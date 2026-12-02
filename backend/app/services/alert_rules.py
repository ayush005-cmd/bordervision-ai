"""Alert rule engine (Milestone 8).

Pure and deterministic: no database, no I/O. It turns the *events* the computer-vision layer already produced
(zone ENTER/EXIT, line crossings) into *alert drafts*. An event is something the system observed; an alert is an
event that satisfies an operational rule. Rules are data (`RULES`), so adding one means adding an entry.

Severity is a rule-based label, not a threat assessment. CRITICAL is supported by the model and the API, but no
current rule produces it: nothing the system observes today justifies calling an event critical.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Iterable


class Severity(str, Enum):
    NORMAL = "normal"
    WARNING = "warning"
    CRITICAL = "critical"

    @property
    def rank(self) -> int:
        return SEVERITY_ORDER.index(self)


SEVERITY_ORDER = (Severity.NORMAL, Severity.WARNING, Severity.CRITICAL)
SEVERITIES = tuple(s.value for s in SEVERITY_ORDER)

ZONE_ENTER, ZONE_EXIT, LINE_CROSS = "zone_enter", "zone_exit", "line_cross"
DIRECTION_TEXT = {"a_to_b": "A→B", "b_to_a": "B→A"}


@dataclass(frozen=True)
class SourceEvent:
    """One event of an analysis, normalised from the stored zone/line event dicts."""

    analysis_id: int
    source: str                 # "zone" | "line"
    kind: str                   # zone_enter | zone_exit | line_cross
    source_id: int | None
    source_name: str
    track_id: int
    class_name: str
    frame_index: int
    timestamp_s: float
    direction: str | None = None
    reason: str | None = None
    data: dict[str, Any] = field(default_factory=dict)   # extra evidence (points, ...)

    @property
    def key(self) -> str:
        """Stable identity of the event: the same event always has the same key, so re-processing an analysis can
        never create a second alert for it. The frontend builds the same key (see eventKey in useEvents.js)."""
        return event_key(self.analysis_id, self.kind, self.source_id, self.track_id, self.frame_index, self.direction)


def event_key(analysis_id: int, kind: str, source_id: int | None, track_id: int, frame_index: int,
              direction: str | None = None) -> str:
    if kind == LINE_CROSS:
        return f"{analysis_id}:l:{source_id}:{track_id}:{direction}:{frame_index}"
    return f"{analysis_id}:z:{source_id}:{track_id}:{'enter' if kind == ZONE_ENTER else 'exit'}:{frame_index}"


@dataclass(frozen=True)
class AlertDraft:
    rule_id: str
    alert_type: str
    severity: Severity
    title: str
    description: str


def _who(e: SourceEvent) -> str:
    return f"{e.class_name.capitalize()} #{e.track_id}"


@dataclass(frozen=True)
class AlertRule:
    id: str
    kind: str
    alert_type: str
    severity: Severity
    title: str
    summary: str                                  # what the rule means, shown in Settings
    describe: Callable[[SourceEvent], str]
    applies: Callable[[SourceEvent], bool] = lambda e: True

    def draft(self, e: SourceEvent) -> AlertDraft:
        return AlertDraft(self.id, self.alert_type, self.severity, self.title, self.describe(e)[:300])


RULES: tuple[AlertRule, ...] = (
    AlertRule(
        id="restricted_zone_entry", kind=ZONE_ENTER, alert_type="restricted_zone_entry", severity=Severity.WARNING,
        title="Restricted Zone Entry",
        summary="A tracked object was confirmed inside a zone the operator marked as restricted. Flagged for review; "
                "this is not a determination of intent or threat.",
        describe=lambda e: f"{_who(e)} entered {e.source_name}",
    ),
    AlertRule(
        id="zone_exit", kind=ZONE_EXIT, alert_type="zone_exit", severity=Severity.NORMAL, title="Zone Exit",
        summary="A tracked object left a monitored zone (or its track ended while inside). Informational.",
        describe=lambda e: f"{_who(e)} left {e.source_name}" + (" (track ended)" if e.reason == "track_ended" else ""),
    ),
    AlertRule(
        id="line_crossing", kind=LINE_CROSS, alert_type="line_crossing", severity=Severity.NORMAL, title="Line Crossing",
        summary="A tracked object crossed a virtual line. Informational; direction is A→B or B→A.",
        describe=lambda e: f"{_who(e)} crossed {e.source_name} {DIRECTION_TEXT.get(e.direction or '', '')}".rstrip(),
    ),
)


def evaluate(event: SourceEvent, min_severity: Severity = Severity.NORMAL) -> AlertDraft | None:
    """First matching rule wins. Returns None when no rule applies or the severity is below `min_severity`."""
    for rule in RULES:
        if rule.kind == event.kind and rule.applies(event):
            return rule.draft(event) if rule.severity.rank >= min_severity.rank else None
    return None


def rules_overview() -> list[dict[str, str]]:
    return [{"id": r.id, "event": r.kind, "alert_type": r.alert_type, "severity": r.severity.value,
             "title": r.title, "summary": r.summary} for r in RULES]


def events_from_analysis(analysis) -> list[SourceEvent]:
    """Normalise the stored zone/line events of an Analysis row, in video order."""
    out: list[SourceEvent] = []
    for e in analysis.zone_events or []:
        try:
            out.append(SourceEvent(
                analysis_id=analysis.id, source="zone", kind=ZONE_ENTER if e["type"] == "enter" else ZONE_EXIT,
                source_id=e.get("zone_id"), source_name=e.get("zone_name", ""), track_id=int(e["track_id"]),
                class_name=str(e.get("class_name", "object")), frame_index=int(e["frame_index"]),
                timestamp_s=float(e.get("timestamp_s", 0.0)), reason=e.get("reason"),
                data={k: e[k] for k in ("point", "since_frame_index") if k in e}))
        except (KeyError, TypeError, ValueError):
            continue   # a malformed stored event is skipped, never fatal
    for e in analysis.line_events or []:
        try:
            out.append(SourceEvent(
                analysis_id=analysis.id, source="line", kind=LINE_CROSS, source_id=e.get("line_id"),
                source_name=e.get("line_name", ""), track_id=int(e["track_id"]),
                class_name=str(e.get("class_name", "object")), frame_index=int(e["frame_index"]),
                timestamp_s=float(e.get("timestamp_s", 0.0)), direction=e.get("direction"),
                data={k: e[k] for k in ("point", "crossing_point", "from_point", "from_frame_index") if k in e}))
        except (KeyError, TypeError, ValueError):
            continue
    out.sort(key=lambda s: (s.frame_index, s.kind, s.track_id))
    return out


def severities_at_least(min_severity: Severity) -> Iterable[str]:
    return [s.value for s in SEVERITY_ORDER if s.rank >= min_severity.rank]
