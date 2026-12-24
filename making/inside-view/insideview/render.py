"""Model to SVG, the interactive HTML page, the print page and SOURCES.md. Pure string building, deterministic."""
from __future__ import annotations

import html
import json
import math
from collections import defaultdict

from .geometry import dot
from .scene import plain
from .style import Style, RAY_COLORS, contrast

from .layout import (BIG_PX, BODY_PX, CANVAS as _CANVAS, CAPTION_PX, CHAR_W, CHIP_PX, COLS, FIG_PX, GAP, LABEL_PX,
                     LH, TITLE_PX, chip_width, wrap)


def esc(s):
    return html.escape(s, quote=True)


def f1(v):
    s = "%.1f" % v
    return "0" if s in ("-0.0", "0.0") else s.rstrip("0").rstrip(".")


def text_el(lines, x, y, size, cls, anchor="start", weight=None):
    out = [f'<text x="{f1(x)}" y="{f1(y)}" class="{cls}" font-size="{size}" text-anchor="{anchor}"'
           + (f' font-weight="{weight}"' if weight else "") + ">"]
    for i, ln in enumerate(lines):
        out.append(f'<tspan x="{f1(x)}" dy="{0 if i == 0 else f1(size * LH)}">')
        out += [f'<tspan data-c="{esc(k)}">{esc(t)}</tspan>' for k, t in ln]
        out.append("</tspan>")
    out.append("</text>")
    return "".join(out)


# ---------------------------------------------------------------- figure items

def _edge_key(a, b):
    ka = tuple(round(x, 4) for x in a)
    kb = tuple(round(x, 4) for x in b)
    return (ka, kb) if ka <= kb else (kb, ka)


def outlines(items):
    """Outline edges per item index: boundary of each part's visible faces, and creases sharper than 25 degrees."""
    owners = defaultdict(list)
    for idx, it in enumerate(items):
        if it.kind != "poly" or it.material == "beam":
            continue
        n = len(it.q)
        for i in range(n):
            owners[(it.part, _edge_key(it.q[i], it.q[(i + 1) % n]))].append((idx, i))
    out = defaultdict(list)
    cos25 = math.cos(math.radians(25))
    for (part, _), lst in owners.items():
        draw = len(lst) == 1
        if len(lst) == 2:
            a, b = items[lst[0][0]], items[lst[1][0]]
            draw = dot(a.normal, b.normal) < cos25
        if draw:
            idx, i = max(lst)                 # drawn with the later item, so nearer faces still cover it
            it = items[idx]
            out[idx].append((it.s2[i], it.s2[(i + 1) % len(it.s2)]))
    return out


def figure_items(model, state, style, hexmode, classes):
    items = model.items[state]
    builds = {p["id"]: p.get("build", 0) for p in model.scene["parts"]}
    ol = outlines(items)
    out, ray_len = [], defaultdict(float)
    for idx, it in enumerate(items):
        b = builds.get(it.part, 0)
        if it.kind == "poly":
            c = style.cls(it.material, it.tone, it.role)
            classes.add(c)
            d = "M" + "L".join(f"{f1(x)} {f1(y)}" for x, y in it.s2) + "Z"
            op = f' fill-opacity="{style.opacity(it.material)}"' if style.opacity(it.material) < 1 else ""
            seam = "" if style.opacity(it.material) < 1 else " sm"
            fill = f' fill="{style.class_hex(c)}"' + (f' stroke="{style.class_hex(c)}"' if seam else "") if hexmode else ""
            out.append(f'<path d="{d}" class="{c}{seam}" data-p="{b}"{op}{fill}/>')
            for (x0, y0), (x1, y1) in ol.get(idx, []):
                out.append(f'<path d="M{f1(x0)} {f1(y0)}L{f1(x1)} {f1(y1)}" class="ol ol-{it.material}" data-p="{b}"/>')
        else:
            (x0, y0), (x1, y1) = it.s2
            key = (it.meta["ray"],)
            o = ray_len[key]
            seg = math.hypot(x1 - x0, y1 - y0)
            ray_len[key] = o + seg
            fade = ""
            if it.meta.get("fade"):
                k = it.meta["piece"] / max(1, it.meta["pieces"] - 1)
                fade = f' opacity="{f1(max(0.0, 1 - k) * 100 / 100)}"' if k > 0 else ""
            d = f"M{f1(x0)} {f1(y0)}L{f1(x1)} {f1(y1)}"
            out.append(f'<g class="ray r-{it.role}" data-p="{b}"{fade}><path d="{d}" class="rl"/>'
                       f'<path d="{d}" class="rd" data-o="{f1(o)}"/></g>')
    return out


