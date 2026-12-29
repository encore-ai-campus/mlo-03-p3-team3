"""대화방·메시지 (BE-CHAT-01·02). WebSocket(BE-CHAT-03)과 REST가 같은 함수를 쓴다.

채팅 본문은 채팅 이벤트(events.py)에만 담고 로그에는 남기지 않는다.
"""

from typing import BinaryIO, Literal
from uuid import uuid4

from sqlalchemy import and_, case, delete, func, or_, select, update
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session, aliased

from tmi_sns.core.errors import AppError, forbidden, not_found
from tmi_sns.db.base import utcnow
from tmi_sns.modules.accounts.models import User
from tmi_sns.modules.chat import attachments
from tmi_sns.modules.chat.events import record_message
from tmi_sns.modules.chat.models import ChatMessage, ChatMessageReaction, ChatRoom, ChatRoomMember
from tmi_sns.modules.chat.schemas import (
    Invite,
    MemberResponse,
    MessageCreate,
    MessageList,
    MessageReactions,
    MessageResponse,
    ReactionCount,
    ReactionKind,
    ReplyPreview,
    RoomCreate,
    RoomList,
    RoomResponse,
)
from tmi_sns.modules.media import storage
from tmi_sns.modules.notifications.models import Notification
from tmi_sns.modules.notifications.service import notify
from tmi_sns.modules.posts.models import MediaAsset
from tmi_sns.modules.posts.service import invalid_state, visible_post
from tmi_sns.modules.social.service import (
    blocked_user_ids,
    is_blocked_between,
    summary,
    visible_user,
)

MAX_MEMBERS = 20
OPEN_STATES = ("invited", "joined")
ROOM_LIST_LIMIT = 100
DELETED_MESSAGE = "deleted"
HIDDEN_MESSAGE = "hidden"
REPLY_PREVIEW_LENGTH = 100
NoticeKind = Literal["invited", "joined", "left"]
# 그룹 대화의 안내. 회원이 쓴 글이 아니므로 읽지 않은 수·채팅 이벤트에 넣지 않고 바꿀 수도 없다.
NOTICE_TYPES = ("invited", "joined", "left")
NOTICE_NAMES = 3


def room_not_found() -> AppError:
    return not_found("대화방을 찾을 수 없습니다.")


def _blocked() -> AppError:
    return forbidden("차단 관계인 회원과는 대화할 수 없습니다.")


def _room_full() -> AppError:
    return AppError(422, "ROOM_FULL", f"대화방 인원은 최대 {MAX_MEMBERS}명입니다.")


def _targets(db: Session, user: User, handles: list[str]) -> list[User]:
    targets = []
    for handle in dict.fromkeys(handles):
        target = visible_user(db, handle, user)
        if target.id == user.id:
            raise AppError(422, "SELF_TARGET", "자기 자신은 대화 상대로 지정할 수 없습니다.")
        if is_blocked_between(db, user.id, target.id):
            raise _blocked()
        targets.append(target)
    return targets


def _membership(
    db: Session, room_id: int, user: User, lock: bool = False
) -> tuple[ChatRoom, ChatRoomMember]:
    """나간 방·남의 방은 존재를 드러내지 않고 404."""
    room = db.get(ChatRoom, room_id, with_for_update=lock)
    member = (
        db.get(ChatRoomMember, (room_id, user.id), with_for_update=lock)
        if room is not None
        else None
    )
    if room is None or member is None or member.state == "left":
        raise room_not_found()
    return room, member


def joined_room(
    db: Session, room_id: int, user: User, lock: bool = False
) -> tuple[ChatRoom, ChatRoomMember]:
    room, member = _membership(db, room_id, user, lock)
    if member.state != "joined":
        raise AppError(403, "NOT_JOINED", "초대를 수락한 뒤 대화를 볼 수 있습니다.")
    return room, member


