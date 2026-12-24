"""Scene spec (JSON) to a built model: resolved values, painted items per state, labels, and the model checks.

Everything here is deterministic: the same spec and ledger give the same model, byte for byte once rendered.
See references/spec.md for the spec format.
"""
from __future__ import annotations

import ast
import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path

from . import geometry as G
from .ledger import Ledger, LedgerError, OPEN_MARK, safe_eval
from .order import paint_order, audit_order, ccw
from . import layout as L

MODES = ("real-object", "concept")
RAY_CLASSES = ("reaches", "caught", "escapes")
ILLUSTRATIVE = "Illustrative: a metaphor for the idea, not the real object."
CANVAS = (1920, 1080)
GEOM_FIELDS = {"lathe": ("z", "r_out", "r_in"), "box": ("x", "y", "z"), "beam": ("z", "r"),
               "rays": ("origin",)}
TOL = 1e-6


class SpecError(Exception):
    pass


@dataclass
class Label:
    part: str
    spans: list
    at: tuple
    side: str
    state: str = ""
    anchor2: tuple = ()
    lines: list = field(default_factory=list)


@dataclass
class Model:
    scene: dict
    path: Path
    root: Path
    ledger: Ledger
    cam: G.Camera
    states: list
    items: dict = field(default_factory=dict)        # state -> ordered items
    order_reports: dict = field(default_factory=dict)
    labels: list = field(default_factory=list)
    texts: dict = field(default_factory=dict)          # name -> spans (header, readouts, caption)
    problems: list = field(default_factory=list)       # blocking
    notes: list = field(default_factory=list)          # non-blocking
    audit: dict = field(default_factory=dict)
    rays: dict = field(default_factory=dict)
    frame: dict = field(default_factory=dict)
    default: str = ""


# ---------------------------------------------------------------- text templates

_TOKEN = re.compile(r"\{([A-Za-z0-9_$]+)(?::(n|raw))?\}")


def spans_of(template: str, ledger: Ledger, state: str = "") -> list:
    """Split a text template into literal and claim spans. A literal may not carry a digit."""
    out, pos = [], 0
    for m in _TOKEN.finditer(template):
        if m.start() > pos:
            out.append(("lit", template[pos:m.start()]))
        cid = m.group(1).replace("$s", state)
        mode = m.group(2)
        txt = ledger.display(cid, with_unit=(mode is None), mark_open=(mode != "raw"))
        out.append((cid if mode is None else f"{cid}:{mode}", txt))
        pos = m.end()
    if pos < len(template):
        out.append(("lit", template[pos:]))
    for kind, txt in out:
        if kind == "lit" and re.search(r"\d", txt):
            raise SpecError(f"a number is typed into the text instead of coming from the ledger: '{template}'")
    return out


def plain(spans) -> str:
    return "".join(t for _, t in spans)


# ---------------------------------------------------------------- value resolution

def _resolve(v, ledger: Ledger, state: str):
    """"@id" is a claim value; "=expr" is arithmetic over claim ids; $s in either is the state id."""
    if isinstance(v, str) and v.startswith("@"):
        return float(ledger.value(v[1:].replace("$s", state)))
    if isinstance(v, str) and v.startswith("="):
        expr = v[1:].replace("$s", state)
        names = {n.id: float(ledger.value(n.id)) for n in ast.walk(ast.parse(expr, mode="eval"))
                 if isinstance(n, ast.Name)}
        return safe_eval(expr, names)
    if isinstance(v, list):
        return [_resolve(x, ledger, state) for x in v]
    return v


def _has_literal(x) -> bool:
    """A typed measurement: a bare non-zero number, or an expression with a number in it. Zero is the axis."""
    if isinstance(x, bool):
        return False
    if isinstance(x, (int, float)):
        return x != 0
    if isinstance(x, str) and x.startswith("="):
        return any(isinstance(n, ast.Constant) and isinstance(n.value, (int, float))
                   for n in ast.walk(ast.parse(x[1:].replace("$s", "s"), mode="eval")))
    return False


