"""사용자 쪽 안전 기능 (BE-SAFE-01–04).

관리자 처리(사건·조치 적용·이의제기 판정)는 관리자 API가 맡는다.
"""

from sqlalchemy import and_, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from tmi_sns.common.outbox import write_event
from tmi_sns.core.errors import AppError, not_found
from tmi_sns.core.pagination import older_than, split_page
from tmi_sns.modules.accounts.models import User
from tmi_sns.modules.moderation.models import OPEN_REPORT_STATUSES, Action, Appeal, Report
from tmi_sns.modules.moderation.schemas import (
    AppealPage,
    AppealResponse,
    MyAction,
    MyActionPage,
    MyReport,
    MyReportPage,
    ReportCreate,
)
from tmi_sns.modules.posts.models import Comment, Post
from tmi_sns.modules.posts.service import visible_post
from tmi_sns.modules.social.service import visible_user

# 이의제기할 수 있는 조치. 복원·해제·기각은 이용자에게 불리하지 않아 대상이 아니다.
APPEALABLE_ACTIONS = ("warn", "hide", "suspend")


def duplicate_report() -> AppError:
    return AppError(409, "DUPLICATE_REPORT", "이미 접수되어 처리 중인 신고가 있습니다.")


def self_report() -> AppError:
    return AppError(422, "SELF_REPORT", "자신이나 자신의 글은 신고할 수 없습니다.")


# ---- 신고 (BE-SAFE-01·02) ----


def _resolve_target(db: Session, reporter: User, payload: ReportCreate) -> tuple[int, int | None]:
    """신고자가 볼 수 있는 대상인지 확인하고 (target_id, 대상 작성자 ID)를 돌려준다."""
    if payload.target_type == "user":
        user = visible_user(db, payload.target_handle or "", reporter)
        return user.id, user.id
    if payload.target_type == "post":
        post = visible_post(db, payload.target_id or 0, reporter)
        return post.id, post.author_id

    comment = db.get(Comment, payload.target_id)
    if comment is None or comment.status == "deleted":
        raise not_found("댓글을 찾을 수 없습니다.")
    if comment.status == "hidden" and comment.author_id != reporter.id:
        raise not_found("댓글을 찾을 수 없습니다.")
    visible_post(db, comment.post_id, reporter)
    return comment.id, comment.author_id


def create_report(db: Session, reporter: User, payload: ReportCreate) -> Report:
    target_id, owner_id = _resolve_target(db, reporter, payload)
    if owner_id == reporter.id:
        raise self_report()

    open_report = db.scalar(
        select(Report.id).where(
            Report.reporter_id == reporter.id,
            Report.target_type == payload.target_type,
            Report.target_id == target_id,
            Report.status.in_(OPEN_REPORT_STATUSES),
        )
    )
    if open_report is not None:
        raise duplicate_report()

    report = Report(
        reporter_id=reporter.id,
        target_type=payload.target_type,
        target_id=target_id,
        reason_code=payload.reason_code,
        detail=payload.detail,
    )
    db.add(report)
    try:
        db.flush()
    except IntegrityError:
        # 같은 신고가 동시에 들어온 경우(uk_reports_active)
        db.rollback()
        raise duplicate_report() from None
    write_event(
        db,
        "report.created",
        "report",
        report.id,
        {
            "report_id": report.id,
            "reporter_id": reporter.id,
            "target_type": report.target_type,
            "target_id": report.target_id,
            "reason_code": report.reason_code,
        },
    )
    db.commit()
    db.refresh(report)
    return report


def my_reports(db: Session, user: User, limit: int, cursor: str | None) -> MyReportPage:
    stmt = select(Report).where(Report.reporter_id == user.id)
    condition = older_than(Report.created_at, Report.id, cursor)
    if condition is not None:
        stmt = stmt.where(condition)
    rows = list(
        db.scalars(stmt.order_by(Report.created_at.desc(), Report.id.desc()).limit(limit + 1))
    )
    page, next_cursor = split_page(rows, limit, key=lambda r: (r.created_at, r.id))
    return MyReportPage(
        items=[
            MyReport(
                id=r.id,
                target_type=r.target_type,
                target_id=r.target_id,
                reason_code=r.reason_code,
                status=r.status,
                created_at=r.created_at,
                resolved_at=r.resolved_at,
            )
            for r in page
        ],
        next_cursor=next_cursor,
    )