def _invite_notice(db: Session, room: ChatRoom, inviter: User, target: User) -> None:
    notify(
        db,
        recipient_id=target.id,
        actor_id=inviter.id,
        type_="invite",
        target_type="room",
        target_id=room.id,
        group_key=f"invite:room:{room.id}",
    )


# ---- 그룹 대화 안내 ----


def _add_notice(
    db: Session, room: ChatRoom, actor: User, kind: NoticeKind, targets: list[User] = ()
) -> ChatMessage:
    """방을 잠근 뒤에 부른다. 이름은 바뀔 수 있어 초대받은 회원의 번호만 본문에 저장한다."""
    room.last_seq += 1
    notice = ChatMessage(
        room_id=room.id,
        seq=room.last_seq,
        sender_id=actor.id,
        client_request_id=str(uuid4()),
        message_type=kind,
        body=",".join(str(target.id) for target in targets) or None,
    )
    db.add(notice)
    return notice


def _invited_ids(message: ChatMessage) -> list[int]:
    if message.message_type != "invited" or not message.body:
        return []
    return [int(user_id) for user_id in message.body.split(",")]


def _invited_names(
    db: Session, messages: list[ChatMessage], hidden: set[int] = frozenset()
) -> dict[int, str]:
    """차단 관계이거나 탈퇴한 회원의 이름은 넣지 않는다."""
    ids = {user_id for message in messages for user_id in _invited_ids(message)} - hidden
    if not ids:
        return {}
    users = db.scalars(select(User).where(User.id.in_(ids), User.status != "withdrawn"))
    return {user.id: summary(user).nickname for user in users}


def _notice_text(message: ChatMessage, names: dict[int, str]) -> str:
    """화면에서 '보낸 회원의 이름 + 님이' 뒤에 붙인다."""
    if message.message_type == "joined":
        return "대화에 참여했어요."
    if message.message_type == "left":
        return "대화에서 나갔어요."
    invited = [names.get(user_id, "알 수 없는 회원") + "님" for user_id in _invited_ids(message)]
    rest = len(invited) - NOTICE_NAMES
    more = f" 외 {rest}명" if rest > 0 else ""
    return ", ".join(invited[:NOTICE_NAMES]) + more + "을 초대했어요."


def _unread_notices(db: Session, user: User, rooms: list[ChatRoom]) -> dict[int, int]:
    ids = [room.id for room in rooms if room.kind == "group"]
    if not ids:
        return {}
    rows = db.execute(
        select(ChatMessage.room_id, func.count())
        .join(
            ChatRoomMember,
            and_(
                ChatRoomMember.room_id == ChatMessage.room_id,
                ChatRoomMember.user_id == user.id,
                ChatMessage.seq > ChatRoomMember.last_read_seq,
            ),
        )
        .where(ChatMessage.room_id.in_(ids), ChatMessage.message_type.in_(NOTICE_TYPES))
        .group_by(ChatMessage.room_id)
    )
    return {room_id: count for room_id, count in rows}


def _rooms_with_talk(db: Session, rooms: list[ChatRoom]) -> set[int]:
    """안내가 아닌 메시지를 한 번이라도 보낸 방."""
    if not rooms:
        return set()
    talk = (
        select(ChatMessage.id)
        .where(ChatMessage.room_id == ChatRoom.id, ChatMessage.message_type.notin_(NOTICE_TYPES))
        .exists()
    )
    return set(
        db.scalars(select(ChatRoom.id).where(ChatRoom.id.in_([room.id for room in rooms]), talk))
    )


# ---- 응답 변환 ----


