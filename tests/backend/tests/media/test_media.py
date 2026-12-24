"""사진 업로드·첨부 (BE-MED-01·02, handoff docs/handoff/backend-media.md §9).

테스트 사진은 모두 Pillow로 코드에서 만든 합성 이미지다.
"""

import io
from datetime import timedelta
from pathlib import Path

import pytest
from PIL import Image
from sqlalchemy import select
from sqlalchemy.orm import Session

from tests.helpers import set_user
from tmi_sns.core.config import settings
from tmi_sns.db.base import utcnow
from tmi_sns.modules.media import storage
from tmi_sns.modules.posts.models import MediaAsset

BODY = {"title": "사진 글", "content": "오늘 찍은 사진"}


@pytest.fixture
def media_root(tmp_path, monkeypatch) -> Path:
    monkeypatch.setattr(settings, "media_root", str(tmp_path))
    return tmp_path


def make_image(fmt="PNG", size=(300, 200), mode="RGB", color=(200, 30, 30), **save) -> bytes:
    image = Image.new(mode, size, color)
    buffer = io.BytesIO()
    image.save(buffer, fmt, **save)
    return buffer.getvalue()


def upload(client, data: bytes, name="photo.png", content_type="image/png"):
    return client.post("/api/media", files={"file": (name, data, content_type)})


def saved(root: Path, url: str) -> Image.Image:
    key = url.removeprefix(settings.media_url_prefix)
    return Image.open(root / key)


def files_in(root: Path) -> list[Path]:
    return [path for path in root.rglob("*") if path.is_file()]


def assets(engine) -> list[MediaAsset]:
    with Session(engine) as session:
        return list(session.scalars(select(MediaAsset).order_by(MediaAsset.id)))


# ---- 업로드 정상 ----


@pytest.mark.parametrize(
    ("fmt", "content_type"), [("PNG", "image/png"), ("JPEG", "image/jpeg"), ("WEBP", "image/webp")]
)
def test_upload_saves_detail_and_thumb_webp(auth_client, media_root, engine, fmt, content_type):
    response = upload(auth_client, make_image(fmt, (2000, 1000)), content_type=content_type)
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["status"] == "uploaded"
    assert body["url"].startswith("/media/posts/") and body["url"].endswith(".webp")
    assert (body["width"], body["height"]) == (1600, 800)
    with saved(media_root, body["url"]) as detail, saved(media_root, body["thumb_url"]) as thumb:
        assert detail.format == thumb.format == "WEBP"
        assert detail.size == (1600, 800)
        assert thumb.size == (480, 240)
    [asset] = assets(engine)
    assert (asset.kind, asset.mime_type, asset.post_id) == ("image", "image/webp", None)
    assert asset.byte_size == (media_root / asset.storage_key).stat().st_size


def test_small_image_is_not_enlarged(auth_client, media_root):
    body = upload(auth_client, make_image(size=(300, 200))).json()
    with saved(media_root, body["url"]) as detail, saved(media_root, body["thumb_url"]) as thumb:
        assert detail.size == thumb.size == (300, 200)


def test_profile_photo_upload_replace_and_remove(auth_client, client, media_root, engine):
    first = auth_client.post(
        "/api/media?purpose=profile",
        files={"file": ("avatar.png", make_image(size=(600, 600)), "image/png")},
    )
    assert first.status_code == 201, first.text
    photo = first.json()
    assert photo["url"].startswith("/media/profiles/")
    path = "/api/me/profile"
    response = auth_client.patch(path, json={"avatar_media_id": photo["id"], "bio": "소개"})
    assert response.status_code == 200
    assert response.json()["avatar_url"] == photo["thumb_url"]
    assert auth_client.get("/api/auth/me").json()["avatar_url"] == photo["thumb_url"]
    profile = client.get("/api/users/tester1").json()
    assert profile["avatar_url"] == photo["thumb_url"]
    # 확대 보기(#202)는 줄이지 않은 사진을 쓴다.
    assert profile["avatar_detail_url"] == response.json()["avatar_detail_url"] == photo["url"]
    assert auth_client.patch(path, json={"avatar_media_id": photo["id"]}).status_code == 200
    assert auth_client.delete(f"/api/media/{photo['id']}").status_code == 409
    assert len(files_in(media_root)) == 2

    second = auth_client.post(
        "/api/media?purpose=profile",
        files={"file": ("avatar.png", make_image(size=(600, 600)), "image/png")},
    ).json()
    changed = auth_client.patch(path, json={"avatar_media_id": second["id"]}).json()
    assert changed["avatar_url"] == second["thumb_url"]
    assert changed["bio"] == "소개"
    old, current = assets(engine)
    assert (old.status, current.status, current.post_id) == ("deleted", "attached", None)
    assert not (media_root / old.storage_key).is_file()
    assert not (media_root / storage.thumb_key(old.storage_key)).is_file()

    removed = auth_client.patch(path, json={"avatar_media_id": None})
    assert removed.status_code == 200 and removed.json()["avatar_url"] is None
    profile = client.get("/api/users/tester1").json()
    assert profile["avatar_url"] is None and profile["avatar_detail_url"] is None
    assert not files_in(media_root)


