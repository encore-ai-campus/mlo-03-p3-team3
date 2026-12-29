import json
import secrets
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "scripts"))
import migrate_media as cli  # noqa: E402

KEY = "posts/2026/12/a.webp"
THUMB = KEY.replace(".webp", "_t480.webp")
CHAT = "chat/clip.mp4"


@pytest.fixture
def sample(tmp_path):
    root = tmp_path / "media"
    private = tmp_path / "private"
    (root / KEY).parent.mkdir(parents=True)
    (private / CHAT).parent.mkdir(parents=True)
    (root / KEY).write_bytes(b"webp")
    (root / THUMB).write_bytes(b"small")
    (private / CHAT).write_bytes(b"mp4")
    inventory = tmp_path / "rows.tsv"
    inventory.write_text(
        "storage_key\tmime_type\tbyte_size\tstate\n"
        f"{KEY}\timage/webp\t4\tpost\n{CHAT}\tvideo/mp4\t3\tchat\n"
        "posts/gone.webp\timage/webp\t1\tdeleted\n"
        "posts/failed.mp4\tvideo/mp4\t0\tfailed\n",
        encoding="utf-8",
    )

    def call(*flags, code=0):
        report = tmp_path / (secrets.token_hex(6) + ".jsonl")
        result = cli.main(
            [
                "--source",
                str(root),
                str(private),
                "--inventory",
                str(inventory),
                "--report",
                str(report),
                *map(str, flags),
            ]
        )
        assert result == code
        if code == 2:
            return {}
        return {r["key"]: r for r in map(json.loads, report.read_text().splitlines())}

    return root, private, call


def test_dry_run_dedup_missing_and_orphans(sample, memory):
    root, private, call = sample
    (root / "posts/other.webp").write_bytes(b"orphan")
    rows = call("--source", root, private)
    assert rows[KEY]["sources"] == 1 and rows[CHAT]["bytes"] == 3
    assert rows[THUMB]["status"] == "planned" and rows["posts/other.webp"]["status"] == "orphan"
    assert rows["posts/failed.mp4"]["status"] == "failed"
    assert rows["posts/gone.webp"]["status"] == "deleted"
    (root / THUMB).unlink()
    assert call()[THUMB]["status"] == "missing_thumb"
    (private / CHAT).unlink()
    assert call(code=1)[CHAT]["status"] == "missing"
    assert memory.calls == []


def test_source_conflict_and_symlink(sample, tmp_path):
    root, private, call = sample
    other = tmp_path / "second"
    (other / KEY).parent.mkdir(parents=True)
    (other / KEY).write_bytes(b"else")
    assert call("--source", other, private, code=1)[KEY]["status"] == "conflict"
    (other / KEY).write_bytes(b"webp")
    assert call("--source", other, private)[KEY]["sources"] == 2
    (root / KEY).unlink()
    (root / KEY).symlink_to(other / KEY)
    assert call(code=1)[KEY]["status"] == "missing"
    (tmp_path / "link").symlink_to(root)
    call("--source", tmp_path / "link", private, code=2)
    with pytest.raises(OSError), cli.source(root, KEY):
        pass


def test_restart_after_interruption_and_corruption(sample, memory, monkeypatch):
    for name in ["S3_ACCESS_KEY_ID", "S3_SECRET_ACCESS_KEY"]:
        monkeypatch.setenv(name, secrets.token_hex(12))
    _, _, call = sample
    args = ["--endpoint", "http://127.0.0.1:1", "--bucket", "test-local"]
    put = memory.put_object

    def interrupt(**kw):
        if kw["Key"] == THUMB:
            raise KeyboardInterrupt
        put(**kw)

    monkeypatch.setattr(memory, "put_object", interrupt)
    with pytest.raises(KeyboardInterrupt):
        call("--apply", *args)
    assert list(memory.files) == [KEY]
    monkeypatch.setattr(memory, "put_object", put)
    rows = call("--apply", *args)
    assert rows[KEY]["status"] == "skipped" and rows[THUMB]["status"] == "copied"
    assert rows[CHAT]["target_sha256"] == rows[CHAT]["sha256"]
    memory.files[KEY] = (b"oops", "image/webp")
    assert call("--verify", *args, code=1)[KEY]["status"] == "mismatch"
    assert call("--apply", *args, code=1)[KEY]["status"] == "conflict"
    assert memory.files[KEY][0] == b"oops"
    assert all(b.closed for b in memory.bodies)


def test_real_minio_copy(sample, minio):
    _, _, call = sample
    args = ["--endpoint", minio.endpoint, "--bucket", minio.bucket]
    assert call("--verify", *args, code=1)[KEY]["status"] == "missing_target"
    for mode, status in [("--apply", "copied"), ("--apply", "skipped"), ("--verify", "verified")]:
        rows = call(mode, *args)
        for key in (KEY, THUMB, CHAT):
            assert rows[key]["status"] == status
            assert rows[key]["target_sha256"] == rows[key]["sha256"]
    minio.client().put_object(Bucket=minio.bucket, Key=KEY, Body=b"oops", ContentType="image/webp")
    assert call("--apply", *args, code=1)[KEY]["status"] == "conflict"


def test_invalid_and_processing_records(sample, tmp_path):
    root, private, call = sample
    with (tmp_path / "rows.tsv").open("a") as rows:
        rows.write("posts/new.mp4\tvideo/mp4\t4\tprocessing\n")
        rows.write("posts/image.webp\timage/png\t4\tpost\n")
        rows.write("https://example.test/signed?token=hidden\timage/png\t4\tpost\n")
    result = call(code=1)
    assert result["posts/new.mp4"]["status"] == "processing"
    assert result["posts/image.webp"]["status"] == "invalid"
    assert "hidden" not in json.dumps(result)
    assert result[KEY]["status"] == "planned"
