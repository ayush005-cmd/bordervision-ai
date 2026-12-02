from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.api.deps import audit
from app.core.config import Settings, get_settings
from app.database.session import get_db
from app.schemas.line import LineCreate, LineOut, LineUpdate
from app.services import line_service

router = APIRouter(tags=["lines"])


@router.get("/videos/{video_id}/lines", response_model=list[LineOut])
def list_lines(video_id: int, db: Session = Depends(get_db)):
    return line_service.list_lines(db, video_id)


@router.post("/videos/{video_id}/lines", response_model=LineOut, status_code=201)
def create_line(video_id: int, body: LineCreate, request: Request, db: Session = Depends(get_db),
                settings: Settings = Depends(get_settings)):
    line = line_service.create_line(db, video_id, body, settings)
    audit(request, db, "line.create", target_type="line", target_id=line.id, detail={"video_id": video_id, "name": line.name})
    return line


@router.get("/lines/{line_id}", response_model=LineOut)
def get_line(line_id: int, db: Session = Depends(get_db)):
    return line_service.get_line(db, line_id)


@router.put("/lines/{line_id}", response_model=LineOut)
def update_line(line_id: int, body: LineUpdate, request: Request, db: Session = Depends(get_db)):
    """Partial update: only the fields present in the body change."""
    line = line_service.update_line(db, line_id, body)
    audit(request, db, "line.update", target_type="line", target_id=line_id, detail={"fields": sorted(body.model_dump(exclude_unset=True))})
    return line


@router.delete("/lines/{line_id}", status_code=204)
def delete_line(line_id: int, request: Request, db: Session = Depends(get_db)):
    line_service.delete_line(db, line_id)
    audit(request, db, "line.delete", target_type="line", target_id=line_id)
