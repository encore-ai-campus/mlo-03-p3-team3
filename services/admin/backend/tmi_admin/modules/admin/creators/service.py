"""게시된 관리자 지표 조회와 심사 트랜잭션."""

import json
from datetime import date, datetime, timedelta
from decimal import Decimal

from sqlalchemy import and_, func, literal, or_, select
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session, aliased, load_only

from tmi_admin.core.errors import AppError, not_found
from tmi_admin.core.pagination import invalid_cursor
from tmi_admin.modules.accounts.models import Profile, User
from tmi_admin.modules.admin.actions.service import audit
from tmi_admin.modules.admin.creators import pagination
from tmi_admin.modules.admin.creators.models import CreatorPublication as Publication
from tmi_admin.modules.admin.creators.models import CreatorReview as Review
from tmi_admin.modules.admin.creators.models import CreatorWeek as Week
from tmi_admin.modules.admin.creators.schemas import (
    CreatorMetrics,
    ReviewRequest,
    id_value,
    invalid_request,
    latest_closed_week,
    oldest_week,
    open_week,
    requested_week,
)

SORT_COLUMNS = {
    "consistency": (Week.active_week_count_8w, Week.engagement_up_streak_weeks),
    "engagement_change": (Week.engagement_change_ratio,),
    "follower_net": (Week.follower_net,),
}


def start_transaction(db: Session, *, write: bool = False) -> None:
    # 인증의 읽기 트랜잭션은 종료한다. 세션 연장은 인증 의존성이 커밋했다.
    db.rollback()
    if db.get_bind().dialect.name in {"mysql", "mariadb"}:
        level = "READ COMMITTED" if write else "REPEATABLE READ"
        db.connection(execution_options={"isolation_level": level})


def timestamp(value: datetime) -> str:
    return value.isoformat(timespec="milliseconds") + "Z"


def plain(value):
    return format(value, ".4f") if isinstance(value, Decimal) else value


def metrics(row):
    return {name: plain(getattr(row, name)) for name in CreatorMetrics.model_fields}


def snapshot(row, publication):
    return {
        **metrics(row),
        "is_final": publication.is_final,
        "metric_version": publication.metric_version,
        "publication_id": str(publication.publication_id),
        "metric_computed_at": timestamp(publication.computed_at),
    }


def is_current(review, row, publication) -> bool:
    if not (review and row and publication):
        return False
    return (
        review.metric_version == publication.metric_version
        and review.metric_snapshot.get("is_final") == publication.is_final
        and all(
            name in review.metric_snapshot and review.metric_snapshot[name] == value
            for name, value in metrics(row).items()
        )
    )


def preview_week(db) -> date | None:
    """마감 전 이번 주에 게시된 잠정 주. 손으로 돌린 미리 보기만 이 주를 게시한다."""
    week = open_week()
    publication = db.get(Publication, week)
    return week if publication is not None and not publication.is_final else None


def require_week(db, week: date | None) -> None:
    """마감 전 주는 게시된 잠정 주일 때만 받는다. 그 외에는 예전처럼 요청 값 오류다."""
    if week is not None and week > latest_closed_week() and preview_week(db) != week:
        raise invalid_request()


def publication_data(week, publication):
    if publication is None:
        return {
            "week_start": week,
            "publication_state": "unpublished",
            "is_final": None,
            "publication_id": None,
            "metric_version": None,
            "computed_at": None,
            "quality_warning": None,
        }
    return {
        "week_start": week,
        "publication_state": "final" if publication.is_final else "provisional",
        "is_final": publication.is_final,
        "publication_id": str(publication.publication_id),
        "metric_version": publication.metric_version,
        "computed_at": timestamp(publication.computed_at),
        "quality_warning": {"checks": publication.quality_warning}
        if publication.quality_warning
        else None,
    }


def author_data(author_id, handle, nickname):
    return {"author_id": str(author_id), "author_handle": handle, "author_nickname": nickname}


