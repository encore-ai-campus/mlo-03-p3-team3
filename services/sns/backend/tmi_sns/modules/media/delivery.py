"""공개 미디어는 DB 관계 검사 후, 채팅은 방 권한 확인 후에만 읽는다."""

import re
from mimetypes import guess_type

import anyio
from botocore.exceptions import ClientError
from fastapi import Request, Response
from fastapi.responses import StreamingResponse
from sqlalchemy import select

from tmi_sns.common.deps import Db
from tmi_sns.core import s3
from tmi_sns.core.config import settings
from tmi_sns.core.errors import not_found
from tmi_sns.modules.accounts.models import Profile, User
from tmi_sns.modules.ads.models import AdCreative
from tmi_sns.modules.media import storage
from tmi_sns.modules.posts.models import MediaAsset, Post


def missing():
    return not_found("미디어를 찾을 수 없습니다.")


def visible(db, asset):
    if asset is None or asset.status not in {"uploaded", "attached"}:
        return False
    if not db.scalar(select(User.id).where(User.id == asset.owner_id, User.status != "withdrawn")):
        return False
    if asset.post_id is not None:
        # 게시물 홍보 소재로도 쓰던 사진은 숨김·삭제 상태가 우선한다.
        return (
            asset.status == "attached"
            and db.scalar(
                select(Post.id).where(
                    Post.id == asset.post_id,
                    Post.author_id == asset.owner_id,
                    Post.status == "active",
                )
            )
            is not None
        )
    if asset.kind != "image":
        return False
    if asset.status == "uploaded":
        # 세션 쿠키 없이 기존 업로드 응답의 임시 미리보기 URL을 유지한다.
        return True
    avatar = db.scalar(
        select(Profile.user_id).where(
            Profile.user_id == asset.owner_id, Profile.avatar_media_id == asset.id
        )
    )
    return (
        avatar is not None
        or db.scalar(select(AdCreative.id).where(AdCreative.media_id == asset.id).limit(1))
        is not None
    )


def public_media(request: Request, key: str, db: Db) -> Response:
    if b"%" in request.scope.get("raw_path", b"") or not s3.allowed(key):
        raise missing()
    original = re.sub(r"_t480(?=\.[^.]+$)", "", key)
    asset = db.scalar(select(MediaAsset).where(MediaAsset.storage_key == original))
    if not visible(db, asset) or (key != original and asset.kind != "image"):
        raise missing()
    mime = asset.mime_type
    if mime != guess_type(original)[0] or not mime.startswith(asset.kind + "/"):
        raise missing()
    db.close()
    return stream(request, key, mime, fallback=original if original != key else None)


def byte_range(header: str | None, size: int) -> tuple[int, int]:
    if header is None:
        return 0, size - 1
    match = re.fullmatch(r"bytes=([0-9]{0,20})-([0-9]{0,20})", header.strip(), re.I)
    if not match or not any(match.groups()):
        raise ValueError
    first, last = match.groups()
    if first:
        start = int(first)
        end = min(int(last), size - 1) if last else size - 1
    else:
        start, end = max(size - int(last), 0), size - 1
    if start > end:
        raise ValueError
    return start, end


class ObjectResponse(StreamingResponse):
    """ASGI 전송 중 예외나 연결 종료가 발생해도 소켓을 반환한다."""

    def __init__(self, body, length, **kwargs):
        self.body_stream = body
        self.length = length
        super().__init__(self.chunks(), **kwargs)

    def chunks(self):
        remaining = self.length
        while remaining:
            try:
                chunk = self.body_stream.read(min(64 * 1024, remaining))
            except s3.ERRORS:
                raise OSError("미디어 읽기 실패") from None
            if not chunk:
                raise OSError("미디어 조기 종료")
            remaining -= len(chunk)
            yield chunk

    async def __call__(self, scope, receive, send):
        try:
            await super().__call__(scope, receive, send)
        finally:
            with anyio.CancelScope(shield=True):
                await anyio.to_thread.run_sync(self.body_stream.close)


def _absent(exc: ClientError):
    return exc.response.get("Error", {}).get("Code") in {"NoSuchKey", "404", "NotFound"}


def stream(request, key, mime, *, fallback=None, local=None) -> Response:
    headers = {
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
        "Accept-Ranges": "bytes",
        "Content-Type": mime,
    }
    cfg = settings.s3
    try:
        if local is not None:
            size = local.stat().st_size
        else:
            client = cfg.client()
            try:
                head = client.head_object(Bucket=cfg.bucket, Key=key)
            except ClientError as exc:
                if not fallback or not _absent(exc):
                    raise
                key = fallback
                head = client.head_object(Bucket=cfg.bucket, Key=key)
            size = head["ContentLength"]
        ranges = request.headers.getlist("range")
        try:
            start, end = byte_range(",".join(ranges) if ranges else None, size)
        except ValueError:
            headers["Content-Range"] = f"bytes */{size}"
            return Response(status_code=416, headers=headers)
        length = end - start + 1
        headers["Content-Length"] = str(length)
        status = 206 if ranges else 200
        params = {}
        if ranges:
            headers["Content-Range"] = f"bytes {start}-{end}/{size}"
            params["Range"] = f"bytes={start}-{end}"
        if request.method == "HEAD":
            return Response(status_code=status, headers=headers)
        if local is not None:
            body = local.open("rb")
            try:
                body.seek(start)
            except OSError:
                body.close()
                raise
        else:
            result = client.get_object(Bucket=cfg.bucket, Key=key, **params)
            body = result["Body"]
            if result["ContentLength"] != length or (
                ranges and result.get("ContentRange") != headers["Content-Range"]
            ):
                body.close()
                raise storage.storage_unavailable()
        return ObjectResponse(body, length, status_code=status, headers=headers)
    except ClientError as exc:
        if _absent(exc):
            raise missing() from None
        raise storage.storage_unavailable() from None
    except FileNotFoundError:
        raise missing() from None
    except s3.ERRORS:
        raise storage.storage_unavailable() from None
