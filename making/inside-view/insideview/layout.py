"""The card frame on the 1920 by 1080 canvas: columns, type sizes, text wrapping and the vertical bands.

Sizes are canvas pixels. The smallest (28) meets the type floor once the card is printed on A4 landscape
with 10 mm margins (11 pt floor times 1920 / 785 pt is 26.9 px); the page check measures it again in the browser.
"""
from __future__ import annotations

CANVAS = (1920, 1080)
LH = 1.3
CHAR_W = 0.54            # average letter width in em, for layout only; the browser check measures real boxes
LABEL_PX = BODY_PX = CAPTION_PX = FIG_PX = CHIP_PX = 28
TITLE_PX, BIG_PX = 44, 76
COLS = {"left": (80, 440), "right": (952, 1270), "panel": (1330, 1840), "full": (80, 1840)}
FIG_X = (472, 920)
GAP = 26


def wrap(spans, width_px, size):
    """Greedy wrap that never breaks inside a claim span, or between pieces with no space between them."""
    toks = []          # [kind, text, space_after]
    for kind, txt in spans:
        if kind != "lit":
            toks.append([kind, txt, False])
            continue
        parts = txt.split(" ")
        for i, w in enumerate(parts):
            last = i == len(parts) - 1
            if w:
                toks.append(["lit", w, not last])
            elif not last and toks:
                toks[-1][2] = True
    words, cur = [], []                 # a word is a run of tokens with no space between them
    for t in toks:
        cur.append(t)
        if t[2]:
            words.append(cur)
            cur = []
    if cur:
        words.append(cur)
    cw = CHAR_W * size
    lines, line, line_w = [], [], 0.0
    for w in words:
        ww = sum(len(t[1]) for t in w) * cw
        if line and line_w + ww > width_px:
            lines.append(line)
            line, line_w = [], 0.0
        line += w
        line_w += ww + cw
    if line:
        lines.append(line)
    out = []
    for ln in lines:
        out.append([(k, t + (" " if sp and j < len(ln) - 1 else "")) for j, (k, t, sp) in enumerate(ln)])
    return out


def chip_width(text):
    return len(text) * CHAR_W * CHIP_PX + 44


def frame(title, lead, caption, chip, legend=False):
    """Vertical bands for a card: where the header ends, the body band, and the caption's first baseline."""
    full = COLS["full"]
    W, H = CANVAS
    tl = wrap(title, full[1] - full[0] - chip_width(chip) - 40, TITLE_PX)
    title_y = 156
    y = title_y + (len(tl) - 1) * TITLE_PX * LH + 14
    ll = wrap(lead, full[1] - full[0], BODY_PX) if lead else []
    lead_y = y + BODY_PX * LH + 6
    head_bottom = lead_y + (len(ll) - 1) * BODY_PX * LH + 12 if ll else y
    cl = wrap(caption, full[1] - full[0], CAPTION_PX)
    cap_y = H - 30 - (len(cl) - 1) * CAPTION_PX * LH
    cap_top = cap_y - CAPTION_PX
    legend_y = cap_top - 30 if legend else None
    body = (head_bottom + 40, (legend_y - BODY_PX - 30) if legend else cap_top - 34)
    return {"title": tl, "title_y": title_y, "lead": ll, "lead_y": lead_y, "caption": cl, "cap_y": cap_y,
            "legend_y": legend_y, "body": body, "panel_bottom": cap_top - 24, "figure_box": (FIG_X[0], body[0] + 10, FIG_X[1] - FIG_X[0], body[1] - body[0] - 20)}
