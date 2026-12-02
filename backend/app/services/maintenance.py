"""Storage upkeep (Milestone 11): bounded evidence cache and clean-up of files a crash can leave behind."""
from __future__ import annotations

import logging
import re
import time
from pathlib import Path
from typing import Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.logging import log_event
from app.models.alert import Alert

logger = logging.getLogger(__name__)
_SNAP = re.compile(r"^alert-(\d+)-(\d+)\.jpg$")


def snapshot_dir(settings: Settings) -> Path:
    return settings.event_path / "snapshots"


def prune_snapshots(settings: Settings, max_bytes: int | None = None) -> dict:
    """Keep the evidence-frame folder under the configured size by deleting the oldest files first (down to 90% of the limit,
    so it does not re-run on every save). Recorded-video snapshots are re-rendered on demand; a pruned *live* snapshot cannot
    be, and its alert then reports that no evidence frame is stored."""
    limit = max_bytes if max_bytes is not None else settings.live_snapshot_cache_max_mb * 1048576
    folder = snapshot_dir(settings)
    if not folder.is_dir():
        return {"deleted": 0, "freed_bytes": 0, "remaining_bytes": 0}
    files = []
    for f in folder.iterdir():
        try:
            if f.is_file():
                st = f.stat()
                files.append((st.st_mtime, st.st_size, f))
        except OSError:
            continue
    total = sum(sz for _, sz, _ in files)
    deleted = freed = 0
    if total > limit:
        target = int(limit * 0.9)
        for _, size, f in sorted(files):
            if total <= target:
                break
            try:
                f.unlink()
                total, freed, deleted = total - size, freed + size, deleted + 1
            except OSError:
                continue
        log_event(logger, logging.WARNING, "snapshot_cache_pruned", deleted=deleted, freed_mb=round(freed / 1048576, 1), limit_mb=round(limit / 1048576))
    return {"deleted": deleted, "freed_bytes": freed, "remaining_bytes": total}


def sweep_orphans(settings: Settings, session_factory: Callable[[], Session], *, min_age_s: float = 600.0) -> dict:
    """At start-up: remove `.part` files older than `min_age_s` (an interrupted upload or snapshot write) and evidence
    snapshots whose alert no longer exists. Never touches anything that is referenced."""
    now = time.time()
    removed_partial = removed_orphans = 0
    for folder in (settings.upload_path, settings.event_path, snapshot_dir(settings)):
        if not folder.is_dir():
            continue
        for f in folder.iterdir():
            try:
                if f.is_file() and (f.suffix == ".part" or ".part." in f.name):
                    if now - f.stat().st_mtime > min_age_s:
                        f.unlink()
                        removed_partial += 1
            except OSError:
                continue
    folder = snapshot_dir(settings)
    if folder.is_dir():
        with session_factory() as db:
            existing = {(i, a) for i, a in db.execute(select(Alert.id, Alert.analysis_id))}
        for f in folder.iterdir():
            m = _SNAP.match(f.name)
            if m and (int(m.group(1)), int(m.group(2))) not in existing:
                try:
                    f.unlink()
                    removed_orphans += 1
                except OSError:
                    continue
    if removed_partial or removed_orphans:
        log_event(logger, logging.INFO, "storage_swept", partial_files=removed_partial, orphan_snapshots=removed_orphans)
    return {"partial_files": removed_partial, "orphan_snapshots": removed_orphans}