@pytest.mark.parametrize(
    ("stored_width", "checked"), [(400, False), (480, False), (481, True), (0, True)]
)
def test_small_avatar_skips_thumbnail_lookup(
    auth_client, media_root, engine, monkeypatch, stored_width, checked
):
    """원본이 목록용 크기 이하면 파일을 찾지 않는다. 크기를 모르는 이관 사진(0)은 찾는다(#180)."""
    photo = auth_client.post(
        "/api/media?purpose=profile", files={"file": ("avatar.png", make_image(), "image/png")}
    ).json()
    auth_client.patch("/api/me/profile", json={"avatar_media_id": photo["id"]})
    with Session(engine) as session:
        session.get(MediaAsset, photo["id"]).width = stored_width
        session.commit()

    looked: list[str] = []
    found = storage.image_preview_key
    monkeypatch.setattr(storage, "image_preview_key", lambda key: looked.append(key) or found(key))
    url = auth_client.get("/api/users/tester1").json()["avatar_url"]
    assert bool(looked) is checked
    assert url == (photo["thumb_url"] if checked else photo["url"])


def test_profile_rejects_foreign_upload_and_post_attachment(auth_client, other_client, media_root):
    foreign = upload(other_client, make_image()).json()["id"]
    own = upload(auth_client, make_image()).json()["id"]
    post = auth_client.post("/api/posts", json={**BODY, "media_ids": [own]})
    assert post.status_code == 201
    for media_id in (foreign, own):
        response = auth_client.patch("/api/me/profile", json={"avatar_media_id": media_id})
        assert response.status_code == 422
    assert auth_client.get("/api/users/tester1").json()["avatar_url"] is None


def test_exif_rotation_applied_and_metadata_removed(auth_client, media_root):
    image = Image.new("RGB", (300, 200), (0, 0, 255))
    image.paste((255, 0, 0), (0, 0, 150, 200))  # 왼쪽 절반 빨강
    exif = Image.Exif()
    exif[0x0112] = 6  # Orientation: 시계 방향 90도 회전해서 볼 것
    exif[0x8825] = {2: (37.0, 33.0, 0.0)}  # GPS 위도
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", exif=exif)

    body = upload(auth_client, buffer.getvalue(), "photo.jpg", "image/jpeg").json()
    assert (body["width"], body["height"]) == (200, 300)
    with saved(media_root, body["url"]) as detail:
        assert detail.size == (200, 300)
        assert not detail.getexif()
        assert "exif" not in detail.info and "xmp" not in detail.info
        # 회전 후 원래 왼쪽(빨강)은 위쪽에 온다.
        red, _, blue = detail.convert("RGB").getpixel((100, 20))
        assert red > 200 and blue < 60


def test_transparent_png_keeps_alpha(auth_client, media_root):
    data = make_image("PNG", (100, 100), "RGBA", (10, 20, 30, 0))
    body = upload(auth_client, data).json()
    with saved(media_root, body["url"]) as detail:
        assert detail.mode == "RGBA"
        assert detail.getpixel((50, 50))[3] == 0


# ---- 검증 실패 ----


def test_rejects_non_image_with_image_extension(auth_client, media_root, engine):
    response = upload(
        auth_client, b"<svg xmlns='http://www.w3.org/2000/svg'/>", "a.jpg", "image/jpeg"
    )
    assert response.status_code == 422
    assert response.json()["code"] == "UNSUPPORTED_MEDIA"
    assert files_in(media_root) == [] and assets(engine) == []


def test_rejects_gif(auth_client, media_root):
    response = upload(auth_client, make_image("GIF"), "a.gif", "image/gif")
    assert response.status_code == 422


