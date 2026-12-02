from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.api.deps import audit
from app.core.config import Settings, get_settings
from app.database.session import get_db
from app.schemas.zone import ZoneCreate, ZoneOut, ZoneUpdate
from app.services import zone_service

router = APIRouter(tags=["zones"])


@router.get("/videos/{video_id}/zones", response_model=list[ZoneOut])
def list_zones(video_id: int, db: Session = Depends(get_db)):
    return zone_service.list_zones(db, video_id)


@router.post("/videos/{video_id}/zones", response_model=ZoneOut, status_code=201)
def create_zone(video_id: int, body: ZoneCreate, request: Request, db: Session = Depends(get_db),
                settings: Settings = Depends(get_settings)):
    zone = zone_service.create_zone(db, video_id, body, settings)
    audit(request, db, "zone.create", target_type="zone", target_id=zone.id, detail={"video_id": video_id, "name": zone.name})
    return zone


@router.get("/zones/{zone_id}", response_model=ZoneOut)
def get_zone(zone_id: int, db: Session = Depends(get_db)):
    return zone_service.get_zone(db, zone_id)


@router.put("/zones/{zone_id}", response_model=ZoneOut)
def update_zone(zone_id: int, body: ZoneUpdate, request: Request, db: Session = Depends(get_db)):
    """Partial update: only the fields present in the body change."""
    zone = zone_service.update_zone(db, zone_id, body)
    audit(request, db, "zone.update", target_type="zone", target_id=zone_id, detail={"fields": sorted(body.model_dump(exclude_unset=True))})
    return zone


@router.delete("/zones/{zone_id}", status_code=204)
def delete_zone(zone_id: int, request: Request, db: Session = Depends(get_db)):
    zone_service.delete_zone(db, zone_id)
    audit(request, db, "zone.delete", target_type="zone", target_id=zone_id)