# ---------------------------------------------------------------- labels

def place_labels(model, labels_by_side, fixed=None):
    """Lay out label blocks beside the figure: each as near its anchor height as a free slot allows.

    Blocks already placed (fixed) never move. Each new block takes the free y nearest its anchor inside the
    figure band, so the result does not depend on how many labels came before it in the spec.
    """
    band = model.frame["body"]
    top, bottom = band[0] + LABEL_PX, band[1]
    placed = []
    for side, labs in labels_by_side.items():
        x0, x1 = COLS[side]
        taken = [(b["y"] - LABEL_PX, b["y"] - LABEL_PX + b["h"]) for b in (fixed or []) if b["side"] == side]
        if not taken:
            placed += _stack(labs, side, top, bottom)
            continue
        for lab in sorted(labs, key=lambda l: (l.anchor2[1], l.part)):
            lines = wrap(lab.spans, x1 - x0, LABEL_PX)
            h = len(lines) * LABEL_PX * LH
            want = lab.anchor2[1] + LABEL_PX * 0.35
            cands = [want] + [t1 + 14 + LABEL_PX for _, t1 in taken] + [t0 - 14 - h + LABEL_PX for t0, _ in taken]
            cands = sorted({round(c, 3) for c in cands}, key=lambda c: (abs(c - want), c))
            y = None
            for c in cands:
                lo, hi = c - LABEL_PX, c - LABEL_PX + h
                if c < top or hi > bottom:
                    continue
                if all(hi + 14 <= t0 or lo >= t1 + 14 for t0, t1 in taken):
                    y = c
                    break
            if y is None:
                y = min(max(want, top), bottom - h + LABEL_PX)
            taken.append((y - LABEL_PX, y - LABEL_PX + h))
            placed.append({"side": side, "lab": lab, "lines": lines, "h": h, "y": y})
    return placed


def _stack(labs, side, top, bottom):
    """Keep the anchors' top-to-bottom order: push blocks down to clear each other, then up from the bottom."""
    x0, x1 = COLS[side]
    blocks = []
    for lab in sorted(labs, key=lambda l: (l.anchor2[1], l.part)):
        lines = wrap(lab.spans, x1 - x0, LABEL_PX)
        blocks.append({"side": side, "lab": lab, "lines": lines, "h": len(lines) * LABEL_PX * LH,
                       "y": max(top, lab.anchor2[1] + LABEL_PX * 0.35)})
    for i in range(1, len(blocks)):
        blocks[i]["y"] = max(blocks[i]["y"], blocks[i - 1]["y"] + blocks[i - 1]["h"] + 14)
    if blocks and blocks[-1]["y"] - LABEL_PX + blocks[-1]["h"] > bottom:
        blocks[-1]["y"] = bottom - blocks[-1]["h"] + LABEL_PX
        for i in range(len(blocks) - 2, -1, -1):
            blocks[i]["y"] = min(blocks[i]["y"], blocks[i + 1]["y"] - blocks[i]["h"] - 14)
    return blocks


def leader_path(b):
    side = b["side"]
    x0, x1 = COLS[side]
    lx = x1 + 12 if side == "left" else x0 - 12
    ex = lx + (14 if side == "left" else -14)
    ly = b["y"] - LABEL_PX * 0.35
    return [(lx, ly), (ex, ly), b["lab"].anchor2]


