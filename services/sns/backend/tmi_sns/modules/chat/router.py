import logging
from contextlib import contextmanager
from typing import Annotated

from fastapi import (
    APIRouter,
    Form,
    Query,
    Request,
    Response,
    UploadFile,
    WebSocket,
    WebSocketDisconnect,
    status,
)
from fastapi.concurrency import run_in_threadpool
from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError

from tmi_sns.common.deps import ActiveUser, CurrentUser, Db, connection_user
from tmi_sns.common.middleware import origin_allowed
from tmi_sns.common.ratelimit import limiter
from tmi_sns.core import s3
from tmi_sns.core.config import settings
from tmi_sns.core.errors import AppError
from tmi_sns.core.pagination import DEFAULT_LIMIT, Limit
from tmi_sns.db.base import utcnow
from tmi_sns.db.session import get_db, hold_db_slot
from tmi_sns.modules.accounts.models import User
from tmi_sns.modules.chat import attachments, service
from tmi_sns.modules.chat.hub import hub
from tmi_sns.modules.chat.schemas import (
    Invite,
    MessageCreate,
    MessageEdit,
    MessageList,
    MessageReactions,
    MessageResponse,
    ReactionKind,
    ReactionSet,
    ReadMark,
    ReplyToId,
    RequestId,
    RoomCreate,
    RoomList,
    RoomResponse,
)
from tmi_sns.modules.media.delivery import missing, stream

logger = logging.getLogger("app.chat")

router = APIRouter(prefix="/api/rooms", tags=["chat"])
ws_router = APIRouter(tags=["chat"])

# WebSocket 종료 코드: 4401 로그인 필요, 4403 권한 없음, 4503 DB 일시 장애
DB_UNAVAILABLE = 4503

NO_CONTENT = {"status_code": status.HTTP_204_NO_CONTENT, "response_class": Response}

# 빈도 제한: 메시지 회원별 10초 30건, 방 만들기·초대 1분 20건
MESSAGE_LIMIT, MESSAGE_WINDOW = 30, 10
ROOM_LIMIT, ROOM_WINDOW = 20, 60


def _message_event(message: MessageResponse) -> dict:
    return {"type": "message", **message.model_dump(mode="json")}


async def _send_notice(notice: MessageResponse | None) -> None:
    if notice is not None:
        await hub.broadcast(notice.room_id, _message_event(notice))


@router.get("", response_model=RoomList)
def list_rooms(user: CurrentUser, db: Db) -> RoomList:
    return service.list_rooms(db, user)


@router.post("", response_model=RoomResponse, status_code=status.HTTP_201_CREATED)
def create_room(payload: RoomCreate, user: ActiveUser, db: Db, response: Response):
    limiter.consume(f"room-create:{user.id}", ROOM_LIMIT, ROOM_WINDOW)
    room, created = service.create_room(db, user, payload)
    if not created:
        response.status_code = status.HTTP_200_OK
    return service.room_detail(db, room, user)


@router.get("/{room_id}", response_model=RoomResponse)
def read_room(room_id: int, user: CurrentUser, db: Db) -> RoomResponse:
    return service.get_room(db, room_id, user)


@router.delete("/{room_id}", **NO_CONTENT)
async def delete_room(room_id: int, user: ActiveUser, db: Db) -> None:
    await run_in_threadpool(service.delete_room, db, room_id, user)
    await hub.close_room(room_id)


@router.post("/{room_id}/invites", **NO_CONTENT)
async def invite(room_id: int, payload: Invite, user: ActiveUser, db: Db) -> None:
    limiter.consume(f"room-create:{user.id}", ROOM_LIMIT, ROOM_WINDOW)
    await _send_notice(await run_in_threadpool(service.invite, db, room_id, user, payload))


@router.post("/{room_id}/accept", **NO_CONTENT)
async def accept(room_id: int, user: CurrentUser, db: Db) -> None:
    await _send_notice(await run_in_threadpool(service.accept, db, room_id, user))


@router.post("/{room_id}/leave", **NO_CONTENT)
async def leave(room_id: int, user: CurrentUser, db: Db) -> None:
    await _send_notice(await run_in_threadpool(service.leave, db, room_id, user))


@router.get("/{room_id}/messages", response_model=MessageList)
def list_messages(
    room_id: int,
    user: CurrentUser,
    db: Db,
    limit: Limit = DEFAULT_LIMIT,
    after_seq: int | None = Query(default=None, ge=0),
    before_seq: int | None = Query(default=None, ge=1),
) -> MessageList:
    return service.list_messages(db, room_id, user, limit, after_seq, before_seq)


