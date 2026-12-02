"""Analysis report, comparison and exports (Milestone 9): JSON, CSV and PDF built from the analytics result.

Everything is derived from `analytics_service.compute`, so the report, the Analytics page and the exports can never
disagree. Evidence images in the PDF are the real snapshots rendered by the M8 evidence service."""
from __future__ import annotations

import csv
import io
from datetime import datetime, timezone
from typing import Any, Iterator

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models.alert import Alert
from app.models.analysis import Analysis
from app.services import analytics_service as an
from app.services.errors import ServiceError

APP_NAME = "BorderVision AI"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ------------------------------------------------------------------ report (structured)
def build_report(db: Session, settings: Settings, analysis_id: int, bucket_s: float | None = None) -> dict[str, Any]:
    analysis = db.get(Analysis, analysis_id)
    if analysis is None:
        raise ServiceError("Analysis not found.", 404)
    if analysis.status not in an.FINISHED:
        raise ServiceError("A report can only be generated for a finished analysis.", 409)
    data = an.compute(db, settings, an.Filters(analysis_id=analysis_id), bucket_s)
    v = analysis.video
    evidence = []
    picks = list(db.scalars(select(Alert).where(Alert.analysis_id == analysis_id).order_by(
        (Alert.severity == "critical").desc(), (Alert.severity == "warning").desc(), Alert.timestamp_s, Alert.id).limit(3)))
    for a in picks:
        evidence.append({"alert_id": a.id, "severity": a.severity, "title": a.title, "description": a.description, "timestamp_s": a.timestamp_s,
                         "frame_index": a.frame_index, "snapshot_url": f"/api/alerts/{a.id}/snapshot"})
    return {
        "report": {"title": f"Analysis Report: {v.original_name if v else 'video'} (analysis #{analysis.id})", "generator": APP_NAME, "generated_at": _now(),
                   "scope": "single analysis"},
        "header": {"analysis_id": analysis.id, "video_id": analysis.video_id, "source_video": v.original_name if v else None,
                   "analysis_created_at": an._iso(analysis.created_at), "analysis_finished_at": an._iso(analysis.finished_at), "status": analysis.status,
                   "video_duration_s": v.duration_s if v else None, "resolution": f"{v.width}x{v.height}" if v else None, "video_fps": v.fps if v else None,
                   "video_frames": v.frame_count if v else None},
        "summary": {"detections": data["kpis"]["detections"], "unique_tracks": data["kpis"]["unique_tracks"], "zone_events": data["kpis"]["zone_events"],
                    "line_crossings": data["kpis"]["line_crossings"], "alerts": data["kpis"]["alerts"], "incidents": data["kpis"]["incidents"],
                    "processing_fps": analysis.fps},
        "configuration": {"model": analysis.model_name, "device": analysis.device, "imgsz": analysis.imgsz, "confidence": analysis.confidence, "iou": analysis.iou,
                          "frame_skip": analysis.frame_skip, "tracking": bool(analysis.tracking_enabled), "tracker": analysis.tracker_name,
                          "tracker_settings": analysis.tracker_settings or {}, "zone_settings": analysis.zone_settings or {}, "line_settings": analysis.line_settings or {},
                          "zones": [{"id": z.get("id"), "name": z.get("name"), "points": z.get("points")} for z in analysis.zones_used or []],
                          "lines": [{"id": z.get("id"), "name": z.get("name"), "points": z.get("points")} for z in analysis.lines_used or []]},
        "analytics": data, "key_findings": data["insights"], "limitations": data["limitations"], "evidence": evidence,
    }


