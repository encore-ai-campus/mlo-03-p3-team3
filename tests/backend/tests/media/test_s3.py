import asyncio
import io
import secrets
from importlib import import_module
from pathlib import Path

import pytest
from botocore.exceptions import ClientError
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from tests.ads.test_self_serve import (  # noqa: F401
    BASE,
    SITE,
    advertiser,
    brand,
    made,
    manager,
    ok,
    site,
)
from tests.chat.test_chat import _box, direct
from tests.helpers import signed_up
from tests.media.test_media import BODY, make_image, upload
from tmi_sns.modules.media import storage
from tmi_sns.modules.media.delivery import ObjectResponse
from tmi_sns.modules.posts.models import MediaAsset, Post

VIDEO = _box(b"ftyp", b"isom0000") + _box(b"moov", b"meta") + _box(b"mdat", b"video")


@pytest.mark.parametrize("name", ["sns", "admin", "advertiser"])
def test_settings_and_independent_packages(monkeypatch, name, tmp_path):
    conf = import_module(f"tmi_{name}.core.config")
    module = import_module(f"tmi_{name}.core.s3")
    assert (
        Path(module.__file__).read_bytes()
        == Path(import_module("tmi_sns.core.s3").__file__).read_bytes()
    )
    monkeypatch.setenv("STORAGE_BACKEND", "s3")
    monkeypatch.delenv("S3_ACCESS_KEY_ID", raising=False)
    with pytest.raises(RuntimeError):
        conf.load_settings()
    secret = secrets.token_hex(20)
    for k, v in dict(
        S3_BUCKET="test-local",
        S3_ACCESS_KEY_ID=secret,
        S3_SECRET_ACCESS_KEY=secret,
        S3_REGION="us-east-1",
        S3_ENDPOINT_URL="https://example.test:9001",
    ).items():
        monkeypatch.setenv(k, v)
    with pytest.raises(RuntimeError):
        conf.load_settings()
    monkeypatch.setenv("S3_ENDPOINT_URL", "https://example.test:9000")
    cfg = conf.load_settings()
    assert secret not in repr(cfg) + repr(cfg.s3)
    client = cfg.s3.client()
    assert client.meta.config.signature_version == "s3v4"
    assert client.meta.config.s3["addressing_style"] == "path"
    monkeypatch.setenv("POST_MEDIA_PATH", "chat/{uuid}.{ext}")
    with pytest.raises(RuntimeError):
        conf.load_settings()
    monkeypatch.delenv("POST_MEDIA_PATH")
    monkeypatch.setenv("S3_CA_BUNDLE", str(tmp_path / "absent"))
    with pytest.raises(RuntimeError):
        conf.load_settings()


def test_upload_public_and_hidden(public, auth_client, memory, engine):
    photo = upload(auth_client, make_image(size=(800, 600))).json()
    assert len(memory.files) == 2
    assert public.get(photo["url"]).content.startswith(b"RIFF")
    assert memory.bodies[-1].closed
    key = photo["thumb_url"][7:]
    post = auth_client.post("/api/posts", json=BODY | {"media_ids": [photo["id"]]}).json()
    memory.calls.clear()
    assert auth_client.get("/api/feed").json()["items"][0]["thumbnail_url"] == photo["thumb_url"]
    assert auth_client.get(f"/api/posts/{post['id']}").status_code == 200
    assert memory.calls == []
    assert public.head(photo["thumb_url"]).status_code == 200
    assert memory.calls == [("HEAD", key)]
    memory.files.pop(key)
    assert public.get(photo["thumb_url"]).content == memory.files[photo["url"][7:]][0]
    with Session(engine) as db:
        db.get(Post, post["id"]).status = "hidden"
        db.commit()
    memory.calls.clear()
    assert public.get(photo["url"]).status_code == 404
    assert public.head(photo["thumb_url"]).status_code == 404
    assert memory.calls == []


def test_profile_replace_and_delete_failure(auth_client, public, memory, monkeypatch, caplog):
    path = "/api/me/profile"

    def avatar():
        return auth_client.post(
            "/api/media?purpose=profile", files={"file": ("a.png", make_image(size=(700, 600)))}
        ).json()

    photo = avatar()
    result = auth_client.patch(path, json={"avatar_media_id": photo["id"]})
    assert result.json()["avatar_url"] == photo["thumb_url"]
    assert public.get(photo["url"]).status_code == 200

    def failed(**kw):
        raise OSError("secret-in-response")

    monkeypatch.setattr(memory, "delete_object", failed)
    assert auth_client.patch(path, json={"avatar_media_id": avatar()["id"]}).status_code == 200
    assert photo["url"][7:] in caplog.text and "secret-in-response" not in caplog.text
    assert len(memory.files) == 4
    assert public.get(photo["url"]).status_code == 404
    assert public.get(photo["thumb_url"]).status_code == 404


