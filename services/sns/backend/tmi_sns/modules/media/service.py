"""사진 업로드·삭제와 게시물 연결 (BE-MED-01·02, API 사용자 §2).

업로드 순서: 검사·변환 → 파일 두 벌 저장 → DB 기록(status=uploaded, post_id=NULL).
- 두 번째 파일이나 DB 기록이 실패하면 이미 쓴 파일을 지우고 503을 보낸다.
- 글에 붙기 전(uploaded)에는 어떤 목록에도 나오지 않는다.
"""

import threading

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from tmi_sns.core.errors import AppError, not_found
from tmi_sns.modules.accounts.models import Profile, User
from tmi_sns.modules.ads.models import AdCreative
from tmi_sns.modules.media import images, storage
from tmi_sns.modules.media.schemas import MediaItem, MediaUploaded
from tmi_sns.modules.posts.models import MediaAsset

MAX_PER_POST = 4
# 변환은 CPU·메모리를 쓰므로 프로세스당 동시에 2장까지만 처리한다.
_CONVERT_SLOTS = threading.BoundedSemaphore(2)
_CONVERT_WAIT_SECONDS = 10


def media_not_found() -> AppError:
    return not_found("사진을 찾을 수 없습니다.")


def busy() -> AppError:
    return AppError(503, "MEDIA_BUSY", "사진을 처리하는 중이에요. 잠시 후 다시 시도해 주세요.")


def prepare_image(data: bytes) -> images.Processed:
    if not _CONVERT_SLOTS.acquire(timeout=_CONVERT_WAIT_SECONDS):
        raise busy()
    try:
        return images.process(data)
    finally:
        _CONVERT_SLOTS.release()


def upload(db: Session, owner: User, data: bytes, *, for_profile: bool = False) -> MediaUploaded:
    base = storage.root()
    processed = prepare_image(data)
    key = storage.new_profile_key(owner.id) if for_profile else storage.new_post_key(owner.id)
    thumb = storage.thumb_key(key)
    written: list[str] = []
    try:
        storage.write(base, key, processed.detail.data)
        written.append(key)
        storage.write(base, thumb, processed.thumb.data)
        written.append(thumb)
        asset = MediaAsset(
            owner_id=owner.id,
            kind="image",
            storage_key=key,
            mime_type="image/webp",
            byte_size=len(processed.detail.data),
            width=processed.detail.width,
            height=processed.detail.height,
            status="uploaded",
        )
        db.add(asset)
        db.commit()
    except Exception as error:
        db.rollback()
        storage.remove(written)
        if not isinstance(error, (OSError, SQLAlchemyError)):
            raise
        raise storage.storage_unavailable() from None

    return MediaUploaded(
        id=asset.id,
        url=storage.url_for(key),
        thumb_url=storage.url_for(thumb),
        width=asset.width,
        height=asset.height,
        status=asset.status,
    )


def delete(db: Session, owner: User, media_id: int) -> None:
    """업로더 본인의 첨부 전(uploaded) 사진만. 남의 것은 404, 이미 첨부된 것은 409."""
    asset = db.get(MediaAsset, media_id, with_for_update=True)
    if asset is None or asset.owner_id != owner.id or asset.status == "deleted":
        raise media_not_found()
    if asset.status != "uploaded" or asset.post_id is not None or storage.referenced(db, asset.id):
        raise AppError(409, "INVALID_STATE", "사용 중인 사진은 여기서 지울 수 없습니다.")
    asset.status = "deleted"
    key = asset.storage_key
    db.commit()
    storage.remove([key, storage.thumb_key(key)])


# ---- 게시물 연결 (posts.service가 호출) ----


