"""Drawing of detection results onto frames (pure OpenCV)."""
from __future__ import annotations

from typing import Collection, Mapping, Sequence

import cv2
import numpy as np

from cv.detector import Detection
from cv.tracker import TrackedObject
from cv.line_monitor import Line, LineEvent
from cv.zone_monitor import Zone

ZONE_IDLE_COLOR = (0, 200, 255)       # amber (BGR): zone with nobody inside
ZONE_ACTIVE_COLOR = (40, 40, 235)     # red: at least one tracked object inside
HIGHLIGHT_COLOR = (40, 40, 235)
LINE_COLOR = (255, 200, 0)            # cyan (BGR): virtual line
LINE_FLASH_COLOR = (60, 220, 60)      # green: a crossing was just counted
CROSSED_COLOR = (60, 200, 60)

# BGR colours; unknown classes get a stable colour derived from their id.
CLASS_COLORS: dict[str, tuple[int, int, int]] = {
    "person": (80, 200, 80),
    "car": (235, 140, 40),
    "motorcycle": (40, 170, 245),
    "bus": (200, 80, 200),
    "truck": (60, 70, 235),
}


def color_for(det: Detection) -> tuple[int, int, int]:
    if det.class_name in CLASS_COLORS:
        return CLASS_COLORS[det.class_name]
    n = det.class_id * 47
    return (60 + n % 180, 60 + (n * 3) % 180, 60 + (n * 7) % 180)


def draw_detections(
    image: np.ndarray, detections: Sequence[Detection], header: str | None = None
) -> np.ndarray:
    """Draw boxes, 'class confidence' labels and an optional header line.

    Draws in place on `image` and returns it. Sizes scale with image height so
    the overlay stays readable on both small and large frames.
    """
    h, w = image.shape[:2]
    thickness = max(1, round(h / 360))
    font = cv2.FONT_HERSHEY_SIMPLEX
    scale = max(0.4, h / 1080 * 0.9)
    text_thickness = max(1, round(scale * 2))

    for det in detections:
        x1, y1, x2, y2 = (int(round(v)) for v in det.bbox)
        color = color_for(det)
        cv2.rectangle(image, (x1, y1), (x2, y2), color, thickness)

        label = f"{det.class_name} {det.confidence:.2f}"
        (tw, th), base = cv2.getTextSize(label, font, scale, text_thickness)
        pad = 2
        top = y1 - th - base - 2 * pad
        if top < 0:  # no room above the box: put the label inside it
            top = y1
        cv2.rectangle(image, (x1, top), (min(x1 + tw + 2 * pad, w - 1), top + th + base + 2 * pad), color, -1)
        cv2.putText(image, label, (x1 + pad, top + th + pad), font, scale, (255, 255, 255), text_thickness, cv2.LINE_AA)

    _draw_header(image, header, font, scale, text_thickness)
    return image


def _draw_header(image: np.ndarray, header: str | None, font: int, scale: float, text_thickness: int) -> None:
    if not header:
        return
    w = image.shape[1]
    (tw, th), base = cv2.getTextSize(header, font, scale, text_thickness)
    cv2.rectangle(image, (0, 0), (min(tw + 12, w - 1), th + base + 10), (0, 0, 0), -1)
    cv2.putText(image, header, (6, th + 5), font, scale, (255, 255, 255), text_thickness, cv2.LINE_AA)


def _track_color(track: TrackedObject) -> tuple[int, int, int]:
    """Stable per-ID colour so one object keeps its colour for its whole life."""
    n = track.track_id * 67
    return (50 + n % 190, 50 + (n * 5) % 190, 50 + (n * 11) % 190)


def draw_zones(
    image: np.ndarray, zones: Sequence[Zone], occupancy: Mapping[int, int] | None = None, *, alpha: float = 0.2
) -> np.ndarray:
    """Draw each zone as a translucent polygon with its name and current occupancy.
    A zone with someone inside is red, an empty one amber. Draws in place and returns `image`."""
    if not zones:
        return image
    h, w = image.shape[:2]
    occupancy = occupancy or {}
    thickness = max(2, round(h / 240))
    font = cv2.FONT_HERSHEY_SIMPLEX
    scale = max(0.4, h / 1080 * 0.9)
    text_thickness = max(1, round(scale * 2))

    overlay = image.copy()
    polys = []
    for zone in zones:
        pts = np.array([(int(round(x)), int(round(y))) for x, y in zone.polygon], dtype=np.int32)
        polys.append(pts)
        color = ZONE_ACTIVE_COLOR if occupancy.get(zone.id, 0) > 0 else ZONE_IDLE_COLOR
        cv2.fillPoly(overlay, [pts], color)
    cv2.addWeighted(overlay, alpha, image, 1 - alpha, 0, dst=image)

    for zone, pts in zip(zones, polys):
        n = occupancy.get(zone.id, 0)
        color = ZONE_ACTIVE_COLOR if n > 0 else ZONE_IDLE_COLOR
        cv2.polylines(image, [pts.reshape(-1, 1, 2)], True, color, thickness, cv2.LINE_AA)
        label = f"{zone.name}: {n} inside"
        (tw, th), base = cv2.getTextSize(label, font, scale, text_thickness)
        ax, ay = pts[int(np.argmin(pts[:, 1]))]            # anchor at the top-most vertex
        x0 = int(min(max(0, ax), max(0, w - tw - 6)))
        y0 = int(min(max(0, ay), max(0, h - th - base - 6)))
        cv2.rectangle(image, (x0, y0), (x0 + tw + 6, y0 + th + base + 6), color, -1)
        cv2.putText(image, label, (x0 + 3, y0 + th + 3), font, scale, (255, 255, 255), text_thickness, cv2.LINE_AA)
    return image


