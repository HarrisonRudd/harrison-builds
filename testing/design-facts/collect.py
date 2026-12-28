#!/usr/bin/env python3
"""Design facts: collect checkable design facts from source. Read-only; stdlib only; no model.

  collect.py --name my-app --root PATH [--root PATH ...] [--exclude TEXT ...] [--out DIR]

Writes facts.json into a new run folder and prints the folder. A lead is a pattern match, not a finding.
"""
import argparse, collections, datetime, json, os, re, sys
from pathlib import Path

EXT = {".css", ".scss", ".tsx", ".jsx", ".ts", ".js", ".mjs", ".html", ".vue", ".svelte", ".py", ".swift", ".kt"}
SKIP_DIRS = {"node_modules", ".git", ".next", ".vercel", "dist", "build", "out", "__pycache__", "vendor", "coverage",
             "_tests", "tests", "__tests__", ".venv", "venv", "evals"}
SECRET = re.compile(r"(^\.env|credential|secret|passw(or)?d|api[-_]?keys?\b|private[-_]?key|auth[-_]?token|\.local\.|\.pem$|\.key$)", re.I)
RULES = re.compile(r"(design[-_ ]?(system|rules|guide|audit)|style[-_ ]?guide|ux[-_ ]|voice|brand|tokens\.json$)", re.I)
MAX_BYTES, PER_KIND = 600_000, 25

# kind: (regex, why a reviewer should look)
LEADS = {
    "gradient": (r"(?:radial|linear|conic)-gradient\(", "decoration unless it encodes something"),
    "blur": (r"(?:backdrop-filter|filter)\s*:\s*[^;]*blur\(", "decoration, and costly on weak devices"),
    "glow": (r"box-shadow\s*:\s*0 0 (?!0 )\d+px|--glow|drop-shadow\(0 0 ", "glow used as decoration"),
    "caps-label": (r"text-transform\s*:\s*uppercase|\buppercase\b.*\btracking-|letter-spacing\s*:\s*\.?0?\.(?:0[6-9]|[1-9])\d*em", "small spaced capitals above headings"),
    "pill": (r"border-radius\s*:\s*(?:999\d*px|100px)|\brounded-full\b", "pills lose meaning when everything is one"),
    "count-up": (r"count-?up|odometer|\bodo-|rolling (?:number|counter)|animateNumber", "a number that shows a false value while it moves"),
    "buzzword": (r"\b(?:AI-powered|supercharge|seamless(?:ly)?|unlock the|elevate your|effortless(?:ly)?|cutting-edge|game-chang\w+|next-gen(?:eration)?)\b", "generic copy"),
    "ai-icon": (r"\b(?:Sparkles?|WandSparkles|MagicWand|BrainCircuit)\b|✨|🚀", "stock AI iconography"),
    "outline-none": (r"outline\s*:\s*(?:none|0)\b|\boutline-none\b", "focus may be invisible"),
    "native-dialog": (r"\bwindow\.(?:confirm|alert|prompt)\(|(?<![\w.])alert\(", "browser dialog; check whether undo fits better"),
    "write-request": (r"method\s*:\s*['\"](?:POST|PUT|PATCH|DELETE)", "an action: trace pending, success, failure and reversal"),
    "full-reload": (r"location\.reload\(", "loses scroll position and focus"),
    "infinite-motion": (r"animation[^;{]*\binfinite\b|\banimate-(?:pulse|ping|bounce|spin)\b", "never settles; needs a reason"),
    "click-on-div": (r"<(?:div|span)[^>]*\bonClick=", "not reachable by keyboard"),
    "img-no-alt": (r"<img(?![^>]*\balt=)[^>]*>", "no text alternative"),
    "no-zoom": (r"user-scalable\s*=\s*no|maximum-scale\s*=\s*1\b", "blocks zoom"),
    "debug-left": (r"\bconsole\.log\(|\bTODO\b|lorem ipsum", "unfinished work in shipped code"),
}
SIGNALS = {
    "transition": r"transition(?!al)", "keyframes": r"@keyframes", "reduced_motion": r"prefers-reduced-motion|motion-reduce|useReducedMotion",
    "focus_visible": r"focus-visible", "pressed_state": r":active|\bactive:", "live_region": r"aria-live|role=\\?[\"'](?:status|alert)",
    "busy_state": r"aria-busy|useFormStatus|isPending|\.disabled\s*=", "undo": r"(?i)\b(?:undo|reopen|restore)\b", "skeleton": r"(?i)skeleton",
    "error_boundary": r"error\.tsx|ErrorBoundary|componentDidCatch", "viewport_meta": r"name=\\?[\"']viewport|export const viewport",
    "html_lang": r"<html[^>]*\blang=",
}