def _reply_preview(message: ChatMessage, hidden: set[int]) -> ReplyPreview | None:
    original = message.reply_to
    if original is None:
        return None
    if original.sender_id in hidden:
        # 차단 관계인 회원의 메시지는 목록에서 빠지므로 답장에도 내용을 남기지 않는다.
        return ReplyPreview(
            id=original.id,
            seq=original.seq,
            sender=None,
            message_type=HIDDEN_MESSAGE,
            body="",
            ref_id=None,
        )
    sender = original.sender
    return ReplyPreview(
        id=original.id,
        seq=original.seq,
        sender=summary(sender) if sender.status != "withdrawn" else None,
        message_type=original.message_type,
        body=(original.body or "")[:REPLY_PREVIEW_LENGTH],
        ref_id=original.ref_id,
    )


def _body(message: ChatMessage, names: dict[int, str]) -> str:
    if message.message_type == DELETED_MESSAGE:
        return "삭제된 메시지예요."
    if message.message_type in NOTICE_TYPES:
        return _notice_text(message, names)
    return message.body or ""


def to_message(
    message: ChatMessage, hidden: set[int] = frozenset(), names: dict[int, str] | None = None
) -> MessageResponse:
    sender = message.sender
    return MessageResponse(
        id=message.id,
        client_request_id=message.client_request_id,
        room_id=message.room_id,
        seq=message.seq,
        sender=summary(sender) if sender.status != "withdrawn" else None,
        message_type=message.message_type,
        body=_body(message, names or {}),
        ref_id=message.ref_id,
        # 전송을 취소한 답장은 무엇에 답했는지도 보이지 않는다.
        reply_to=None
        if message.message_type == DELETED_MESSAGE
        else _reply_preview(message, hidden),
        created_at=message.created_at,
    )


def _room_response(
    room: ChatRoom,
    user: User,
    last: ChatMessage | None,
    names: dict[int, str],
    unread_notices: int,
    talked: bool,
) -> RoomResponse:
    mine = next(member for member in room.members if member.user_id == user.id)
    members = [
        MemberResponse(user=summary(member.user), state=member.state)
        for member in room.members
        if member.state != "left" and member.user.status != "withdrawn"
    ]
    joined = mine.state == "joined"
    unread = room.last_seq - mine.last_read_seq - unread_notices if joined else 0
    return RoomResponse(
        id=room.id,
        kind=room.kind,
        title=room.title,
        state=mine.state,
        members=members,
        last_seq=room.last_seq,
        unread_count=max(unread, 0),
        last_message=to_message(last, names=names) if last is not None and joined else None,
        last_activity_at=last.created_at if last is not None else room.created_at,
        can_delete=room.created_by == user.id and not talked and joined,
    )


def _room_responses(
    db: Session, rooms: list[ChatRoom], user: User, hidden: set[int]
) -> list[RoomResponse]:
    last = _last_messages(db, rooms)
    names = _invited_names(db, list(last.values()), hidden)
    notices = _unread_notices(db, user, rooms)
    talked = _rooms_with_talk(db, [room for room in rooms if room.created_by == user.id])
    return [
        _room_response(
            room, user, last.get(room.id), names, notices.get(room.id, 0), room.id in talked
        )
        for room in rooms
    ]


def _last_messages(db: Session, rooms: list[ChatRoom]) -> dict[int, ChatMessage]:
    pairs = [
        and_(ChatMessage.room_id == room.id, ChatMessage.seq == room.last_seq) for room in rooms
    ]
    if not pairs:
        return {}
    rows = db.scalars(select(ChatMessage).where(or_(*pairs)))
    return {message.room_id: message for message in rows}


def room_detail(db: Session, room: ChatRoom, user: User) -> RoomResponse:
    return _room_responses(db, [room], user, blocked_user_ids(db, user.id))[0]


# ---- 대화방 (BE-CHAT-01) ----


def find_direct(db: Session, user_id: int, other_id: int) -> ChatRoom | None:
    mine, theirs = aliased(ChatRoomMember), aliased(ChatRoomMember)
    return db.scalar(
        select(ChatRoom)
        .join(mine, mine.room_id == ChatRoom.id)
        .join(theirs, theirs.room_id == ChatRoom.id)
        .where(ChatRoom.kind == "direct", mine.user_id == user_id, theirs.user_id == other_id)
        .limit(1)
    )