def _cross(p1, p2, p3, p4):
    def o(a, b, c):
        v = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
        return 0 if abs(v) < 1e-9 else (1 if v > 0 else -1)
    return o(p1, p2, p3) * o(p1, p2, p4) < 0 and o(p3, p4, p1) * o(p3, p4, p2) < 0


def leader_crossings(blocks):
    """Pairs of leader lines that cross: a reader can follow the wrong one."""
    out = []
    for i in range(len(blocks)):
        a = leader_path(blocks[i])
        for b_ in blocks[i + 1:]:
            b = leader_path(b_)
            if any(_cross(a[j], a[j + 1], b[k], b[k + 1]) for j in range(len(a) - 1) for k in range(len(b) - 1)):
                out.append(sorted([blocks[i]["lab"].part, b_["lab"].part]))
    return out


def label_svg(b, primary_hex_attr=""):
    lab, side = b["lab"], b["side"]
    x0, x1 = COLS[side]
    tx, anchor = (x1, "end") if side == "left" else (x0, "start")
    ty = b["y"]
    lx = x1 + 12 if side == "left" else x0 - 12
    ex = lx + (14 if side == "left" else -14)
    ax, ay = lab.anchor2
    ly = ty - LABEL_PX * 0.35
    return (f'<g class="lab" data-part="{esc(lab.part)}">'
            f'<path class="leader" d="M{f1(lx)} {f1(ly)}L{f1(ex)} {f1(ly)}L{f1(ax)} {f1(ay)}"/>'
            f'<circle class="pin" cx="{f1(ax)}" cy="{f1(ay)}" r="5"/>'
            + text_el(b["lines"], tx, ty, LABEL_PX, "tl", anchor) + "</g>")


# ---------------------------------------------------------------- whole figure

def svg(model, hexmode=False, state_only=None):
    st = Style(model.scene.get("theme", "house"))
    W, H = _CANVAS
    T = model.texts
    classes = set()
    parts = []
    full = COLS["full"]
    # header
    fr = model.frame
    parts.append(text_el([T["fig"]], full[0], 96, FIG_PX, "fig", weight=600))
    chip = "Illustrative" if model.scene["mode"] == "concept" else "Real object"
    cw = chip_width(chip)
    parts.append(f'<g class="chip"><rect x="{f1(full[1] - cw)}" y="64" width="{f1(cw)}" height="46" rx="23" class="chipbg"/>'
                 + text_el([[("lit", chip)]], full[1] - cw / 2, 97, CHIP_PX, "chipt", "middle", 600) + "</g>")
    parts.append(text_el(fr["title"], full[0], fr["title_y"], TITLE_PX, "title", weight=600))
    if fr["lead"]:
        parts.append(text_el(fr["lead"], full[0], fr["lead_y"], BODY_PX, "lead"))

    states = [state_only] if state_only else model.states
    shared = [l for l in model.labels if not l.state]
    fixed = place_labels(model, {s: [l for l in shared if l.side == s] for s in ("left", "right")})
    fig_layers, label_layers, panel_layers = [], [], []
    for s in states:
        body = "".join(figure_items(model, s, st, hexmode, classes))
        fig_layers.append(f'<g class="st" data-st="{s}">{body}</g>')
        mine = [l for l in model.labels if l.state == s]
        placed = place_labels(model, {side: [l for l in mine if l.side == side] for side in ("left", "right")}, fixed)
        model.audit.setdefault("leaders", {})[s] = leader_crossings(fixed + placed)
        label_layers.append(f'<g class="st" data-st="{s}">' + "".join(label_svg(b) for b in placed) + "</g>")
        panel_layers.append(f'<g class="st" data-st="{s}">' + panel_state(model, s) + "</g>")
    parts.append('<g id="fig">' + "".join(fig_layers) + "</g>")
    parts.append('<g id="labels">' + "".join(label_svg(b) for b in fixed) + "".join(label_layers) + "</g>")
    parts.append('<g id="panel">' + panel_static(model) + "".join(panel_layers) + "</g>")
    parts.append(legend_row(model))
    parts.append(text_el(fr["caption"], full[0], fr["cap_y"], CAPTION_PX, "cap"))

    css = svg_css(st, classes, hexmode)
    title = esc(plain(T["fig"]) + ". " + plain(T["title"]))
    head = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" role="img" '
            f'aria-label="{title}" class="insideview" data-default="{model.default}">')
    return head + f"<title>{title}</title><style>{css}</style>" + \
        f'<rect class="bg" x="0" y="0" width="{W}" height="{H}"/>' + "".join(parts) + "</svg>", st


