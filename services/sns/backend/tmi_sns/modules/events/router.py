from fastapi import APIRouter, Request, status

from tmi_sns.common.deps import Db, OptionalUser
from tmi_sns.common.ratelimit import limiter
from tmi_sns.core.errors import AppError
from tmi_sns.modules.ads.serving import charge_click
from tmi_sns.modules.events import service
from tmi_sns.modules.events.schemas import BatchResult, EventBatch

router = APIRouter(prefix="/api/events", tags=["events"])

# 화면은 30초마다 한 번 보낸다. 탭을 여러 개 열거나 다시 보내는 경우까지 여유를 둔다.
BATCH_LIMIT, BATCH_WINDOW = 30, 60
MAX_BYTES = 64 * 1024


@router.post("", response_model=BatchResult, status_code=status.HTTP_202_ACCEPTED)
def collect_events(
    payload: EventBatch, request: Request, viewer: OptionalUser, db: Db
) -> BatchResult:
    """화면의 행동 이벤트를 모아 받는다. 회원은 로그인 정보로 정하고 본문의 값은 받지 않는다."""
    if int(request.headers.get("content-length") or 0) > MAX_BYTES:
        raise AppError(413, "TOO_LARGE", "한 번에 보낼 수 있는 크기를 넘었습니다.")
    user_id = viewer.id if viewer else None
    # 로그인 확인이 끝나면 돌려준다. 그 뒤로는 광고 클릭이 있을 때만 잠깐 다시 쓴다.
    db.close()
    client = request.client.host if request.client else "-"
    limiter.consume(f"events:{user_id or client}", BATCH_LIMIT, BATCH_WINDOW)
    return service.collect(payload, user_id, lambda seen: charge_click(db, seen), db=db)
