from tmi_advertiser.modules.accounts.models import Profile
from tmi_advertiser.modules.media import storage
from tmi_advertiser.modules.posts.models import MediaAsset

THUMB_WIDTH = 480


def _preview_url(asset: MediaAsset) -> str:
    key = asset.storage_key
    if asset.kind == "image":
        key = storage.image_preview_key(key)
    return storage.url_for(key)


def _avatar_asset(profile: Profile) -> MediaAsset | None:
    asset = profile.avatar_media
    if (
        asset is None
        or asset.owner_id != profile.user_id
        or asset.status != "attached"
        or asset.kind != "image"
        or asset.post_id is not None
    ):
        return None
    return asset


def avatar_url(profile: Profile) -> str | None:
    asset = _avatar_asset(profile)
    if asset is None:
        return None
    # 원본이 이미 작은 이미지 크기면 파일을 찾지 않는다. 프로필 사진은 회원마다 폴더가 달라
    # 처음 보는 작성자가 많은 추천 피드에서 NFS 확인이 쌓인다(#180).
    if 0 < asset.width <= THUMB_WIDTH:
        return storage.url_for(asset.storage_key)
    return _preview_url(asset)
