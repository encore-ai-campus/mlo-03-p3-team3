"""미디어 TSV와 원본 루트 대조, 조건부 복사, 전체 재검증. 기본은 오프라인 조사."""

import argparse
import csv
import hashlib
import json
import os
import stat
import sys
from collections import Counter, defaultdict
from contextlib import closing, contextmanager
from mimetypes import guess_type
from pathlib import Path

from botocore.exceptions import ClientError

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services/sns/backend"))
from tmi_sns.core.s3 import ERRORS, S3, allowed

SKIP = {"deleted", "failed", "detached"}
LIVE = {"post", "profile", "ad", "hidden", "pending", "chat"}
BAD = {
    "missing",
    "conflict",
    "invalid",
    "processing",
    "error",
    "mismatch",
    "unsafe",
    "missing_target",
}


def safe_key(key):
    if allowed(key, chat=key.startswith("chat/")):
        return key
    return "sha256:" + hashlib.sha256(os.fsencode(key)).hexdigest()


def inventory(path, report):
    items = {}
    with path.open(encoding="utf-8", newline="") as f:
        rows = csv.DictReader(f, delimiter="\t")
        if rows.fieldnames != ["storage_key", "mime_type", "byte_size", "state"]:
            raise ValueError("TSV")
        for row in rows:
            if None in row or None in row.values():
                raise ValueError("TSV")
            key, mime, size, state = row.values()
            chat = key.startswith("chat/")
            if not allowed(key, chat=chat):
                report(safe_key(key), "invalid", reason="key")
                continue
            if key in items:
                report(key, "conflict", reason="duplicate_inventory_key")
                items[key] = None
                continue
            if state == "processing":
                report(key, "processing", state=state)
                items[key] = None
                continue
            if (
                state not in LIVE | SKIP
                or not size.isdecimal()
                or (
                    state in LIVE
                    and ((state == "chat") != chat or guess_type(key)[0] != mime)
                )
            ):
                report(key, "invalid", reason="state_size_or_mime")
                items[key] = None
                continue
            items[key] = (state, mime, int(size), False)
            if not chat and mime.startswith("image/"):
                stem, ext = key.rsplit(".", 1)
                thumb = f"{stem}_t480.{ext}"
                if stem.endswith("_t480") or thumb in items or not allowed(thumb):
                    report(key, "conflict", reason="thumbnail_key")
                    items[key] = None
                    if thumb in items:
                        items[thumb] = None
                    continue
                items[thumb] = (state, mime, None, True)
    return items


def roots(pairs):
    found = {}
    for pair in pairs:
        for private, raw in enumerate(pair):
            root = Path(raw).absolute()
            if root.resolve(strict=True) != root or not root.is_dir():
                raise ValueError("루트 또는 심볼릭 링크")
            for other in found:
                if root != other and (
                    root.is_relative_to(other) or other.is_relative_to(root)
                ):
                    raise ValueError("중첩 루트")
            if found.setdefault(root, private) != private:
                raise ValueError("채팅 경로 중복")
    return found


def scan(locations, report):
    files = defaultdict(list)
    seen = set()

    def abort(exc):
        raise exc

    for root, private in locations.items():
        ident = (root.stat().st_dev, root.stat().st_ino)
        if ident in seen:
            continue
        seen.add(ident)
        for folder, dirs, names in os.walk(root, onerror=abort):
            for name in dirs + names:
                path = Path(folder) / name
                key = path.relative_to(root).as_posix()
                mode = path.lstat().st_mode
                if stat.S_ISDIR(mode):
                    continue
                if not stat.S_ISREG(mode) or key.startswith("chat/") != bool(private):
                    report(safe_key(key), "unsafe", reason="link_type_or_root")
                else:
                    files[key].append(root)
    return files


