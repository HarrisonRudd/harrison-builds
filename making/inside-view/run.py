"""Inside view command line. Run from anywhere: python run.py <command> ...

  build <scene.json> [--out DIR] [--formats html,svg,png,pdf] [--root DIR] [--fps 30]
        add mp4 to --formats for a video; it needs ffmpeg
  check <scene.json> [--root DIR]        model, ledger and voice checks only (no browser, no files written)
  selftest [--browser]                   unit tests; --browser adds the headless Chrome tests
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))


def main(argv=None):
    ap = argparse.ArgumentParser(prog="insideview")
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("scene")
    b.add_argument("--out")
    b.add_argument("--formats", default="html,svg,png,pdf")
    b.add_argument("--root")
    b.add_argument("--fps", type=int, default=30)
    c = sub.add_parser("check")
    c.add_argument("scene")
    c.add_argument("--root")
    t = sub.add_parser("selftest")
    t.add_argument("--browser", action="store_true")
    a = ap.parse_args(argv)

    if a.cmd == "selftest":
        import os
        import unittest
        if a.browser:
            os.environ["INSIDEVIEW_BROWSER_TESTS"] = "1"
        suite = unittest.defaultTestLoader.discover(str(Path(__file__).resolve().parent / "tests"), pattern="test_*.py")
        res = unittest.TextTestRunner(verbosity=1).run(suite)
        return 0 if res.wasSuccessful() else 1

    from insideview.scene import build, SpecError
    from insideview.ledger import LedgerError
    from insideview.checks import voice
    try:
        if a.cmd == "check":
            m = build(a.scene, a.root)
            probs = m.problems + voice(m)
            print(json.dumps({"passed": not probs, "problems": probs, "audit": m.audit}, indent=1, default=str))
            return 0 if not probs else 3
        from insideview.export import run
        rep = run(a.scene, a.out, tuple(a.formats.split(",")), a.root, a.fps)
    except (SpecError, LedgerError) as e:
        print(f"insideview: {e}", file=sys.stderr)
        return 2
    print(json.dumps({"passed": rep["passed"], "problems": rep["problems"], "files": rep["files"],
                      "timings": rep["timings"]}, indent=1))
    return 0 if rep["passed"] else 3


if __name__ == "__main__":
    sys.exit(main())
