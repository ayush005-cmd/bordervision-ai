"""Deterministic insights and limitations for an analytics result (Milestone 9).

Every insight is produced by a rule that checks the numbers first and states only what they show. There is no
generated narrative, no prediction and no threat language. An insight carries the metric it is based on."""
from __future__ import annotations

from typing import Any


def _fmt(n: float) -> str:
    return f"{n:,.1f}".rstrip("0").rstrip(".") if isinstance(n, float) else f"{n:,}"


def build_insights(r: dict[str, Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []

    def add(key: str, text: str, **basis: Any) -> None:
        out.append({"id": key, "text": text, "basis": basis})

    det, kp = r["detections"], r["kpis"]
    if det["by_class"]:
        top = det["by_class"][0]
        tied = len(det["by_class"]) > 1 and det["by_class"][1]["count"] == top["count"]
        if not tied:
            add("top_class", f"{top['name'].capitalize()} was the most frequently detected class: {_fmt(top['count'])} of {_fmt(det['total'] if not r['scope']['filters'].get('class_name') else top['count'])} detections"
                             + (f" ({top['percent']}%)." if top["percent"] is not None and len(det["by_class"]) > 1 else "."), class_name=top["name"], count=top["count"])
    zones = [z for z in r["zones"]["rows"] if z["entries"] > 0]
    if len(zones) >= 2 and zones[0]["entries"] > zones[1]["entries"]:
        add("top_zone_entries", f"{zones[0]['name']} recorded the highest number of zone entries ({zones[0]['entries']}).", zone=zones[0]["name"], entries=zones[0]["entries"])
    elif len(zones) == 1:
        add("zone_entries", f"{zones[0]['name']} recorded {zones[0]['entries']} zone entr{'y' if zones[0]['entries'] == 1 else 'ies'} and {zones[0]['exits']} exit{'' if zones[0]['exits'] == 1 else 's'}.",
            zone=zones[0]["name"], entries=zones[0]["entries"], exits=zones[0]["exits"])
    peaks = [z for z in r["zones"]["rows"] if z["peak_occupancy"]]
    if peaks:
        p = max(peaks, key=lambda z: z["peak_occupancy"])
        if sum(1 for z in peaks if z["peak_occupancy"] == p["peak_occupancy"]) == 1:
            add("peak_occupancy", f"Peak occupancy was {p['peak_occupancy']} object{'' if p['peak_occupancy'] == 1 else 's'} at the same time in {p['name']}.", zone=p["name"], peak=p["peak_occupancy"])
    ln = r["lines"]
    if ln["total"] > 0:
        a_pct, b_pct = ln["a_to_b_percent"], round(100 - ln["a_to_b_percent"], 1)
        lead, share, d = ("A→B", a_pct, "A→B") if ln["a_to_b"] >= ln["b_to_a"] else ("B→A", b_pct, "B→A")
        if ln["a_to_b"] != ln["b_to_a"]:
            add("direction_share", f"{lead} crossings represented {share}% of all {ln['total']} line crossings.", a_to_b=ln["a_to_b"], b_to_a=ln["b_to_a"])
        else:
            add("direction_even", f"Line crossings were evenly split between directions ({ln['a_to_b']} each).", a_to_b=ln["a_to_b"], b_to_a=ln["b_to_a"])
        rows = [x for x in ln["rows"] if x["total"] > 0]
        if len(rows) >= 2 and rows[0]["total"] > rows[1]["total"]:
            add("top_line", f"{rows[0]['name']} was the most active line with {rows[0]['total']} crossings.", line=rows[0]["name"], total=rows[0]["total"])
    al = r["alerts"]
    if al["total"] > 0:
        w, c = al["by_severity"]["warning"], al["by_severity"]["critical"]
        if w:
            add("warning_alerts", f"Warning alerts accounted for {w} of {al['total']} generated alerts.", warning=w, total=al["total"])
        if c:
            add("critical_alerts", f"{c} alert{'s were' if c != 1 else ' was'} rated critical.", critical=c)
        unresolved = al["by_status"]["new"] + al["by_status"]["acknowledged"]
        add("alert_status", f"{al['by_status']['resolved']} of {al['total']} alerts are resolved; {unresolved} still need attention.", resolved=al["by_status"]["resolved"], total=al["total"])
        t = al["response"]["time_to_resolve"]
        if t["count"] and t["median_s"] is not None:
            add("resolve_time", f"Median time from alert generation to resolution was {_fmt(t['median_s'])} s across {t['count']} resolved alert{'s' if t['count'] != 1 else ''} (wall-clock).", median_s=t["median_s"])
    inc = r["incidents"]
    if inc["total"] > 0:
        add("incidents", f"{inc['total']} incident{'s' if inc['total'] != 1 else ''} recorded; {inc['by_status']['open'] + inc['by_status']['acknowledged']} not yet resolved.", total=inc["total"])
    tl = r.get("timeline")
    if tl:
        busy = max(tl["buckets"], key=lambda b: b["events"])
        if busy["events"] > 0 and sum(1 for b in tl["buckets"] if b["events"] == busy["events"]) == 1:
            add("busiest_period", f"The busiest period was {busy['label']} of video time with {busy['events']} zone/line events.", start_s=busy["start_s"], events=busy["events"])
    trk = r["tracking"]
    if trk["longest_track"]:
        lt = trk["longest_track"]
        add("longest_track", f"The longest track ({lt['class_name']} #{lt['track_id']}) was visible for {_fmt(lt['duration_s'])} s of video time.", track_id=lt["track_id"], duration_s=lt["duration_s"])
    perf = r["performance"]
    if perf["weighted_fps"] is not None:
        n = r["scope"]["count"]
        add("fps", f"{'Analysis' if n == 1 else f'{n} analyses'} processed at {'an average of ' if n > 1 else ''}{_fmt(perf['weighted_fps'])} FPS.", fps=perf["weighted_fps"])
    return out


def limitations(r: dict[str, Any], scope: list) -> list[str]:
    out = ["All figures are descriptive statistics of stored analysis results; they are not threat predictions or behaviour assessments.",
           "Timelines use video time (seconds into the video). Individual events have no wall-clock timestamp, so no hourly/daily trend is shown.",
           "Analyses are run on uploaded files; there is no live CCTV/RTSP alerting.",
           "Detections are per-frame and counted once per frame; unique tracks come from ByteTrack and can fragment under occlusion or missed detections, so they may overstate real counts.",
           "Zone entries/exits and line crossings depend on track continuity and the debounce/margin settings in force when the analysis ran."]
    if any((a.zone_event_count or 0) > len(a.zone_events or []) or (a.line_event_count or 0) > len(a.line_events or []) for a in scope):
        out.append("Some analyses produced more events than the database stores; totals are exact, but per-class splits, timelines and alerts use the stored events only.")
    if any(not a.tracking_enabled for a in scope):
        out.append("Tracking was disabled in at least one analysis, so it has no unique-track, zone or line data.")
    if any(a.frame_skip and a.frame_skip > 1 for a in scope):
        out.append("At least one analysis used frame skipping, so counts and debounce windows cover fewer frames than the video contains.")
    out.append("The source videos may be sample/test footage; figures describe that footage only and do not generalise to other scenes.")
    return out