@router.post("/{room_id}/messages", response_model=MessageResponse, status_code=201)
async def send_message(
    room_id: int, payload: MessageCreate, user: ActiveUser, db: Db, response: Response
):
    """WebSocket이 끊겼을 때 쓰는 보내기. 저장한 뒤 같은 방의 연결에도 전달한다."""
    limiter.consume(f"chat-send:{user.id}", MESSAGE_LIMIT, MESSAGE_WINDOW)
    message, created = await run_in_threadpool(service.send_message, db, room_id, user, payload)
    if created:
        await hub.broadcast(room_id, _message_event(message))
    else:
        response.status_code = status.HTTP_200_OK
    return message


@router.post("/{room_id}/messages/attachment", response_model=MessageResponse, status_code=201)
async def send_attachment(
    room_id: int,
    file: UploadFile,
    client_request_id: Annotated[RequestId, Form()],
    user: ActiveUser,
    db: Db,
    response: Response,
    body: Annotated[str, Form(max_length=1000)] = "",
    reply_to_id: Annotated[ReplyToId | None, Form()] = None,
) -> MessageResponse:
    limiter.consume(f"chat-send:{user.id}", MESSAGE_LIMIT, MESSAGE_WINDOW)
    limiter.consume(f"chat-upload:{user.id}", 10, 60)
    message, created = await run_in_threadpool(
        service.send_attachment,
        db,
        room_id,
        user,
        client_request_id,
        body,
        file.file,
        reply_to_id,
    )
    if created:
        await hub.broadcast(room_id, _message_event(message))
    else:
        response.status_code = status.HTTP_200_OK
    return message


@router.get("/{room_id}/messages/{message_id}/attachment", response_class=Response)
@router.head("/{room_id}/messages/{message_id}/attachment", response_class=Response)
def read_attachment(
    request: Request, room_id: int, message_id: int, user: CurrentUser, db: Db
) -> Response:
    asset = service.get_attachment(db, room_id, message_id, user)
    key, mime = asset.storage_key, asset.mime_type
    if not s3.allowed(key, chat=True) or mime != (
        "video/mp4" if key.endswith(".mp4") else "image/webp"
    ):
        raise missing()
    local = None if settings.storage_backend == "s3" else attachments.file_path(asset)
    db.close()
    return stream(request, key, mime, local=local)


@router.patch("/{room_id}/messages/{message_id}", response_model=MessageResponse)
async def edit_message(
    room_id: int, message_id: int, payload: MessageEdit, user: ActiveUser, db: Db
) -> MessageResponse:
    limiter.consume(f"chat-send:{user.id}", MESSAGE_LIMIT, MESSAGE_WINDOW)
    message = await run_in_threadpool(
        service.edit_message, db, room_id, message_id, user, payload.body
    )
    await hub.broadcast(
        room_id, {"type": "message_changed", "room_id": room_id, "seq": message.seq}
    )
    return message


@router.delete("/{room_id}/messages/{message_id}", response_model=MessageResponse)
async def delete_message(
    room_id: int, message_id: int, user: ActiveUser, db: Db
) -> MessageResponse:
    limiter.consume(f"chat-send:{user.id}", MESSAGE_LIMIT, MESSAGE_WINDOW)
    message = await run_in_threadpool(service.delete_message, db, room_id, message_id, user)
    await hub.broadcast(
        room_id, {"type": "message_changed", "room_id": room_id, "seq": message.seq}
    )
    return message


async def _change_reaction(
    room_id: int, message_id: int, user: User, db: Db, reaction: ReactionKind | None
) -> MessageReactions:
    limiter.consume(f"chat-reaction:{user.id}", 30, 10)
    seq, summary = await run_in_threadpool(
        service.change_reaction, db, room_id, message_id, user, reaction
    )
    await hub.broadcast(room_id, {"type": "message_changed", "room_id": room_id, "seq": seq})
    return summary


@router.put("/{room_id}/messages/{message_id}/reaction", response_model=MessageReactions)
async def set_reaction(
    room_id: int, message_id: int, payload: ReactionSet, user: ActiveUser, db: Db
) -> MessageReactions:
    return await _change_reaction(room_id, message_id, user, db, payload.reaction)


@router.delete("/{room_id}/messages/{message_id}/reaction", response_model=MessageReactions)
async def remove_reaction(
    room_id: int, message_id: int, user: ActiveUser, db: Db
) -> MessageReactions:
    return await _change_reaction(room_id, message_id, user, db, None)


@router.post("/{room_id}/read", **NO_CONTENT)
def mark_read(room_id: int, payload: ReadMark, user: CurrentUser, db: Db) -> None:
    service.mark_read(db, room_id, user, payload.seq)