def panel_layout(model):
    """Panel rows top to bottom: state label, option buttons, then per state the readouts, then the legend.

    The legend sits under the tallest state's readouts, so it never moves when the state changes."""
    x0, x1 = COLS["panel"]
    T = model.texts
    y = model.frame["body"][0] + BODY_PX
    rows = {"x0": x0, "x1": x1}
    if T.get("state_label"):
        rows["state_label"] = (wrap(T["state_label"], x1 - x0, BODY_PX), y)
        y += (len(rows["state_label"][0]) - 1) * BODY_PX * LH + 22
    opts = model.scene.get("states", {}).get("options", [])
    if len(opts) > 1:
        rows["options"] = y
        y += 58 + GAP + 10
    rows["readouts_y"] = y
    tallest = y
    per = {}
    for s in model.states:
        yy, els = y, []
        for i, _ in enumerate(model.scene.get("readouts", [])):
            big = T.get(f"readoutbig{i}:{s}")
            if big:
                els.append(("big", [big], yy + BIG_PX * 0.8))
                yy += BIG_PX * 0.8 + 18 + BODY_PX
            lines = wrap(T[f"readout{i}:{s}"], x1 - x0, BODY_PX)
            els.append(("ro", lines, yy))
            last = yy + (len(lines) - 1) * BODY_PX * LH + 0.3 * BODY_PX     # bottom of the last line's descenders
            yy += (len(lines) - 1) * BODY_PX * LH + BODY_PX + GAP
            tallest = max(tallest, last)
        per[s] = els
    rows["per_state"] = per
    rows["bottom"] = tallest
    if tallest > model.frame["panel_bottom"]:
        _flag(model, "layout: the panel text runs into the caption; shorten the readouts")
    return rows


def panel_static(model):
    P = panel_layout(model)
    x0, x1 = P["x0"], P["x1"]
    T = model.texts
    out = []
    if "state_label" in P:
        out.append(text_el(P["state_label"][0], x0, P["state_label"][1], BODY_PX, "plab"))
    opts = model.scene.get("states", {}).get("options", [])
    if "options" in P:
        y = P["options"]
        gap = 16
        bw = (x1 - x0 - gap * (len(opts) - 1)) / len(opts)
        for i, o in enumerate(opts):
            bx = x0 + i * (bw + gap)
            lines = [T.get(f"option:{o['id']}", [("lit", o["id"])])]
            out.append(f'<g class="opt" data-opt="{o["id"]}" role="button" tabindex="0">'
                       f'<rect x="{f1(bx)}" y="{f1(y)}" width="{f1(bw)}" height="58" rx="14" class="optbg"/>'
                       + text_el(lines, bx + bw / 2, y + 39, BODY_PX, "optt", "middle", 600) + "</g>")
    return "".join(out)


def _flag(model, msg):
    if msg not in model.problems:
        model.problems.append(msg)


def legend_row(model):
    """One row of ray keys above the caption, spaced by estimated text length (the page check measures)."""
    y = model.frame.get("legend_y")
    if y is None:
        return ""
    x = COLS["full"][0]
    out = []
    for i, item in enumerate(model.scene.get("legend", [])):
        spans = model.texts[f"legend{i}"]
        out.append(f'<g class="leg r-{item.get("ray", "")}"><path d="M{f1(x)} {f1(y - 9)}L{f1(x + 44)} {f1(y - 9)}" class="rl"/>'
                   f'<path d="M{f1(x)} {f1(y - 9)}L{f1(x + 44)} {f1(y - 9)}" class="rd" style="stroke-dashoffset:0"/></g>')
        out.append(text_el([spans], x + 58, y, BODY_PX, "legt"))
        x += 58 + len(plain(spans)) * CHAR_W * BODY_PX + 56
    if x - 56 > COLS["right"][1]:
        _flag(model, "layout: the legend row runs under the panel; shorten the legend")
    return "".join(out)


