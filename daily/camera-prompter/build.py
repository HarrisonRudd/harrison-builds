#!/usr/bin/env python3
"""Build a ready-to-open prompter page with one script preloaded.

Usage:
    python build.py <script.md|.txt|.pdf> [--out <page.html>] [--open]

The output is a single offline HTML file written next to the script by default
(<stem>_prompter.html). Standard library only; a PDF input needs pypdf, or drag
the PDF onto prompter.html instead.
"""
import argparse
import json
import pathlib
import sys
import webbrowser

HERE = pathlib.Path(__file__).resolve().parent
MARKER = '<script type="application/json" id="prompter-preload">null</script>'


def read_script(path: pathlib.Path):
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        try:
            from pypdf import PdfReader
        except ImportError:
            sys.exit("Reading a PDF here needs pypdf (pip install pypdf). "
                     "Or open prompter.html and drag the PDF onto it.")
        text = "\n\n".join((page.extract_text() or "") for page in PdfReader(str(path)).pages)
        return text, "pdf"
    text = path.read_text(encoding="utf-8")
    return text, "md" if suffix in (".md", ".markdown") else "txt"


def find_browser():
    """Chrome or Edge, which can open a chromeless app window and the always-on-top pop-out."""
    import os
    import shutil
    if sys.platform == "darwin":
        cands = ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                 "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"]
    elif sys.platform.startswith("win"):
        pf, pf86, local = (os.environ.get(k, "") for k in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"))
        cands = [rf"{pf}\Google\Chrome\Application\chrome.exe", rf"{pf86}\Google\Chrome\Application\chrome.exe",
                 rf"{local}\Google\Chrome\Application\chrome.exe", rf"{pf86}\Microsoft\Edge\Application\msedge.exe",
                 rf"{pf}\Microsoft\Edge\Application\msedge.exe"]
    else:
        cands = [shutil.which(n) or "" for n in ("google-chrome", "chromium", "microsoft-edge")]
    return next((c for c in cands if c and pathlib.Path(c).exists()), None)


def screen_width():
    try:
        if sys.platform.startswith("win"):
            import ctypes
            ctypes.windll.user32.SetProcessDPIAware()
            return ctypes.windll.user32.GetSystemMetrics(0)
        if sys.platform == "darwin":
            import subprocess
            out = subprocess.run(["osascript", "-e", 'tell application "Finder" to get bounds of window of desktop'],
                                 capture_output=True, text=True, timeout=5).stdout
            return int(out.split(",")[2])
    except Exception:
        pass
    return 1440


def open_small(url, width=560, height=230):
    """Open a small window at the top center of the main screen, just under a laptop or monitor camera."""
    import subprocess
    browser = find_browser()
    if not browser:
        webbrowser.open(url)
        return "default browser (no Chrome or Edge found, so it opens as a normal tab)"
    x = max(0, (screen_width() - width) // 2)
    subprocess.Popen([browser, f"--app={url}", f"--window-size={width},{height}", f"--window-position={x},0"])
    return f"small window at the top center ({pathlib.Path(browser).stem})"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("script", type=pathlib.Path)
    ap.add_argument("--out", type=pathlib.Path)
    ap.add_argument("--open", action="store_true", help="open the page as a small window under the camera")
    ap.add_argument("--size", default="560x230", help="window size for --open, WIDTHxHEIGHT (default 560x230)")
    a = ap.parse_args()

    src = a.script.expanduser().resolve()
    if not src.is_file():
        sys.exit(f"No such file: {src}")
    text, kind = read_script(src)
    if not text.strip():
        sys.exit("The script is empty.")

    template = (HERE / "prompter.html").read_text(encoding="utf-8")
    if MARKER not in template:
        sys.exit("prompter.html is missing its preload slot.")
    payload = json.dumps({"name": src.name, "kind": kind, "text": text}, ensure_ascii=False)
    payload = payload.replace("</", "<\\/").replace("<!--", "<\\!--")
    page = template.replace(MARKER, MARKER.replace("null", payload))

    out = (a.out.expanduser().resolve() if a.out else src.with_name(src.stem + "_prompter.html"))
    out.write_text(page, encoding="utf-8")
    print(out)
    if a.open:
        w, h = (int(n) for n in a.size.lower().split("x"))
        print("Opened:", open_small(out.as_uri(), w, h))


if __name__ == "__main__":
    main()
