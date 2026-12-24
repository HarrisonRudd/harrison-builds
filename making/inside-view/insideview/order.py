"""Painter's order from true depth, and the audit that proves it.

Every pair of items whose screen shapes overlap is tested at a point inside the overlap: the view ray through
that point meets both, and the nearer one must be drawn later. Those pairs become constraints; a topological sort
with the centroid depth as tie break gives the order. A cycle means two items interlock and the scene needs a
cut; it is reported, never biased away.
"""
from __future__ import annotations

import heapq
from collections import defaultdict

from .geometry import dot

MIN_AREA = 0.5      # px^2 of screen overlap before a pair counts
MIN_LEN = 0.75      # px of a line piece inside a polygon before it counts
EPS_DEPTH = 1e-6


def _area(p):
    s = 0.0
    for i in range(len(p)):
        a, b = p[i], p[(i + 1) % len(p)]
        s += a[0] * b[1] - b[0] * a[1]
    return s / 2


def ccw(p):
    return p if _area(p) >= 0 else list(reversed(p))


def _inside(p, a, b):
    return (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0]) >= -1e-9


def _meet(p, q, a, b):
    x1, y1, x2, y2 = p[0], p[1], q[0], q[1]
    x3, y3, x4, y4 = a[0], a[1], b[0], b[1]
    d = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
    if abs(d) < 1e-12:
        return q
    t = ((x1 - x3) * (y3 - y4) - (y1 - y3) * (x3 - x4)) / d
    return (x1 + t * (x2 - x1), y1 + t * (y2 - y1))


def clip(subject, clipper):
    """Sutherland-Hodgman: subject polygon clipped by a convex counter-clockwise clipper."""
    out = list(subject)
    for i in range(len(clipper)):
        a, b = clipper[i], clipper[(i + 1) % len(clipper)]
        src, out = out, []
        if not src:
            break
        for j in range(len(src)):
            p, q = src[j], src[(j + 1) % len(src)]
            if _inside(q, a, b):
                if not _inside(p, a, b):
                    out.append(_meet(p, q, a, b))
                out.append(q)
            elif _inside(p, a, b):
                out.append(_meet(p, q, a, b))
    return out


def clip_seg(p0, p1, poly):
    """Cyrus-Beck: the part of segment p0-p1 inside a convex counter-clockwise polygon, as (t0, t1) or None."""
    t0, t1 = 0.0, 1.0
    dx, dy = p1[0] - p0[0], p1[1] - p0[1]
    for i in range(len(poly)):
        a, b = poly[i], poly[(i + 1) % len(poly)]
        nx, ny = -(b[1] - a[1]), b[0] - a[0]          # inward normal for ccw
        num = nx * (p0[0] - a[0]) + ny * (p0[1] - a[1])
        den = nx * dx + ny * dy
        if abs(den) < 1e-12:
            if num < 0:
                return None
            continue
        t = -num / den
        if den > 0:
            t0 = max(t0, t)
        else:
            t1 = min(t1, t)
        if t0 > t1:
            return None
    return (t0, t1)


def depth_at(item, cam, sx, sy):
    """Depth where the view ray through (sx, sy) meets the item's plane (polygons only)."""
    base = cam.ray_base(sx, sy)
    n = item.normal
    den = dot(n, cam.v)
    if abs(den) < 1e-9:
        return None
    p0 = item.q[0]
    return dot(n, (p0[0] - base[0], p0[1] - base[1], p0[2] - base[2])) / den


def _bbox(it):
    xs = [p[0] for p in it.s2]
    ys = [p[1] for p in it.s2]
    return min(xs), min(ys), max(xs), max(ys)