def _literal_fields(part):
    """Geometry fields typed as numbers rather than ledger references."""
    out = []
    fields = list(GEOM_FIELDS.get(part.get("kind"), ()))
    if part.get("kind") == "lathe":
        fields.append("thickness")
    for f in fields:
        v = part.get(f)
        vals = v if isinstance(v, list) else [v]
        if any(_has_literal(x) for x in vals):
            out.append(f)
    return out


# ---------------------------------------------------------------- geometry of one part, true coordinates

def lathe_dims(p, ledger, state):
    z0, z1 = _resolve(p["z"], ledger, state)
    ro = _resolve(p.get("r_out", [0, 0]), ledger, state)
    ri = _resolve(p.get("r_in", [0, 0]), ledger, state) if "r_in" in p else [0.0, 0.0]
    if "thickness" in p:
        t = _resolve(p["thickness"], ledger, state)
        ro = [ri[0] + t, ri[1] + t]
    if not isinstance(ro, list):
        ro = [ro, ro]
    if not isinstance(ri, list):
        ri = [ri, ri]
    return z0, z1, ro[0], ro[1], ri[0], ri[1]


def _r_at(z, z0, z1, a, b):
    return a if z1 == z0 else a + (b - a) * (z - z0) / (z1 - z0)


def _shape(p, ledger, state):
    k = p["kind"]
    if k == "lathe":
        z0, z1, ro0, ro1, ri0, ri1 = lathe_dims(p, ledger, state)
        return {"kind": "lathe", "z": (z0, z1), "ro": (ro0, ro1), "ri": (ri0, ri1)}
    if k == "box":
        x, y, z = (_resolve(p[f], ledger, state) for f in ("x", "y", "z"))
        return {"kind": "box", "x": tuple(x), "y": tuple(y), "z": tuple(z)}
    return None


def _rect_circle_overlap(x, y, r):
    cx = min(max(0.0, x[0]), x[1])
    cy = min(max(0.0, y[0]), y[1])
    return cx * cx + cy * cy < r * r - TOL


def _rect_far(x, y):
    return max(math.hypot(a, b) for a in x for b in y)


def interferes(a, b):
    """True if two solids share volume (more than touching)."""
    za, zb = a["z"], b["z"]
    lo, hi = max(za[0], zb[0]), min(za[1], zb[1])
    if hi - lo <= TOL:
        return False
    if a["kind"] == "box" and b["kind"] == "box":
        return (min(a["x"][1], b["x"][1]) - max(a["x"][0], b["x"][0]) > TOL and
                min(a["y"][1], b["y"][1]) - max(a["y"][0], b["y"][0]) > TOL)
    if a["kind"] == "lathe" and b["kind"] == "lathe":
        for k in range(1, 8):
            z = lo + (hi - lo) * k / 8
            ai = (_r_at(z, *za, *a["ri"]), _r_at(z, *za, *a["ro"]))
            bi = (_r_at(z, *zb, *b["ri"]), _r_at(z, *zb, *b["ro"]))
            if min(ai[1], bi[1]) - max(ai[0], bi[0]) > 1e-4:
                return True
        return False
    lt, bx = (a, b) if a["kind"] == "lathe" else (b, a)
    for k in range(1, 8):
        z = lo + (hi - lo) * k / 8
        ro, ri = _r_at(z, *lt["z"], *lt["ro"]), _r_at(z, *lt["z"], *lt["ri"])
        if _rect_circle_overlap(bx["x"], bx["y"], ro) and _rect_far(bx["x"], bx["y"]) > ri + TOL:
            return True
    return False


