from pathlib import Path

import pytest

from app.core.config import settings
from app.modules.media import storage

KEY = "posts/2026/12/a.webp"


@pytest.fixture
def root(tmp_path, monkeypatch) -> Path:
    monkeypatch.setattr(settings, "media_root", str(tmp_path))
    storage._previews.clear()
    yield tmp_path
    storage._previews.clear()


@pytest.fixture
def clock(monkeypatch) -> list[float]:
    now = [1000.0]
    monkeypatch.setattr(storage.time, "monotonic", lambda: now[0])
    return now


def add_thumb(root: Path) -> str:
    thumb = storage.thumb_key(KEY)
    (root / thumb).parent.mkdir(parents=True, exist_ok=True)
    (root / thumb).write_bytes(b"x")
    return thumb


def test_checks_file_once(root, clock, monkeypatch):
    thumb = add_thumb(root)
    assert storage.image_preview_key(KEY) == thumb

    def fail(*args):
        raise AssertionError("파일을 다시 확인했다")

    monkeypatch.setattr(storage, "_path", fail)
    clock[0] += storage.PREVIEW_FOUND_TTL - 1
    assert storage.image_preview_key(KEY) == thumb


def test_missing_preview_is_checked_again_soon(root, clock):
    assert storage.image_preview_key(KEY) == KEY
    thumb = add_thumb(root)
    assert storage.image_preview_key(KEY) == KEY
    clock[0] += storage.PREVIEW_MISSING_TTL
    assert storage.image_preview_key(KEY) == thumb


def test_removed_preview_is_forgotten(root, clock):
    thumb = add_thumb(root)
    storage.image_preview_key(KEY)
    storage.remove([KEY, thumb])
    assert storage.image_preview_key(KEY) == KEY


def test_still_rejects_path_outside_root(root):
    with pytest.raises(ValueError):
        storage.image_preview_key("../../outside/a.webp")


def test_cache_does_not_grow_without_limit(root, monkeypatch):
    monkeypatch.setattr(storage, "PREVIEW_CACHE_SIZE", 3)
    for i in range(10):
        storage.image_preview_key(f"posts/{i}.webp")
    assert len(storage._previews) <= 3
