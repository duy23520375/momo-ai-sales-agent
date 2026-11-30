import base64
import re
import struct
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from uuid import uuid4

from PIL import Image

from app.config import settings

MAX_UPLOAD_BYTES = 5 * 1024 * 1024  # 5 MB
MAX_IMAGE_PIXELS = 25_000_000
_PNG_END_CHUNK = b"\x00\x00\x00\x00IEND\xaeB\x60\x82"
BE_DIR = Path(__file__).resolve().parents[2]
SAMPLE_IMAGES_DIR = (BE_DIR / "data" / "test_images").resolve()
IMAGE_REF_RE = re.compile(r"^img_[0-9a-f]{24}$")
SAMPLE_REF_RE = re.compile(r"^sample:([a-zA-Z0-9_.-]+\.(?:png|jpg|jpeg|webp))$")


class UploadValidationError(ValueError):
    """Lỗi kiểm tra file ảnh tải lên kèm mã HTTP tương ứng."""

    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.message = message


@dataclass(frozen=True)
class StoredImage:
    image_ref: str
    mime_type: str
    size_bytes: int
    path: Path
    url: str


def get_upload_dir() -> Path:
    """Trả về thư mục lưu ảnh upload an toàn (tuyệt đối)."""
    raw = Path(settings.upload_dir)
    if raw.is_absolute():
        return raw.resolve()
    return (BE_DIR / raw).resolve()


def detect_image_mime(data: bytes) -> tuple[str, str] | None:
    """Kiểm tra magic bytes để xác định định dạng thực (PNG/JPEG/WebP)."""
    if not data:
        return None
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ("image/png", ".png")
    if data.startswith(b"\xff\xd8\xff"):
        return ("image/jpeg", ".jpg")
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ("image/webp", ".webp")
    return None


def _normalize_declared_mime(declared_content_type: str | None) -> str:
    if not declared_content_type:
        return ""
    return declared_content_type.split(";", 1)[0].strip().lower()


def _complete_png_end_crc(data: bytes) -> bytes:
    """Restore missing bytes only when the PNG ends with an IEND chunk prefix."""
    for missing_crc_bytes in range(1, 5):
        if data.endswith(_PNG_END_CHUNK[:-missing_crc_bytes]):
            return data + _PNG_END_CHUNK[-missing_crc_bytes:]
    return data


def _validate_image_content(data: bytes, mime_type: str) -> None:
    formats = (mime_type.removeprefix("image/").upper(),)
    try:
        # Pillow verifies PNG chunks up to IEND without checking that chunk's CRC.
        if mime_type == "image/png" and not data.endswith(_PNG_END_CHUNK):
            raise ValueError("Missing or invalid PNG end chunk")
        with Image.open(BytesIO(data), formats=formats) as image:
            frame_count = getattr(image, "n_frames", 1)
            if image.width * image.height * frame_count > MAX_IMAGE_PIXELS:
                raise Image.DecompressionBombError("Upload exceeds total pixel limit")
            image.verify()
        # Reopen after verify() to check that the pixel data decodes as well.
        with Image.open(BytesIO(data), formats=formats) as image:
            for frame_index in range(frame_count):
                image.seek(frame_index)
                image.load()
    except Image.DecompressionBombError as exc:
        raise UploadValidationError(
            413, "Ảnh vượt quá giới hạn 25 megapixel. Vui lòng chọn ảnh nhỏ hơn."
        ) from exc
    # Pillow can raise IndexError while verifying a PNG with no image data chunks.
    except (EOFError, IndexError, OSError, SyntaxError, ValueError, struct.error) as exc:
        raise UploadValidationError(
            415, "Ảnh bị hỏng hoặc không đầy đủ. Vui lòng chọn ảnh khác."
        ) from exc