def touches(a, b, eps=1e-3):
    """Face or side contact between two solids."""
    for s, t in ((a, b), (b, a)):
        if abs(s["z"][1] - t["z"][0]) < eps:
            z = s["z"][1]
            if s["kind"] == "lathe" and t["kind"] == "lathe":
                si = (s["ri"][1], s["ro"][1])
                ti = (t["ri"][0], t["ro"][0])
                if min(si[1], ti[1]) - max(si[0], ti[0]) > eps:
                    return True
            elif s["kind"] == "box" and t["kind"] == "box":
                if (min(s["x"][1], t["x"][1]) > max(s["x"][0], t["x"][0]) and
                        min(s["y"][1], t["y"][1]) > max(s["y"][0], t["y"][0])):
                    return True
            else:
                lt, bx = (s, t) if s["kind"] == "lathe" else (t, s)
                r = lt["ro"][1] if lt is s else lt["ro"][0]
                if _rect_circle_overlap(bx["x"], bx["y"], r):
                    return True
    if a["kind"] == "lathe" and b["kind"] == "lathe":
        lo, hi = max(a["z"][0], b["z"][0]), min(a["z"][1], b["z"][1])
        if hi - lo > eps:
            z = (lo + hi) / 2
            for s, t in ((a, b), (b, a)):
                if abs(_r_at(z, *s["z"], *s["ro"]) - _r_at(z, *t["z"], *t["ri"])) < eps:
                    return True
    return False


# ---------------------------------------------------------------- rays

def _ray_hit(theta, phi, origin, targets):
    """First surface a straight ray from origin meets; targets are lathe shapes in true coordinates."""
    st, ct = math.sin(theta), math.cos(theta)
    best = (None, None)

    def take(t, pid):
        nonlocal best
        if t > 1e-6 and (best[0] is None or t < best[0]):
            best = (t, pid)

    for pid, sh in targets:
        (z0, z1), (ro0, ro1), (ri0, ri1) = sh["z"], sh["ro"], sh["ri"]
        oz = origin[2]
        if ct > 1e-12:
            t = (z0 - oz) / ct
            r = t * st
            if ri0 - TOL <= r <= ro0 + TOL:
                take(t, pid)
        for a, b in ((ri0, ri1), (ro0, ro1)):
            if a <= 0 and b <= 0:
                continue
            slope = (b - a) / (z1 - z0) if z1 != z0 else 0.0
            den = st - slope * ct
            if abs(den) < 1e-12:
                continue
            t = (a + slope * (oz - z0)) / den
            z = oz + t * ct
            if z0 - TOL <= z <= z1 + TOL:
                take(t, pid)
    return best


def build_rays(p, ledger, state, shapes, cam, parts_by_id):
    if p.get("origin_on"):
        base = shapes[p["origin_on"]]
        origin = (0.0, 0.0, base["z"][1])          # the top centre of the part the vapor leaves
    else:
        origin = tuple(_resolve(p["origin"], ledger, state))
    tmax = float(_resolve(p["max_angle"], ledger, state)) * G.RAD
    n = int(p.get("per_side", 6))
    length = float(_resolve(p["length"], ledger, state))
    planes = [cam.bearing + 90 + p.get("plane_offset", 10), cam.bearing + 270 - p.get("plane_offset", 10)]
    targets = [(pid, sh) for pid, sh in shapes.items() if sh and sh["kind"] == "lathe" and pid in p["targets"]]
    rays, items = [], []
    for side, phi_deg in enumerate(planes):
        phi = phi_deg * G.RAD
        for i in range(n + 1):
            if side == 1 and i == 0:
                continue
            theta = tmax * i / n
            t, pid = _ray_hit(theta, phi, origin, targets)
            cls = parts_by_id[pid].get("ray_class", "caught") if pid else "escapes"
            t = t if t else length / max(math.cos(theta), 0.2)
            d = (math.sin(theta) * math.cos(phi), math.sin(theta) * math.sin(phi), math.cos(theta))
            end = tuple(origin[j] + t * d[j] for j in range(3))
            rays.append({"theta_deg": round(theta / G.RAD, 4), "side": side, "hits": pid, "class": cls,
                         "end": [round(x, 4) for x in end]})
            segs = G.segments(p["id"], cam, origin, end, int(p.get("pieces", 10)), "ray", cls, state)
            for s in segs:
                s.meta["ray"] = len(rays) - 1
                s.meta["fade"] = cls == "escapes"
            items += segs
    return rays, items


