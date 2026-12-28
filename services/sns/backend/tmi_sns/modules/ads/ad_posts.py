"""게시물이 없는 광고의 좋아요·댓글·저장을 모으는 광고용 글 (#343).

posts.status가 ad라 피드·프로필·검색에는 나오지 않고, 광고 소재의 landing_post_id로 찾는다.
"""

from sqlalchemy import exists

from tmi_sns.modules.ads.models import AdCampaign, AdCreative, AdGroup, Advertiser
from tmi_sns.modules.posts.models import Post


def is_open():
    """심사를 통과했고 중단되지 않은 광고의 글인지. 기간이 끝난 광고는 계속 볼 수 있다."""
    return (
        exists()
        .where(
            AdCreative.landing_post_id == Post.id,
            AdCreative.landing_type != "post",
            AdCreative.review_status == "approved",
            AdGroup.id == AdCreative.ad_group_id,
            AdCampaign.id == AdGroup.campaign_id,
            AdCampaign.suspended_at.is_(None),
            Advertiser.id == AdCampaign.advertiser_id,
            Advertiser.status == "active",
        )
        .correlate(Post)
    )
