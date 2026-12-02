"""Analytics, comparison, export and report endpoints (Milestone 9). Read-only; computed on demand."""
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse, Response
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.database.session import get_db
from app.services import analytics_service as an
from app.services import report_service as rs

router = APIRouter(tags=["analytics"])


def _filters(analysis_id: int | None = None, video_id: int | None = None, zone_id: int | None = None, line_id: int | None = None,
             class_name: str | None = Query(None, max_length=30), severity: str | None = None, status: str | None = None,
             created_from: datetime | None = None, created_to: datetime | None = None, camera_id: int | None = None) -> an.Filters:
    return an.Filters(analysis_id, video_id, zone_id, line_id, class_name.lower() if class_name else None, severity, status, created_from, created_to, camera_id)


def _attachment(content: bytes | str, media: str, name: str) -> Response:
    return Response(content, media_type=media, headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.get("/analytics")
def analytics(f: an.Filters = Depends(_filters), bucket_s: float | None = None, db: Session = Depends(get_db), settings: Settings = Depends(get_settings)):
    """Everything the Analytics page shows, for the analyses matching the filters. A timeline and track durations
    are included when exactly one analysis is in scope."""
    return an.compute(db, settings, f, bucket_s)


@router.get("/analytics/compare")
def compare(a: int, b: int, db: Session = Depends(get_db), settings: Settings = Depends(get_settings)):
    return rs.compare(db, settings, a, b)


@router.get("/analytics/export")
def export_analytics(format: Literal["json", "csv"] = "json", f: an.Filters = Depends(_filters), bucket_s: float | None = None,
                     db: Session = Depends(get_db), settings: Settings = Depends(get_settings)):
    data = an.compute(db, settings, f, bucket_s)
    if format == "csv":
        return _attachment(rs.to_csv(data, [("BorderVision AI analytics export", ""), ("filters", data["scope"]["filters"]), ("analyses", data["scope"]["analysis_ids"])]), "text/csv; charset=utf-8", "analytics.csv")
    return _attachment(JSONResponse(data).body, "application/json", "analytics.json")


@router.get("/reports/{analysis_id}")
def report(analysis_id: int, format: Literal["json", "csv", "pdf"] = "json", bucket_s: float | None = None, download: bool = False,
           db: Session = Depends(get_db), settings: Settings = Depends(get_settings)):
    rep = rs.build_report(db, settings, analysis_id, bucket_s)
    name = f"analysis-{analysis_id}-report"
    if format == "pdf":
        return _attachment(rs.to_pdf(rep, settings, db), "application/pdf", f"{name}.pdf")
    if format == "csv":
        h = rep["header"]
        return _attachment(rs.to_csv(rep["analytics"], [("BorderVision AI analysis report", ""), ("analysis_id", h["analysis_id"]), ("source_video", h["source_video"]),
                                                       ("generated_at", rep["report"]["generated_at"])]), "text/csv; charset=utf-8", f"{name}.csv")
    if download:
        return _attachment(JSONResponse(rep).body, "application/json", f"{name}.json")
    return rep
