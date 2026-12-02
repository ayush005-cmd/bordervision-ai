from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.api.deps import audit
from app.core.config import Settings, get_settings
from app.database.session import get_db
from app.schemas.analysis import AnalysisOut, AnalysisStartRequest
from app.services import analysis_service, video_service
from app.services.analysis_manager import AnalysisManager

router = APIRouter(tags=["analysis"])


def get_analysis_manager(request: Request) -> AnalysisManager:
    """Looked up on the running app so tests can override it with a fake backend."""
    return request.app.state.analysis_manager


@router.post("/videos/{video_id}/analyses", response_model=AnalysisOut, status_code=201)
def start_analysis(
    video_id: int,
    request: Request,
    body: AnalysisStartRequest = AnalysisStartRequest(),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    manager: AnalysisManager = Depends(get_analysis_manager),
):
    video = video_service.get_video(db, video_id)
    config, frame_skip = analysis_service.build_detector_config(body, settings)
    tracker_config = analysis_service.build_tracker_config(body, settings)
    analysis = manager.start(db, video, config, frame_skip, tracker_config)
    audit(request, db, "analysis.start", target_type="analysis", target_id=analysis.id, detail={"video_id": video_id})
    return analysis


@router.get("/videos/{video_id}/analyses", response_model=list[AnalysisOut])
def list_video_analyses(video_id: int, db: Session = Depends(get_db)):
    video_service.get_video(db, video_id)  # 404s if the video does not exist
    return analysis_service.list_analyses_for_video(db, video_id)


@router.get("/analyses", response_model=list[AnalysisOut])
def list_analyses(limit: int = Query(200, ge=1, le=500), db: Session = Depends(get_db)):
    """Analyses of all videos, newest first."""
    return analysis_service.list_all_analyses(db, limit)


@router.get("/analyses/{analysis_id}", response_model=AnalysisOut)
def get_analysis(analysis_id: int, db: Session = Depends(get_db)):
    return analysis_service.get_analysis(db, analysis_id)


@router.post("/analyses/{analysis_id}/stop", response_model=AnalysisOut)
def stop_analysis(
    analysis_id: int,
    request: Request,
    db: Session = Depends(get_db),
    manager: AnalysisManager = Depends(get_analysis_manager),
):
    analysis = manager.stop(db, analysis_id)
    audit(request, db, "analysis.stop", target_type="analysis", target_id=analysis_id)
    return analysis


@router.get("/analyses/{analysis_id}/zone-events")
def list_zone_events(analysis_id: int, db: Session = Depends(get_db)):
    """ENTER/EXIT events of an analysis, oldest first. `stored` can be smaller than `total`
    when an analysis produced more events than the database keeps; the results file has all."""
    analysis = analysis_service.get_analysis(db, analysis_id)
    return {
        "analysis_id": analysis.id, "zone_monitoring": analysis.zone_monitoring,
        "total": analysis.zone_event_count, "stored": len(analysis.zone_events),
        "events": analysis.zone_events,
    }


@router.get("/analyses/{analysis_id}/line-events")
def list_line_events(analysis_id: int, db: Session = Depends(get_db)):
    """Line-crossing events of an analysis, oldest first. `stored` can be smaller than `total` when an
    analysis produced more events than the database keeps; the results file has all of them."""
    analysis = analysis_service.get_analysis(db, analysis_id)
    return {
        "analysis_id": analysis.id, "line_monitoring": analysis.line_monitoring,
        "total": analysis.line_event_count, "stored": len(analysis.line_events),
        "events": analysis.line_events,
    }


@router.get("/analyses/{analysis_id}/output")
def stream_analysis_output(
    analysis_id: int,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    analysis = analysis_service.get_analysis(db, analysis_id)
    path = analysis_service.analysis_output_path(analysis, settings)
    return FileResponse(path, media_type="video/mp4")


@router.get("/analyses/{analysis_id}/results")
def stream_analysis_results(
    analysis_id: int,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    """Raw per-frame detections as newline-delimited JSON (one object per analysed frame)."""
    analysis = analysis_service.get_analysis(db, analysis_id)
    path = analysis_service.analysis_results_path(analysis, settings)
    return FileResponse(path, media_type="application/x-ndjson")