def panel_state(model, s):
    P = panel_layout(model)
    out = []
    for kind, lines, y in P["per_state"][s]:
        size, w = (BIG_PX, 600) if kind == "big" else (BODY_PX, None)
        out.append(text_el(lines, P["x0"], y, size, kind, weight=w))
    return "".join(out)


def svg_css(st, classes, hexmode):
    h = st.hex
    v = (lambda k: h(k)) if hexmode else (lambda k: f"var(--color-{_kebab(k)})")
    font = st.font()
    rays = "".join(f".r-{k} .rl{{stroke:{v(c)}}}.r-{k} .rd{{stroke:{v(c)}}}" for k, c in RAY_COLORS.items())
    base = (f".insideview{{font-family:'{font}',sans-serif}}.insideview text{{white-space:pre}}"
            f".bg{{fill:{v('page')}}}.fig{{fill:{v('primary')}}}.title{{fill:{v('primary')}}}.lead{{fill:{v('textSoft')}}}"
            f".tl{{fill:{v('text')}}}.cap{{fill:{v('textSoft')}}}.plab{{fill:{v('textSoft')}}}.ro{{fill:{v('text')}}}"
            f".big{{fill:{v('primary')}}}.legt{{fill:{v('text')}}}.chipbg{{fill:{v('chipBg')}}}.chipt{{fill:{v('primary')}}}"
            f".optbg{{fill:{v('card')};stroke:{v('line')};stroke-width:2}}.optt{{fill:{v('primary')}}}"
            f".opt{{cursor:pointer}}.opt.on .optbg{{fill:{v('primary')};stroke:{v('primary')}}}.opt.on .optt{{fill:{v('onPrimary')}}}"
            f".opt:focus{{outline:none}}.opt:focus-visible .optbg{{stroke:{v('accent')};stroke-width:4}}"
            f".sm{{stroke-width:.6;stroke-linejoin:round}}"
            f".ol{{fill:none;stroke:{v('primary')};stroke-opacity:.55;stroke-width:1.3;stroke-linecap:round}}"
            f".ol-glass,.ol-lens{{stroke:{v('accent')};stroke-opacity:.8}}"
            f".leader{{fill:none;stroke:{v('primary')};stroke-width:1.6;stroke-opacity:.75}}"
            f".pin{{fill:{v('primary')};stroke:{v('page')};stroke-width:2}}"
            f".rl{{fill:none;stroke-width:1.6;stroke-opacity:.35}}.rd{{fill:none;stroke-width:6;stroke-linecap:round;"
            f"stroke-dasharray:0.1 26}}" + rays)
    if hexmode:
        shades = "".join(f".{c}{{fill:{st.class_hex(c)}}}.{c}.sm{{stroke:{st.class_hex(c)}}}" for c in sorted(classes))
    else:
        shades = st.class_css(classes) + "".join(
            f".{c}.sm{{stroke:color-mix(in srgb,var(--color-{_kebab(_mat(c)[1])}) {c.split('-')[2]}%,"
            f"var(--color-{_kebab(_mat(c)[0])}))}}" for c in sorted(classes))
    return base + shades


def _mat(c):
    from .style import MATERIALS
    return MATERIALS[c.split("-")[1]]


def _kebab(s):
    return "".join("-" + c.lower() if c.isupper() else c for c in s)


# ---------------------------------------------------------------- pages