def test_collision_and_commit_failure(auth_client, public, memory, monkeypatch):
    key = "posts/2026/12/test.webp"
    thumb = storage.thumb_key(key)
    monkeypatch.setattr(storage, "new_post_key", lambda owner: key)
    memory.files[thumb] = (b"old", "image/webp")
    assert upload(auth_client, make_image()).status_code == 503
    assert memory.files == {thumb: (b"old", "image/webp")}
    memory.files.clear()

    def broken(self):
        raise OperationalError("commit", {}, Exception())

    monkeypatch.setattr(Session, "commit", broken)
    assert upload(auth_client, make_image()).status_code == 503
    assert memory.files == {}


@pytest.mark.parametrize("code", ["AccessDenied", "RequestTimeout"])
def test_thumbnail_error_no_fallback(public, auth_client, memory, monkeypatch, code):
    photo = upload(auth_client, make_image()).json()

    def failed(**kw):
        raise ClientError({"Error": {"Code": code}}, "HeadObject")

    monkeypatch.setattr(memory, "head_object", failed)
    assert public.get(photo["thumb_url"]).status_code == 503
    assert not memory.bodies


def test_deny_unsafe_keys_and_unreferenced(public, memory):
    for path in [
        "chat/file.webp",
        "chat%2Ffile.webp",
        "%2563hat/file.webp",
        "%2e%2e/chat/file.webp",
        "posts/%252e%252e%252fchat/file.webp",
        "posts//abc.webp",
        "other/a.webp",
        "posts/2026/12/unlinked.webp",
        "posts/",
        "",
    ]:
        assert public.get("/media/" + path).status_code == 404
        assert public.head("/media/" + path).status_code == 404
    assert not memory.calls


def check_range(api, path, data, mime):
    headers = {"Range": "bytes=0-3"}
    for method in (api.get, api.head):
        result = method(path, headers=headers)
        assert result.status_code == 206
        assert result.headers["content-type"] == mime
        assert result.headers["accept-ranges"] == "bytes"
        assert result.headers["content-range"] == f"bytes 0-3/{len(data)}"
        assert result.headers["content-length"] == "4"
        assert result.content == (data[:4] if method == api.get else b"")
        assert result.headers["x-content-type-options"] == "nosniff"
        assert result.headers["cache-control"] == "private, no-store"
        for bad in ["bytes=-0", "bytes=5-4", "bytes=999999-", "bad", "bytes=0-1,2-3"]:
            invalid = method(path, headers={"Range": bad})
            assert (
                invalid.status_code == 416
                and invalid.headers["content-range"] == f"bytes */{len(data)}"
            )
    assert api.get(path, headers={"Range": "bytes=-3"}).content == data[-3:]
    assert api.get(path, headers={"Range": "bytes=2-"}).content == data[2:]


def test_stream_releases_db_slot_before_first_chunk(public, auth_client, engine, monkeypatch):
    """느린 영상 전송이 다른 요청의 DB 슬롯을 계속 점유하지 않아야 한다."""
    from tmi_sns.db import session as db_session

    photo = upload(auth_client, make_image()).json()
    monkeypatch.delitem(public.app.dependency_overrides, db_session.get_db)
    monkeypatch.setattr(db_session, "engine", engine)
    monkeypatch.setattr(db_session, "slots", asyncio.Semaphore(1))
    original = ObjectResponse.chunks
    occupied = []

    def observe(self):
        occupied.append(db_session.slots.locked())
        yield from original(self)

    monkeypatch.setattr(ObjectResponse, "chunks", observe)
    result = public.get(photo["url"], headers={"Range": "bytes=0-3"})
    assert result.status_code == 206 and result.content == b"RIFF"
    assert occupied == [False]


def test_video(public, auth_client, memory, engine):
    photo = upload(auth_client, make_image()).json()
    post = auth_client.post("/api/posts", json=BODY | {"media_ids": [photo["id"]]}).json()
    key = f"posts/2026/12/{post['id']}/old.mp4"
    with Session(engine) as db:
        asset = db.get(MediaAsset, photo["id"])
        asset.storage_key, asset.kind, asset.mime_type = key, "video", "video/mp4"
        db.commit()
    memory.files[key] = (VIDEO, "video/mp4")
    check_range(public, "/media/" + key, VIDEO, "video/mp4")
    assert ("GET", key, "bytes=0-3") in memory.calls
    assert all(body.closed for body in memory.bodies)
    assert auth_client.delete(f"/api/posts/{post['id']}").status_code == 204
    assert key not in memory.files


@pytest.mark.parametrize("video", [True, False])
def test_private_attachment(public, memory, auth_client, other_client, new_client, video):
    room = direct(auth_client)["id"]
    stranger = signed_up(new_client(), "stranger")
    path = f"/api/rooms/{room}/messages"
    file = VIDEO if video else make_image()

    def send():
        return auth_client.post(
            path + "/attachment",
            data={"client_request_id": "retry-1"},
            files={"file": ("file", file)},
        )

    first = send()
    assert first.status_code == 201 and send().status_code == 200
    assert len(memory.calls) == 1
    [key] = memory.files
    assert key.startswith("chat/")
    message = path + "/" + str(first.json()["id"])
    download = message + "/attachment"
    assert public.get("/media/" + key).status_code == 404
    for method in (stranger.get, stranger.head):
        assert method(download, headers={"Range": "bytes=0-3"}).status_code == 404
    assert len(memory.calls) == 1
    check_range(other_client, download, *memory.files[key])
    assert other_client.put("/api/users/tester1/block").status_code == 204
    assert other_client.head(download).status_code == 404
    assert other_client.delete("/api/users/tester1/block").status_code == 204
    assert auth_client.delete(message).status_code == 200
    assert other_client.get(download).status_code == 404
    assert memory.files == {}