def save_uploaded_image(data: bytes, declared_content_type: str | None = None) -> StoredImage:
    """Xác thực dung lượng, định dạng và nội dung trước khi lưu ảnh."""
    if not data:
        raise UploadValidationError(400, "File ảnh trống, vui lòng chọn ảnh hợp lệ.")

    detected = detect_image_mime(data)
    if detected is not None and detected[0] == "image/png":
        data = _complete_png_end_crc(data)
    if len(data) > MAX_UPLOAD_BYTES:
        raise UploadValidationError(
            413,
            "Ảnh vượt quá giới hạn 5MB. Vui lòng chọn ảnh có dung lượng nhỏ hơn.",
        )

    if detected is None:
        raise UploadValidationError(
            415,
            "Định dạng ảnh không hợp lệ. Chỉ chấp nhận ảnh PNG, JPEG hoặc WebP.",
        )

    detected_mime, ext = detected
    declared = _normalize_declared_mime(declared_content_type)
    allowed_declared = {"", "application/octet-stream", detected_mime}
    if detected_mime == "image/jpeg":
        allowed_declared.add("image/jpg")
    if declared not in allowed_declared:
        raise UploadValidationError(
            415,
            "Kiểu MIME khai báo không khớp với dữ liệu thực của ảnh.",
        )

    _validate_image_content(data, detected_mime)

    upload_dir = get_upload_dir()
    upload_dir.mkdir(parents=True, exist_ok=True)
    image_ref = f"img_{uuid4().hex[:24]}"
    target = (upload_dir / f"{image_ref}{ext}").resolve()
    if target.parent != upload_dir:
        raise UploadValidationError(400, "Đường dẫn lưu ảnh không hợp lệ.")
    target.write_bytes(data)

    return StoredImage(
        image_ref=image_ref,
        mime_type=detected_mime,
        size_bytes=len(data),
        path=target,
        url=f"/api/uploads/{image_ref}",
    )


def _inspect_image_file(candidate: Path) -> tuple[str, int] | None:
    """Đọc tối đa 16 byte đầu + stat kích thước thay vì nạp cả file 5MB vào RAM."""
    try:
        size_bytes = candidate.stat().st_size
        if size_bytes <= 0:
            return None
        with candidate.open("rb") as fh:
            header = fh.read(16)
    except OSError:
        return None
    detected = detect_image_mime(header)
    if detected is None:
        return None
    return detected[0], size_bytes


def resolve_image_ref(image_ref: str) -> StoredImage | None:
    """Ánh xạ image_ref (`img_<hex>` hoặc `sample:<filename>`) sang file an toàn."""
    clean_ref = image_ref.strip()
    if not clean_ref:
        return None

    if IMAGE_REF_RE.match(clean_ref):
        upload_dir = get_upload_dir()
        for ext in (".png", ".jpg", ".webp"):
            candidate = (upload_dir / f"{clean_ref}{ext}").resolve()
            if candidate.parent != upload_dir or not candidate.is_file():
                continue
            inspected = _inspect_image_file(candidate)
            if inspected is None:
                return None
            mime_type, size_bytes = inspected
            return StoredImage(
                image_ref=clean_ref,
                mime_type=mime_type,
                size_bytes=size_bytes,
                path=candidate,
                url=f"/api/uploads/{clean_ref}",
            )
        return None

    sample_match = SAMPLE_REF_RE.match(clean_ref)
    if sample_match:
        filename = sample_match.group(1)
        if ".." in filename:
            return None
        candidate = (SAMPLE_IMAGES_DIR / filename).resolve()
        if candidate.parent != SAMPLE_IMAGES_DIR or not candidate.is_file():
            return None
        inspected = _inspect_image_file(candidate)
        if inspected is None:
            return None
        mime_type, size_bytes = inspected
        canonical_ref = f"sample:{filename}"
        return StoredImage(
            image_ref=canonical_ref,
            mime_type=mime_type,
            size_bytes=size_bytes,
            path=candidate,
            url=f"/api/uploads/{canonical_ref}",
        )

    return None


def load_image_data_url(image_ref: str) -> tuple[StoredImage, str] | None:
    """Đọc ảnh và mã hóa base64 data URL phục vụ model Vision."""
    stored = resolve_image_ref(image_ref)
    if stored is None:
        return None
    b64 = base64.b64encode(stored.path.read_bytes()).decode("ascii")
    return stored, f"data:{stored.mime_type};base64,{b64}"
