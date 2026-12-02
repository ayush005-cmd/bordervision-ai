"""Helpers used by the analysis API: building a validated DetectorConfig from
a request, and resolving analysis output files safely."""
from __future__ import annotations

from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models.analysis import Analysis
from app.schemas.analysis import AnalysisStartRequest
from app.services.errors import ServiceError
from cv.detector import ConfigError, DetectorConfig
from cv.tracker import TrackerConfig, TrackerError


def build_detector_config(req: AnalysisStartRequest, settings: Settings) -> tuple[DetectorConfig, int]:
    """Merge request overrides onto the server defaults and validate once,
    through DetectorConfig itself, so thresholds are never re-validated by hand."""
    frame_skip = req.frame_skip if req.frame_skip is not None else settings.frame_skip
    try:
        config = DetectorConfig(
            confidence=req.confidence if req.confidence is not None else settings.confidence_threshold,
            iou=req.iou if req.iou is not None else settings.iou_threshold,
            imgsz=req.imgsz if req.imgsz is not None else settings.inference_size,
            device=req.device if req.device is not None else settings.device,
            allowed_classes=settings.allowed_class_list,
        )
        if not (1 <= frame_skip <= 120):
            raise ConfigError("frame_skip must be between 1 and 120.")
    except ConfigError as exc:
        raise ServiceError(str(exc), 422) from exc
    return config, frame_skip


def build_tracker_config(req: AnalysisStartRequest, settings: Settings) -> TrackerConfig | None:
    """None means tracking is off for this analysis. Settings were validated at startup."""
    enabled = req.tracking if req.tracking is not None else settings.tracking_enabled
    if not enabled:
        return None
    try:
        return settings.tracker_config
    except TrackerError as exc:
        raise ServiceError(str(exc), 500) from exc


def list_all_analyses(db: Session, limit: int = 200) -> list[Analysis]:
    """Analyses of every video, newest first (read-only; feeds the dashboard, events and analytics views). Live camera
    sessions (Milestone 10) are not listed here: they belong to the camera views."""
    return list(db.scalars(select(Analysis).where(Analysis.camera_id.is_(None)).order_by(Analysis.id.desc()).limit(limit)))


def get_analysis(db: Session, analysis_id: int) -> Analysis:
    analysis = db.get(Analysis, analysis_id)
    if analysis is None:
        raise ServiceError("Analysis not found.", 404)
    return analysis


def list_analyses_for_video(db: Session, video_id: int) -> list[Analysis]:
    stmt = select(Analysis).where(Analysis.video_id == video_id).order_by(Analysis.created_at.desc(), Analysis.id.desc())
    return list(db.scalars(stmt))


def _resolve_in(root: Path, name: str) -> Path:
    path = (root / name).resolve()
    if root not in path.parents:
        raise ServiceError("Invalid stored file path.", 400)
    return path


def analysis_output_path(analysis: Analysis, settings: Settings) -> Path:
    if not analysis.has_output:
        raise ServiceError("This analysis has no annotated video (it may have failed or found no frames).", 404)
    path = _resolve_in(settings.analysis_path.resolve(), analysis.output_name)
    if not path.is_file():
        raise ServiceError("The annotated video is missing from storage.", 404)
    return path


def analysis_results_path(analysis: Analysis, settings: Settings) -> Path:
    if not analysis.has_results:
        raise ServiceError("This analysis has no results file.", 404)
    path = _resolve_in(settings.analysis_path.resolve(), analysis.results_name)
    if not path.is_file():
        raise ServiceError("The results file is missing from storage.", 404)
    return path