# ---------------------------------------------------------------- build

def load_scene(path: Path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise SpecError(f"{path}: not valid JSON ({e})")


def validate(scene: dict) -> list:
    errs = []
    for k in ("id", "mode", "title", "ledger", "parts", "fig"):
        if k not in scene:
            errs.append(f"spec needs '{k}'")
    if scene.get("mode") not in MODES:
        errs.append(f"mode must be one of {', '.join(MODES)}")
    ids = [p.get("id") for p in scene.get("parts", [])]
    if len(ids) != len(set(ids)):
        errs.append("part ids must be unique")
    for p in scene.get("parts", []):
        if p.get("kind") not in GEOM_FIELDS:
            errs.append(f"part {p.get('id')}: kind must be one of {', '.join(GEOM_FIELDS)}")
        if p.get("material") and p.get("kind") != "rays":
            from .style import MATERIALS
            if p["material"] not in MATERIALS:
                errs.append(f"part {p.get('id')}: unknown material {p['material']}")
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,60}", str(scene.get("id", ""))):
        errs.append("id must be lowercase letters, digits and hyphens")
    ident = re.compile(r"[A-Za-z0-9_-]{1,40}")
    for p in scene.get("parts", []):
        if not ident.fullmatch(str(p.get("id", ""))):
            errs.append(f"part id {p.get('id')!r}: letters, digits, _ and - only")
        if p.get("ray_class", "caught") not in RAY_CLASSES:
            errs.append(f"part {p.get('id')}: ray_class must be one of {', '.join(RAY_CLASSES)}")
        for k, hi in (("segments", 256), ("pieces", 64), ("per_side", 32)):
            if k in p and not (isinstance(p[k], int) and 1 <= p[k] <= hi):
                errs.append(f"part {p.get('id')}: {k} must be a whole number from 1 to {hi}")
    opts = (scene.get("states") or {}).get("options", [])
    if len(opts) > 6:
        errs.append("at most six states")
    for o in opts:
        if not ident.fullmatch(str(o.get("id", ""))):
            errs.append(f"state id {o.get('id')!r}: letters, digits, _ and - only")
    for lab in scene.get("labels", []):
        if lab.get("side", "left") not in ("left", "right"):
            errs.append("label side must be left or right")
    for lg in scene.get("legend", []):
        if lg.get("ray", "reaches") not in RAY_CLASSES:
            errs.append(f"legend ray must be one of {', '.join(RAY_CLASSES)}")
    total = (scene.get("timeline") or {}).get("total", 20)
    if not (isinstance(total, (int, float)) and 8 <= total <= 60):
        errs.append("timeline.total must be 8 to 60 seconds")
    if not isinstance(scene.get("fig"), int) or isinstance(scene.get("fig"), bool):
        errs.append("fig must be a whole number")
    from .style import themes
    if scene.get("theme", "house") not in themes():
        errs.append(f"theme must be one of: {', '.join(themes())}")
    led = str(scene.get("ledger", ""))
    if Path(led).is_absolute() or Path(led).drive or Path(led).anchor or ".." in Path(led).parts or "\\" in led or ":" in led:
        errs.append("ledger must be a path inside the scene folder")
    return errs