def week_data(row, publication, review, handle, nickname):
    state = "unreviewed"
    if review is not None:
        state = review.decision if is_current(review, row, publication) else "stale"
    return {
        **author_data(row.author_id, handle, nickname),
        **metrics(row),
        "week_start": row.week_start,
        "publication_id": str(publication.publication_id),
        "is_final": publication.is_final,
        "metric_version": publication.metric_version,
        "computed_at": timestamp(publication.computed_at),
        "latest_review_id": str(review.id) if review else None,
        "review_state": state,
    }


def review_data(review, handle, private: bool, current: bool):
    return {
        "id": str(review.id),
        "author_id": str(review.author_id),
        "week_start": review.week_start,
        "decision": review.decision,
        "note": review.note if private else None,
        "reviewer_id": str(review.reviewer_id) if private else None,
        "reviewer_label": handle if private else None,
        "publication_id": str(review.publication_id),
        "metric_version": review.metric_version,
        "metric_computed_at": timestamp(review.metric_computed_at),
        "created_at": timestamp(review.created_at),
        "is_current": current,
    }


def visible_user(user, user_id):
    return and_(user.id == user_id, user.status != "withdrawn")


def latest_review_id(week, author):
    current = aliased(Review)
    return (
        select(func.max(current.id))
        .where(
            current.week_start == week,
            current.author_id == author,
        )
        .correlate(Week, Review)
        .scalar_subquery()
    )


def latest_review(week):
    # 주 조건을 함께 걸어 심사 표 전체 대신 주별 인덱스 범위만 읽는다.
    return and_(
        Review.week_start == week.week_start,
        Review.author_id == week.author_id,
        Review.id == latest_review_id(week.week_start, week.author_id),
    )


def week_rows():
    return (
        select(Week, Publication, Review, User.handle, Profile.nickname)
        .options(
            load_only(Review.id, Review.decision, Review.metric_version, Review.metric_snapshot)
        )
        .join(Publication, Publication.week_start == Week.week_start)
        .outerjoin(Review, latest_review(Week))
        .outerjoin(User, visible_user(User, Week.author_id))
        .outerjoin(Profile, Profile.user_id == User.id)
    )


def sort_values(row, columns):
    return [plain(getattr(row, column.key)) for column in columns]


def after_anchor(anchor, columns):
    # DESC는 두 DB에서 자연스럽게 NULL을 뒤에 둔다. NULL 구간에서만 ID로 이어간다.
    if len(columns) == 2:
        active, streak = columns
        return or_(
            active < anchor.active_week_count_8w,
            and_(active == anchor.active_week_count_8w, streak < anchor.engagement_up_streak_weeks),
            and_(
                active == anchor.active_week_count_8w,
                streak == anchor.engagement_up_streak_weeks,
                Week.author_id > anchor.author_id,
            ),
        )
    column = columns[0]
    value = getattr(anchor, column.key)
    if value is None:
        return and_(column.is_(None), Week.author_id > anchor.author_id)
    return or_(
        column < value, column.is_(None), and_(column == value, Week.author_id > anchor.author_id)
    )


def list_weeks(db, week, sort, min_active, hide_sanctioned, limit, cursor):
    publication = db.get(Publication, week)
    scope = ["weeks", week.isoformat(), sort, min_active, hide_sanctioned, limit]
    columns = SORT_COLUMNS[sort]
    filt = [Week.week_start == week, Week.active_week_count_8w >= min_active]
    if hide_sanctioned:
        filt.extend(
            [
                or_(Week.sanction_count.is_(None), Week.sanction_count == 0),
                or_(Week.is_suspended.is_(None), Week.is_suspended.is_(False)),
            ]
        )
    page = week_rows().where(*filt)
    if cursor is not None:
        pub_id = publication.publication_id if publication else None
        anchor_id, keys = pagination.decode(cursor, scope, pub_id)
        anchor = db.scalar(select(Week).where(*filt, Week.author_id == anchor_id))
        if not anchor or json.dumps(sort_values(anchor, columns)) != json.dumps(keys):
            raise invalid_cursor()
        page = page.where(after_anchor(anchor, columns))

    response = {
        **publication_data(week, publication),
        "preview_week": preview_week(db),
        "applied_filters": {"min_active_weeks": min_active, "hide_sanctioned": hide_sanctioned},
        "summary": None,
        "items": [],
        "next_cursor": None,
    }
    if publication is None:
        return response

    reviewed = (
        select(Week, Review)
        .options(
            load_only(Review.id, Review.decision, Review.metric_version, Review.metric_snapshot)
        )
        .join(Review, latest_review(Week))
        .where(*filt)
        .execution_options(yield_per=500)
    )
    summary = {
        "author_count": publication.row_count,
        "candidate_count": db.scalar(select(func.count()).select_from(Week).where(*filt)),
        "approved_count": 0,
        "held_count": 0,
    }
    for row, review in db.execute(reviewed):
        if is_current(review, row, publication):
            summary[review.decision + "_count"] += 1

    rows = db.execute(
        page.order_by(*(column.desc() for column in columns), Week.author_id).limit(limit + 1)
    ).all()
    if len(rows) > limit:
        last = rows[limit - 1][0]
        response["next_cursor"] = pagination.encode(
            scope, last.author_id, sort_values(last, columns), publication.publication_id
        )
    response["summary"] = summary
    response["items"] = [week_data(*row) for row in rows[:limit]]
    return response