# ------------------------------------------------------------------ flat tables (CSV)
def flatten(data: dict[str, Any]) -> Iterator[tuple[str, str, str, Any]]:
    """(section, name, metric, value) rows covering the analytics result. One canonical flattening for every export."""
    for k, v in data["kpis"].items():
        yield "kpis", "all", k, v
    d = data["detections"]
    yield "detections", "all", "total", d["total"]
    yield "detections", "all", "frames_processed", d["frames_processed"]
    yield "detections", "all", "per_frame_avg", d["per_frame_avg"]
    for r in d["by_class"]:
        yield "detections_by_class", r["name"], "count", r["count"]
        yield "detections_by_class", r["name"], "percent", r["percent"]
    t = data["tracking"]
    yield "tracking", "all", "total_unique", t["total_unique"]
    for k in ("avg_duration_s", "avg_active_per_frame", "max_active"):
        yield "tracking", "all", k, t[k]
    if t["longest_track"]:
        yield "tracking", "all", "longest_track_s", t["longest_track"]["duration_s"]
    for r in t["by_class"]:
        yield "tracks_by_class", r["name"], "count", r["count"]
        yield "tracks_by_class", r["name"], "percent", r["percent"]
    for z in data["zones"]["rows"]:
        for k in ("entries", "exits", "events", "entry_exit_ratio", "peak_occupancy"):
            yield "zones", z["name"], k, z[k]
        for c, v in z["by_class"].items():
            yield "zones_by_class", f"{z['name']}|{c}", "entries", v["entries"]
            yield "zones_by_class", f"{z['name']}|{c}", "exits", v["exits"]
    for ln in data["lines"]["rows"]:
        for k in ("total", "a_to_b", "b_to_a", "a_to_b_percent"):
            yield "lines", ln["name"], k, ln[k]
        for c, v in ln["by_class"].items():
            yield "lines_by_class", f"{ln['name']}|{c}", "a_to_b", v["a_to_b"]
            yield "lines_by_class", f"{ln['name']}|{c}", "b_to_a", v["b_to_a"]
    a = data["alerts"]
    yield "alerts", "all", "total", a["total"]
    for s, n in a["by_status"].items():
        yield "alerts_by_status", s, "count", n
    for s, n in a["by_severity"].items():
        yield "alerts_by_severity", s, "count", n
    for key in ("by_type", "by_zone", "by_line", "by_class"):
        for r in a[key]:
            yield f"alerts_{key}", r["name"], "count", r["count"]
    for k in ("time_to_acknowledge", "time_to_resolve"):
        for m, v in a["response"][k].items():
            yield "alert_response", k, m, v
    i = data["incidents"]
    yield "incidents", "all", "total", i["total"]
    for s, n in i["by_status"].items():
        yield "incidents_by_status", s, "count", n
    for s, n in i["by_severity"].items():
        yield "incidents_by_severity", s, "count", n
    for it in i["items"]:
        yield "incident_items", f"#{it['id']} {it['title']}", "alert_count", it["alert_count"]
    p = data["performance"]
    yield "performance", "all", "weighted_fps", p["weighted_fps"]
    yield "performance", "all", "total_processing_s", p["total_processing_s"]
    for r in p["rows"]:
        for k in ("fps", "elapsed_s", "processed_frames", "total_frames", "video_duration_s", "avg_inference_ms", "avg_tracking_ms"):
            yield "performance_by_analysis", f"#{r['analysis_id']}", k, r[k]
    tl = data.get("timeline")
    if tl:
        for b in tl["buckets"]:
            for k in ("detections", "avg_detections_per_frame", "avg_active_tracks", "new_tracks", "zone_entries", "zone_exits", "line_crossings", "alerts"):
                yield "timeline", f"{b['start_s']}s", k, b[k]


def to_csv(data: dict[str, Any], header_rows: list[tuple[str, Any]] | None = None) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    for k, v in header_rows or []:
        w.writerow(["# " + k, v])
    w.writerow(["section", "name", "metric", "value"])
    for sec, name, metric, value in flatten(data):
        w.writerow([sec, _safe(name), metric, "" if value is None else value])
    return buf.getvalue()


def _safe(text: Any) -> Any:
    """Neutralise spreadsheet formula injection for user-supplied names (zone/line/incident titles)."""
    s = str(text)
    return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") else s


# ------------------------------------------------------------------ comparison
_COUNT = ("detections", "unique_tracks", "zone_events", "line_crossings", "alerts", "incidents")


