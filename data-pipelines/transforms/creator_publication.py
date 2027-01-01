"""작성자 Gold의 변경할 수 없는 주별 게시본과 완료 정보."""

import json
from datetime import date, timedelta
from hashlib import sha256
from uuid import uuid4

from daily import utcnow
from lake import MART, Lake

FACT = f"{MART}/fact_creator_week"
METRIC_VERSION = "creator-growth-v1"
MAX_SAFE_COUNT = 9_007_199_254_740_991
OPTIONAL_COUNTS = ("lost_follower_count", "follower_count", "sanction_count")


def encoded(value) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")


def digest(value) -> str:
    return sha256(encoded(value)).hexdigest()


def partition_version(lake: Lake, table: str, day: date) -> str | None:
    """현재 읽을 원천 파일과 완료 표시로 사본의 세대를 식별한다."""
    if not lake.has(table, day):
        return None
    path = lake.hadoop.Path(lake.path(table, day))
    files = lake.fs.listFiles(path, True)
    version = []
    while files.hasNext():
        file = files.next()
        version.append((str(file.getPath()), file.getLen(), file.getModificationTime()))
    return digest(sorted(version))


def publication(lake: Lake, monday: date) -> dict | None:
    """주별 가장 최근 게시본을 고른다. 이후 읽기는 그 게시본의 경로에 고정한다."""
    root = lake.path(FACT, monday) + "/_generations"
    paths = lake.fs.globStatus(lake.hadoop.Path(root + "/*")) or []
    numbers = [
        int(name)
        for item in paths
        if item.isDirectory() and (name := item.getPath().getName()).isdigit()
    ]
    if not numbers:
        return None
    number = max(numbers)
    path = f"{root}/{number}"
    success = lake.hadoop.Path(path + "/data/_SUCCESS")
    if not lake.fs.exists(success):
        raise ValueError(f"{monday} 게시본 {number}에 완료 표시가 없습니다.")
    stream = lake.fs.open(lake.hadoop.Path(path + "/_publication.json"))
    try:
        body = lake.spark._jvm.org.apache.commons.io.IOUtils.toString(stream, "UTF-8")
        manifest = json.loads(body)
    finally:
        stream.close()
    if (
        manifest["publication_id"] != number
        or manifest["week_start"] != monday.isoformat()
        or manifest["partition"] != path + "/data"
    ):
        raise ValueError(f"{monday} 게시본 {number}과 완료 정보가 일치하지 않습니다.")
    return manifest


def published_weeks(lake: Lake) -> list[date]:
    """완료 정보가 있는 주만 달력 순서대로 돌려준다."""
    paths = lake.fs.globStatus(lake.hadoop.Path(lake.path(FACT) + "/dt=*/_generations/*")) or []
    return sorted(
        {
            date.fromisoformat(item.getPath().getParent().getParent().getName()[3:])
            for item in paths
            if item.isDirectory() and item.getPath().getName().isdigit()
        }
    )


def read_published(lake: Lake, *manifests: dict):
    return lake.spark.read.parquet(*(manifest["partition"] for manifest in manifests))


def contents(frame, monday: date, final: bool) -> dict:
    """정렬된 논리 행을 검사하고 물리 파일 이름에 무관한 지문을 만든다."""
    marker = sha256()
    counts = {name: 0 for name in frame.columns if name.endswith("_count")}
    nulls = dict.fromkeys(frame.columns, 0)
    prev = None
    size = duplicates = 0
    for row in frame.orderBy("author_id").toLocalIterator():
        values = row.asDict()
        author = values["author_id"]
        if author is None or author == prev:
            duplicates += 1
        if author is not None and author <= 0:
            raise ValueError("작성자 ID 범위를 벗어났습니다.")
        if values["dt"] != monday or values["is_final"] != final:
            raise ValueError("Gold 행의 날짜나 확정 상태가 게시 주와 다릅니다.")
        for name, value in values.items():
            if value is None:
                nulls[name] += 1
            if name in counts:
                if value is None and name in OPTIONAL_COUNTS:
                    continue
                if value is None or not 0 <= value <= MAX_SAFE_COUNT:
                    raise ValueError(f"{name} 값이 없거나 안전한 정수 범위를 벗어났습니다.")
                counts[name] += value
        if not (
            0 <= values["active_week_count_8w"] <= values["history_week_count"] <= 8
            and values["engagement_up_streak_weeks"] >= 0
        ):
            raise ValueError("작성자 관측 주 수 또는 연속 횟수가 올바르지 않습니다.")
        marker.update(encoded(values) + b"\n")
        prev = author
        size += 1
    return {
        "row_count": size,
        "duplicate_keys": duplicates,
        "data_fingerprint": marker.hexdigest(),
        "counts": counts,
        "null_counts": nulls,
    }


def publish(
    lake: Lake, frame, monday: date, final: bool, previous, info: dict, validate=None
) -> dict:
    """Parquet 및 완료 정보를 검증한 뒤 동일 파일시스템에서 한 번에 공개한다."""
    number = previous["publication_id"] + 1 if previous else 1
    table = f"{FACT}/dt={monday}/_pending-{uuid4().hex}"
    stage = lake.path(table)
    root = lake.path(FACT, monday) + "/_generations"
    target = f"{root}/{number}"
    path = lake.hadoop.Path
    try:
        lake.write(frame, f"{table}/data", None)
        if not lake.fs.exists(path(stage + "/data/_SUCCESS")):
            raise ValueError("새 Gold 데이터에 완료 표시가 없습니다.")
        stored = lake.spark.read.parquet(stage + "/data")
        if contents(stored, monday, final) != info["contents"]:
            raise ValueError("임시 Gold 데이터의 행 수 또는 지문이 다릅니다.")
        manifest = info | {
            "week_start": monday.isoformat(),
            "is_final": final,
            "publication_id": number,
            "partition": target + "/data",
            "computed_at": utcnow().isoformat(timespec="milliseconds") + "Z",
            "row_count": info["contents"]["row_count"],
        }
        out = lake.fs.create(path(stage + "/_publication.json"), False)
        try:
            out.write(bytearray(encoded(manifest)))
        finally:
            out.close()
        lake.fs.mkdirs(path(root))
        if validate:
            validate()
        rename_generation(lake, stage, target)
        return manifest
    finally:
        lake.fs.delete(path(stage), True)


def rename_generation(lake: Lake, stage: str, target: str) -> None:
    """같은 번호를 동시에 게시하는 경우에도 이미 열린 게시본을 바꾸지 않는다."""
    spark = lake.spark
    context = lake.hadoop.FileContext.getFileContext(
        lake.fs.getUri(), spark._jsc.hadoopConfiguration()
    )
    flags = spark.sparkContext._gateway.new_array(lake.hadoop.Options.Rename, 1)
    flags[0] = lake.hadoop.Options.Rename.NONE
    # FileContext는 FileSystem과 달리 hdfs:///처럼 서버 이름이 없는 경로를 거절한다.
    old, new = (lake.fs.makeQualified(lake.hadoop.Path(path)) for path in (stage, target))
    context.rename(old, new, flags)


def prior_weeks(monday: date) -> list[date]:
    return [monday - timedelta(weeks=n) for n in range(1, 8)]