def attach(db: Session, owner: User, post_id: int, media_ids: list[int]) -> None:
    """글 저장과 같은 트랜잭션에서 호출한다. commit은 호출한 쪽이 한다."""
    if not media_ids:
        return
    if len(media_ids) > MAX_PER_POST or len(set(media_ids)) != len(media_ids):
        raise AppError(422, "VALIDATION_ERROR", "사진은 서로 다른 4장까지 붙일 수 있어요.")
    assets = {
        asset.id: asset
        for asset in db.scalars(
            select(MediaAsset).where(MediaAsset.id.in_(media_ids)).with_for_update()
        )
    }
    for media_id in media_ids:
        asset = assets.get(media_id)
        if (
            asset is None
            or asset.owner_id != owner.id
            or asset.status != "uploaded"
            or asset.post_id is not None
        ):
            raise AppError(
                422, "VALIDATION_ERROR", "붙일 수 없는 사진이 있어요. 사진을 다시 올려 주세요."
            )
    for order, media_id in enumerate(media_ids):
        asset = assets[media_id]
        asset.post_id = post_id
        asset.sort_order = order
        asset.status = "attached"


def detach_for_deleted_post(db: Session, post_id: int) -> list[str]:
    """글이 지워지면 연결 사진도 deleted. 지울 파일 키를 돌려준다(파일은 commit 뒤에 지운다)."""
    keys = []
    assets = db.scalars(
        select(MediaAsset)
        .where(MediaAsset.post_id == post_id, MediaAsset.status == "attached")
        .with_for_update()
    )
    for asset in assets:
        if storage.referenced(db, asset.id):
            continue
        asset.status = "deleted"
        keys.append(asset.storage_key)
        if asset.kind == "image":
            keys.append(storage.thumb_key(asset.storage_key))
    return keys


def _attached(db: Session, post_ids: list[int]) -> dict[int, list[MediaAsset]]:
    if not post_ids:
        return {}
    rows = db.scalars(
        select(MediaAsset)
        .where(
            MediaAsset.post_id.in_(post_ids),
            MediaAsset.status == "attached",
            MediaAsset.kind.in_(("image", "video")),
        )
        .order_by(MediaAsset.post_id, MediaAsset.sort_order, MediaAsset.id)
    )
    grouped: dict[int, list[MediaAsset]] = {}
    for asset in rows:
        grouped.setdefault(asset.post_id, []).append(asset)
    return grouped


def _ad_images(db: Session, post_ids: list[int]) -> dict[int, list[MediaAsset]]:
    """광고용 글의 사진. 사진은 글이 아니라 광고 소재에 붙어 있다."""
    if not post_ids:
        return {}
    rows = db.execute(
        select(AdCreative.landing_post_id, MediaAsset)
        .join(MediaAsset, MediaAsset.id == AdCreative.media_id)
        .where(
            AdCreative.landing_post_id.in_(post_ids),
            MediaAsset.kind == "image",
            MediaAsset.status != "deleted",
        )
    )
    return {post_id: [asset] for post_id, asset in rows}


def media_items(db: Session, post_id: int, ad: bool = False) -> list[MediaItem]:
    return [
        MediaItem(
            id=asset.id,
            kind=asset.kind,
            url=storage.url_for(asset.storage_key),
            thumb_url=_preview_url(asset),
            width=asset.width,
            height=asset.height,
        )
        for asset in (_ad_images if ad else _attached)(db, [post_id]).get(post_id, [])
    ]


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
    if 0 < asset.width <= images.THUMB_WIDTH:
        return storage.url_for(asset.storage_key)
    return _preview_url(asset)


def avatar_detail_url(profile: Profile) -> str | None:
    """프로필 사진 확대 보기용. 480px로 줄이지 않은 사진이다(#202)."""
    asset = _avatar_asset(profile)
    return storage.url_for(asset.storage_key) if asset else None


def thumbnails(db: Session, post_ids: list[int], ad_ids: list[int]) -> dict[int, tuple[str, str]]:
    """글마다 첫 첨부 파일의 표시 URL과 종류를 조회한다. ad_ids는 그중 광고용 글."""
    return {
        post_id: (_preview_url(assets[0]), assets[0].kind)
        for post_id, assets in (_attached(db, post_ids) | _ad_images(db, ad_ids)).items()
    }