def timeline(model):
    builds = sorted({p.get("build", 0) for p in model.scene["parts"]})
    tl = model.scene.get("timeline", {})
    total = float(tl.get("total", 20.0))
    step, dur = 0.26, 0.6
    build = {str(b): [round(0.2 + i * step, 3), round(0.2 + i * step + dur, 3)] for i, b in enumerate(builds)}
    built = 0.2 + (len(builds) - 1) * step + dur
    others = [s for s in model.states if s != model.default]
    fade = 0.8
    sched = []
    hold0 = built + 3.0
    if others:
        span = (total - hold0 - fade * (len(others) + 1) - 1.5) / len(others)
        if span < 1.5:
            _flag(model, f"timeline: {total:g} s leaves under 1.5 s per state; raise timeline.total")
            span = 1.5
        t = hold0
        sched.append([model.default, 0.0, round(t, 3)])
        for s in others:
            sched.append([s, round(t + fade, 3), round(t + fade + span, 3)])
            t = t + fade + span
        sched.append([model.default, round(t + fade, 3), total + 1])
    else:
        sched.append([model.default, 0.0, total + 1])
    return {"total": total, "build": build, "built": round(built, 3), "labels": [round(built - 0.2, 3), round(built + 0.5, 3)],
            "states": sched, "fade": fade, "speed": 70.0, "period": 26.1, "default": model.default,
            "states_all": model.states}


PAGE_JS = r"""
(function(){
const TL = %TL%;
const svg = document.querySelector('svg.insideview');
const ease = x => x <= 0 ? 0 : x >= 1 ? 1 : x * x * (3 - 2 * x);
const byP = {};
svg.querySelectorAll('#fig [data-p]').forEach(el => { (byP[el.dataset.p] = byP[el.dataset.p] || []).push(el); });
const stFig = {}, stLab = {}, stPan = {};
for (const g of svg.querySelectorAll('#fig > .st')) stFig[g.dataset.st] = g;
for (const g of svg.querySelectorAll('#labels > .st')) stLab[g.dataset.st] = g;
for (const g of svg.querySelectorAll('#panel > .st')) stPan[g.dataset.st] = g;
const dots = {};
for (const s in stFig) dots[s] = Array.from(stFig[s].querySelectorAll('.rd'));
const opts = Array.from(svg.querySelectorAll('.opt'));
const shared = Array.from(svg.querySelectorAll('#labels > .lab'));
const last = {};
let manual = null;
function weights(t) {
  const w = {}; for (const s of TL.states_all) w[s] = 0;
  if (manual) { w[manual] = 1; return w; }
  for (let i = 0; i < TL.states.length; i++) {
    const [s, a, b] = TL.states[i];
    let v = 0;
    if (t >= a && t <= b) v = 1;
    else if (t > b && i + 1 < TL.states.length && t < TL.states[i + 1][1]) v = 1 - ease((t - b) / TL.fade);
    else if (t < a && i > 0 && t > TL.states[i - 1][2]) v = ease((t - TL.states[i - 1][2]) / TL.fade);
    w[s] = Math.max(w[s], v);
  }
  return w;
}
function set(el, k, v) { const key = k; if (el['_' + key] !== v) { el['_' + key] = v; el.style.setProperty(k, v); } }
function seek(t, flowT) {
  const ft = flowT === undefined ? t : flowT;
  for (const b in TL.build) {
    const [a, z] = TL.build[b];
    const e = ease((t - a) / (z - a));
    const val = e.toFixed(3);
    if (last[b] === val) continue;
    last[b] = val;
    for (const el of byP[b] || []) {
      el.style.opacity = val;
      el.style.transform = e >= 1 ? '' : 'translate(0px,' + (-36 * (1 - e)).toFixed(2) + 'px)';
    }
  }
  const lab = ease((t - TL.labels[0]) / (TL.labels[1] - TL.labels[0]));
  const w = weights(t);
  for (const s in stFig) {
    set(stFig[s], 'opacity', w[s].toFixed(3));
    set(stLab[s], 'opacity', (w[s] * lab).toFixed(3));
    set(stPan[s], 'opacity', (w[s] * lab).toFixed(3));
    stFig[s].style.display = w[s] > 0 ? '' : 'none';
    if (w[s] > 0) for (const d of dots[s]) set(d, 'stroke-dashoffset', ((+d.dataset.o - ft * TL.speed) % TL.period).toFixed(2));
  }
  for (const el of shared) set(el, 'opacity', lab.toFixed(3));
  set(svg.querySelector('#panel'), 'opacity', '1');
  let top = TL.default, best = -1;
  for (const s in w) if (w[s] > best) { best = w[s]; top = s; }
  for (const o of opts) o.classList.toggle('on', o.dataset.opt === top);
}
window.TOTAL = TL.total;
window.seek = seek;
window.__static = function(s) { manual = s || TL.default; seek(TL.total, 0); return manual; };
window.__auto = function() { manual = null; };
const reduce = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
let start = null, flow0 = null, visible = true;
if ('IntersectionObserver' in window) new IntersectionObserver(es => { visible = es[0].isIntersecting; }).observe(svg);
function choose(s) { manual = s; }
for (const o of opts) {
  o.addEventListener('click', () => choose(o.dataset.opt));
  o.addEventListener('keydown', e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); choose(o.dataset.opt); } });
}
document.addEventListener('keydown', e => {
  if (e.key !== 'ArrowRight' && e.key !== 'ArrowLeft') return;
  const i = TL.states_all.indexOf(manual || TL.default);
  const n = TL.states_all.length;
  choose(TL.states_all[(i + (e.key === 'ArrowRight' ? 1 : n - 1)) % n]);
});
if (location.hash === '#static' || reduce) { window.__static(TL.default); return; }
function frame(now) {
  if (start === null) start = now;
  const el = (now - start) / 1000;
  if (visible) seek(manual ? TL.total : el % TL.total, el);
  requestAnimationFrame(frame);
}
if (location.hash === '#drive') seek(0); else requestAnimationFrame(frame);
})();
"""


