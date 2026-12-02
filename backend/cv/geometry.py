"""Small 2-D geometry helpers shared by the zone and line monitors (pure Python, no dependencies).

Points are (x, y) pairs in image pixels. Orientation conventions follow the image, where y grows
downward, so `cross` > 0 means the point is on the *right-hand* side of the directed line when you
look along it as drawn on screen.
"""
from __future__ import annotations

import math
from typing import Sequence

EPS = 1e-9


def cross(o: Sequence[float], a: Sequence[float], b: Sequence[float]) -> float:
    """Cross product (a - o) x (b - o). Twice the signed area of triangle o, a, b."""
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


def on_segment(p: Sequence[float], a: Sequence[float], b: Sequence[float], tol: float = 1e-7) -> bool:
    """True when p lies on segment ab (within a tiny tolerance)."""
    if abs(cross(a, b, p)) > tol * max(1.0, math.dist(a, b)):
        return False
    return (min(a[0], b[0]) - tol <= p[0] <= max(a[0], b[0]) + tol
            and min(a[1], b[1]) - tol <= p[1] <= max(a[1], b[1]) + tol)


def segments_intersect(p1, p2, p3, p4) -> bool:
    """Proper or touching intersection of segments p1p2 and p3p4."""
    d1, d2 = cross(p3, p4, p1), cross(p3, p4, p2)
    d3, d4 = cross(p1, p2, p3), cross(p1, p2, p4)
    if ((d1 > EPS and d2 < -EPS) or (d1 < -EPS and d2 > EPS)) and \
       ((d3 > EPS and d4 < -EPS) or (d3 < -EPS and d4 > EPS)):
        return True
    return (on_segment(p1, p3, p4) or on_segment(p2, p3, p4)
            or on_segment(p3, p1, p2) or on_segment(p4, p1, p2))


def segment_intersection_point(p1, p2, p3, p4) -> tuple[float, float] | None:
    """Intersection point of two non-parallel segments, or None if they do not meet
    (parallel and collinear segments return None)."""
    rx, ry = p2[0] - p1[0], p2[1] - p1[1]
    sx, sy = p4[0] - p3[0], p4[1] - p3[1]
    denom = rx * sy - ry * sx
    if abs(denom) < EPS:
        return None
    t = ((p3[0] - p1[0]) * sy - (p3[1] - p1[1]) * sx) / denom
    u = ((p3[0] - p1[0]) * ry - (p3[1] - p1[1]) * rx) / denom
    if -1e-9 <= t <= 1 + 1e-9 and -1e-9 <= u <= 1 + 1e-9:
        return (p1[0] + t * rx, p1[1] + t * ry)
    return None
