"""Alerts and incidents (Milestone 8).

An *event* is stored on its Analysis (zone_events / line_events, plus the full results file). An *alert* is an event
that satisfied a rule; it references the event by a stable `event_key` and keeps only what an operator needs.
An *incident* groups alerts of one analysis that need attention together."""
from datetime import datetime

from sqlalchemy import JSON, DateTime, Float, ForeignKey, Index, Integer, String, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.session import Base
from app.models.camera import utcnow

ALERT_STATUSES = ("new", "acknowledged", "resolved")
INCIDENT_STATUSES = ("open", "acknowledged", "resolved")


class Alert(Base):
    __tablename__ = "alerts"
    __table_args__ = (
        UniqueConstraint("analysis_id", "event_key", name="uq_alert_event"),     # one alert per source event
        Index("ix_alerts_status_severity", "status", "severity"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    analysis_id: Mapped[int] = mapped_column(ForeignKey("analyses.id", ondelete="CASCADE"), index=True)
    event_key: Mapped[str] = mapped_column(String(120))
    source_type: Mapped[str] = mapped_column(String(10))            # zone | line
    kind: Mapped[str] = mapped_column(String(20))                   # zone_enter | zone_exit | line_cross
    rule_id: Mapped[str] = mapped_column(String(40))
    alert_type: Mapped[str] = mapped_column(String(40))
    severity: Mapped[str] = mapped_column(String(10))               # normal | warning | critical
    title: Mapped[str] = mapped_column(String(120))
    description: Mapped[str] = mapped_column(String(300))
    status: Mapped[str] = mapped_column(String(12), default="new")  # new | acknowledged | resolved

    # reference to the zone/line (no FK: the zone may be edited/deleted later; the name is a snapshot)
    source_ref_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    source_name: Mapped[str] = mapped_column(String(100), default="")
    track_id: Mapped[int] = mapped_column(Integer)
    class_name: Mapped[str] = mapped_column(String(30))
    direction: Mapped[str | None] = mapped_column(String(8), nullable=True)
    frame_index: Mapped[int] = mapped_column(Integer)
    timestamp_s: Mapped[float] = mapped_column(Float)               # video time of the event
    event_data: Mapped[dict] = mapped_column(JSON, default=dict, server_default=text("'{}'"))   # points etc.

    incident_id: Mapped[int | None] = mapped_column(ForeignKey("incidents.id", ondelete="SET NULL"), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    analysis: Mapped["Analysis"] = relationship(back_populates="alerts")  # noqa: F821
    incident: Mapped["Incident | None"] = relationship(back_populates="alerts")
    history: Mapped[list["AlertHistory"]] = relationship(
        back_populates="alert", cascade="all, delete-orphan", order_by="AlertHistory.id")


class AlertHistory(Base):
    """Every status change of an alert (including its creation), so the audit trail is persistent."""

    __tablename__ = "alert_history"

    id: Mapped[int] = mapped_column(primary_key=True)
    alert_id: Mapped[int] = mapped_column(ForeignKey("alerts.id", ondelete="CASCADE"), index=True)
    from_status: Mapped[str | None] = mapped_column(String(12), nullable=True)
    to_status: Mapped[str] = mapped_column(String(12))
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    note: Mapped[str | None] = mapped_column(String(300), nullable=True)

    alert: Mapped[Alert] = relationship(back_populates="history")


class Incident(Base):
    __tablename__ = "incidents"

    id: Mapped[int] = mapped_column(primary_key=True)
    analysis_id: Mapped[int] = mapped_column(ForeignKey("analyses.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(160))
    severity: Mapped[str] = mapped_column(String(10), default="normal")     # highest severity among its alerts
    status: Mapped[str] = mapped_column(String(12), default="open")        # open | acknowledged | resolved
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    analysis: Mapped["Analysis"] = relationship(back_populates="incidents")  # noqa: F821
    alerts: Mapped[list[Alert]] = relationship(back_populates="incident", order_by="Alert.timestamp_s, Alert.id")
    notes: Mapped[list["IncidentNote"]] = relationship(
        back_populates="incident", cascade="all, delete-orphan", order_by="IncidentNote.id")


class IncidentNote(Base):
    __tablename__ = "incident_notes"

    id: Mapped[int] = mapped_column(primary_key=True)
    incident_id: Mapped[int] = mapped_column(ForeignKey("incidents.id", ondelete="CASCADE"), index=True)
    text: Mapped[str] = mapped_column(String(2000))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    incident: Mapped[Incident] = relationship(back_populates="notes")
