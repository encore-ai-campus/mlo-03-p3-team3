from pathlib import Path

import pytest

from tmi_sns.core.config import settings
from tmi_sns.modules.media import storage

KEY = "posts/2026/12/a.webp"


@pytest.fixture
def root(tmp_path, monkeypatch) -> Path:
    monkeypatch.setattr(settings, "media_root", str(tmp_path))
    storage.clear_preview_cache()
    yield tmp_path
    storage.clear_preview_cache()


@pytest.fixture
def clock(monkeypatch) -> list[float]:
    now = [1000.0]
    monkeypatch.setattr(storage.time, "monotonic", lambda: now[0])
    return now


def add_thumb(root: Path, key: str = KEY) -> str:
    thumb = storage.thumb_key(key)
    (root / thumb).parent.mkdir(parents=True, exist_ok=True)
    (root / thumb).write_bytes(b"x")
    return thumb


def forbid_file_checks(monkeypatch):
    def fail(*args):
        raise AssertionError("파일을 다시 확인했다")

    monkeypatch.setattr(storage, "_path", fail)


def test_reads_folder_once_for_many_posts(root, clock, monkeypatch):
    """추천 피드는 매번 다른 글을 보여 주므로, 처음 보는 사진도 파일을 확인하지 않아야 한다."""
    keys = [f"posts/2026/12/{i}.webp" for i in range(30)]
    for key in keys:
        add_thumb(root, key)
    assert storage.image_preview_key(keys[0]) == storage.thumb_key(keys[0])

    forbid_file_checks(monkeypatch)
    assert [storage.image_preview_key(k) for k in keys] == [storage.thumb_key(k) for k in keys]


def test_preview_added_after_listing_is_found(root, clock):
    add_thumb(root, KEY)
    storage.image_preview_key(KEY)
    later = add_thumb(root, "posts/2026/12/later.webp")
    assert storage.image_preview_key("posts/2026/12/later.webp") == later


def test_profile_preview_is_checked_once(root, clock, monkeypatch):
    key = "profiles/7/a.webp"
    thumb = add_thumb(root, key)
    assert storage.image_preview_key(key) == thumb
    forbid_file_checks(monkeypatch)
    clock[0] += storage.PREVIEW_FOUND_TTL - 1
    assert storage.image_preview_key(key) == thumb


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
