"""Application configuration.

All tunable values come from environment variables (or a .env file), so
nothing is hard-coded. See .env.example in the project root.
"""
from functools import lru_cache
from pathlib import Path

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from cv.tracker import TrackerConfig, TrackerConfigError
from cv.line_monitor import LineError, LineMonitorConfig
from cv.zone_monitor import ZoneError, ZoneMonitorConfig

_TRACK_DEFAULTS = TrackerConfig()  # single source of truth for tracking defaults

# Project root = two levels above backend/app/core/
PROJECT_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "AI Video Analytics Platform"
    app_version: str = "0.1.0"

    # --- Computer vision ---
    model_path: str = "bordervision_eval/runs/yolo11n_correct/weights/best.pt"
    confidence_threshold: float = 0.25
    iou_threshold: float = 0.5
    inference_size: int = 640          # YOLO input size (px); smaller = faster, less accurate
    frame_skip: int = 1                # analyse every Nth frame
    device: str = "cpu"                # auto | cpu | mps | cuda | cuda:N
    allowed_classes: str = "person,car,motorcycle,bus,truck"  # comma-separated COCO names

    # --- Tracking (Milestone 4); defaults come from cv.tracker.TrackerConfig ---
    tracking_enabled: bool = True      # default for new analyses; a request may override it
    track_high_thresh: float = _TRACK_DEFAULTS.track_high_thresh
    track_low_thresh: float = _TRACK_DEFAULTS.track_low_thresh
    new_track_thresh: float = _TRACK_DEFAULTS.new_track_thresh
    track_buffer: int = _TRACK_DEFAULTS.track_buffer   # processed frames a lost track survives
    match_thresh: float = _TRACK_DEFAULTS.match_thresh
    track_fuse_score: bool = _TRACK_DEFAULTS.fuse_score
    track_duplicate_iou: float = _TRACK_DEFAULTS.duplicate_iou
    track_history_length: int = _TRACK_DEFAULTS.history_length
    # --- Zone monitoring (Milestone 5) ---
    zone_enter_frames: int = ZoneMonitorConfig().enter_frames   # consecutive processed frames inside before ENTER
    zone_exit_frames: int = ZoneMonitorConfig().exit_frames     # consecutive processed frames outside before EXIT
    max_zones_per_video: int = 20
    max_stored_zone_events: int = 1000   # events kept in the database row per analysis (all go to the results file)
    # --- Line crossing (Milestone 6) ---
    line_margin_px: float = LineMonitorConfig().margin_px                 # distance from the line that confirms a side
    line_highlight_frames: int = LineMonitorConfig().highlight_frames     # processed frames a crossing stays highlighted
    max_lines_per_video: int = 10
    max_stored_line_events: int = 1000   # events kept in the database row per analysis (all go to the results file)
    # --- Alerts (Milestone 8) ---
    alert_min_severity: str = "normal"   # events below this severity never become alerts (normal | warning | critical)
    max_incident_alerts: int = 200       # alerts one incident may group
    # --- Live cameras (Milestone 10) ---
    max_live_cameras: int = 6               # cameras that may process at the same time
    live_max_fps: float = 8.0               # default per-camera processing cap (frames/s); excess frames are dropped
    live_reconnect_initial_s: float = 1.0   # first wait before a reconnect attempt (doubles each attempt)
    live_reconnect_max_s: float = 15.0
    live_max_reconnect_attempts: int = 30   # consecutive failed attempts before a camera is marked 'error'
    live_stale_after_s: float = 6.0         # no frame for this long = the stream is considered lost
    live_open_timeout_s: float = 6.0        # connection / read timeout handed to the video backend
    live_max_session_alerts: int = 5000     # alerts one live session may create (events beyond are counted, not alerted)
    live_flush_interval_s: float = 1.0      # how often session counters are written to the database
    camera_allowed_schemes: str = "rtsp,rtsps,http,https"
    correlation_default_gap_s: float = 30.0 # default time window for Related Activity between linked cameras
    # --- Hardening (Milestone 11) ---
    live_stall_after_s: float = 45.0         # a camera whose frames arrive but are not processed for this long is restarted
    live_watchdog_interval_s: float = 5.0    # how often running cameras are health-checked
    live_watchdog_max_restarts: int = 3      # automatic restarts of one camera inside the window before it is marked 'error'
    live_watchdog_window_s: float = 600.0
    live_inference_timeout_s: float = 30.0   # longest a camera waits for the shared model before treating it as a processing error
    live_snapshot_cache_max_mb: int = 512    # live-alert evidence frames are pruned (oldest first) above this size
    min_free_disk_mb: int = 200              # readiness fails below this much free space on the data volume
    max_json_body_kb: int = 1024             # larger non-upload request bodies are rejected with 413 (uploads have their own limit)
    slow_request_ms: float = 2000.0          # requests slower than this are logged at WARNING
    sqlite_busy_timeout_ms: int = 15000      # how long a writer waits for a locked SQLite database before failing
    shutdown_timeout_s: float = 20.0         # time allowed for workers to finish on shutdown
    log_format: str = "text"           # text | json
    # --- Authentication, RBAC and audit (Milestone 12) ---
    secret_key: str | None = None            # encrypts camera credentials at rest; if unset a random key is kept in data/.secret_key
    session_ttl_hours: float = 12.0          # absolute lifetime of a login session
    session_idle_minutes: float = 120.0      # a session unused for this long ends
    cookie_secure: bool = False              # set true behind HTTPS so the session cookie is never sent over plain HTTP
    allow_public_registration: bool = True   # public sign-up only ever creates a read-only DEMO_VIEWER
    password_min_length: int = 10
    login_max_failures: int = 5              # failed logins of one account (from one address) before it is locked for a while
    login_lockout_minutes: float = 15.0
    auth_cache_ttl_s: float = 5.0            # how long a verified session is trusted without asking the database (0 = always ask)
    bootstrap_admin_username: str | None = None   # creates the first ADMIN at start-up, only while no user exists
    bootstrap_admin_password: str | None = None

    # --- Storage ---
    database_url: str = "sqlite:///./data/analytics.db"
    upload_directory: str = "data/videos"
    event_directory: str = "data/events"
    analysis_directory: str = "data/analyses"   # annotated videos + per-frame results
    max_upload_size_mb: int = 500

    # --- API ---
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    @field_validator("confidence_threshold", "iou_threshold")
    @classmethod
    def _unit_interval(cls, v: float) -> float:
        if not 0.0 <= v <= 1.0:
            raise ValueError("threshold must be between 0 and 1")
        return v

    @field_validator("max_upload_size_mb")
    @classmethod
    def _positive(cls, v: int) -> int:
        if v <= 0:
            raise ValueError("max_upload_size_mb must be positive")
        return v

    @field_validator("inference_size")
    @classmethod
    def _imgsz(cls, v: int) -> int:
        if not 32 <= v <= 4096:
            raise ValueError("inference_size must be between 32 and 4096")
        return v

    @field_validator("frame_skip")
    @classmethod
    def _skip(cls, v: int) -> int:
        if not 1 <= v <= 120:
            raise ValueError("frame_skip must be between 1 and 120")
        return v

    @field_validator("max_zones_per_video", "max_stored_zone_events", "max_lines_per_video", "max_stored_line_events")
    @classmethod
    def _limits(cls, v: int) -> int:
        if not 1 <= v <= 10000:
            raise ValueError("limit must be between 1 and 10000")
        return v

    @field_validator("alert_min_severity")
    @classmethod
    def _alert_severity(cls, v: str) -> str:
        v = v.strip().lower()
        if v not in ("normal", "warning", "critical"):
            raise ValueError("alert_min_severity must be normal, warning or critical")
        return v

    @field_validator("max_incident_alerts")
    @classmethod
    def _incident_limit(cls, v: int) -> int:
        if not 1 <= v <= 1000:
            raise ValueError("max_incident_alerts must be between 1 and 1000")
        return v

    @field_validator("max_live_cameras")
    @classmethod
    def _live_cams(cls, v: int) -> int:
        if not 1 <= v <= 64:
            raise ValueError("max_live_cameras must be between 1 and 64")
        return v

    @field_validator("live_max_fps")
    @classmethod
    def _live_fps(cls, v: float) -> float:
        if not 0.5 <= v <= 60:
            raise ValueError("live_max_fps must be between 0.5 and 60")
        return v

    @field_validator("live_reconnect_initial_s", "live_reconnect_max_s", "live_stale_after_s", "live_open_timeout_s",
                     "live_flush_interval_s", "correlation_default_gap_s")
    @classmethod
    def _live_seconds(cls, v: float) -> float:
        if not 0.05 <= v <= 3600:
            raise ValueError("live time values must be between 0.05 and 3600 seconds")
        return v

    @field_validator("live_max_reconnect_attempts", "live_max_session_alerts")
    @classmethod
    def _live_counts(cls, v: int) -> int:
        if not 1 <= v <= 1_000_000:
            raise ValueError("live count limits must be between 1 and 1000000")
        return v

    @field_validator("live_stall_after_s", "live_watchdog_interval_s", "live_watchdog_window_s", "live_inference_timeout_s", "shutdown_timeout_s")
    @classmethod
    def _hardening_seconds(cls, v: float) -> float:
        if not 0.05 <= v <= 86400:
            raise ValueError("time values must be between 0.05 and 86400 seconds")
        return v

    @field_validator("live_watchdog_max_restarts", "live_snapshot_cache_max_mb", "min_free_disk_mb", "sqlite_busy_timeout_ms", "max_json_body_kb")
    @classmethod
    def _hardening_counts(cls, v: int) -> int:
        if not 0 <= v <= 10_000_000:
            raise ValueError("value must be between 0 and 10000000")
        return v

    @field_validator("session_ttl_hours", "session_idle_minutes", "login_lockout_minutes")
    @classmethod
    def _auth_durations(cls, v: float) -> float:
        if not 0.01 <= v <= 24 * 365:
            raise ValueError("session and lockout durations must be between 0.01 and 8760")
        return v

    @field_validator("auth_cache_ttl_s")
    @classmethod
    def _auth_cache_ttl(cls, v: float) -> float:
        if not 0 <= v <= 60:
            raise ValueError("auth_cache_ttl_s must be between 0 and 60 seconds")
        return v

    @field_validator("password_min_length")
    @classmethod
    def _pw_len(cls, v: int) -> int:
        if not 8 <= v <= 128:
            raise ValueError("password_min_length must be between 8 and 128")
        return v

    @field_validator("login_max_failures")
    @classmethod
    def _login_failures(cls, v: int) -> int:
        if not 1 <= v <= 100:
            raise ValueError("login_max_failures must be between 1 and 100")
        return v

    @field_validator("secret_key", "bootstrap_admin_username", "bootstrap_admin_password")
    @classmethod
    def _blank_is_unset(cls, v: str | None) -> str | None:
        return v if v and v.strip() else None

    @field_validator("secret_key")
    @classmethod
    def _secret_strength(cls, v: str | None) -> str | None:
        if v is not None and len(v) < 16:
            raise ValueError("secret_key must be at least 16 characters (use: python -c \"import secrets; print(secrets.token_urlsafe(32))\")")
        return v

    @field_validator("slow_request_ms")
    @classmethod
    def _slow_ms(cls, v: float) -> float:
        if not 1 <= v <= 600_000:
            raise ValueError("slow_request_ms must be between 1 and 600000")
        return v

    @field_validator("camera_allowed_schemes")
    @classmethod
    def _schemes(cls, v: str) -> str:
        items = [s.strip().lower() for s in v.split(",") if s.strip()]
        if not items or any(s not in ("rtsp", "rtsps", "http", "https") for s in items):
            raise ValueError("camera_allowed_schemes may only list rtsp, rtsps, http, https")
        return ",".join(items)

    @field_validator("log_format")
    @classmethod
    def _log_format(cls, v: str) -> str:
        v = v.strip().lower()
        if v not in ("text", "json"):
            raise ValueError("log_format must be 'text' or 'json'")
        return v

    @model_validator(mode="after")
    def _check_tracker(self) -> "Settings":
        try:
            self.tracker_config  # validates every tracking value in one place (TrackerConfig)
            self.zone_config
            self.line_config
        except (TrackerConfigError, ZoneError, LineError) as exc:
            raise ValueError(str(exc)) from exc
        return self

    # ---- derived helpers -------------------------------------------------
    @property
    def line_config(self) -> LineMonitorConfig:
        return LineMonitorConfig(margin_px=self.line_margin_px, highlight_frames=self.line_highlight_frames)

    @property
    def zone_config(self) -> ZoneMonitorConfig:
        return ZoneMonitorConfig(enter_frames=self.zone_enter_frames, exit_frames=self.zone_exit_frames)

    @property
    def tracker_config(self) -> TrackerConfig:
        return TrackerConfig(
            track_high_thresh=self.track_high_thresh, track_low_thresh=self.track_low_thresh,
            new_track_thresh=self.new_track_thresh, track_buffer=self.track_buffer,
            match_thresh=self.match_thresh, fuse_score=self.track_fuse_score,
            duplicate_iou=self.track_duplicate_iou, history_length=self.track_history_length,
        )

    @property
    def capture_stall_after_s(self) -> float:
        """A blocked capture is only declared stuck after the longest legitimate wait (back-off plus connect and read timeouts)."""
        return max(self.live_stall_after_s, self.live_reconnect_max_s + 2 * self.live_open_timeout_s + 5.0)

    @property
    def camera_scheme_list(self) -> tuple[str, ...]:
        return tuple(s for s in self.camera_allowed_schemes.split(",") if s)

    @property
    def max_upload_size_bytes(self) -> int:
        return self.max_upload_size_mb * 1024 * 1024

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    def resolve_path(self, value: str) -> Path:
        """Resolve a configured path relative to the project root."""
        p = Path(value)
        return p if p.is_absolute() else (PROJECT_ROOT / p).resolve()

    @property
    def upload_path(self) -> Path:
        return self.resolve_path(self.upload_directory)

    @property
    def event_path(self) -> Path:
        return self.resolve_path(self.event_directory)

    @property
    def analysis_path(self) -> Path:
        return self.resolve_path(self.analysis_directory)

    @property
    def allowed_class_list(self) -> tuple[str, ...]:
        return tuple(c.strip().lower() for c in self.allowed_classes.split(",") if c.strip())

    @property
    def model_file(self) -> Path:
        return self.resolve_path(self.model_path)

    @property
    def sqlalchemy_url(self) -> str:
        """Make relative SQLite paths relative to the project root."""
        prefix = "sqlite:///"
        if self.database_url.startswith(prefix) and not self.database_url.startswith("sqlite:////"):
            rel = self.database_url[len(prefix):]
            return f"{prefix}{(PROJECT_ROOT / rel).resolve()}"
        return self.database_url


@lru_cache
def get_settings() -> Settings:
    return Settings()