# ---- WebSocket (BE-CHAT-03) ----


def _sessions(socket: WebSocket):
    """WebSocket은 연결이 길어서 세션을 붙잡지 않고 작업마다 새로 연다.

    테스트가 get_db를 바꿔 끼우므로 앱에 등록된 대체 함수를 그대로 따른다.
    """
    return contextmanager(socket.app.dependency_overrides.get(get_db, get_db))


def _error(code: str, detail: str, request_id: str | None = None) -> dict:
    return {"type": "error", "code": code, "detail": detail, "client_request_id": request_id}


@ws_router.websocket("/api/ws/rooms/{room_id}")
async def room_socket(socket: WebSocket, room_id: int) -> None:
    """연결 때 쿠키·Origin·멤버십을 확인하고, 실패하면 4401·4403으로 닫는다."""
    sessions = _sessions(socket)
    origin = socket.headers.get("origin")

    def authenticate() -> tuple[int | None, int | None]:
        with sessions() as db:
            user = connection_user(socket, db)
            if user is None:
                return None, 4401
            try:
                service.joined_room(db, room_id, user)
            except AppError:
                return None, 4403
            return user.id, None

    await socket.accept()
    if origin is not None and not origin_allowed(origin, socket.headers.get("host")):
        await socket.close(code=4403)
        return
    try:
        async with hold_db_slot():
            user_id, close_code = await run_in_threadpool(authenticate)
    except (AppError, SQLAlchemyError) as error:
        # DB에 연결할 수 없으면 종료 코드 없이 끊기지 않게 4503으로 닫는다(원인은 로그에만).
        logger.error("채팅 연결 확인 실패 room=%s: %s", room_id, type(error).__name__)
        user_id, close_code = None, DB_UNAVAILABLE
    if close_code is not None:
        await socket.close(code=close_code)
        return

    def handle(kind: str, data: dict) -> tuple[MessageResponse | dict, bool]:
        with sessions() as db:
            user = db.get(User, user_id)
            if user is None or user.status == "withdrawn":
                raise AppError(401, "AUTH_REQUIRED", "로그인이 필요합니다.")
            if kind == "read":
                seq = ReadMark(seq=data.get("seq", 0)).seq
                service.mark_read(db, room_id, user, seq)
                return {"type": "read", "seq": seq}, False
            if user.is_suspended(utcnow()):
                raise AppError(
                    403, "ACCOUNT_SUSPENDED", "이용이 정지된 계정은 메시지를 보낼 수 없습니다."
                )
            payload = MessageCreate(**{k: v for k, v in data.items() if k != "type"})
            return service.send_message(db, room_id, user, payload)

    hub.add(room_id, socket)
    # 인증·멤버십 확인이 끝났음을 알린다. 클라이언트는 이 신호 뒤에 보내기를 시작한다.
    await socket.send_json({"type": "ready"})
    try:
        while True:
            data = await socket.receive_json()
            kind = data.get("type") if isinstance(data, dict) else None
            request_id = data.get("client_request_id") if isinstance(data, dict) else None
            if kind not in ("send", "read"):
                await socket.send_json(_error("INVALID_MESSAGE", "알 수 없는 요청입니다."))
                continue
            try:
                if kind == "send":
                    limiter.consume(f"chat-send:{user_id}", MESSAGE_LIMIT, MESSAGE_WINDOW)
                async with hold_db_slot():
                    message, created = await run_in_threadpool(handle, kind, data)
            except ValidationError:
                await socket.send_json(
                    _error("VALIDATION_ERROR", "메시지 형식을 확인해 주세요.", request_id)
                )
                continue
            except SQLAlchemyError:
                # SQL 내용은 보내지 않는다. 연결은 유지하고 클라이언트가 다시 보내게 한다.
                await socket.send_json(
                    _error("SERVICE_UNAVAILABLE", "잠시 후 다시 시도해 주세요.", request_id)
                )
                continue
            except AppError as error:
                await socket.send_json(_error(error.code, error.detail, request_id))
                if error.status_code in (401, 404) or error.code == "NOT_JOINED":
                    await socket.close(code=4401 if error.status_code == 401 else 4403)
                    return
                continue
            if isinstance(message, dict):
                # 읽음 처리 확인. 클라이언트는 이 응답으로 반영 완료를 안다.
                await socket.send_json(message)
                continue
            if created:
                await hub.broadcast(room_id, _message_event(message))
            else:
                await socket.send_json(_message_event(message))
    except WebSocketDisconnect:
        pass
    finally:
        hub.remove(room_id, socket)