def build(scene_path, root=None) -> Model:
    scene_path = Path(scene_path).resolve()
    scene = load_scene(scene_path)
    errs = validate(scene)
    if errs:
        raise SpecError("; ".join(errs))
    lpath = (scene_path.parent / scene["ledger"]).resolve()
    try:
        lpath.relative_to(scene_path.parent)
    except ValueError:
        raise SpecError("ledger must be a path inside the scene folder")
    ledger = Ledger.load(lpath, root)
    root = ledger.root
    m = Model(scene, scene_path, root, ledger, None, [])
    m.problems += [f"ledger: {p}" for p in ledger.verify()]
    ledger.used = set()

    cam_spec = scene.get("camera", {})
    radial = float(scene.get("scale", {}).get("radial", 1.0))
    cam = G.Camera(cam_spec.get("bearing", 40), cam_spec.get("elevation", 22), radial)
    m.cam = cam
    if radial != 1.0:
        ledger.add_figure_param("radial_scale", radial, "Widths drawn this many times true scale", scene_path,
                                '"radial"', root)
    ledger.add_figure_param("fig_number", scene["fig"], "Figure number", scene_path, '"fig"', root)

    st = scene.get("states") or {"options": [{"id": "only"}], "default": "only"}
    m.states = [o["id"] for o in st["options"]]
    default = st.get("default", m.states[0])
    if default not in m.states:
        raise SpecError(f"default state '{default}' is not an option")
    parts = scene["parts"]
    parts_by_id = {p["id"]: p for p in parts}

    # mode rules
    mode = scene["mode"]
    if mode == "real-object":
        for p in parts:
            lit = _literal_fields(p)
            sch = set(p.get("schematic_fields", []))
            if p.get("form") == "schematic":
                continue
            left = [f for f in lit if f not in sch]
            if p.get("schematic_fields") and not p.get("schematic_note"):
                m.problems.append(f"real-object: part '{p['id']}' has schematic fields but no schematic_note for the caption")
            if left:
                m.problems.append(f"real-object: part '{p['id']}' types {', '.join(left)} as bare numbers; "
                                  "reference ledger claims, or mark the part or field schematic")

    # camera fit on every state's solids
    pts = []
    shapes_by_state = {}
    for s in m.states:
        shapes = {}
        for p in parts:
            if p.get("states") and s not in p["states"]:
                continue
            try:
                sh = _shape(p, ledger, s)
            except (LedgerError, KeyError, TypeError, ValueError, ArithmeticError, SyntaxError) as e:
                raise SpecError(f"part {p['id']}: {e}")
            shapes[p["id"]] = sh
            if sh and sh["kind"] == "lathe":
                for z, r in ((sh["z"][0], sh["ro"][0]), (sh["z"][1], sh["ro"][1])):
                    for a in range(0, 360, 15):
                        pts.append((r * math.cos(a * G.RAD), r * math.sin(a * G.RAD), z))
            elif sh and sh["kind"] == "box":
                pts += [(x, y, z) for x in sh["x"] for y in sh["y"] for z in sh["z"]]
        shapes_by_state[s] = shapes
    # every text first (they mark which claims are shown), then the frame they leave for the figure
    m.default = default
    label_specs = []
    for lab in scene.get("labels", []):
        per_state = bool(lab.get("states")) or "$s" in json.dumps(lab)
        for s in ((lab.get("states") or m.states) if per_state else [default]):
            label_specs.append((Label(lab["part"], spans_of(lab["text"], ledger, s), (), lab.get("side", "left"),
                                      s if per_state else ""), lab))
    T = {}
    T["title"] = spans_of(scene["title"], ledger)
    T["lead"] = spans_of(scene.get("lead", ""), ledger) if scene.get("lead") else []
    T["fig"] = [("fig_number", "Fig " + str(scene["fig"]))]
    for i, r in enumerate(scene.get("readouts", [])):
        for s in m.states:
            T[f"readout{i}:{s}"] = spans_of(r["text"], ledger, s)
            if r.get("big"):
                T[f"readoutbig{i}:{s}"] = spans_of(r["big"], ledger, s)
    T["state_label"] = spans_of(st.get("label", ""), ledger) if st.get("label") else []
    for o in st["options"]:
        if o.get("text"):
            T[f"option:{o['id']}"] = spans_of(o["text"], ledger, o["id"])
    for i, lg in enumerate(scene.get("legend", [])):
        T[f"legend{i}"] = spans_of(lg["text"], ledger)
    T["caption"] = caption_spans(m, scene, ledger, parts)
    m.texts = T
    chip = "Illustrative" if mode == "concept" else "Real object"
    m.frame = L.frame(T["title"], T["lead"], T["caption"], chip, bool(scene.get("legend")))
    cam.fit(pts, tuple(m.frame["figure_box"]))

    # items per state
    for s in m.states:
        shapes = shapes_by_state[s]
        items = []
        for p in parts:
            if p.get("states") and s not in p["states"]:
                continue
            k = p["kind"]
            mat = p.get("material", "metal")
            from .style import MATERIALS
            op = MATERIALS.get(mat, (0, 0, 0, 0, 1.0))[4]
            cut = None
            if p.get("cut"):
                half = float(p.get("cut_deg", 180)) / 2
                cut = (cam.bearing + half, cam.bearing + 360 - half)
            if k == "lathe":
                z0, z1, ro0, ro1, ri0, ri1 = lathe_dims(p, ledger, s)
                items += G.lathe(p["id"], cam, z0, z1, ro0, ro1, ri0, ri1, int(p.get("segments", 48)), cut, mat, op, s)
            elif k == "beam":
                z0, z1 = _resolve(p["z"], ledger, s)
                r0, r1 = _resolve(p["r"], ledger, s)
                items += G.lathe(p["id"], cam, z0, z1, r0, r1, 0, 0, int(p.get("segments", 48)), None, mat, op, s)
            elif k == "box":
                sh = shapes[p["id"]]
                items += G.box(p["id"], cam, *sh["x"], *sh["y"], *sh["z"], mat, op, s)
            elif k == "rays":
                rays, segs = build_rays(p, ledger, s, shapes, cam, parts_by_id)
                m.rays[s] = rays
                items += segs
        G.shade(items, cam)
        ordered, rep = paint_order(items, cam)
        m.items[s] = ordered
        m.order_reports[s] = rep
        aud = audit_order(ordered, cam)
        aud["cycles"] = rep["cycle_items"]
        m.audit.setdefault("order", {})[s] = aud
        if rep["cycle_items"]:
            m.problems.append(f"order [{s}]: {rep['cycle_items']} items interlock ({', '.join(rep['cycle_parts'])}); "
                              "split a part so it can be ordered")
        if aud["violations"]:
            m.problems.append(f"order [{s}]: {len(aud['violations'])} overlaps drawn in the wrong depth order")

        # physical checks
        phys = {pid: sh for pid, sh in shapes.items() if sh and parts_by_id[pid].get("physical", True)}
        ids = sorted(phys)
        clash, links = [], {i: set() for i in ids}
        for i, a in enumerate(ids):
            for b in ids[i + 1:]:
                ga, gb = parts_by_id[a].get("group"), parts_by_id[b].get("group")
                if interferes(phys[a], phys[b]) and not (ga and ga == gb):
                    clash.append([a, b])
                if touches(phys[a], phys[b]):
                    links[a].add(b)
                    links[b].add(a)
        seen, components = set(), []
        for i in ids:
            if i in seen:
                continue
            comp, stack = [], [i]
            while stack:
                x = stack.pop()
                if x in seen:
                    continue
                seen.add(x)
                comp.append(x)
                stack += sorted(links[x] - seen)
            components.append(sorted(comp))
        loose = []
        for comp in components:
            if not any(parts_by_id[x].get("ground") or parts_by_id[x].get("floating") for x in comp):
                loose.append(comp)
        m.audit.setdefault("physical", {})[s] = {"interference": clash, "components": components, "unsupported": loose}
        for a, b in clash:
            m.problems.append(f"geometry [{s}]: {a} and {b} pass through each other")
        for comp in loose:
            m.problems.append(f"geometry [{s}]: {', '.join(comp)} rest on nothing; touch a part, or mark one "
                              "'ground' or 'floating' with the reason")

        # asserts
        for a in scene.get("asserts", []):
            names = {}
            for pid, sh in shapes.items():
                if sh and sh["kind"] == "lathe":
                    names[f"{pid}_z0"], names[f"{pid}_z1"] = sh["z"]
            for k2, v in a.get("claims", {}).items():
                names[k2] = float(ledger.value(v.replace("$s", s)))
            try:
                ok = safe_eval(a["expr"], names) >= 0
            except (LedgerError, ArithmeticError, ValueError, TypeError, SyntaxError) as e:
                ok, a = False, dict(a, why=str(e))
            m.audit.setdefault("asserts", []).append({"state": s, "expr": a["expr"], "ok": ok, "text": a.get("text", "")})
            if not ok:
                m.problems.append(f"assert [{s}]: {a.get('text') or a['expr']} fails")

        # rays end on something
        for r in m.rays.get(s, []):
            if r["class"] != "escapes" and not r["hits"]:
                m.problems.append(f"rays [{s}]: a ray ends in the air")

    # labels: anchors now that the camera is placed
    for lab, spec in label_specs:
        lab.at = _anchor(spec, ledger, lab.state or default, cam)
        m.labels.append(lab)
    _check_anchors(m)
    if mode == "concept" and ILLUSTRATIVE not in plain(T["caption"]):
        m.problems.append("concept mode: the caption must carry the illustrative line")
    return m