def author_exists(role, status) -> bool:
    return role == "member" and status != "withdrawn"


def author_detail(db, author_id, until, weeks):
    user = db.execute(
        select(User.role, User.status, User.handle, Profile.nickname)
        .outerjoin(Profile, Profile.user_id == User.id)
        .where(User.id == author_id)
    ).one_or_none()
    oldest = oldest_week()
    if user is not None and not author_exists(user.role, user.status):
        raise not_found()
    if (
        user is None
        and db.scalar(
            select(Week.author_id)
            .where(Week.author_id == author_id, Week.week_start >= oldest)
            .limit(1)
        )
        is None
    ):
        raise not_found()

    start = max(oldest, until - timedelta(weeks=weeks - 1))
    days = [start + timedelta(weeks=n) for n in range((until - start).days // 7 + 1)]
    publications = {
        row.week_start: row
        for row in db.scalars(
            select(Publication).where(Publication.week_start.between(start, until))
        )
    }
    rows = db.execute(
        week_rows()
        .where(Week.author_id == author_id, Week.week_start.between(start, until))
        .order_by(Week.week_start)
    )
    return {
        **author_data(author_id, user.handle if user else None, user.nickname if user else None),
        "from_week": start,
        "until_week": until,
        "publications": [publication_data(day, publications.get(day)) for day in days],
        "weeks": [week_data(*row) for row in rows],
    }


def list_reviews(db, week, author_id, limit, cursor, private):
    scope = [
        "reviews",
        week.isoformat() if week else None,
        str(author_id) if author_id else None,
        limit,
    ]
    filt = [Review.week_start == week] if week is not None else []
    if author_id is not None:
        filt.append(Review.author_id == author_id)
    if cursor is not None:
        anchor, keys = pagination.decode(cursor, scope)
        if keys or not db.scalar(select(Review.id).where(*filt, Review.id == anchor)):
            raise invalid_cursor()
        filt.append(Review.id < anchor)

    reviewer = aliased(User)
    statement = (
        select(
            Review,
            Week,
            Publication,
            reviewer.handle if private else literal(None),
            (Review.id == latest_review_id(Review.week_start, Review.author_id)).label("latest"),
        )
        .outerjoin(
            Week, and_(Review.week_start == Week.week_start, Review.author_id == Week.author_id)
        )
        .outerjoin(Publication, Publication.week_start == Week.week_start)
        .where(*filt)
        .order_by(Review.id.desc())
        .limit(limit + 1)
    )
    if private:
        statement = statement.outerjoin(reviewer, visible_user(reviewer, Review.reviewer_id))
    else:
        statement = statement.options(
            load_only(
                Review.id,
                Review.author_id,
                Review.week_start,
                Review.decision,
                Review.publication_id,
                Review.metric_version,
                Review.metric_computed_at,
                Review.created_at,
                Review.metric_snapshot,
            )
        )
    rows = db.execute(statement).all()
    return {
        "items": [
            review_data(review, handle, private, latest and is_current(review, row, publication))
            for review, row, publication, handle, latest in rows[:limit]
        ],
        "next_cursor": pagination.encode(scope, rows[limit - 1][0].id, [])
        if len(rows) > limit
        else None,
    }


def conflict(code, detail):
    return AppError(409, code, detail)


def key_lookup(db, key: str):
    return db.scalar(select(Review).where(Review.idempotency_key == key))


def reviewer_handle(db, reviewer_id):
    return db.scalar(select(User.handle).where(visible_user(User, reviewer_id)))


def replay(db, row, actor_id, author_id, body):
    if (
        row.reviewer_id != actor_id
        or row.author_id != author_id
        or row.week_start != body.week_start
        or row.decision != body.decision
        or row.note != body.note
        or row.publication_id != id_value(body.expected_publication_id)
        or row.expected_review_id != id_value(body.expected_review_id)
    ):
        raise conflict("IDEMPOTENCY_CONFLICT", "이미 다른 심사 요청에 사용된 키입니다.")
    return review_data(row, reviewer_handle(db, actor_id), True, True), False


def audit_state(row):
    if row is None:
        return {}
    return {
        "review_id": str(row.id),
        "decision": row.decision,
        "week_start": row.week_start.isoformat(),
        "publication_id": str(row.publication_id),
        "metric_version": row.metric_version,
        "metric_computed_at": timestamp(row.metric_computed_at),
    }


def review_once(db, actor, actor_id, author_id: int, body: ReviewRequest, key: str, latest: date):
    if existing := key_lookup(db, key):
        return replay(db, existing, actor_id, author_id, body)
    week = requested_week(body.week_start, latest)
    publication = db.scalar(
        select(Publication).where(Publication.week_start == week).with_for_update()
    )
    if existing := key_lookup(db, key):
        return replay(db, existing, actor_id, author_id, body)

    target = db.execute(select(User.role, User.status).where(User.id == author_id)).one_or_none()
    if target is None or not author_exists(target.role, target.status):
        raise not_found()
    if publication is None:
        raise conflict("CREATOR_WEEK_UNPUBLISHED", "아직 게시되지 않은 주입니다.")
    if not publication.is_final:
        raise conflict("CREATOR_WEEK_PROVISIONAL", "확정된 주의 자료만 심사할 수 있습니다.")
    row = db.get(Week, (week, author_id))
    if row is None:
        raise not_found()
    if publication.publication_id != id_value(body.expected_publication_id):
        raise conflict(
            "CREATOR_PUBLICATION_CHANGED", "주간 지표가 갱신되었습니다. 다시 확인해 주세요."
        )
    previous = db.scalar(
        select(Review)
        .where(Review.week_start == week, Review.author_id == author_id)
        .order_by(Review.id.desc())
        .limit(1)
    )
    if (previous.id if previous else None) != id_value(body.expected_review_id):
        raise conflict("CREATOR_REVIEW_CHANGED", "심사 결정이 갱신되었습니다. 다시 확인해 주세요.")

    review = Review(
        author_id=author_id,
        reviewer_id=actor_id,
        week_start=week,
        decision=body.decision,
        note=body.note,
        idempotency_key=key,
        expected_review_id=id_value(body.expected_review_id),
        publication_id=publication.publication_id,
        metric_version=publication.metric_version,
        metric_computed_at=publication.computed_at,
        metric_snapshot=snapshot(row, publication),
    )
    db.add(review)
    db.flush()
    reason = "보상 후보 승인" if body.decision == "approved" else "보상 후보 보류"
    audit(
        db,
        actor,
        "creator.review",
        "user",
        author_id,
        audit_state(previous),
        audit_state(review),
        reason,
    )
    response = review_data(review, reviewer_handle(db, actor_id), True, True)
    db.commit()
    return response, True


def submit_review(db, actor, author_id, body, key, latest):
    actor_id = actor.id
    for retry in range(2):
        start_transaction(db, write=True)
        try:
            return review_once(db, actor, actor_id, author_id, body, key, latest)
        except IntegrityError:
            # 다른 주에서 동일한 전역 키가 먼저 커밋했을 수 있다.
            db.rollback()
            if existing := key_lookup(db, key):
                return replay(db, existing, actor_id, author_id, body)
            raise
        except DBAPIError as error:
            db.rollback()
            if retry or not error.orig.args or error.orig.args[0] not in {1205, 1213}:
                raise