def draw_lines(
    image: np.ndarray, lines: Sequence[Line], counts: Mapping[int, Mapping[str, int]] | None = None,
    recent: Mapping[int, LineEvent] | None = None,
) -> np.ndarray:
    """Draw virtual lines with their name and per-direction counts. An arrow across the middle of
    each line points from the A side to the B side (the direction counted as 'A->B'). A line that
    just counted a crossing (`recent`) is drawn thick and green. Draws in place; returns `image`."""
    if not lines:
        return image
    h, w = image.shape[:2]
    counts, recent = counts or {}, recent or {}
    thickness = max(2, round(h / 240))
    font = cv2.FONT_HERSHEY_SIMPLEX
    scale = max(0.4, h / 1080 * 0.9)
    text_thickness = max(1, round(scale * 2))
    arm = max(14.0, h / 22)

    for line in lines:
        flash = line.id in recent
        color = LINE_FLASH_COLOR if flash else LINE_COLOR
        p1 = (int(round(line.p1[0])), int(round(line.p1[1])))
        p2 = (int(round(line.p2[0])), int(round(line.p2[1])))
        cv2.line(image, p1, p2, color, thickness * 2 if flash else thickness, cv2.LINE_AA)
        for p in (p1, p2):
            cv2.circle(image, p, thickness + 2, color, -1, cv2.LINE_AA)

        mx, my = (line.p1[0] + line.p2[0]) / 2, (line.p1[1] + line.p2[1]) / 2
        nx, ny = line.normal_towards_b()
        start = (int(round(mx - nx * arm)), int(round(my - ny * arm)))     # on the A side
        tip = (int(round(mx + nx * arm)), int(round(my + ny * arm)))       # on the B side
        cv2.arrowedLine(image, start, tip, color, thickness, cv2.LINE_AA, tipLength=0.35)
        for tag, pt, sign in (("A", start, -1), ("B", tip, 1)):
            (tw, th), _ = cv2.getTextSize(tag, font, scale, text_thickness)
            tx = int(pt[0] + sign * nx * (tw / 2 + 4) - tw / 2)
            ty = int(pt[1] + sign * ny * (th / 2 + 4) + th / 2)
            cv2.putText(image, tag, (tx, ty), font, scale, color, text_thickness, cv2.LINE_AA)

        c = counts.get(line.id, {})
        label = f"{line.name}: A->B {c.get('a_to_b', 0)}  B->A {c.get('b_to_a', 0)}"
        (tw, th), base = cv2.getTextSize(label, font, scale, text_thickness)
        x0 = int(min(max(0, mx - tw / 2), max(0, w - tw - 6)))
        y0 = int(min(max(0, my + arm + 22), max(0, h - th - base - 6)))
        cv2.rectangle(image, (x0, y0), (x0 + tw + 6, y0 + th + base + 6), color, -1)
        cv2.putText(image, label, (x0 + 3, y0 + th + 3), font, scale, (0, 0, 0), text_thickness, cv2.LINE_AA)
    return image


def draw_tracks(
    image: np.ndarray, tracks: Sequence[TrackedObject], header: str | None = None, *, trails: bool = True,
    highlighted: Collection[int] = (), crossed: Mapping[int, str] | None = None,
) -> np.ndarray:
    """Draw boxes labelled 'class #id', a short trail of each object's ground
    point, and an optional header. Tracks whose id is in `highlighted` (inside a zone)
    get a red, thicker box and an 'IN ZONE' tag. Tracks in `crossed` (id -> 'a_to_b'|'b_to_a', a
    recent line crossing) are drawn green with an 'A->B' / 'B->A' tag. Draws in place and returns `image`."""
    h, w = image.shape[:2]
    thickness = max(1, round(h / 360))
    font = cv2.FONT_HERSHEY_SIMPLEX
    scale = max(0.4, h / 1080 * 0.9)
    text_thickness = max(1, round(scale * 2))

    for track in tracks:
        inside = track.track_id in highlighted
        crossing = (crossed or {}).get(track.track_id)
        color = HIGHLIGHT_COLOR if inside else CROSSED_COLOR if crossing else _track_color(track)
        if trails and len(track.trail) > 1:
            pts = np.array([(int(round(x)), int(round(y))) for x, y in track.trail], dtype=np.int32)
            cv2.polylines(image, [pts.reshape(-1, 1, 2)], False, color, thickness, cv2.LINE_AA)
        x1, y1, x2, y2 = (int(round(v)) for v in track.bbox)
        cv2.rectangle(image, (x1, y1), (x2, y2), color, thickness * 2 if (inside or crossing) else thickness)

        label = f"{track.class_name} #{track.track_id}" + (" IN ZONE" if inside else "") \
            + (" A->B" if crossing == "a_to_b" else " B->A" if crossing == "b_to_a" else "")
        (tw, th), base = cv2.getTextSize(label, font, scale, text_thickness)
        pad = 2
        top = y1 - th - base - 2 * pad
        if top < 0:
            top = y1
        cv2.rectangle(image, (x1, top), (min(x1 + tw + 2 * pad, w - 1), top + th + base + 2 * pad), color, -1)
        cv2.putText(image, label, (x1 + pad, top + th + pad), font, scale, (255, 255, 255), text_thickness, cv2.LINE_AA)

    _draw_header(image, header, font, scale, text_thickness)
    return image
