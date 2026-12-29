"""사진 검사·변환 (BE-MED-01). 업로드할 때 한 번만 변환한다.

- 파일 내용(시그니처 + Pillow 판별)으로 JPEG·PNG·WebP 정지 사진만 받는다(확장자는 보지 않음).
- EXIF 회전을 적용한 뒤 EXIF·GPS 등 메타데이터는 저장본에 넣지 않는다.
- 상세용(가로 최대 1600px)과 목록용(가로 최대 480px) WebP 두 벌을 만든다. 확대하지 않는다.
"""

import io
from dataclasses import dataclass

from PIL import Image, ImageOps, UnidentifiedImageError

from tmi_advertiser.core.errors import AppError

MAX_BYTES = 5 * 1024 * 1024
# 디코딩 전에 거르는 픽셀 수 상한(작은 파일로 메모리를 크게 쓰게 하는 공격 대비).
MAX_PIXELS = 40_000_000
MAX_SIDE = 12_000
DETAIL_WIDTH = 1600
THUMB_WIDTH = 480
# 아주 긴 세로 캡처가 거대한 파일이 되지 않도록 세로도 가로의 3배까지만 둔다.
HEIGHT_RATIO = 3
WEBP_QUALITY = 80
ALLOWED_FORMATS = {"JPEG", "PNG", "WEBP"}

Image.MAX_IMAGE_PIXELS = MAX_PIXELS


def unsupported() -> AppError:
    return AppError(422, "UNSUPPORTED_MEDIA", "JPEG, PNG, WebP 사진만 올릴 수 있어요.")


def invalid_image() -> AppError:
    return AppError(422, "INVALID_IMAGE", "사진 파일을 읽을 수 없어요. 다른 사진을 골라 주세요.")


def too_large() -> AppError:
    return AppError(413, "FILE_TOO_LARGE", "사진 한 장은 5MB 이하만 올릴 수 있어요.")


def too_many_pixels() -> AppError:
    return AppError(422, "IMAGE_TOO_LARGE", "사진 해상도가 너무 커요. 더 작은 사진을 골라 주세요.")


@dataclass
class Variant:
    data: bytes
    width: int
    height: int


@dataclass
class Processed:
    detail: Variant
    thumb: Variant


def sniff(head: bytes) -> str | None:
    """파일 앞부분 시그니처로 형식을 판별한다."""
    if head.startswith(b"\xff\xd8\xff"):
        return "JPEG"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "PNG"
    if len(head) >= 12 and head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "WEBP"
    return None


def _fit(image: Image.Image, max_width: int) -> Image.Image:
    max_height = max_width * HEIGHT_RATIO
    scale = min(max_width / image.width, max_height / image.height, 1.0)
    if scale >= 1.0:
        return image.copy()
    size = (max(1, round(image.width * scale)), max(1, round(image.height * scale)))
    return image.resize(size, Image.Resampling.LANCZOS)


def _pad(image: Image.Image) -> Image.Image:
    """가로로 긴 사진의 위아래를 왼쪽 위 색으로 채운다. 정사각형 화면에서 양옆이 잘리지 않는다."""
    if image.width <= image.height:
        return image
    return ImageOps.pad(image, (image.width, image.width), color=image.getpixel((0, 0)))


def _encode(image: Image.Image) -> Variant:
    buffer = io.BytesIO()
    # exif·xmp를 넘기지 않으므로 저장본에 메타데이터가 없다.
    image.save(buffer, "WEBP", quality=WEBP_QUALITY, method=4)
    return Variant(buffer.getvalue(), image.width, image.height)


def process(data: bytes, square: bool = False) -> Processed:
    if len(data) > MAX_BYTES:
        raise too_large()
    expected = sniff(data[:16])
    if expected is None:
        raise unsupported()
    try:
        with Image.open(io.BytesIO(data)) as image:
            if image.format not in ALLOWED_FORMATS or image.format != expected:
                raise unsupported()
            if getattr(image, "is_animated", False):
                raise AppError(422, "UNSUPPORTED_MEDIA", "움직이는 사진은 아직 올릴 수 없어요.")
            width, height = image.size
            if width * height > MAX_PIXELS or max(width, height) > MAX_SIDE:
                raise too_many_pixels()
            image.load()
            image = ImageOps.exif_transpose(image)
            has_alpha = image.mode in ("RGBA", "LA") or (
                image.mode == "P" and "transparency" in image.info
            )
            image = image.convert("RGBA" if has_alpha else "RGB")
            image.info.clear()
            detail = _fit(image, DETAIL_WIDTH)
            if square:
                detail = _pad(detail)
            thumb = _fit(detail, THUMB_WIDTH)
            return Processed(_encode(detail), _encode(thumb))
    except AppError:
        raise
    except Image.DecompressionBombError as error:
        raise too_many_pixels() from error
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError) as error:
        raise invalid_image() from error