def files(roots, exclude):
    for root in roots:
        for d, dirs, names in os.walk(root):
            dirs[:] = sorted(x for x in dirs if x not in SKIP_DIRS and not SECRET.search(x))
            for n in sorted(names):
                p = Path(d) / n
                if SECRET.search(n) or p.is_symlink() or any(x in str(p) for x in exclude):
                    continue
                yield root, p


def collect(roots, exclude=()):
    leads, totals, sig = [], collections.Counter(), collections.Counter()
    vals = {k: collections.Counter() for k in ("font_size", "radius", "duration", "color", "font_family")}
    rules, scanned, skipped = [], [], []
    for root, p in files(roots, exclude):
        if RULES.search(p.name) and p.suffix in {".md", ".json", ".css", ".mdx"}:
            rules.append(str(p))
        if p.suffix not in EXT:
            continue
        if p.stat().st_size > MAX_BYTES:
            skipped.append({"file": str(p), "why": "larger than 600 KB"})
            continue
        t = p.read_text(encoding="utf-8", errors="replace")
        scanned.append(str(p))
        for k, r in SIGNALS.items():
            sig[k] += len(re.findall(r, t))
        if p.name == "error.tsx":
            sig["error_boundary"] += 1
        for k, r in (("font_size", r"font-size\s*:\s*([^;}\"']+)"), ("radius", r"border-radius\s*:\s*([^;}\"']+)"),
                     ("duration", r"(?<![\w.])(\d*\.?\d+m?s)\b(?=[^\n]*[;,}])"), ("color", r"(#[0-9a-fA-F]{6}\b)"),
                     ("font_family", r"font-family\s*:\s*([^;}]+)")):
            vals[k].update(x.strip().lower() for x in re.findall(r, t))
        for i, line in enumerate(t.splitlines(), 1):
            for kind, (r, why) in LEADS.items():
                m = re.search(r, line)
                if not m:
                    continue
                totals[kind] += 1
                if totals[kind] <= PER_KIND:
                    a = max(0, m.start() - 60)
                    leads.append({"id": "%s-%02d" % (kind, totals[kind]), "kind": kind, "file": str(p), "line": i,
                                  "text": line[a:a + 180].strip(), "why": why})
    return {"roots": [str(r) for r in roots], "files_scanned": len(scanned), "files": scanned, "files_skipped": skipped,
            "house_rules": rules, "signals": {k: sig[k] for k in SIGNALS},
            "variety": {k: {"distinct": len(c), "top": c.most_common(12)} for k, c in vals.items()},
            "lead_totals": dict(totals), "leads": leads}


def run_dir(name, roots, out=None):
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "target"
    home, tool = (Path.home() / ".design-facts" / "runs").resolve(), Path(__file__).resolve().parent
    base = Path(out).expanduser().resolve() if out else home
    # A review never writes inside what it reviews, or inside this tool: its screenshots can show client data.
    if any(base == r or r in base.parents for r in [*roots, tool]):
        base = home
    d, n = base / ("%s-%s" % (datetime.date.today().isoformat(), slug)), 2
    while d.exists():
        d, n = base / ("%s-%s-r%d" % (datetime.date.today().isoformat(), slug, n)), n + 1
    d.mkdir(parents=True)
    return d


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", required=True)
    ap.add_argument("--root", action="append", required=True)
    ap.add_argument("--exclude", action="append", default=[])
    ap.add_argument("--out")
    a = ap.parse_args()
    roots = [Path(r).expanduser().resolve() for r in a.root]
    bad = [str(r) for r in roots if not r.is_dir()]
    if bad:
        sys.exit("not a folder: " + ", ".join(bad))
    f = collect(roots, a.exclude)
    if not f["files_scanned"]:
        sys.exit("no source files found; check --root and --exclude (nothing was reviewed)")
    f["name"] = a.name
    d = run_dir(a.name, roots, a.out)
    (d / "facts.json").write_text(json.dumps(f, indent=1), encoding="utf-8")
    print(json.dumps({"run_dir": str(d), "files_scanned": f["files_scanned"], "house_rules": f["house_rules"],
                      "signals": f["signals"], "distinct": {k: v["distinct"] for k, v in f["variety"].items()},
                      "lead_totals": f["lead_totals"]}, indent=1))


if __name__ == "__main__":
    main()
