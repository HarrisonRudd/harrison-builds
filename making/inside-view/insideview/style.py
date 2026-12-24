"""Colors, type and shading for the figures.

Solid shading is a mix of two palette colors (CSS color-mix in the page). The standalone SVG gets the same mixes written
out as hex, because not every SVG viewer reads color-mix.
"""
from __future__ import annotations

FONT = "Helvetica Neue"
FLOOR_PT = 11           # smallest printed text
COLORS = {
    "primary": "#1F3A34", "onPrimary": "#FFFFFF", "accent": "#3E7C8A", "attention": "#C4532D", "attentionBg": "#FBE7DE",
    "text": "#24262B", "textSoft": "#5A5F66", "page": "#FFFFFF", "card": "#F6F3EC", "line": "#DDD8CC",
    "calloutBg": "#E7F0F1", "chipBg": "#F1ECDF",
}


def themes():
    return ["house"]


# base token, shade token, mix percent of shade at full light and at full shadow, opacity
MATERIALS = {
    "metal": ("card", "primary", 6, 52, 1.0),
    "body": ("line", "primary", 22, 70, 1.0),
    "plate": ("card", "textSoft", 8, 44, 1.0),
    "glass": ("calloutBg", "accent", 18, 52, 0.45),
    "lens": ("calloutBg", "accent", 30, 64, 1.0),
    "hot": ("attentionBg", "attention", 80, 100, 1.0),
    "beam": ("attention", "attention", 100, 100, 0.16),
}
CUT_MIX = 64            # section faces: shade percent, flat
RAY_COLORS = {"reaches": "attention", "caught": "accent", "escapes": "textSoft"}
STEPS = 2               # tone quantum in percent, keeps the class list short


class Style:
    def __init__(self, theme_id="house"):
        self.theme_id = theme_id

    def hex(self, token):
        return COLORS[token]

    def mix_pct(self, material, tone, role=""):
        base, shade, lo, hi, _ = MATERIALS[material]
        if role == "cut":
            return CUT_MIX
        p = lo + (hi - lo) * (1.0 - max(0.0, min(1.0, tone)))
        return int(round(p / STEPS) * STEPS)

    def opacity(self, material):
        return MATERIALS[material][4]

    def cls(self, material, tone, role=""):
        return f"m-{material}-{self.mix_pct(material, tone, role)}"

    def class_css(self, classes):
        out = []
        for c in sorted(classes):
            _, material, pct = c.split("-")
            base, shade, *_ = MATERIALS[material]
            out.append(f".{c}{{fill:color-mix(in srgb,var(--color-{_kebab(shade)}) {pct}%,var(--color-{_kebab(base)}))}}")
        return "".join(out)

    def class_hex(self, c):
        _, material, pct = c.split("-")
        base, shade, *_ = MATERIALS[material]
        return mix_hex(self.hex(shade), self.hex(base), int(pct) / 100.0)

    def css_vars(self):
        body = "".join(f"--color-{_kebab(k)}:{v};" for k, v in COLORS.items())
        return ":root{" + body + f"--font-body:'{FONT}'" + "}"

    def font_css(self):
        return ""        # a system font: nothing is embedded or downloaded

    def font(self):
        return FONT

    def floor_px(self, canvas_w=1920, printable_pt=785.2):
        """Smallest text size in canvas px that still meets the type floor once printed on A4."""
        return FLOOR_PT * canvas_w / printable_pt


def _kebab(s):
    return "".join("-" + c.lower() if c.isupper() else c for c in s)


def mix_hex(a, b, w):
    """w of color a over color b, per channel in sRGB (what CSS color-mix in srgb does)."""
    ca = [int(a[i:i + 2], 16) for i in (1, 3, 5)]
    cb = [int(b[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join("%02X" % int(round(x * w + y * (1 - w))) for x, y in zip(ca, cb))


def luminance(h):
    def ch(c):
        c = c / 255.0
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (int(h[i:i + 2], 16) for i in (1, 3, 5))
    return 0.2126 * ch(r) + 0.7152 * ch(g) + 0.0722 * ch(b)


def contrast(a, b):
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)