def caption_spans(m, scene, ledger, parts):
    out = []
    if scene["mode"] == "concept":
        out.append(("lit", ILLUSTRATIVE + " "))
    if scene.get("caption"):
        out += spans_of(scene["caption"], ledger)
        out.append(("lit", " "))
    if scene["mode"] == "real-object":
        sch = [p.get("name", p["id"]) for p in parts if p.get("form") == "schematic"]
        sch += [p["schematic_note"] for p in parts if p.get("schematic_fields") and p.get("schematic_note")]
        if sch:
            out.append(("lit", "Shape only: " + ", ".join(sch) + ". "))
        if float(scene.get("scale", {}).get("radial", 1.0)) != 1.0:
            out += [("lit", "Widths drawn "), ("radial_scale", ledger.display("radial_scale")),
                    ("lit", " times; heights to scale. ")]
    if any(ledger.is_open(c) for c in sorted(ledger.used) if c in ledger.claims):
        out.append(("lit", OPEN_MARK + " Assumed; not published. "))
    out.append(("lit", "Every number traces to the sources."))
    for kind, txt in out:
        if kind == "lit" and re.search(r"\d", txt):
            raise SpecError("caption literal carries a number")
    return out


def _anchor(lab, ledger, state, cam):
    """A label anchor: "at" is a world point; "at_cyl" is radius, angle and height on the vertical axis, with the
    angle named relative to the view (front, back, left or right section plane) or given in degrees."""
    if "at" in lab:
        return tuple(_resolve(lab["at"], ledger, state))
    c = lab["at_cyl"]
    r, z = _resolve(c["r"], ledger, state), _resolve(c["z"], ledger, state)
    names = {"front": 0.0, "back": 180.0, "right": 90.0, "left": 270.0}
    ang = c.get("angle", "front")
    deg = cam.bearing + names[ang] if ang in names else float(ang)
    return (r * math.cos(deg * G.RAD), r * math.sin(deg * G.RAD), z)


def _check_anchors(m: Model):
    """Each label's anchor must land on a visible face of its own part (the top item under that screen point)."""
    bad = []
    for lab in m.labels:
        states = [lab.state] if lab.state else m.states
        for s in states:
            sx, sy = m.cam.project(lab.at)
            lab.anchor2 = (sx, sy)
            top, own = None, False
            for it in m.items[s]:
                if it.kind != "poly":
                    continue
                inside = _point_in(sx, sy, ccw(it.s2))
                if inside and it.part == lab.part:
                    own = True
                if inside and it.opacity >= 0.5:
                    top = it.part
            translucent = all(it.opacity < 0.5 for it in m.items[s] if it.part == lab.part and it.kind == "poly")
            if translucent and own:
                continue
            if top != lab.part:
                bad.append(f"label for '{lab.part}' [{s}] points at {top or 'empty space'}")
    m.audit["anchors"] = bad
    m.problems += [f"labels: {b}" for b in bad]


def _point_in(x, y, poly):
    for i in range(len(poly)):
        a, b = poly[i], poly[(i + 1) % len(poly)]
        if (b[0] - a[0]) * (y - a[1]) - (b[1] - a[1]) * (x - a[0]) < -1e-9:
            return False
    return True