def test_rejects_animated_webp(auth_client, media_root):
    frames = [Image.new("RGB", (50, 50), color) for color in ("red", "blue")]
    buffer = io.BytesIO()
    frames[0].save(buffer, "WEBP", save_all=True, append_images=frames[1:])
    assert upload(auth_client, buffer.getvalue(), "a.webp", "image/webp").status_code == 422


def test_rejects_truncated_jpeg(auth_client, media_root):
    data = make_image("JPEG", (800, 600))
    response = upload(auth_client, data[: len(data) // 2], "a.jpg", "image/jpeg")
    assert response.status_code == 422
    assert response.json()["code"] == "INVALID_IMAGE"


def test_rejects_file_over_5mb(auth_client, media_root):
    data = make_image() + b"\0" * (5 * 1024 * 1024)
    assert upload(auth_client, data).status_code == 413


def test_rejects_too_many_pixels_before_decoding(auth_client, media_root):
    data = make_image("PNG", (8000, 8000), "1", 0)  # 파일은 작지만 6400만 화소
    response = upload(auth_client, data)
    assert response.status_code == 422
    assert response.json()["code"] == "IMAGE_TOO_LARGE"


# ---- 권한·저장소 ----


def test_upload_requires_login(client, media_root):
    assert upload(client, make_image()).status_code == 401


def test_suspended_member_cannot_upload(auth_client, media_root, engine):
    set_user(engine, "tester1", status="suspended", suspended_until=utcnow() + timedelta(days=1))
    assert upload(auth_client, make_image()).status_code == 403


def test_upload_503_without_media_root(auth_client, monkeypatch):
    monkeypatch.setattr(settings, "media_root", None)
    response = upload(auth_client, make_image())
    assert response.status_code == 503
    assert response.json()["code"] == "STORAGE_UNAVAILABLE"


def test_second_file_failure_leaves_nothing(auth_client, media_root, engine, monkeypatch):
    real_write = storage.write
    calls = []

    def failing_write(base, key, data):
        calls.append(key)
        if len(calls) == 2:
            raise OSError("disk full")
        real_write(base, key, data)

    monkeypatch.setattr(storage, "write", failing_write)
    assert upload(auth_client, make_image()).status_code == 503
    assert files_in(media_root) == [] and assets(engine) == []


def test_db_failure_removes_written_files(auth_client, media_root, monkeypatch):
    from sqlalchemy.exc import OperationalError

    def broken_commit(self):
        raise OperationalError("INSERT", {}, Exception("db down"))

    monkeypatch.setattr(Session, "commit", broken_commit)
    assert upload(auth_client, make_image()).status_code == 503
    assert files_in(media_root) == []


# ---- 삭제 ----


def test_delete_own_uploaded_media(auth_client, media_root, engine):
    body = upload(auth_client, make_image()).json()
    assert auth_client.delete(f"/api/media/{body['id']}").status_code == 204
    assert files_in(media_root) == []
    assert assets(engine)[0].status == "deleted"
    assert auth_client.delete(f"/api/media/{body['id']}").status_code == 404


def test_cannot_delete_others_media(auth_client, other_client, media_root):
    media_id = upload(auth_client, make_image()).json()["id"]
    assert other_client.delete(f"/api/media/{media_id}").status_code == 404


def test_cannot_delete_attached_media(auth_client, media_root):
    media_id = upload(auth_client, make_image()).json()["id"]
    assert auth_client.post("/api/posts", json={**BODY, "media_ids": [media_id]}).status_code == 201
    assert auth_client.delete(f"/api/media/{media_id}").status_code == 409


# ---- 게시물 연결 ----


def test_post_with_media_detail_and_list(auth_client, client, media_root):
    first = upload(auth_client, make_image(size=(2000, 1000))).json()
    second = upload(auth_client, make_image(size=(600, 900))).json()
    created = auth_client.post(
        "/api/posts", json={**BODY, "media_ids": [second["id"], first["id"]]}
    )
    assert created.status_code == 201, created.text
    post_id = created.json()["id"]

    detail = client.get(f"/api/posts/{post_id}").json()
    assert [item["id"] for item in detail["media"]] == [second["id"], first["id"]]
    assert detail["media"][0] == {
        "id": second["id"],
        "kind": "image",
        "url": second["url"],
        "thumb_url": second["thumb_url"],
        "width": 600,
        "height": 900,
    }

    listing = client.get("/api/posts")
    [summary] = listing.json()["items"]
    assert summary["thumbnail_url"] == second["thumb_url"]
    assert summary["thumbnail_kind"] == "image"
    # 목록 응답에는 상세용 큰 사진 주소가 없다.
    assert second["url"] not in listing.text and first["url"] not in listing.text


def test_post_without_media_has_empty_fields(auth_client, media_root):
    post_id = auth_client.post("/api/posts", json=BODY).json()["id"]
    assert auth_client.get(f"/api/posts/{post_id}").json()["media"] == []
    assert auth_client.get("/api/posts").json()["items"][0]["thumbnail_url"] is None


@pytest.mark.parametrize(
    ("kind", "name", "mime_type"),
    [
        ("image", "imported.jpg", "image/jpeg"),
        ("video", "imported.mp4", "video/mp4"),
    ],
)
def test_imported_attachment_uses_original_url(
    auth_client, client, media_root, engine, kind, name, mime_type
):
    uploaded = upload(auth_client, make_image()).json()
    created = auth_client.post("/api/posts", json={**BODY, "media_ids": [uploaded["id"]]})
    post_id = created.json()["id"]
    key = f"posts/2026/12/{post_id}/{name}"
    with Session(engine) as session:
        asset = session.get(MediaAsset, uploaded["id"])
        asset.kind = kind
        asset.storage_key = key
        asset.mime_type = mime_type
        session.commit()
    storage.write(media_root, key, b"imported")

    url = f"/media/{key}"
    [item] = client.get(f"/api/posts/{post_id}").json()["media"]
    assert (item["kind"], item["url"], item["thumb_url"]) == (kind, url, url)
    [summary] = client.get("/api/posts").json()["items"]
    assert (summary["thumbnail_kind"], summary["thumbnail_url"]) == (kind, url)


def test_cannot_attach_others_media(auth_client, other_client, media_root, engine):
    media_id = upload(other_client, make_image()).json()["id"]
    response = auth_client.post("/api/posts", json={**BODY, "media_ids": [media_id]})
    assert response.status_code == 422
    assert auth_client.get("/api/posts").json()["items"] == []
    assert assets(engine)[0].status == "uploaded"


def test_media_cannot_be_attached_twice(auth_client, media_root):
    media_id = upload(auth_client, make_image()).json()["id"]
    payload = {**BODY, "media_ids": [media_id]}
    assert auth_client.post("/api/posts", json=payload).status_code == 201
    assert auth_client.post("/api/posts", json=payload).status_code == 422


def test_failed_post_leaves_media_uploaded(auth_client, media_root, engine):
    good = upload(auth_client, make_image()).json()["id"]
    response = auth_client.post("/api/posts", json={**BODY, "media_ids": [good, 999]})
    assert response.status_code == 422
    asset = assets(engine)[0]
    assert (asset.status, asset.post_id) == ("uploaded", None)
    # 같은 사진으로 다시 쓰면 붙는다.
    assert auth_client.post("/api/posts", json={**BODY, "media_ids": [good]}).status_code == 201


@pytest.mark.parametrize("media_ids", [[1, 2, 3, 4, 5], [1, 1]])
def test_media_ids_limits(auth_client, media_root, media_ids):
    for _ in range(4):
        upload(auth_client, make_image())
    assert auth_client.post("/api/posts", json={**BODY, "media_ids": media_ids}).status_code == 422


def test_deleting_post_deletes_media(auth_client, media_root, engine):
    media_id = upload(auth_client, make_image()).json()["id"]
    post_id = auth_client.post("/api/posts", json={**BODY, "media_ids": [media_id]}).json()["id"]
    assert auth_client.delete(f"/api/posts/{post_id}").status_code == 204
    assert assets(engine)[0].status == "deleted"
    assert files_in(media_root) == []


def test_two_servers_sharing_media_root_see_same_file(auth_client, client, media_root):
    """Blue/Green: 같은 MEDIA_ROOT(NFS)면 한쪽에서 올린 사진을 다른 쪽에서도 찾는다."""
    body = upload(auth_client, make_image()).json()
    post_id = auth_client.post("/api/posts", json={**BODY, "media_ids": [body["id"]]}).json()["id"]
    url = client.get(f"/api/posts/{post_id}").json()["media"][0]["url"]
    assert (media_root / url.removeprefix(settings.media_url_prefix)).is_file()
