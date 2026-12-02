"""Importing this package registers every ORM model with SQLAlchemy's metadata."""
from app.models.alert import Alert, AlertHistory, Incident, IncidentNote  # noqa: F401
from app.models.analysis import Analysis  # noqa: F401
from app.models.camera import Camera, CameraLink  # noqa: F401
from app.models.event import Event  # noqa: F401
from app.models.line import Line  # noqa: F401
from app.models.video import Video  # noqa: F401
from app.models.zone import Zone  # noqa: F401
from app.models.user import AuditLog, AuthSession, User  # noqa: F401
