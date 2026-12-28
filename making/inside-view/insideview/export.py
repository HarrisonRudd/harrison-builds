"""Build everything for one scene: HTML, SVG, PNG stills, A4 PDF, MP4, SOURCES.md, and the check report."""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import time
from pathlib import Path

from . import __version__
from .browser import Browser, find_chrome
from .checks import browser_checks, external_refs, voice
from .render import page_html, print_html, sources_md, sources_print_html, svg, timeline, contrast_report
from .ledger import LedgerError
from .scene import build as build_model
from .style import Style

ALL = ("html", "svg", "png", "pdf", "mp4")


def ffmpeg_exe():
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except (ImportError, RuntimeError):
        return shutil.which("ffmpeg")


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()[:16]


def run(scene_path, out_dir=None, formats=ALL, root=None, fps=30, log=print):
    t_all = time.perf_counter()
    timings = {}
    t = time.perf_counter()
    model = build_model(scene_path, root)
    timings["model_s"] = round(time.perf_counter() - t, 3)
    bad = model.ledger.verify()
    if bad:
        raise LedgerError("nothing was drawn, because a source check failed: " + "; ".join(bad))
    scene_path = Path(scene_path).resolve()
    out = Path(out_dir) if out_dir else scene_path.parent / "out"
    out.mkdir(parents=True, exist_ok=True)
    sid = model.scene["id"]
    problems = list(model.problems) + voice(model)
    report = {"scene": scene_path.name, "id": sid, "mode": model.scene["mode"], "engine": f"insideview {__version__}",
              "audit": model.audit, "order": model.order_reports, "rays": model.rays}

    t = time.perf_counter()
    rows = model.ledger.rows()
    expected = expected_spans(model)
    page = out / f"{sid}.html"
    page.write_text(page_html(model, rows), encoding="utf-8")
    svg_text, style = svg(model, hexmode=True, state_only=model.default)
    svg_text = svg_text.replace('<style>', '<style>' + style.font_css(), 1)
    (out / f"{sid}.svg").write_text(svg_text, encoding="utf-8")
    (out / "SOURCES.md").write_text(sources_md(model, rows), encoding="utf-8")
    printp = out / f"_{sid}.print.html"
    printp.write_text(print_html(model, model.default), encoding="utf-8")
    srcp = out / f"_{sid}.sources.html"
    srcp.write_text(sources_print_html(model, rows), encoding="utf-8")
    timings["render_s"] = round(time.perf_counter() - t, 3)
    for p in (page, out / f"{sid}.svg", printp, srcp):
        ext = external_refs(p.read_text(encoding="utf-8"))
        if ext:
            problems.append(f"safety: {p.name} refers outside the file: {', '.join(sorted(set(ext))[:4])}")
    problems += [p for p in model.problems if p not in problems]
    for s_, pairs in sorted(model.audit.get("leaders", {}).items()):
        problems += [f"labels [{s_}]: leaders for {a} and {b} cross" for a, b in pairs]
    report["contrast"] = contrast_report(style)
    problems += [f"contrast: {c['fg']} on {c['bg']} is {c['ratio']}" for c in report["contrast"] if c["ratio"] < 4.5]

    files = {"html": page.name, "svg": f"{sid}.svg", "sources": "SOURCES.md"}
    if True:   # the page checks always run; they are what proves legibility, the ledger match and no network
        if not find_chrome():
            problems.append("browser: no Chrome, Chromium or Edge found, so the page checks did not run")
        else:
            t = time.perf_counter()
            with Browser() as br:
                report["browser"] = br.call("Browser.getVersion").get("product", "")
                br.open(page, "#drive")
                floor = style.floor_px()
                bp, per_state = browser_checks(model, br, page, floor, expected)
                report["legibility"] = {"floor_px": round(floor, 2), "states": per_state}
                problems += [f"legibility/ledger: {p}" for p in bp]
                timings["checks_s"] = round(time.perf_counter() - t, 3)
                if "png" in formats:
                    t = time.perf_counter()
                    files["png"] = []
                    for s in model.states:
                        br.js(f"window.__static({s!r})")
                        name = f"{sid}-{s}.png"
                        (out / name).write_bytes(br.shot())
                        files["png"].append(name)
                    br.viewport(1920, 1080, 2)
                    br.js(f"window.__static({model.default!r})")
                    (out / f"{sid}@2x.png").write_bytes(br.shot(scale=1))
                    files["png"].append(f"{sid}@2x.png")
                    br.viewport(1920, 1080, 1)
                    timings["png_s"] = round(time.perf_counter() - t, 3)
                if "pdf" in formats:
                    t = time.perf_counter()
                    br.open(printp)
                    (out / f"{sid}.pdf").write_bytes(br.pdf())
                    br.open(srcp)
                    (out / f"{sid}-sources.pdf").write_bytes(br.pdf())
                    files["pdf"] = f"{sid}.pdf"
                    files["sources_pdf"] = f"{sid}-sources.pdf"
                    timings["pdf_s"] = round(time.perf_counter() - t, 3)
                if "mp4" in formats:
                    t = time.perf_counter()
                    ff = ffmpeg_exe()
                    if not ff:
                        problems.append("mp4: no ffmpeg (pip install imageio-ffmpeg, or brew install ffmpeg)")
                    else:
                        br.open(page, "#drive")
                        total = timeline(model)["total"]
                        n = int(round(total * fps))
                        mp4 = out / f"{sid}.mp4"
                        cmd = [ff, "-y", "-loglevel", "error", "-f", "image2pipe", "-framerate", str(fps), "-i", "-",
                               "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p",
                               "-threads", "4", "-movflags", "+faststart", "-fflags", "+bitexact",
                               "-flags:v", "+bitexact", "-map_metadata", "-1", str(mp4)]
                        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
                        try:
                            for i in range(n):
                                br.js(f"seek({i / fps!r})")
                                proc.stdin.write(br.shot())
                                if i % (fps * 5) == 0:
                                    log(f"  mp4 frame {i}/{n}")
                        finally:
                            proc.stdin.close()
                            proc.wait()
                        if proc.returncode != 0:
                            problems.append(f"mp4: ffmpeg exited {proc.returncode}")
                        files["mp4"] = mp4.name
                        report["mp4"] = {"seconds": total, "fps": fps, "frames": n, "size": "1920x1080"}
                    timings["mp4_s"] = round(time.perf_counter() - t, 3)
                report["blocked_requests"] = list(br.blocked)
                report["page_errors"] = list(br.events)
                if br.blocked:
                    problems.append(f"safety: the page tried the network: {br.blocked[:3]}")
                if br.events:
                    problems.append(f"page: script errors: {br.events[:3]}")

    timings["total_s"] = round(time.perf_counter() - t_all, 3)
    report["problems"] = problems
    report["passed"] = not problems
    report["timings"] = timings
    report["files"] = files
    report["hashes"] = {p.name: sha(p) for p in sorted(out.iterdir()) if p.is_file() and p.suffix in
                        (".html", ".svg", ".md", ".png", ".pdf", ".mp4")}
    report["inputs"] = {"scene": sha(scene_path), "ledger": sha(model.ledger.path)}
    (out / "checks.json").write_text(json.dumps(report, indent=1, sort_keys=True, default=str), encoding="utf-8")
    return report


def expected_spans(model):
    """What the ledger itself says each claim span must read, keyed as the page marks them (id or id:mode)."""
    kinds = {k for spans in model.texts.values() for k, _ in spans if k != "lit"}
    kinds |= {k for lab in model.labels for k, _ in lab.spans if k != "lit"}
    out = {}
    for k in sorted(kinds):
        if k == "fig_number":
            out[k] = "Fig " + str(model.scene["fig"])
            continue
        cid, _, mode = k.partition(":")
        out[k] = model.ledger.display(cid, with_unit=(mode == ""), mark_open=(mode != "raw"))
    return out