@contextmanager
def source(root, key):
    # 확인 뒤 파일이 교체돼도 링크를 따라가지 않도록 경로 구성 요소마다 검사한다.
    fd = os.open(root, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        *parts, name = key.split("/")
        for part in parts:
            child = os.open(part, os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = child
        with os.fdopen(
            os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd), "rb"
        ) as f:
            if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
                raise ValueError("파일 형식")
            yield f
    finally:
        os.close(fd)


def digest(stream):
    sha = hashlib.sha256()
    size = 0
    while chunk := stream.read(1024 * 1024):
        sha.update(chunk)
        size += len(chunk)
    return size, sha.hexdigest()


def remote(cfg, key):
    try:
        obj = cfg.client().get_object(Bucket=cfg.bucket, Key=key)
    except ClientError as exc:
        if exc.response["Error"]["Code"] == "NoSuchKey":
            return None
        raise
    with closing(obj["Body"]) as body:
        size, sha = digest(body)
        if size != obj["ContentLength"]:
            raise ValueError("대상 길이")
        return size, sha, obj["ContentType"]


def transfer(cfg, mode, root, key, expected, meta):
    if mode == "dry-run":
        return "planned"
    got = remote(cfg, key)
    if got is None and mode == "verify":
        return "missing_target"
    status = "verified" if mode == "verify" else "skipped"
    if got is None:
        with source(root, key) as f:
            if digest(f) != expected[:2]:
                return "conflict"
            f.seek(0)
            try:
                cfg.put(key, f, expected[2])
                status = "copied"
            except ClientError as exc:
                if exc.response["ResponseMetadata"]["HTTPStatusCode"] != 412:
                    raise
        got = remote(cfg, key)
    if got:
        meta.update(target_bytes=got[0], target_sha256=got[1])
    if got != expected:
        return "conflict" if status == "skipped" else "mismatch"
    return status


def run(args, cfg, output):
    counts = Counter()
    total = 0
    source_count = 0
    failed = set()
    states = Counter()

    def report(key, status, **fields):
        counts[status] += 1
        if status in BAD:
            failed.add(key)
        if fields.get("state") and not fields.get("derived"):
            states[fields["state"]] += 1
        entry = {
            "key": key,
            "status": status,
            "reason": status if status in BAD else "",
            "bytes": None,
            "sha256": None,
            **fields,
        }
        output.write(json.dumps(entry, ensure_ascii=True) + "\n")
        output.flush()

    items = inventory(args.inventory, report)
    files = scan(args.locations, report)
    for key, item in items.items():
        paths = files.pop(key, [])
        if item is None:
            continue
        state, mime, expected, derived = item
        meta = {"state": state, "mime": mime, "derived": derived, "sources": len(paths)}
        if state in SKIP:
            report(key, state, **meta)
            continue
        if derived and args.mode == "apply":
            stem, ext = key.rsplit(".", 1)
            if f"{stem.removesuffix('_t480')}.{ext}" in failed:
                report(key, "blocked", reason="original_failed", **meta)
                continue
        try:
            if not paths:
                if derived and cfg and remote(cfg, key) is not None:
                    report(key, "conflict", reason="unexpected_thumbnail", **meta)
                else:
                    report(key, "missing_thumb" if derived else "missing", **meta)
                continue
            variants = set()
            for root in paths:
                with source(root, key) as f:
                    variants.add(digest(f))
            size, sha = next(iter(variants))
            meta.update(bytes=size, sha256=sha)
            if len(variants) > 1:
                report(key, "conflict", variants=sorted(variants), **meta)
                continue
            if not size or (expected is not None and expected != size):
                report(key, "mismatch", reason="inventory_size", **meta)
                continue
            total += size
            source_count += 1
            status = transfer(cfg, args.mode, paths[0], key, (size, sha, mime), meta)
            report(key, status, **meta)
        except (*ERRORS, ValueError, KeyError) as exc:
            report(key, "error", reason=type(exc).__name__, **meta)
    for key, paths in files.items():
        # 관리 대상 외 이름은 경로 대신 지문만 남긴다.
        report(
            safe_key(key),
            "orphan",
            sources=len(paths),
            bytes=(paths[0] / key).lstat().st_size,
        )
    print(
        json.dumps(
            {
                "mode": args.mode,
                "source_bytes": total,
                "source_files": source_count,
                "counts": counts,
                "states": states,
            },
            sort_keys=True,
        )
    )
    return int(any(counts[k] for k in BAD))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    for mode in ("dry-run", "apply", "verify"):
        group.add_argument("--" + mode, dest="mode", action="store_const", const=mode)
    parser.set_defaults(mode="dry-run")
    parser.add_argument(
        "--source",
        nargs=2,
        action="append",
        metavar=("MEDIA_ROOT", "CHAT_MEDIA_ROOT"),
        required=True,
    )
    parser.add_argument("--inventory", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--endpoint")
    parser.add_argument("--bucket")
    args = parser.parse_args(argv)
    if args.mode != "dry-run" and not (args.endpoint and args.bucket):
        parser.error("대상 --endpoint와 --bucket이 필요합니다.")
    try:
        args.locations = roots(args.source)
        if any(
            args.report.resolve().is_relative_to(root)
            for root in (*args.locations, ROOT)
        ):
            raise ValueError("원본·저장소 밖의 새 보고서 경로가 필요합니다.")
        cfg = (
            None if args.mode == "dry-run" else S3.from_env(args.endpoint, args.bucket)
        )
        fd = os.open(args.report, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            return run(args, cfg, f)
    except (ValueError, RuntimeError, OSError, csv.Error) as exc:
        print("목록·경로·설정 확인 필요", type(exc).__name__, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
