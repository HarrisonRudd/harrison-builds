"""Camera, solids and facets. The projection is standard orthographic math.

World units are millimetres of the real object: x and y on the floor, z up. A scene may widen x and y by
`radial` (heights stay true); every point is widened before it is projected, so depth, normals and the
painter's order all live in the same widened space. Physical checks (interference, support) use the true
part parameters instead, never the widened points.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

RAD = math.pi / 180.0


def dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def norm(a):
    n = math.sqrt(dot(a, a)) or 1.0
    return (a[0] / n, a[1] / n, a[2] / n)


class Camera:
    """Orthographic camera. bearing is the floor angle of the direction toward the viewer."""

    def __init__(self, bearing=40.0, elevation=22.0, radial=1.0, k=1.0, origin=(0.0, 0.0)):
        a, e = bearing * RAD, elevation * RAD
        self.bearing, self.elevation, self.radial = bearing, elevation, radial
        self.v = (math.cos(e) * math.cos(a), math.cos(e) * math.sin(a), math.sin(e))   # toward the viewer
        self.u = (-math.sin(a), math.cos(a), 0.0)                                      # screen right
        self.up = (-math.sin(e) * math.cos(a), -math.sin(e) * math.sin(a), math.cos(e))
        self.k, self.origin = k, origin

    def widen(self, p):
        return (p[0] * self.radial, p[1] * self.radial, p[2])

    def screen(self, q):
        """Screen point of an already widened point q (SVG y grows downward)."""
        return (self.origin[0] + self.k * dot(q, self.u), self.origin[1] - self.k * dot(q, self.up))

    def project(self, p):
        return self.screen(self.widen(p))

    def depth(self, q):
        """Larger is nearer the viewer. q is widened."""
        return dot(q, self.v)

    def ray_base(self, sx, sy):
        """The widened point at depth 0 under a screen point; the view ray is base + t * v."""
        a = (sx - self.origin[0]) / self.k
        b = -(sy - self.origin[1]) / self.k
        return (a * self.u[0] + b * self.up[0], a * self.u[1] + b * self.up[1], a * self.u[2] + b * self.up[2])

    def fit(self, points3, box):
        """Scale and place so the widened points fill box = (x, y, w, h), centred."""
        self.k, self.origin = 1.0, (0.0, 0.0)
        pts = [self.project(p) for p in points3]
        x0, x1 = min(p[0] for p in pts), max(p[0] for p in pts)
        y0, y1 = min(p[1] for p in pts), max(p[1] for p in pts)
        bx, by, bw, bh = box
        k = min(bw / max(x1 - x0, 1e-9), bh / max(y1 - y0, 1e-9))
        self.k = k
        self.origin = (bx + (bw - (x1 - x0) * k) / 2 - x0 * k, by + (bh - (y1 - y0) * k) / 2 - y0 * k)
        return self


@dataclass
class Item:
    """One thing the painter orders: a planar convex polygon or a line piece."""
    part: str
    kind: str                     # "poly" or "seg"
    q: list                       # widened 3D points
    material: str
    opacity: float = 1.0
    normal: tuple = (0.0, 0.0, 1.0)
    tone: float = 1.0             # 0 dark to 1 lit
    edges: list = field(default_factory=list)   # (i, j) index pairs drawn as outline
    role: str = ""                # "cut" for section faces; ray class for segments
    state: str = ""               # state id when the item belongs to one state only
    meta: dict = field(default_factory=dict)
    s2: list = field(default_factory=list)
    depth: float = 0.0
    key: tuple = ()


def newell(q):
    n = [0.0, 0.0, 0.0]
    for i in range(len(q)):
        a, b = q[i], q[(i + 1) % len(q)]
        n[0] += (a[1] - b[1]) * (a[2] + b[2])
        n[1] += (a[2] - b[2]) * (a[0] + b[0])
        n[2] += (a[0] - b[0]) * (a[1] + b[1])
    return norm(tuple(n))


def light_dir(cam):
    """Key light from the upper left, a little toward the viewer, in camera terms."""
    l = tuple(-0.45 * cam.u[i] + 0.75 * cam.up[i] + 0.5 * cam.v[i] for i in range(3))
    return norm(l)


def _poly(part, pts, cam, material, outward, opacity, edges, role="", state=""):
    q = [cam.widen(p) for p in pts]
    n = newell(q)
    if dot(n, outward) < 0:
        n = (-n[0], -n[1], -n[2])
    return Item(part, "poly", q, material, opacity, n, 1.0, edges, role, state)


def lathe(part, cam, z0, z1, ro0, ro1, ri0=0.0, ri1=0.0, seg=48, cut=None, material="metal",
          opacity=1.0, state="", cx=0.0, cy=0.0):
    """A turned part on a vertical axis: a frustum, or a shell when the inner radii are above zero.

    cut = (start_deg, end_deg) keeps only that arc of the part and closes the two cut planes with section faces.
    Returns facets that face the viewer only (back faces are culled).
    """
    hollow = ri0 > 0 or ri1 > 0
    if cut:
        a0, a1 = cut
    else:
        a0, a1 = 0.0, 360.0
    n_seg = max(3, int(round(seg * (a1 - a0) / 360.0)))
    angs = [(a0 + (a1 - a0) * i / n_seg) * RAD for i in range(n_seg + 1)]
    ring = lambda r, z, t: (cx + r * math.cos(t), cy + r * math.sin(t), z)
    out = []
    for i in range(n_seg):
        t0, t1, tm = angs[i], angs[i + 1], (angs[i] + angs[i + 1]) / 2
        radial_out = (math.cos(tm), math.sin(tm), 0.0)
        pts = [ring(ro0, z0, t0), ring(ro0, z0, t1), ring(ro1, z1, t1), ring(ro1, z1, t0)]
        out.append(_poly(part, pts, cam, material, radial_out, opacity, [(2, 3), (0, 1)], state=state))
        if hollow:
            pts = [ring(ri0, z0, t0), ring(ri0, z0, t1), ring(ri1, z1, t1), ring(ri1, z1, t0)]
            out.append(_poly(part, pts, cam, material, (-radial_out[0], -radial_out[1], 0.0), opacity, [(2, 3), (0, 1)], state=state))
            for z, r_o, r_i, up in ((z1, ro1, ri1, 1.0), (z0, ro0, ri0, -1.0)):
                pts = [ring(r_i, z, t0), ring(r_o, z, t0), ring(r_o, z, t1), ring(r_i, z, t1)]
                out.append(_poly(part, pts, cam, material, (0.0, 0.0, up), opacity, [(1, 2), (3, 0)], state=state))
    if not hollow:
        for z, r, up in ((z1, ro1, 1.0), (z0, ro0, -1.0)):
            if r <= 0:
                continue
            if cut:
                pts = [(cx, cy, z)] + [ring(r, z, t) for t in angs]
                edges = [(i, i + 1) for i in range(1, len(pts) - 1)]
            else:
                pts = [ring(r, z, t) for t in angs[:-1]]
                edges = [(i, (i + 1) % len(pts)) for i in range(len(pts))]
            out.append(_poly(part, pts, cam, material, (0.0, 0.0, up), opacity, edges, state=state))
    if cut:
        for t, sign in ((angs[0], -1.0), (angs[-1], 1.0)):
            side = (sign * -math.sin(t), sign * math.cos(t), 0.0)
            rin0, rin1 = (ri0, ri1) if hollow else (0.0, 0.0)
            pts = [ring(rin0, z0, t), ring(ro0, z0, t), ring(ro1, z1, t), ring(rin1, z1, t)]
            out.append(_poly(part, pts, cam, material, side, opacity, [(0, 1), (1, 2), (2, 3), (3, 0)], role="cut", state=state))
    return [f for f in out if dot(f.normal, cam.v) > 1e-9]


def box(part, cam, x0, x1, y0, y1, z0, z1, material="metal", opacity=1.0, state=""):
    faces = [
        ([(x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)], (0, 0, 1)),
        ([(x0, y0, z0), (x0, y1, z0), (x1, y1, z0), (x1, y0, z0)], (0, 0, -1)),
        ([(x1, y0, z0), (x1, y1, z0), (x1, y1, z1), (x1, y0, z1)], (1, 0, 0)),
        ([(x0, y0, z0), (x0, y0, z1), (x0, y1, z1), (x0, y1, z0)], (-1, 0, 0)),
        ([(x0, y1, z0), (x0, y1, z1), (x1, y1, z1), (x1, y1, z0)], (0, 1, 0)),
        ([(x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1)], (0, -1, 0)),
    ]
    out = []
    for pts, n in faces:
        out.append(_poly(part, pts, cam, material, n, opacity, [(0, 1), (1, 2), (2, 3), (3, 0)], state=state))
    return [f for f in out if dot(f.normal, cam.v) > 1e-9]


def segments(part, cam, p0, p1, pieces, material, role, state="", opacity=1.0):
    """A straight line in pieces, so each piece can take its own slot in the painter's order."""
    out = []
    for i in range(pieces):
        a = [p0[j] + (p1[j] - p0[j]) * i / pieces for j in range(3)]
        b = [p0[j] + (p1[j] - p0[j]) * (i + 1) / pieces for j in range(3)]
        it = Item(part, "seg", [cam.widen(a), cam.widen(b)], material, opacity, (0, 0, 0), 1.0, [], role, state)
        it.meta = {"piece": i, "pieces": pieces}
        out.append(it)
    return out


def shade(items, cam):
    l = light_dir(cam)
    for it in items:
        if it.kind == "poly":
            it.tone = 0.30 + 0.70 * max(0.0, dot(it.normal, l))
        it.s2 = [cam.screen(q) for q in it.q]
        it.depth = sum(cam.depth(q) for q in it.q) / len(it.q)
    return items