def create_room(db: Session, user: User, payload: RoomCreate) -> tuple[ChatRoom, bool]:
    """1:1은 같은 상대와의 방이 있으면 그 방을 다시 연다(created=False)."""
    targets = _targets(db, user, payload.handles)
    now = utcnow()

    if payload.kind == "direct":
        other = targets[0]
        room = find_direct(db, user.id, other.id)
        if room is not None:
            room = db.get(ChatRoom, room.id, populate_existing=True, with_for_update=True)
        if room is not None:
            member = db.get(ChatRoomMember, (room.id, user.id), with_for_update=True)
            if member.state != "joined":
                member.state, member.joined_at, member.left_at = "joined", now, None
                member.last_read_seq = room.last_seq
                db.commit()
            return room, False
        room = ChatRoom(kind="direct", created_by=user.id)
        db.add(room)
        db.flush()
        for member_id in (user.id, other.id):
            db.add(
                ChatRoomMember(room_id=room.id, user_id=member_id, state="joined", joined_at=now)
            )
    else:
        if len(targets) + 1 > MAX_MEMBERS:
            raise _room_full()
        room = ChatRoom(kind="group", title=payload.title, created_by=user.id)
        db.add(room)
        db.flush()
        db.add(ChatRoomMember(room_id=room.id, user_id=user.id, state="joined", joined_at=now))
        for target in targets:
            db.add(ChatRoomMember(room_id=room.id, user_id=target.id, state="invited"))
            _invite_notice(db, room, user, target)
        _add_notice(db, room, user, "invited", targets)
    db.commit()
    db.refresh(room)
    return room, True


def list_rooms(db: Session, user: User) -> RoomList:
    """참여·초대 중인 방을 최근 대화 순으로. 차단 관계인 상대와의 1:1 방은 숨긴다.

    chat_rooms에는 갱신 시각 컬럼이 없어 마지막 메시지(last_seq) 시각으로 정렬한다.
    """
    rooms = list(
        db.scalars(
            select(ChatRoom)
            .join(ChatRoomMember, ChatRoomMember.room_id == ChatRoom.id)
            .where(ChatRoomMember.user_id == user.id, ChatRoomMember.state.in_(OPEN_STATES))
            .order_by(ChatRoom.id.desc())
            .limit(ROOM_LIST_LIMIT)
        )
    )
    hidden = blocked_user_ids(db, user.id)
    rooms = [
        room
        for room in rooms
        if room.kind != "direct" or not any(member.user_id in hidden for member in room.members)
    ]
    items = _room_responses(db, rooms, user, hidden)
    items.sort(key=lambda item: (item.last_activity_at, item.id), reverse=True)
    return RoomList(items=items)


def get_room(db: Session, room_id: int, user: User) -> RoomResponse:
    room, _ = _membership(db, room_id, user)
    return room_detail(db, room, user)


def _commit_notice(db: Session, notice: ChatMessage) -> MessageResponse:
    db.flush()
    result = to_message(notice, names=_invited_names(db, [notice]))
    db.commit()
    return result


def invite(db: Session, room_id: int, user: User, payload: Invite) -> MessageResponse | None:
    """새로 초대한 회원이 있으면 대화에 남긴 안내를 돌려준다."""
    room, _ = joined_room(db, room_id, user, lock=True)
    if room.kind != "group":
        raise invalid_state("1:1 대화방에는 초대할 수 없습니다.")
    targets = _targets(db, user, payload.handles)
    count = sum(1 for member in room.members if member.state in OPEN_STATES)
    invited = []
    for target in targets:
        existing = db.get(ChatRoomMember, (room.id, target.id))
        if existing is not None and existing.state in OPEN_STATES:
            continue
        count += 1
        if count > MAX_MEMBERS:
            raise _room_full()
        if existing is None:
            db.add(ChatRoomMember(room_id=room.id, user_id=target.id, state="invited"))
        else:
            existing.state, existing.left_at = "invited", None
        _invite_notice(db, room, user, target)
        invited.append(target)
    if not invited:
        return None
    return _commit_notice(db, _add_notice(db, room, user, "invited", invited))


