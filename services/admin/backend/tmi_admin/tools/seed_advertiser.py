"""로컬 Compose에서 광고 화면을 시험하는 도구.

회원을 광고주로 등록하고, 그 회원이 낸 심사 대기 광고를 모두 승인한다.
--numbers를 붙이면 진행 중인 광고에 지난 60일의 시험용 전송 수를 넣는다.
"""

import argparse
from datetime import timedelta
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from tmi_admin.core.config import settings
from tmi_admin.db.base import utcnow
from tmi_admin.db.session import engine
from tmi_admin.modules.accounts.models import User
from tmi_admin.modules.ads.models import (
    AdAccount,
    AdCampaign,
    AdCreative,
    AdDailyDelivery,
    AdGroup,
    Advertiser,
)
from tmi_admin.tools.seed_admin import is_local


def prepare(db: Session, handle: str) -> int:
    """광고주로 등록하고 승인한 광고 수를 돌려준다."""
    user = db.scalar(select(User).where(User.handle == handle, User.status == "active"))
    if user is None:
        raise ValueError(f"활성 회원 {handle}을(를) 찾을 수 없습니다. SNS에서 먼저 가입하세요.")
    advertiser = db.scalar(select(Advertiser).where(Advertiser.profile_user_id == user.id))
    if advertiser is None:
        advertiser = Advertiser(
            name=user.profile.nickname, profile_user_id=user.id, status="active", created_by=user.id
        )
        db.add(advertiser)
        db.flush()
        db.add(AdAccount(advertiser_id=advertiser.id, balance=0))
    pending = db.scalars(
        select(AdCreative)
        .join(AdGroup, AdGroup.id == AdCreative.ad_group_id)
        .join(AdCampaign, AdCampaign.id == AdGroup.campaign_id)
        .where(AdCampaign.advertiser_id == advertiser.id, AdCreative.review_status == "pending")
    ).all()
    for creative in pending:
        creative.review_status = "approved"
        creative.reviewed_at = utcnow()
        campaign = db.get(AdCampaign, db.get(AdGroup, creative.ad_group_id).campaign_id)
        if campaign.status == "draft":
            campaign.status, campaign.review_status = "active", "approved"
            campaign.reviewed_at = utcnow()
    db.commit()
    return len(pending)


def add_numbers(db: Session, handle: str) -> int:
    """진행 중인 광고에 시험용 전송 수를 넣는다. 이미 숫자가 있는 광고는 건너뛴다."""
    today = (utcnow() + timedelta(hours=9)).date()
    count = 0
    for campaign_id in db.scalars(
        select(AdCampaign.id)
        .join(Advertiser, Advertiser.id == AdCampaign.advertiser_id)
        .join(User, User.id == Advertiser.profile_user_id)
        .where(User.handle == handle, AdCampaign.status == "active")
    ).all():
        if db.scalar(
            select(AdDailyDelivery.served).where(AdDailyDelivery.campaign_id == campaign_id)
        ):
            continue
        db.add_all(
            AdDailyDelivery(
                campaign_id=campaign_id,
                delivery_date=today - timedelta(days=ago),
                hour=12,
                served=180 + (60 - ago) * 5 + ago * 37 % 90,
            )
            for ago in range(60)
        )
        count += 1
    db.commit()
    return count


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("handle", help="SNS 핸들")
    parser.add_argument("--numbers", action="store_true", help="시험용 전송 수 넣기")
    args = parser.parse_args()
    if (
        engine is None
        or not Path("/.dockerenv").exists()
        or settings.cookie_secure
        or not is_local(settings.database_url)
    ):
        raise SystemExit("로컬 Compose admin-backend의 tmi에서만 실행하세요.")
    with Session(engine) as session:
        try:
            approved = prepare(session, args.handle)
        except ValueError as error:
            raise SystemExit(str(error)) from None
        print(f"{args.handle}: 광고주로 등록돼 있습니다. 광고 {approved}개를 승인했습니다.")
        if args.numbers:
            print(f"광고 {add_numbers(session, args.handle)}개에 시험용 숫자를 넣었습니다.")