def page_html(model, sources_rows):
    svg_markup, st = svg(model)
    tl = json.dumps(timeline(model), separators=(",", ":"))
    title = esc(plain(model.texts["fig"]) + ". " + plain(model.texts["title"]))
    rows = "".join(
        f"<tr><td>{esc(r['id'])}: {esc(r['shown'])}</td><td>{esc(r['status'])}</td><td>{esc(r['text'])}</td>"
        f"<td><code>{esc(r['where'])}</code>" + (f"<br>{esc(formula_text(r['formula']))}" if r["formula"] else "") + "</td></tr>"
        for r in sources_rows)
    css = (st.font_css() + st.css_vars() +
           "html,body{margin:0;background:var(--color-page);color:var(--color-text);font-family:var(--font-body),sans-serif}"
           "svg.insideview{display:block;width:100%;height:auto;max-width:1920px;margin:0 auto}"
           ".sources{max-width:1760px;margin:24px auto 48px;padding:0 16px;font-size:16px;line-height:1.4}"
           ".sources h2{font-size:22px;font-weight:600;color:var(--color-primary);margin:0 0 12px}"
           ".sources table{border-collapse:collapse;width:100%}.sources td,.sources th{border-top:1px solid var(--color-line);"
           "padding:6px 8px;text-align:left;vertical-align:top}.sources th{color:var(--color-text-soft);font-weight:600}"
           ".sources code{font-family:var(--font-body),sans-serif;color:var(--color-text-soft);overflow-wrap:anywhere}")
    return ("<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">"
            "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
            f"<title>{title}</title><style>{css}</style></head><body>{svg_markup}"
            "<section class=\"sources\"><h2>Sources</h2><table><thead><tr><th>Claim: shown as</th><th>Status</th>"
            f"<th>What it is</th><th>Where it comes from</th></tr></thead><tbody>{rows}</tbody></table></section>"
            f"<script>{PAGE_JS.replace('%TL%', tl)}</script></body></html>")


def print_html(model, state):
    """The figure alone on one A4 landscape page."""
    svg_markup, st = svg(model, state_only=state)
    css = (st.font_css() + st.css_vars() +
           "@page{size:A4 landscape;margin:10mm}html,body{margin:0;background:var(--color-page);color:var(--color-text);"
           "font-family:var(--font-body),sans-serif}svg.insideview{display:block;width:277mm;height:auto}")
    title = esc(plain(model.texts["fig"]) + ". " + plain(model.texts["title"]))
    return ("<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">"
            f"<title>{title}</title><style>{css}</style></head><body>{svg_markup}"
            f"<script>for(const o of document.querySelectorAll('.opt'))o.classList.toggle('on',o.dataset.opt==='{state}');"
            "</script></body></html>")


