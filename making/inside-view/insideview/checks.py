"""Checks before handover that do not need the model: static page safety, voice, and the in-browser checks."""
from __future__ import annotations

import re

from .scene import plain

DASHES = ("—", "–")
_EXTERNAL = [
    re.compile(r"""(?:src|href|xlink:href)\s*=\s*["'](?!data:|#|javascript:void)""", re.I),
    re.compile(r"""url\(\s*['"]?(?!data:|#)""", re.I),
    re.compile(r"@import", re.I),
    re.compile(r"\b(?:fetch|XMLHttpRequest|WebSocket|EventSource|sendBeacon|navigator\.sendBeacon)\s*\(", re.I),
]
_ALLOWED_URLS = {"http://www.w3.org/2000/svg"}


def external_refs(text: str) -> list:
    """Anything in a built page that could reach outside the file: links, imports, network calls, URLs."""
    hits = []
    for rx in _EXTERNAL:
        hits += [m.group(0) for m in rx.finditer(text)]
    for m in re.finditer(r"https?://[^\s\"'<>)]+", text):
        if m.group(0) not in _ALLOWED_URLS:
            hits.append(m.group(0))
    return hits


def voice(model) -> list:
    """No em or en dashes anywhere the reader sees, and no tool-as-subject wording."""
    probs = []
    for name, spans in sorted(model.texts.items()):
        t = plain(spans)
        if any(d in t for d in DASHES):
            probs.append(f"voice: dash in {name}")
        if re.search(r"\bAI\b|\bClaude\b|\bthe model\b", t):
            probs.append(f"voice: tool wording in {name}")
    for lab in model.labels:
        t = plain(lab.spans)
        if any(d in t for d in DASHES):
            probs.append(f"voice: dash in a label for {lab.part}")
    return probs


COLLECT_JS = r"""
(() => {
  const out = [];
  const vis = el => { for (let e = el; e && e.tagName; e = e.parentElement) {
      const cs = getComputedStyle(e); if (cs.display === 'none' || cs.visibility === 'hidden' || +cs.opacity === 0) return false; }
    return true; };
  for (const t of document.querySelectorAll('svg.insideview text')) {
    if (!vis(t)) continue;
    const r = t.getBoundingClientRect();
    const spans = Array.from(t.querySelectorAll('tspan[data-c]')).map(s => [s.dataset.c, s.textContent]);
    const loose = Array.from(t.childNodes).filter(n => n.nodeType === 3).map(n => n.textContent).join('');
    out.push({x: r.left, y: r.top, w: r.width, h: r.height, size: parseFloat(getComputedStyle(t).fontSize),
              cls: t.getAttribute('class'), text: t.textContent, spans, loose});
  }
  return out;
})()
"""


def browser_checks(model, br, page, floor_px, expected):
    """Legibility, overlap and ledger match on the rendered page, per state."""
    probs, per_state = [], {}
    for s in model.states:
        br.js(f"window.__static({s!r})")
        texts = br.js(COLLECT_JS)
        sp = []
        for t in texts:
            if t["size"] + 1e-6 < floor_px:
                sp.append(f"text under the type floor ({t['size']:.1f} px < {floor_px:.1f}): '{t['text'][:40]}'")
            if t["x"] < -0.5 or t["y"] < -0.5 or t["x"] + t["w"] > 1920.5 or t["y"] + t["h"] > 1080.5:
                sp.append(f"text runs off the canvas: '{t['text'][:40]}'")
            if re.search(r"\d", t["loose"] or ""):
                sp.append(f"a number outside the ledger spans: '{t['text'][:40]}'")
            for kind, txt in t["spans"]:
                if kind == "lit":
                    if re.search(r"\d", txt):
                        sp.append(f"a typed number in '{t['text'][:40]}'")
                elif kind in expected and expected[kind] != txt.strip():
                    sp.append(f"'{txt}' on screen but the ledger says '{expected[kind]}' for {kind}")
                elif kind not in expected:
                    sp.append(f"span names unknown claim {kind}")
        shrink = 2.0
        for i in range(len(texts)):
            a = texts[i]
            for b in texts[i + 1:]:
                if (a["x"] + shrink < b["x"] + b["w"] - shrink and b["x"] + shrink < a["x"] + a["w"] - shrink and
                        a["y"] + shrink < b["y"] + b["h"] - shrink and b["y"] + shrink < a["y"] + a["h"] - shrink):
                    sp.append(f"text overlaps: '{a['text'][:30]}' and '{b['text'][:30]}'")
        per_state[s] = {"texts": len(texts), "problems": sp}
        probs += [f"[{s}] {p}" for p in sp]
    return probs, per_state