def compare(db: Session, settings: Settings, a_id: int, b_id: int) -> dict[str, Any]:
    if a_id == b_id:
        raise ServiceError("Choose two different analyses to compare.", 422)
    ana = []
    for i in (a_id, b_id):
        a = db.get(Analysis, i)
        if a is None:
            raise ServiceError(f"Analysis {i} not found.", 404)
        if a.status != "completed":
            raise ServiceError(f"Analysis {i} is {a.status}; only completed analyses can be compared.", 409)
        ana.append(a)
    a, b = ana
    ra, rb = (an.compute(db, settings, an.Filters(analysis_id=i)) for i in (a_id, b_id))

    def side(x: Analysis, r: dict) -> dict[str, Any]:
        v = x.video
        return {"analysis_id": x.id, "video_id": x.video_id, "video_name": v.original_name if v else None, "video_duration_s": v.duration_s if v else None,
                "frames": x.processed_frames, "fps": x.fps, **{k: r["kpis"][k] for k in _COUNT}}
    sa, sb = side(a, ra), side(b, rb)
    notes: list[str] = []
    not_comparable: set[str] = set()
    if a.video_id != b.video_id:
        notes.append("The analyses are of different videos, so differences reflect different footage as well as different results.")
    if (sa["video_duration_s"] or 0) != (sb["video_duration_s"] or 0):
        notes.append("The videos have different durations; raw counts are not normalised for length (see the per-minute rows).")
    cfg_diff = [k for k in ("model_name", "imgsz", "confidence", "iou", "frame_skip") if getattr(a, k) != getattr(b, k)]
    if cfg_diff:
        notes.append("Detection settings differ (" + ", ".join(cfg_diff) + "), so detection counts are not directly comparable.")
        not_comparable.add("detections")
    if a.tracking_enabled != b.tracking_enabled:
        notes.append("Tracking was enabled in only one analysis, so unique tracks, zone events and line crossings are not comparable.")
        not_comparable.update(("unique_tracks", "zone_events", "line_crossings"))
    if (a.zone_monitoring, a.line_monitoring) != (b.zone_monitoring, b.line_monitoring):
        notes.append("Zone/line monitoring was configured differently, so zone events and line crossings are not comparable.")
        not_comparable.update(("zone_events", "line_crossings"))

    def row(key: str, label: str, unit: str | None = None) -> dict[str, Any]:
        va, vb = sa[key], sb[key]
        ok = key not in not_comparable and va is not None and vb is not None
        diff = round(vb - va, 2) if ok else None
        return {"key": key, "label": label, "unit": unit, "a": va, "b": vb, "difference": diff, "percent": round(100.0 * (vb - va) / va, 1) if ok and va else None,
                "comparable": ok, "percent_note": "Not defined: Analysis A is 0." if ok and not va else None}
    rows = [row("video_duration_s", "Video duration", "s"), row("frames", "Processed frames"), row("fps", "Processing FPS"), row("detections", "Total detections"),
            row("unique_tracks", "Unique tracks"), row("zone_events", "Zone events"), row("line_crossings", "Line crossings"), row("alerts", "Alerts"), row("incidents", "Incidents")]
    per_min = []
    da, db_ = sa["video_duration_s"] or 0, sb["video_duration_s"] or 0
    if da > 0 and db_ > 0:
        for key, label in (("detections", "Detections per minute"), ("zone_events", "Zone events per minute"), ("line_crossings", "Line crossings per minute"), ("alerts", "Alerts per minute")):
            va, vb = sa[key] / da * 60, sb[key] / db_ * 60
            ok = key not in not_comparable
            per_min.append({"key": key + "_per_min", "label": label, "unit": "/min", "a": round(va, 2), "b": round(vb, 2), "difference": round(vb - va, 2) if ok else None,
                            "percent": round(100.0 * (vb - va) / va, 1) if ok and va else None, "comparable": ok, "percent_note": None if va or not ok else "Not defined: Analysis A is 0."})
    return {"a": sa, "b": sb, "rows": rows, "normalised_rows": per_min, "notes": notes,
            "basis": "difference = B − A; percent = difference / A, undefined when A is 0"}


