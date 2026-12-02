from fastapi import APIRouter, Depends, File, Query, Request, UploadFile
from fastapi.responses import FileResponse, Response
from sqlalchemy.orm import Session

from app.api.deps import audit
from app.core.config import Settings, get_settings
from app.database.session import get_db
from app.schemas.video import UploadLimits, VideoOut
from app.services import video_service

router = APIRouter(prefix="/videos", tags=["videos"])


# NOTE: fixed paths (/limits) are declared before /{video_id} so they are not
# captured by the path parameter.
@router.get("/limits", response_model=UploadLimits)
def upload_limits(settings: Settings = Depends(get_settings)):
    return UploadLimits(
        allowed_extensions=sorted(video_service.ALLOWED_EXTENSIONS),
        max_upload_size_bytes=settings.max_upload_size_bytes,
    )


@router.post("", response_model=VideoOut, status_code=201)
def upload_video(
    request: Request,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    video = video_service.save_upload(db, file.file, file.filename, settings)
    audit(request, db, "video.upload", target_type="video", target_id=video.id, detail={"name": video.original_name, "size_bytes": video.size_bytes})
    return video


@router.get("", response_model=list[VideoOut])
def list_videos(db: Session = Depends(get_db)):
    return video_service.list_videos(db)


@router.get("/{video_id}", response_model=VideoOut)
def get_video(video_id: int, db: Session = Depends(get_db)):
    return video_service.get_video(db, video_id)


@router.get("/{video_id}/stream")
def stream_video(
    video_id: int,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    """Serve the file for the <video> player. FileResponse handles HTTP Range
    requests, which browsers need for seeking."""
    video = video_service.get_video(db, video_id)
    path = video_service.video_file_path(video, settings)
    media_type = video_service.ALLOWED_EXTENSIONS.get(path.suffix.lower(), "application/octet-stream")
    return FileResponse(path, media_type=media_type)


@router.get("/{video_id}/frame")
def video_frame(
    video_id: int,
    index: int = Query(0, ge=0, le=10_000_000),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    """One decoded frame as a JPEG. Works for any codec OpenCV can read, so zones can be
    drawn even on files the browser cannot play."""
    video = video_service.get_video(db, video_id)
    return Response(video_service.video_frame_jpeg(video, settings, index), media_type="image/jpeg",
                    headers={"Cache-Control": "private, max-age=300"})


@router.delete("/{video_id}", status_code=204)
def delete_video(
    video_id: int,
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    video_service.delete_video(db, video_id, settings)
    audit(request, db, "video.delete", target_type="video", target_id=video_id)