# ---- 나에게 적용된 조치 (BE-SAFE-03) ----


def _actions_on_me(user: User):
    """내 계정, 내가 쓴 글, 내가 쓴 댓글을 대상으로 한 조치."""
    my_posts = select(Post.id).where(Post.author_id == user.id)
    my_comments = select(Comment.id).where(Comment.author_id == user.id)
    return or_(
        and_(Action.target_type == "user", Action.target_id == user.id),
        and_(Action.target_type == "post", Action.target_id.in_(my_posts)),
        and_(Action.target_type == "comment", Action.target_id.in_(my_comments)),
    )


def my_actions(db: Session, user: User, limit: int, cursor: str | None) -> MyActionPage:
    stmt = select(Action, Appeal.status).outerjoin(Appeal, Appeal.action_id == Action.id)
    stmt = stmt.where(_actions_on_me(user))
    condition = older_than(Action.created_at, Action.id, cursor)
    if condition is not None:
        stmt = stmt.where(condition)
    rows = list(
        db.execute(stmt.order_by(Action.created_at.desc(), Action.id.desc()).limit(limit + 1)).all()
    )
    page, next_cursor = split_page(rows, limit, key=lambda row: (row[0].created_at, row[0].id))
    return MyActionPage(
        items=[
            MyAction(
                action_id=action.id,
                action_type=action.action_type,
                target_type=action.target_type,
                target_id=action.target_id,
                reason=action.reason,
                expires_at=action.expires_at,
                created_at=action.created_at,
                appealable=action.action_type in APPEALABLE_ACTIONS and appeal_status is None,
                appeal_status=appeal_status,
            )
            for action, appeal_status in page
        ],
        next_cursor=next_cursor,
    )


# ---- 이의제기 (BE-SAFE-04) ----


def to_appeal(appeal: Appeal) -> AppealResponse:
    return AppealResponse(
        id=appeal.id,
        action_id=appeal.action_id,
        status=appeal.status,
        decision_note=appeal.decision_note,
        created_at=appeal.created_at,
        decided_at=appeal.decided_at,
    )


def create_appeal(db: Session, user: User, action_id: int, reason: str) -> Appeal:
    action = db.scalar(select(Action).where(Action.id == action_id, _actions_on_me(user)))
    if action is None:
        # 남의 조치인지 없는 조치인지 구분하지 않는다.
        raise not_found("조치를 찾을 수 없습니다.")
    if action.action_type not in APPEALABLE_ACTIONS:
        raise AppError(409, "INVALID_STATE", "이의제기할 수 없는 조치입니다.")
    duplicate = AppError(409, "DUPLICATE_APPEAL", "이미 이의제기한 조치입니다.")
    if db.scalar(select(Appeal.id).where(Appeal.action_id == action.id)) is not None:
        raise duplicate

    appeal = Appeal(action_id=action.id, user_id=user.id, reason=reason)
    db.add(appeal)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise duplicate from None
    write_event(
        db,
        "moderation.appealed",
        "appeal",
        appeal.id,
        {"appeal_id": appeal.id, "action_id": action.id, "user_id": user.id},
    )
    db.commit()
    db.refresh(appeal)
    return appeal


def my_appeals(db: Session, user: User, limit: int, cursor: str | None) -> AppealPage:
    stmt = select(Appeal).where(Appeal.user_id == user.id)
    condition = older_than(Appeal.created_at, Appeal.id, cursor)
    if condition is not None:
        stmt = stmt.where(condition)
    rows = list(
        db.scalars(stmt.order_by(Appeal.created_at.desc(), Appeal.id.desc()).limit(limit + 1))
    )
    page, next_cursor = split_page(rows, limit, key=lambda a: (a.created_at, a.id))
    return AppealPage(items=[to_appeal(a) for a in page], next_cursor=next_cursor)