def accept(db: Session, room_id: int, user: User) -> MessageResponse | None:
    room, member = _membership(db, room_id, user, lock=True)
    if member.state == "joined":
        return None
    notice = _add_notice(db, room, user, "joined")
    member.state, member.joined_at = "joined", utcnow()
    member.last_read_seq = room.last_seq
    return _commit_notice(db, notice)


def leave(db: Session, room_id: int, user: User) -> MessageResponse | None:
    room, member = _membership(db, room_id, user, lock=True)
    was_joined = member.state == "joined"
    member.state, member.left_at = "left", utcnow()
    if room.kind != "group" or not was_joined:
        # 초대를 거절했거나 1:1 대화를 나간 것은 상대에게 알리지 않는다.
        db.commit()
        return None
    return _commit_notice(db, _add_notice(db, room, user, "left"))


def delete_room(db: Session, room_id: int, user: User) -> None:
    room, _ = joined_room(db, room_id, user, lock=True)
    if room.created_by != user.id:
        raise forbidden("대화방을 만든 회원만 삭제할 수 있습니다.")
    if _rooms_with_talk(db, [room]):
        raise invalid_state("메시지를 보낸 대화방은 삭제할 수 없습니다.")
    db.execute(
        delete(Notification).where(
            Notification.target_type == "room", Notification.target_id == room.id
        )
    )
    db.execute(delete(ChatMessage).where(ChatMessage.room_id == room.id))
    db.execute(delete(ChatRoomMember).where(ChatRoomMember.room_id == room.id))
    db.execute(delete(ChatRoom).where(ChatRoom.id == room.id))
    db.commit()


# ---- 메시지 (BE-CHAT-02) ----


def _owned_message(db: Session, room_id: int, message_id: int, user: User) -> ChatMessage:
    message = _lock_message(db, room_id, message_id, user)
    if message.sender_id != user.id:
        raise forbidden("보낸 회원만 메시지를 수정하거나 삭제할 수 있습니다.")
    return message


def _lock_message(db: Session, room_id: int, message_id: int, user: User) -> ChatMessage:
    joined_room(db, room_id, user, lock=True)
    message = db.scalar(
        select(ChatMessage)
        .where(ChatMessage.id == message_id, ChatMessage.room_id == room_id)
        .with_for_update()
    )
    if message is None or message.message_type in NOTICE_TYPES:
        raise not_found("메시지를 찾을 수 없습니다.")
    return message


def edit_message(
    db: Session, room_id: int, message_id: int, user: User, body: str
) -> MessageResponse:
    message = _owned_message(db, room_id, message_id, user)
    if message.message_type != "text":
        raise invalid_state("삭제하지 않은 텍스트 메시지만 수정할 수 있습니다.")
    message.body = body
    record_message(db, "message.updated", message)
    hidden = blocked_user_ids(db, user.id)
    result = to_message(message, hidden)
    db.commit()
    reactions = _reaction_counts(db, user, [message_id], hidden).get(message_id)
    if reactions is not None:
        result.reactions, result.my_reaction = reactions.reactions, reactions.my_reaction
    return result