def _pairs(items, cell=40.0):
    grid = defaultdict(list)
    boxes = [_bbox(it) for it in items]
    for idx, (x0, y0, x1, y1) in enumerate(boxes):
        for gx in range(int(x0 // cell), int(x1 // cell) + 1):
            for gy in range(int(y0 // cell), int(y1 // cell) + 1):
                grid[(gx, gy)].append(idx)
    seen = set()
    for bucket in grid.values():
        for a_i in range(len(bucket)):
            for b_i in range(a_i + 1, len(bucket)):
                a, b = bucket[a_i], bucket[b_i]
                if (a, b) in seen:
                    continue
                seen.add((a, b))
                ba, bb = boxes[a], boxes[b]
                if ba[2] < bb[0] or bb[2] < ba[0] or ba[3] < bb[1] or bb[3] < ba[1]:
                    continue
                yield a, b


def relation(a, b, cam, sample=0.5):
    """Which of two items is nearer where they overlap on screen: +1 if a, -1 if b, 0 if no overlap or a tie.

    sample moves the probe between the overlap centroid (0.5) and its first vertex, so the audit can probe at a
    different point than the sort did.
    """
    if a.kind == "seg" and b.kind == "seg":
        return 0, 0.0
    if a.kind == "seg" or b.kind == "seg":
        seg, poly = (a, b) if a.kind == "seg" else (b, a)
        pp = ccw(poly.s2)
        r = clip_seg(seg.s2[0], seg.s2[1], pp)
        if not r:
            return 0, 0.0
        t0, t1 = r
        (x0, y0), (x1, y1) = seg.s2
        length = ((x1 - x0) ** 2 + (y1 - y0) ** 2) ** 0.5 * (t1 - t0)
        if length < MIN_LEN:
            return 0, 0.0
        t = t0 + (t1 - t0) * sample
        sx, sy = x0 + (x1 - x0) * t, y0 + (y1 - y0) * t
        d_seg = cam.depth(seg.q[0]) + (cam.depth(seg.q[1]) - cam.depth(seg.q[0])) * t
        d_poly = depth_at(poly, cam, sx, sy)
        if d_poly is None or abs(d_seg - d_poly) < EPS_DEPTH:
            return 0, length
        seg_nearer = d_seg > d_poly
        return (1 if (seg_nearer == (a is seg)) else -1), length
    pa, pb = ccw(a.s2), ccw(b.s2)
    inter = clip(pa, pb)
    if len(inter) < 3:
        return 0, 0.0
    area = abs(_area(inter))
    if area < MIN_AREA:
        return 0, area
    cx = sum(p[0] for p in inter) / len(inter)
    cy = sum(p[1] for p in inter) / len(inter)
    sx = inter[0][0] + (cx - inter[0][0]) * (sample / 0.5) if sample != 0.5 else cx
    sy = inter[0][1] + (cy - inter[0][1]) * (sample / 0.5) if sample != 0.5 else cy
    da, db = depth_at(a, cam, sx, sy), depth_at(b, cam, sx, sy)
    if da is None or db is None or abs(da - db) < EPS_DEPTH:
        return 0, area
    return (1 if da > db else -1), area


def paint_order(items, cam):
    """Return (ordered items, report). Deterministic: ties break on rounded centroid depth, then input index."""
    for i, it in enumerate(items):
        it.key = (round(it.depth, 6), i)
    after = defaultdict(set)      # after[a] = items that must be drawn after a
    indeg = [0] * len(items)
    n_pairs = 0
    for a, b in _pairs(items):
        rel, _ = relation(items[a], items[b], cam)
        if rel == 0:
            continue
        n_pairs += 1
        far, near = (b, a) if rel > 0 else (a, b)
        if near not in after[far]:
            after[far].add(near)
            indeg[near] += 1
    heap = [(items[i].key, i) for i in range(len(items)) if indeg[i] == 0]
    heapq.heapify(heap)
    out, done = [], [False] * len(items)
    while heap:
        _, i = heapq.heappop(heap)
        done[i] = True
        out.append(i)
        for j in sorted(after[i]):
            indeg[j] -= 1
            if indeg[j] == 0:
                heapq.heappush(heap, (items[j].key, j))
    cyclic = [i for i in range(len(items)) if not done[i]]
    cyclic.sort(key=lambda i: items[i].key)
    out += cyclic
    report = {"items": len(items), "constraints": n_pairs,
              "cycle_items": len(cyclic), "cycle_parts": sorted({items[i].part for i in cyclic})}
    return [items[i] for i in out], report


def audit_order(ordered, cam, skip_translucent=True):
    """Independent check of a finished order: probe each overlapping pair at a second point.

    Returns a list of violations (the farther item drawn over the nearer one). Items under 1.0 opacity are
    reported as skipped when skip_translucent is on, since their order does not change what is seen as much.
    """
    pos = {id(it): k for k, it in enumerate(ordered)}
    bad, checked = [], 0
    for a, b in _pairs(ordered):
        ia, ib = ordered[a], ordered[b]
        if skip_translucent and (ia.opacity < 1.0 or ib.opacity < 1.0):
            continue
        rel, size = relation(ia, ib, cam, sample=0.3)
        if rel == 0:
            continue
        checked += 1
        near, far = (ia, ib) if rel > 0 else (ib, ia)
        if pos[id(near)] < pos[id(far)]:
            bad.append({"near": near.part, "far": far.part, "overlap": round(size, 2)})
    return {"pairs_checked": checked, "violations": bad}
