import logging
from typing import Annotated

from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from starlette.concurrency import run_in_threadpool

from app.config import settings
from app.schemas import UploadImageResponse
from app.services.upload_store import (
    MAX_UPLOAD_BYTES,
    UploadValidationError,
    resolve_image_ref,
    save_uploaded_image,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/uploads", tags=["uploads"])


@router.post("", response_model=UploadImageResponse)
async def upload_image(file: Annotated[UploadFile, File(...)]) -> UploadImageResponse:
    """Tải lên một ảnh (PNG/JPEG/WebP <= 5MB) và trả về mã image_ref an toàn."""
    try:
        raw = await file.read(MAX_UPLOAD_BYTES + 1)
    finally:
        await file.close()

    try:
        stored = await run_in_threadpool(
            save_uploaded_image, raw, declared_content_type=file.content_type
        )
    except UploadValidationError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    except OSError as exc:
        # Thường do container chạy user không có quyền ghi UPLOAD_DIR, hoặc đĩa đầy.
        logger.error(
            "Cannot store upload in UPLOAD_DIR=%s: %s: %s",
            settings.upload_dir,
            type(exc).__name__,
            exc,
        )
        raise HTTPException(
            status_code=503,
            detail="Máy chủ tạm thời chưa lưu ảnh được, anh/chị vui lòng thử lại sau ít phút ạ.",
        ) from exc

    return UploadImageResponse(
        ok=True,
        image_ref=stored.image_ref,
        mime_type=stored.mime_type,
        size_bytes=stored.size_bytes,
        url=stored.url,
    )


@router.get("/{image_ref}")
async def get_uploaded_image(image_ref: str) -> FileResponse:
    """Trả về ảnh đã tải lên hoặc ảnh mẫu hợp lệ theo image_ref (stream không chặn event loop)."""
    stored = resolve_image_ref(image_ref)
    if stored is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy ảnh đính kèm.")
    return FileResponse(
        path=stored.path,
        media_type=stored.mime_type,
        headers={
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, max-age=3600",
        },
    )