def delete_message(db: Session, room_id: int, message_id: int, user: User) -> MessageResponse:
    message = _owned_message(db, room_id, message_id, user)
    try:
        db.execute(delete(ChatMessageReaction).where(ChatMessageReaction.message_id == message.id))
    except DBAPIError as error:
        if not _reaction_table_unavailable(error):
            raise
    asset = _message_asset(db, message)
    base = None
    if (
        asset is not None
        and db.scalar(
            select(ChatMessage.id)
            .where(
                ChatMessage.id != message.id,
                ChatMessage.ref_id == asset.id,
                ChatMessage.message_type.in_(attachments.MEDIA_TYPES),
            )
            .limit(1)
            .with_for_update()
        )
        is not None
    ):
        asset = None
    if asset is not None:
        asset.status = "deleted"
        try:
            base = attachments.media_root()
        except AppError:
            # 마운트 장애 중에도 대화에서 첨부 접근 권한을 즉시 없앤다.
            pass
    key = asset.storage_key if asset is not None else None
    if message.message_type != DELETED_MESSAGE:
        message.message_type, message.body, message.ref_id = DELETED_MESSAGE, None, None
        record_message(db, "message.deleted", message)
    result = to_message(message)
    db.commit()
    if key:
        if base is not None or storage.settings.storage_backend == "s3":
            storage.remove([key], base=base)
        else:
            storage.logger.warning("채팅 첨부 삭제 재시도 key=%r", key)
    return result


def _reaction_table_unavailable(error: DBAPIError) -> bool:
    detail = str(error.orig).lower()
    if detail == "no such table: chat_message_reactions":
        return True
    args = getattr(error.orig, "args", ())
    # MariaDB: 1142는 테이블 권한 누락, 1146은 테이블 미설치다.
    return bool(args and args[0] in (1142, 1146) and "chat_message_reactions" in detail)


def _reactions_unavailable() -> AppError:
    return AppError(503, "CHAT_REACTIONS_UNAVAILABLE", "메시지 공감을 잠시 사용할 수 없어요.")


def _reaction_counts(
    db: Session, user: User, message_ids: list[int], hidden: set[int] | None = None
) -> dict[int, MessageReactions]:
    if not message_ids:
        return {}
    row = ChatMessageReaction
    visible = select(
        row.message_id,
        row.reaction,
        func.count(),
        func.max(case((row.user_id == user.id, 1), else_=0)),
    ).where(row.message_id.in_(message_ids))
    if hidden:
        visible = visible.where(row.user_id.notin_(hidden))
    try:
        counts = db.execute(visible.group_by(row.message_id, row.reaction).order_by(row.reaction))
    except DBAPIError as error:
        if not _reaction_table_unavailable(error):
            raise
        return {}
    grouped: dict[int, MessageReactions] = {}
    for message_id, reaction, count, is_mine in counts:
        result = grouped.setdefault(message_id, MessageReactions())
        result.reactions.append(ReactionCount(reaction=reaction, count=count))
        if is_mine:
            result.my_reaction = reaction
    return grouped


def change_reaction(
    db: Session, room_id: int, message_id: int, user: User, reaction: ReactionKind | None
) -> tuple[int, MessageReactions]:
    message = _lock_message(db, room_id, message_id, user)
    hidden = blocked_user_ids(db, user.id)
    if message.message_type == DELETED_MESSAGE or message.sender_id in hidden:
        raise not_found("메시지를 찾을 수 없습니다.")
    seq = message.seq
    try:
        current = db.get(ChatMessageReaction, (message_id, user.id), with_for_update=True)
        if reaction is None:
            if current is not None:
                db.delete(current)
        elif current is None:
            db.add(ChatMessageReaction(message_id=message_id, user_id=user.id, reaction=reaction))
        else:
            current.reaction = reaction
        db.commit()
    except DBAPIError as error:
        if not _reaction_table_unavailable(error):
            raise
        db.rollback()
        raise _reactions_unavailable() from error
    summary = _reaction_counts(db, user, [message_id], hidden).get(message_id, MessageReactions())
    return seq, summary