# ------------------------------------------------------------------ PDF
def to_pdf(report: dict[str, Any], settings: Settings, db: Session) -> bytes:
    from reportlab.graphics.charts.barcharts import VerticalBarChart
    from reportlab.graphics.shapes import Drawing, String
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Image, KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    NAVY, INK, MUTED, LINE = colors.HexColor("#14213d"), colors.HexColor("#1f2937"), colors.HexColor("#6b7280"), colors.HexColor("#d1d5db")
    PAL = [colors.HexColor(c) for c in ("#2563eb", "#0d9488", "#d97706", "#7c3aed", "#dc2626", "#0891b2")]
    ss = getSampleStyleSheet()
    body = ParagraphStyle("b", parent=ss["BodyText"], fontSize=9, leading=12.5, textColor=INK)
    small = ParagraphStyle("s", parent=body, fontSize=7.5, leading=10, textColor=MUTED)
    h1 = ParagraphStyle("h1", parent=ss["Heading1"], fontSize=19, leading=23, textColor=NAVY, spaceAfter=2)
    h2 = ParagraphStyle("h2", parent=ss["Heading2"], fontSize=12, leading=15, textColor=NAVY, spaceBefore=12, spaceAfter=4)
    cell = ParagraphStyle("c", parent=body, fontSize=8.5, leading=11)
    data, hd, summ, cfg = report["analytics"], report["header"], report["summary"], report["configuration"]

    def esc(x: Any) -> str:
        return str(x if x is not None else "—").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    def table(rows: list[list[Any]], widths: list[float] | None = None, header: bool = True) -> Table:
        t = Table([[Paragraph(esc(c), cell) for c in r] for r in rows], colWidths=widths, repeatRows=1 if header else 0)
        st = [("GRID", (0, 0), (-1, -1), 0.4, LINE), ("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4),
              ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]
        if header:
            st += [("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eef2f7"))]
        t.setStyle(TableStyle(st))
        return t

    def bars(labels: list[str], series: list[tuple[str, list[float]]], height: int = 130) -> Drawing:
        d = Drawing(170 * mm, height)
        c = VerticalBarChart()
        c.x, c.y, c.width, c.height = 30, 28, 170 * mm - 45, height - 45
        c.data = [s[1] for s in series]
        c.categoryAxis.categoryNames = labels
        c.categoryAxis.labels.fontSize = 6.5
        c.categoryAxis.labels.angle = 30 if len(labels) > 6 else 0
        c.categoryAxis.labels.boxAnchor = "ne" if len(labels) > 6 else "n"
        c.valueAxis.labels.fontSize = 7
        c.valueAxis.valueMin = 0
        c.valueAxis.visibleGrid = True
        c.valueAxis.gridStrokeColor = LINE
        c.bars.strokeColor = None
        c.groupSpacing = 4
        for i in range(len(series)):
            c.bars[i].fillColor = PAL[i % len(PAL)]
        d.add(c)
        for i, (name, _) in enumerate(series):
            d.add(String(34 + i * 90, height - 9, "■ " + name, fontSize=7, fillColor=PAL[i % len(PAL)]))
        return d

    def footer(canvas, doc):
        canvas.saveState()
        canvas.setFont("Helvetica", 7)
        canvas.setFillColor(MUTED)
        canvas.drawString(18 * mm, 10 * mm, f"{APP_NAME} · Analysis report #{hd['analysis_id']} · generated {report['report']['generated_at']} · descriptive analytics, not threat assessment")
        canvas.drawRightString(A4[0] - 18 * mm, 10 * mm, f"Page {doc.page}")
        canvas.setStrokeColor(NAVY)
        canvas.setLineWidth(2)
        canvas.line(18 * mm, A4[1] - 12 * mm, A4[0] - 18 * mm, A4[1] - 12 * mm)
        canvas.restoreState()

    W = A4[0] - 36 * mm
    story: list[Any] = [Paragraph(APP_NAME, ParagraphStyle("brand", parent=small, fontSize=9, textColor=PAL[0], fontName="Helvetica-Bold")),
                        Paragraph("Border Surveillance Analysis Report", h1), Paragraph(esc(report["report"]["title"]), body), Spacer(1, 6)]
    dur = hd["video_duration_s"]
    story.append(table([["Analysis ID", f"#{hd['analysis_id']}", "Source video", hd["source_video"]],
                        ["Analysed", hd["analysis_created_at"], "Video duration", f"{dur:.1f} s" if dur is not None else "—"],
                        ["Status", hd["status"], "Resolution", hd["resolution"]]], [W * .17, W * .33, W * .17, W * .33], header=False))

    story.append(Paragraph("1. Executive summary", h2))
    kp = [("Detections", summ["detections"]), ("Unique tracks", summ["unique_tracks"]), ("Zone events", summ["zone_events"]), ("Line crossings", summ["line_crossings"]),
          ("Alerts", summ["alerts"]), ("Incidents", summ["incidents"]), ("Processing FPS", f"{summ['processing_fps']:.1f}" if summ["processing_fps"] is not None else "—")]
    story.append(table([[k for k, _ in kp], [v for _, v in kp]], header=True))
    story.append(Spacer(1, 4))
    story.append(Paragraph("Timestamps in this report are <b>video time</b> unless marked wall-clock. Detections are per-frame counts; unique tracks are ByteTrack identities.", small))

    story.append(Paragraph("2. Key findings", h2))
    story += [Paragraph("• " + esc(i["text"]), body) for i in report["key_findings"]] or [Paragraph("No findings are supported by the data (no events, alerts or detections).", body)]

    story.append(Paragraph("3. Detection analysis", h2))
    d = data["detections"]
    if d["by_class"]:
        story.append(bars([r["name"] for r in d["by_class"]], [("Detections", [r["count"] for r in d["by_class"]])]))
        story.append(table([["Class", "Detections", "Share"]] + [[r["name"], r["count"], f"{r['percent']}%" if r["percent"] is not None else "—"] for r in d["by_class"]], [W * .5, W * .25, W * .25]))
        story.append(Paragraph(f"{d['total']} detections over {d['frames_processed']} processed frames ({d['per_frame_avg']} per frame on average; most in one frame: {d['max_in_frame']}).", small))
    else:
        story.append(Paragraph("No detections were recorded.", body))

    story.append(Paragraph("4. Tracking analysis", h2))
    t = data["tracking"]
    if t["total_unique"]:
        story.append(table([["Class", "Unique tracks", "Share"]] + [[r["name"], r["count"], f"{r['percent']}%" if r["percent"] is not None else "—"] for r in t["by_class"]], [W * .5, W * .25, W * .25]))
        if t["detail_available"]:
            lt = t["longest_track"]
            story.append(Paragraph(f"Average track duration {t['avg_duration_s']} s; longest {lt['class_name']} #{lt['track_id']} at {lt['duration_s']} s (first to last seen). Average active tracks per frame: {t['avg_active_per_frame']}; maximum: {t['max_active']}.", small))
    else:
        story.append(Paragraph("Tracking was disabled or produced no tracks.", body))

    story.append(Paragraph("5. Zone analysis", h2))
    zr = data["zones"]["rows"]
    story.append(table([["Zone", "Entries", "Exits", "Entry/exit", "Peak occupancy"]] + [[z["name"], z["entries"], z["exits"], z["entry_exit_ratio"], z["peak_occupancy"]] for z in zr], [W * .36, W * .16, W * .16, W * .16, W * .16])
                 if zr else Paragraph("No zones were monitored in this analysis.", body))

    story.append(Paragraph("6. Line analysis", h2))
    lr = data["lines"]["rows"]
    story.append(table([["Line", "Crossings", "A→B", "B→A", "A→B share"]] + [[x["name"], x["total"], x["a_to_b"], x["b_to_a"], f"{x['a_to_b_percent']}%" if x["a_to_b_percent"] is not None else "—"] for x in lr], [W * .36, W * .16, W * .16, W * .16, W * .16])
                 if lr else Paragraph("No lines were monitored in this analysis.", body))

    tl = data.get("timeline")
    story.append(Paragraph("7. Activity over video time", h2))
    if tl and any(b["events"] or b["alerts"] for b in tl["buckets"]):
        story.append(bars([b["label"] for b in tl["buckets"]], [("Zone events", [b["zone_entries"] + b["zone_exits"] for b in tl["buckets"]]), ("Line crossings", [b["line_crossings"] for b in tl["buckets"]]),
                                                                  ("Alerts", [b["alerts"] for b in tl["buckets"]])]))
        story.append(Paragraph(f"{tl['bucket_s']:g}-second buckets of video time (not wall-clock).", small))
    else:
        story.append(Paragraph("No events or alerts to plot over video time.", body))

    story.append(Paragraph("8. Alert analysis", h2))
    al = data["alerts"]
    if al["total"]:
        story.append(table([["Severity", "Count", "Status", "Count"]] + [[s.capitalize(), al["by_severity"][s], st.capitalize(), al["by_status"][st]] for s, st in zip(("normal", "warning", "critical"), ("new", "acknowledged", "resolved"))], [W * .25] * 4))
        story.append(Spacer(1, 3))
        story.append(table([["Alert type", "Count"]] + [[r["name"].replace("_", " "), r["count"]] for r in al["by_type"]], [W * .6, W * .4]))
        for key, label in (("by_zone", "Zone"), ("by_line", "Line")):
            if al[key]:
                story += [Spacer(1, 3), table([[f"Alerts by {label.lower()}", "Count"]] + [[r["name"], r["count"]] for r in al[key]], [W * .6, W * .4])]
    else:
        story.append(Paragraph("No alerts were generated.", body))

    story.append(Paragraph("9. Incident analysis", h2))
    inc = data["incidents"]
    story.append(table([["ID", "Title", "Severity", "Status", "Alerts"]] + [[f"#{i['id']}", i["title"], i["severity"], i["status"], i["alert_count"]] for i in inc["items"]], [W * .08, W * .52, W * .14, W * .14, W * .12])
                 if inc["items"] else Paragraph("No incidents were created for this analysis.", body))

    if report["evidence"]:
        from app.services import evidence_service
        story.append(Paragraph("10. Evidence snapshots", h2))
        shown = 0
        for ev in report["evidence"]:
            alert = db.get(Alert, ev["alert_id"])
            try:
                path = evidence_service.snapshot_jpeg(alert, settings)
            except Exception:                  # a missing source video must not fail the whole report
                continue
            img = Image(str(path), width=W * .6, height=W * .6 * 0.75)
            story.append(KeepTogether([img, Paragraph(f"Alert #{ev['alert_id']} · {ev['severity']} · {esc(ev['description'])} · video time {ev['timestamp_s']:.1f}s (frame {ev['frame_index']}). Real frame from the source video.", small), Spacer(1, 6)]))
            shown += 1
        if not shown:
            story.append(Paragraph("Evidence frames could not be rendered (the source video may have been removed).", body))

    story.append(Paragraph("11. Performance and configuration", h2))
    pr = data["performance"]["rows"][0] if data["performance"]["rows"] else {}
    story.append(table([["FPS", "Processing time", "Frames", "Resolution"], [pr.get("fps") and round(pr["fps"], 1), f"{pr.get('elapsed_s', 0):.1f} s", f"{pr.get('processed_frames')} / {pr.get('total_frames')}", pr.get("resolution")],
                        ["Model", "Device", "Image size / confidence / IoU", "Tracking / frame skip"],
                        [cfg["model"], cfg["device"], f"{cfg['imgsz']} / {cfg['confidence']} / {cfg['iou']}", f"{cfg['tracker'] if cfg['tracking'] else 'off'} / {cfg['frame_skip']}"]], header=False))
    if cfg["zones"] or cfg["lines"]:
        story.append(Spacer(1, 3))
        story.append(table([["Geometry (pixels)", "Name", "Points"]] + [["Zone", z["name"], z["points"]] for z in cfg["zones"]] + [["Line", z["name"], z["points"]] for z in cfg["lines"]], [W * .2, W * .25, W * .55]))

    story.append(Paragraph("12. Limitations", h2))
    story += [Paragraph("• " + esc(x), body) for x in report["limitations"]]
    story += [Paragraph("• " + esc(x), body) for x in data["notes"]]

    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=18 * mm, bottomMargin=16 * mm, title=report["report"]["title"],
                      author=APP_NAME, subject="Analysis report").build(story, onFirstPage=footer, onLaterPages=footer)
    return buf.getvalue()