def test_advertiser_and_admin_images(public, memory, site, made, manager):  # noqa: F811
    def send():
        return ok(site.post(f"{SITE}/media", files={"file": ("ad.png", make_image())}), 201)

    first, second, third = send(), send(), send()
    path = f"/ad-creatives/{made[2]}"
    for photo in [first, second]:
        ok(site.patch(SITE + path, json={"media_id": photo["media_id"]}))
        assert public.get(photo["thumb_url"]).status_code == 200
    assert public.get(first["url"]).status_code == 404
    ok(manager.patch(BASE + path, json={"media_id": third["media_id"], "landing_type": "profile"}))
    assert len(memory.files) == 2 and public.get(third["url"]).status_code == 200
    assert public.get(second["url"]).status_code == 404


@pytest.mark.parametrize("failure", ["disconnect", "read"])
def test_stream_close(failure):
    class Source(io.BytesIO):
        def read(self, n):
            if failure == "read":
                raise OSError()
            return super().read(n)

    async def send(msg):
        if msg["type"] == "http.response.body":
            raise OSError()

    body = Source(VIDEO)
    response = ObjectResponse(body, len(VIDEO))
    from starlette.requests import ClientDisconnect

    with pytest.raises((ClientDisconnect, OSError)):
        asyncio.run(response({"type": "http", "asgi": {"spec_version": "2.4"}}, None, send))
    assert body.closed


def test_real_minio(minio, backend, auth_client, other_client):
    with TestClient(backend(minio)) as api:
        photo = upload(auth_client, make_image()).json()
        key = photo["url"][7:]
        data = api.get(photo["url"]).content
        assert data.startswith(b"RIFF")
        check_range(api, photo["url"], data, "image/webp")
        with pytest.raises(ClientError) as error:
            minio.put(key, b"different", "image/webp")
        assert error.value.response["ResponseMetadata"]["HTTPStatusCode"] == 412
        assert api.get(photo["url"]).content == data
        minio.delete(photo["thumb_url"][7:])
        assert api.get(photo["thumb_url"]).content == data
        assert auth_client.delete("/api/media/" + str(photo["id"])).status_code == 204
        assert api.get(photo["url"]).status_code == 404
        path = f"/api/rooms/{direct(auth_client)['id']}/messages"
        sent = auth_client.post(
            path + "/attachment",
            data={"client_request_id": "mp4-1"},
            files={"file": ("v.mp4", VIDEO)},
        )
        check_range(other_client, path + f"/{sent.json()['id']}/attachment", VIDEO, "video/mp4")


def test_shared_ad_keeps_file_but_deleted_post_is_private(public, memory, auth_client, engine):
    from tmi_sns.modules.ads.models import AdCreative

    photo = upload(auth_client, make_image()).json()
    post = auth_client.post("/api/posts", json=BODY | {"media_ids": [photo["id"]]}).json()
    with Session(engine) as db:
        db.add(
            AdCreative(
                ad_group_id=1,
                headline="공유",
                body="홍보",
                media_id=photo["id"],
                landing_type="post",
                landing_post_id=post["id"],
            )
        )
        db.commit()
    assert auth_client.delete(f"/api/posts/{post['id']}").status_code == 204
    assert len(memory.files) == 2 and public.get(photo["url"]).status_code == 404
    assert public.head(photo["thumb_url"]).status_code == 404


def test_chat_rollback(public, memory, auth_client, other_client, monkeypatch):
    room = direct(auth_client)["id"]

    def fail(self):
        raise OperationalError("commit", {}, Exception())

    monkeypatch.setattr(Session, "commit", fail)
    result = auth_client.post(
        f"/api/rooms/{room}/messages/attachment",
        data={"client_request_id": "fail-1"},
        files={"file": ("f", VIDEO)},
    )
    assert result.status_code == 503 and memory.files == {}


@pytest.mark.parametrize("name", ["sns", "admin", "advertiser"])
def test_dev_static_files_deny_chat(name, tmp_path, monkeypatch, engine):
    main = import_module(f"tmi_{name}.main")
    monkeypatch.setattr(main.settings, "media_serve_local", True)
    monkeypatch.setattr(main.settings, "media_root", str(tmp_path))
    (tmp_path / "chat").mkdir()
    (tmp_path / "chat/asset.webp").write_bytes(b"private")
    for mode in ("local", "s3"):
        monkeypatch.setattr(main.settings, "storage_backend", mode)
        instance = main.create_app()
        instance.dependency_overrides.update(main.app.dependency_overrides)
        api = TestClient(instance)
        for key in ("chat/asset.webp", "chat%2fasset.webp", "%2563hat/asset.webp"):
            assert api.get("/media/" + key).status_code == 404
            assert api.head("/media/" + key).status_code == 404