def _message_asset(db: Session, message: ChatMessage) -> MediaAsset | None:
    if message.message_type not in attachments.MEDIA_TYPES or message.ref_id is None:
        return None
    asset = db.get(MediaAsset, message.ref_id)
    if (
        asset is None
        or asset.owner_id != message.sender_id
        or asset.post_id is not None
        or asset.status != "attached"
        or asset.kind != message.message_type
        or not asset.storage_key.startswith(attachments.PRIVATE_PREFIX)
    ):
        return None
    return asset


def get_attachment(db: Session, room_id: int, message_id: int, user: User) -> MediaAsset:
    joined_room(db, room_id, user)
    message = db.get(ChatMessage, message_id)
    if (
        message is None
        or message.room_id != room_id
        or is_blocked_between(db, user.id, message.sender_id)
    ):
        raise not_found("첨부 파일을 찾을 수 없어요.")
    asset = _message_asset(db, message)
    if asset is None:
        raise not_found("첨부 파일을 찾을 수 없어요.")
    return asset


def list_messages(
    db: Session,
    room_id: int,
    user: User,
    limit: int,
    after_seq: int | None = None,
    before_seq: int | None = None,
) -> MessageList:
    """after_seq가 있으면 그 뒤를 오래된 순으로(재접속 복구), 없으면 최근 limit개(위로 넘기기)."""
    room, _ = joined_room(db, room_id, user)
    stmt = select(ChatMessage).where(ChatMessage.room_id == room.id)
    hidden = blocked_user_ids(db, user.id)
    if hidden:
        stmt = stmt.where(ChatMessage.sender_id.notin_(hidden))
    if after_seq is not None:
        rows = list(
            db.scalars(
                stmt.where(ChatMessage.seq > after_seq).order_by(ChatMessage.seq).limit(limit + 1)
            )
        )
        has_more = len(rows) > limit
        rows = rows[:limit]
    else:
        if before_seq is not None:
            stmt = stmt.where(ChatMessage.seq < before_seq)
        rows = list(db.scalars(stmt.order_by(ChatMessage.seq.desc()).limit(limit + 1)))
        has_more = len(rows) > limit
        rows = rows[:limit][::-1]
    reactions = _reaction_counts(
        db, user, [row.id for row in rows if row.message_type != DELETED_MESSAGE], hidden
    )
    names = _invited_names(db, rows, hidden)
    items = []
    for row in rows:
        item = to_message(row, hidden, names)
        summary = reactions.get(row.id)
        if summary is not None:
            item.reactions, item.my_reaction = summary.reactions, summary.my_reaction
        items.append(item)
    return MessageList(items=items, last_seq=room.last_seq, has_more=has_more)


def _existing_request(db: Session, user: User, client_request_id: str) -> ChatMessage | None:
    return db.scalar(
        select(ChatMessage).where(
            ChatMessage.sender_id == user.id, ChatMessage.client_request_id == client_request_id
        )
    )


def _duplicate_response(message: ChatMessage, room_id: int) -> tuple[MessageResponse, bool]:
    if message.room_id != room_id:
        raise AppError(409, "DUPLICATE_REQUEST", "이미 다른 대화방에 쓴 요청 번호입니다.")
    return to_message(message), False