def sources_print_html(model, sources_rows):
    """The sources list as a portrait A4 document that travels with the figure PDF."""
    st = Style(model.scene.get("theme", "house"))
    rows = "".join(
        f"<tr><td>{esc(r['id'])}: {esc(r['shown'])}</td><td>{esc(r['status'])}</td><td>{esc(r['text'])}</td>"
        f"<td>{esc(r['where'])}" + (f"<br>{esc(formula_text(r['formula']))}" if r["formula"] else "") + "</td></tr>"
        for r in sources_rows)
    css = (st.font_css() + st.css_vars() +
           "@page{size:A4;margin:16mm 14mm}html,body{margin:0;background:var(--color-page);color:var(--color-text);"
           "font-family:var(--font-body),sans-serif;font-size:11.5pt;line-height:1.35}"
           "h1{font-size:16pt;font-weight:600;color:var(--color-primary);margin:0 0 4pt}"
           "p{margin:0 0 10pt;color:var(--color-text-soft)}table{border-collapse:collapse;width:100%}"
           "td,th{border-top:0.75pt solid var(--color-line);padding:3pt 4pt;text-align:left;vertical-align:top}"
           "th{color:var(--color-text-soft);font-weight:600}td:last-child{overflow-wrap:anywhere;width:38%}")
    title = esc(plain(model.texts["fig"]) + ". " + plain(model.texts["title"]))
    return ("<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">"
            f"<title>Sources for {title}</title><style>{css}</style></head><body>"
            f"<h1>Sources for {title}</h1><p>Every number and named fact on the figure is one row. FACT rows were "
            "checked against the quoted line of the file named; DERIVED rows were recomputed; OPEN rows are assumptions "
            "our analysis made, marked with a dagger on the figure.</p>"
            "<table><thead><tr><th>Claim: shown as</th><th>Status</th>"
            f"<th>What it is</th><th>Where it comes from</th></tr></thead><tbody>{rows}</tbody></table></body></html>")


def formula_text(f):
    """A formula as a reader sees it: a minus sign, not a spaced hyphen (which reads as a dash)."""
    return (f or "").replace(" - ", " − ")


def sources_md(model, rows):
    out = [f"# Sources for {plain(model.texts['fig'])}: {plain(model.texts['title'])}", "",
           f"Mode: {model.scene['mode']}. Ledger: `{model.ledger.path.name}`. Every number and named fact on the figure "
           "is one row here. FACT rows were checked against the quoted line of the file named; DERIVED rows were "
           "recomputed and compared with the value a source states (or carry the reason none does); OPEN rows are "
           "assumptions our analysis made, marked with a dagger on the figure.", "",
           "| Claim | Shown as | Status | What it is | Where | Quote or formula |", "| :-- | :-- | :-- | :-- | :-- | :-- |"]
    for r in rows:
        q = formula_text(r["formula"]) or r["quote"]
        if r["check_exempt"]:
            q += f" (no stated value: {r['check_exempt']})"
        cells = [r["id"], r["shown"], r["status"] + (" (from an assumption)" if r["open"] and r["status"] == "DERIVED" else ""),
                 r["text"], f"`{r['where']}`" + (f" (origin: {r['origin']})" if r["origin"] else ""), q]
        out.append("| " + " | ".join(c.replace("|", "\\|") for c in cells) + " |")
    return "\n".join(out) + "\n"


def contrast_report(style):
    """Text color pairs used on the figure, with WCAG contrast; every pair must reach 4.5."""
    pairs = [("primary", "page"), ("text", "page"), ("textSoft", "page"), ("primary", "chipBg"),
             ("primary", "card"), ("onPrimary", "primary")]
    return [{"fg": a, "bg": b, "ratio": round(contrast(style.hex(a), style.hex(b)), 2)} for a, b in pairs]