def _reply_target(
    db: Session, room_id: int, user: User, message_id: int | None
) -> ChatMessage | None:
    """답장할 원본. 방을 잠근 뒤에 불러 전송 취소와 겹치지 않게 한다."""
    if message_id is None:
        return None
    # 이 트랜잭션이 먼저 읽은 시점이 아니라 지금 상태를 봐야 하므로 잠금 조회를 쓴다.
    original = db.scalar(
        select(ChatMessage)
        .where(ChatMessage.id == message_id, ChatMessage.room_id == room_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if (
        original is None
        or original.message_type in NOTICE_TYPES
        or original.sender_id in blocked_user_ids(db, user.id)
    ):
        raise not_found("답장할 메시지를 찾을 수 없습니다.")
    if original.message_type == DELETED_MESSAGE:
        raise invalid_state("전송을 취소한 메시지에는 답장할 수 없습니다.")
    return original


def _prepare_room(room: ChatRoom, db: Session, user: User) -> None:
    if room.kind == "direct":
        other = next((m for m in room.members if m.user_id != user.id), None)
        if other is not None:
            if is_blocked_between(db, user.id, other.user_id):
                raise _blocked()
            if other.state == "left":
                # 상대가 나간 1:1 방에 새 메시지가 오면 상대 목록에 다시 보이게 한다.
                other.state, other.joined_at, other.left_at = "joined", utcnow(), None


def send_message(
    db: Session, room_id: int, user: User, payload: MessageCreate
) -> tuple[MessageResponse, bool]:
    """같은 client_request_id는 처음 저장한 메시지의 현재 상태를 돌려준다."""
    room, member = joined_room(db, room_id, user, lock=True)
    existing = _existing_request(db, user, payload.client_request_id)
    if existing is not None:
        return _duplicate_response(existing, room_id)
    _prepare_room(room, db, user)
    if payload.message_type == "post_share":
        post = visible_post(db, payload.ref_id, user)
        if post.status != "active":
            raise invalid_state("숨김 처리된 글은 공유할 수 없습니다.")
    original = _reply_target(db, room_id, user, payload.reply_to_id)

    message = ChatMessage(
        room_id=room.id,
        sender_id=user.id,
        client_request_id=payload.client_request_id,
        message_type=payload.message_type,
        body=payload.body,
        ref_id=payload.ref_id,
        reply_to=original,
    )
    try:
        return _save_message(db, room, member, message), True
    except IntegrityError:
        db.rollback()
        existing = _existing_request(db, user, payload.client_request_id)
        if existing is None:
            raise
        return _duplicate_response(existing, room_id)


def send_attachment(
    db: Session,
    room_id: int,
    user: User,
    request_id: str,
    body: str,
    file: BinaryIO,
    reply_to_id: int | None = None,
) -> tuple[MessageResponse, bool]:
    room, member = joined_room(db, room_id, user, lock=True)
    existing = _existing_request(db, user, request_id)
    if existing is not None:
        return _duplicate_response(existing, room_id)
    _prepare_room(room, db, user)
    original = _reply_target(db, room_id, user, reply_to_id)
    asset, base = attachments.store(file, user.id)
    key = asset.storage_key
    try:
        db.add(asset)
        db.flush()
        message = ChatMessage(
            room_id=room.id,
            sender_id=user.id,
            client_request_id=request_id,
            message_type=asset.kind,
            body=body.strip(),
            ref_id=asset.id,
            reply_to=original,
        )
        return _save_message(db, room, member, message), True
    except Exception as error:
        db.rollback()
        storage.remove([key], base=base)
        if isinstance(error, IntegrityError):
            existing = _existing_request(db, user, request_id)
            if existing is not None:
                return _duplicate_response(existing, room_id)
        raise


def _save_message(
    db: Session, room: ChatRoom, member: ChatRoomMember, message: ChatMessage
) -> MessageResponse:
    room.last_seq += 1
    member.last_read_seq = max(member.last_read_seq, room.last_seq)
    message.seq = room.last_seq
    db.add(message)
    record_message(db, "message.created", message)
    result = to_message(message)
    db.commit()
    return result


def mark_read(db: Session, room_id: int, user: User, seq: int) -> None:
    room, _ = joined_room(db, room_id, user)
    # 읽음 위치는 앞으로만 간다. 보내기와 겹쳐도 덮어쓰지 않게 조건부 UPDATE 한 번으로 바꾼다.
    target = min(seq, room.last_seq)
    db.execute(
        update(ChatRoomMember)
        .where(
            ChatRoomMember.room_id == room.id,
            ChatRoomMember.user_id == user.id,
            ChatRoomMember.last_read_seq < target,
        )
        .values(last_read_seq=target)
    )
    db.commit()
