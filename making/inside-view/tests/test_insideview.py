"""Inside view self-test. Run: python run.py selftest (add --browser for the headless Chrome tests)."""
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from insideview import geometry as G  # noqa: E402
from insideview.checks import external_refs, voice  # noqa: E402
from insideview.ledger import Ledger, LedgerError, safe_eval, OPEN_MARK  # noqa: E402
from insideview.order import paint_order, audit_order  # noqa: E402
from insideview.render import page_html, svg  # noqa: E402
from insideview.scene import build, interferes, touches, spans_of, SpecError, _ray_hit  # noqa: E402

EXAMPLE = ROOT / "examples" / "sieves" / "scene.json"


def _tmp_scene(scene_patch=None, ledger_patch=None):
    """A copy of the example in a temp folder, with edits, so a test can break one thing at a time."""
    d = Path(tempfile.mkdtemp(prefix="insideview-test-"))
    for f in ("scene.json", "ledger.json", "sources.md"):
        shutil.copy(EXAMPLE.parent / f, d / f)
    sc = json.loads((d / "scene.json").read_text(encoding="utf-8"))
    lg = json.loads((d / "ledger.json").read_text(encoding="utf-8"))
    if scene_patch:
        scene_patch(sc)
    if ledger_patch:
        ledger_patch(lg)
    (d / "scene.json").write_text(json.dumps(sc, indent=1), encoding="utf-8")
    (d / "ledger.json").write_text(json.dumps(lg, indent=1), encoding="utf-8")
    return d


class Camera(unittest.TestCase):
    def test_right_handed_not_mirrored(self):
        cam = G.Camera(37, 21)
        self.assertTrue(all(abs(a - b) < 1e-12 for a, b in zip(G.cross(cam.u, cam.up), cam.v)))

    def test_nearer_point_has_larger_depth(self):
        cam = G.Camera(40, 20)
        self.assertGreater(cam.depth(cam.widen((10, 10, 0))), cam.depth(cam.widen((-10, -10, 0))))

    def test_ray_base_inverts_screen(self):
        cam = G.Camera(40, 20, 2.0, k=1.7, origin=(300, 200))
        q = cam.widen((12, -5, 30))
        sx, sy = cam.screen(q)
        base = cam.ray_base(sx, sy)
        back = cam.screen(base)
        self.assertAlmostEqual(back[0], sx, 6)
        self.assertAlmostEqual(back[1], sy, 6)


class Order(unittest.TestCase):
    def _two_boxes(self):
        cam = G.Camera(45, 30)
        far = G.box("far", cam, -10, 10, -10, 10, 0, 20)
        near = G.box("near", cam, 15, 35, 15, 35, 0, 20)
        cam.fit([q for it in far + near for q in it.q], (0, 0, 800, 600))
        far = G.box("far", cam, -10, 10, -10, 10, 0, 20)
        near = G.box("near", cam, 15, 35, 15, 35, 0, 20)
        items = G.shade(far + near, cam)
        return cam, items

    def test_nearer_drawn_later_and_audit_clean(self):
        cam, items = self._two_boxes()
        ordered, rep = paint_order(items, cam)
        self.assertEqual(rep["cycle_items"], 0)
        last_far = max(i for i, it in enumerate(ordered) if it.part == "far")
        first_near = min(i for i, it in enumerate(ordered) if it.part == "near")
        self.assertLess(last_far, first_near)
        self.assertEqual(audit_order(ordered, cam)["violations"], [])

    def test_audit_catches_a_wrong_order(self):
        cam, items = self._two_boxes()
        ordered, _ = paint_order(items, cam)
        wrong = [it for it in ordered if it.part == "near"] + [it for it in ordered if it.part == "far"]
        self.assertTrue(audit_order(wrong, cam)["violations"])

    def test_audit_catches_interpenetration(self):
        """Two plates that pass through each other cannot be painted in one order; the second probe sees it."""
        cam = G.Camera(0, 89.9)
        a = G.Item("a", "poly", [(0, 0, 0), (10, 0, 10), (10, 10, 10), (0, 10, 0)], "metal")
        b = G.Item("b", "poly", [(0, 0, 10), (10, 0, 0), (10, 10, 0), (0, 10, 10)], "metal")
        for it in (a, b):
            it.normal = G.newell(it.q)
            if G.dot(it.normal, cam.v) < 0:
                it.normal = tuple(-x for x in it.normal)
        cam.fit([q for it in (a, b) for q in it.q], (0, 0, 400, 400))
        G.shade([a, b], cam)
        ordered, _ = paint_order([a, b], cam)
        both = audit_order(ordered, cam)["violations"] or audit_order(list(reversed(ordered)), cam)["violations"]
        self.assertTrue(both)


class LedgerTests(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp(prefix="insideview-ledger-"))
        (self.d / "src.md").write_text("alpha line\nthe focus is 400 mm here\nradius 15 mm\ndiameter 30 mm\n", encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def _ledger(self, claims):
        return Ledger({"claims": claims}, self.d / "ledger.json", self.d)

    def test_good_quote_passes(self):
        L = self._ledger([{"id": "f", "value": 400, "status": "FACT", "source": {"file": "src.md", "line": 2, "quote": "focus is 400 mm"}}])
        self.assertEqual(L.verify(), [])

    def test_quote_on_wrong_line_fails(self):
        L = self._ledger([{"id": "f", "value": 400, "status": "FACT", "source": {"file": "src.md", "line": 1, "quote": "focus is 400 mm"}}])
        self.assertTrue(L.verify())

    def test_missing_file_and_escape_fail(self):
        for f in ("nope.md", "../src.md", str(self.d / "src.md")):
            L = self._ledger([{"id": "f", "value": 1, "status": "FACT", "source": {"file": f, "line": 1, "quote": "alpha"}}])
            self.assertTrue(L.verify(), f)

    def test_derived_recomputes_and_checks(self):
        src = {"file": "src.md", "line": 3, "quote": "radius 15 mm"}
        ok = self._ledger([{"id": "d", "value": 30, "status": "FACT", "source": {"file": "src.md", "line": 4, "quote": "diameter 30 mm"}},
                           {"id": "r", "status": "DERIVED", "formula": "d/2", "inputs": {"d": "d"}, "check": {"value": 15, "source": src}}])
        self.assertEqual(ok.verify(), [])
        bad = self._ledger([{"id": "d", "value": 31, "status": "FACT", "source": {"file": "src.md", "line": 4, "quote": "diameter 30 mm"}},
                            {"id": "r", "status": "DERIVED", "formula": "d/2", "inputs": {"d": "d"}, "check": {"value": 15, "source": src, "tolerance": 0.001}}])
        self.assertTrue(any("computed" in p for p in bad.verify()))

    def test_number_must_be_in_the_quote(self):
        def why(value, quote="focus is 400 mm", **kw):
            return self._ledger([{"id": "f", "value": value, "status": "FACT", "source": {"file": "src.md", "line": 2, "quote": quote}, **kw}]).verify()
        self.assertEqual(why(400), [])
        self.assertIn("does not state 999", why(999)[0])
        self.assertIn("does not state 40", why(40)[0])
        self.assertEqual(why(4, value_exempt="the source writes it as a word"), [])
        for text, value in (("about 1,655 records", 1655), ("10-30 mm", 30), ("at -80 C", -80), ("4.5%", 4.5)):
            self.assertIsNone(Ledger._unstated({"value": value}, {"quote": text}), text)

    def test_derived_needs_check_or_reason(self):
        L = self._ledger([{"id": "d", "value": 30, "status": "FACT", "source": {"file": "src.md", "line": 3, "quote": "radius"}},
                          {"id": "r", "status": "DERIVED", "formula": "d/2", "inputs": {"d": "d"}}])
        self.assertTrue(L.verify())

    def test_url_alone_is_not_a_source(self):
        L = self._ledger([{"id": "u", "value": 1, "status": "FACT", "url": "https://example.org"}])
        self.assertTrue(L.verify())

    def test_open_is_marked_and_carries_into_derived(self):
        L = self._ledger([{"id": "o", "value": 20, "unit": "mm", "status": "OPEN", "source": {"file": "src.md", "line": 3, "quote": "radius"}},
                          {"id": "h", "status": "DERIVED", "formula": "o/2", "inputs": {"o": "o"}, "unit": "mm", "check_exempt": "test"}])
        self.assertTrue(L.display("o").endswith(OPEN_MARK))
        self.assertTrue(L.display("h").endswith(OPEN_MARK))

    def test_safe_eval_is_arithmetic_only(self):
        self.assertAlmostEqual(safe_eval("sqrt(a**2+b**2)", {"a": 3, "b": 4}), 5.0)
        for bad in ("__import__('os')", "a.__class__", "open('x')", "[a]"):
            with self.assertRaises((LedgerError, SyntaxError)):
                safe_eval(bad, {"a": 1})

    def test_format_is_one_spec_field_only(self):
        base = {"id": "f", "value": 4.0, "status": "FACT", "source": {"file": "src.md", "line": 2, "quote": "focus"}}
        self.assertEqual(self._ledger([dict(base, format="×{:.1f}")]).display("f"), "×4.0")
        for bad in ("{0.__class__}", "{.real}", "{!r}", "{:.1f}{:.1f}"):
            L = self._ledger([dict(base, format=bad)])
            self.assertTrue(L.verify(), bad)
            with self.assertRaises(LedgerError):
                L.display("f")

    def test_power_is_capped(self):
        with self.assertRaises(LedgerError):
            safe_eval("a**b", {"a": 10, "b": 10 ** 6})

    def test_typed_numbers_are_refused(self):
        L = self._ledger([{"id": "f", "value": 400, "unit": "mm", "status": "FACT", "source": {"file": "src.md", "line": 2, "quote": "focus"}}])
        self.assertEqual("".join(t for _, t in spans_of("Lens at {f}", L)), "Lens at 400 mm")
        with self.assertRaises(SpecError):
            spans_of("Lens at 400 mm", L)


class SceneRules(unittest.TestCase):
    def test_example_builds_clean(self):
        m = build(EXAMPLE)
        self.assertEqual(m.problems + voice(m), [])

    def test_concept_mode_carries_illustrative_caption(self):
        m = build(EXAMPLE)
        self.assertIn("Illustrative", "".join(t for _, t in m.texts["caption"]))

    def test_real_object_refuses_bare_measurements(self):
        d = _tmp_scene(lambda s: s.update(mode="real-object"))
        try:
            m = build(d / "scene.json")
            self.assertTrue(any("bare numbers" in p for p in m.problems))
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def test_dash_in_text_is_caught(self):
        d = _tmp_scene(lambda s: s.update(title="Three sieves — fewer each pass"))
        try:
            self.assertTrue(voice(build(d / "scene.json")))
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def test_tampered_ledger_blocks(self):
        def tamper(lg):
            lg["claims"][0]["value"] = 121
            lg["claims"][0]["source"]["quote"] = "Pass one keeps 121 candidates"
        d = _tmp_scene(ledger_patch=tamper)
        try:
            self.assertTrue(any(p.startswith("ledger:") for p in build(d / "scene.json").problems))
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def test_nothing_is_drawn_when_a_source_check_fails(self):
        from insideview.export import run
        d = _tmp_scene(ledger_patch=lambda lg: lg["claims"][0].update(value=999))
        try:
            with self.assertRaises(LedgerError):
                run(d / "scene.json", d / "out")
            self.assertFalse((d / "out").exists())
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def test_floating_part_is_caught(self):
        def lift(s):
            s["parts"][4]["z"] = [160, 168]
        d = _tmp_scene(lift)
        try:
            self.assertTrue(any("rest on nothing" in p or "points at" in p for p in build(d / "scene.json").problems))
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def test_interference_and_contact(self):
        a = {"kind": "lathe", "z": (0, 10), "ro": (10, 10), "ri": (0, 0)}
        b = {"kind": "lathe", "z": (10, 20), "ro": (5, 5), "ri": (0, 0)}
        c = {"kind": "lathe", "z": (5, 15), "ro": (8, 8), "ri": (0, 0)}
        self.assertFalse(interferes(a, b))
        self.assertTrue(touches(a, b))
        self.assertTrue(interferes(a, c))
        box = {"kind": "box", "x": (-3, 3), "y": (-3, 3), "z": (20, 30)}
        self.assertTrue(touches(b, box))

    def test_ray_hits_cone_wall_or_glass(self):
        cone = {"kind": "lathe", "z": (50, 284), "ri": (5, 15), "ro": (6.5, 16.5)}
        glass = {"kind": "lathe", "z": (284, 287), "ri": (0, 0), "ro": (15, 15)}
        t, pid = _ray_hit(0.0, 0.0, (0, 0, 0), [("cone", cone), ("glass", glass)])
        self.assertEqual(pid, "glass")
        t, pid = _ray_hit(0.08, 0.0, (0, 0, 0), [("cone", cone), ("glass", glass)])
        self.assertEqual(pid, "cone")
        t, pid = _ray_hit(0.3, 0.0, (0, 0, 0), [("cone", cone), ("glass", glass)])
        self.assertIsNone(pid)

    def test_same_spec_same_output(self):
        a, b = build(EXAMPLE), build(EXAMPLE)
        self.assertEqual(svg(a)[0], svg(b)[0])
        self.assertEqual(page_html(a, a.ledger.rows()), page_html(b, b.ledger.rows()))


class Safety(unittest.TestCase):
    def test_external_refs_found(self):
        self.assertTrue(external_refs('<img src="https://x.org/a.png">'))
        self.assertTrue(external_refs("<script>fetch('/x')</script>"))
        self.assertTrue(external_refs("<style>@import 'x.css'</style>"))
        self.assertEqual(external_refs('<svg xmlns="http://www.w3.org/2000/svg"><image href="data:image/png;base64,AA"/></svg>'), [])

    def test_built_page_is_self_contained(self):
        m = build(EXAMPLE)
        self.assertEqual(external_refs(page_html(m, m.ledger.rows())), [])

    def test_only_the_browser_module_opens_sockets(self):
        net = re.compile(r"^\s*(?:import|from)\s+(?:socket|urllib(?!\.parse\b)|http|requests|ssl|ftplib|smtplib)\b", re.M)
        for p in sorted((ROOT / "insideview").glob("*.py")):
            hits = net.findall(p.read_text(encoding="utf-8"))
            if p.name == "browser.py":
                self.assertEqual([h.split()[-1] for h in hits], ["socket"])
            else:
                self.assertEqual(hits, [], p.name)

    def test_ids_that_reach_markup_are_checked(self):
        for patch_ in (lambda s: s.update(states={"options": [{"id": "a'];alert(1);//"}], "default": "a'];alert(1);//"}),
                       lambda s: s["parts"][0].update(ray_class='x" onload="y'),
                       lambda s: s["parts"][0].update(id="base<"),
                       lambda s: s["parts"][0].update(segments=100000)):
            d = _tmp_scene(patch_)
            try:
                with self.assertRaises(SpecError):
                    build(d / "scene.json")
            finally:
                shutil.rmtree(d, ignore_errors=True)

    def test_spec_overrides_are_checked(self):
        for patch_ in (lambda s: s.update(theme="../../evil"),
                       lambda s: s.update(ledger="../ledger.json"),
                       lambda s: s.update(ledger="D:ledger.json")):
            d = _tmp_scene(patch_)
            try:
                with self.assertRaises(SpecError):
                    build(d / "scene.json")
            finally:
                shutil.rmtree(d, ignore_errors=True)

    def test_ledger_root_is_confined(self):
        for bad in ("/", "C:/", "../../../../../..", "../elsewhere"):
            d = _tmp_scene(ledger_patch=lambda lg, b=bad: lg.update(root=b))
            try:
                with self.assertRaises(LedgerError):
                    build(d / "scene.json")
            finally:
                shutil.rmtree(d, ignore_errors=True)

    def test_bad_expressions_fail_as_spec_errors(self):
        for expr in ("=1/0", "=sqrt(-1)", "=1+"):
            d = _tmp_scene(lambda s, e=expr: s["parts"][0].update(z=[0, e]))
            try:
                with self.assertRaises(SpecError):
                    build(d / "scene.json")
            finally:
                shutil.rmtree(d, ignore_errors=True)
        d = _tmp_scene(lambda s: s.update(asserts=[{"expr": "1/0", "text": "broken"}]))
        try:
            self.assertTrue(any("broken" in p for p in build(d / "scene.json").problems))
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def test_file_loads_limited_to_page_folder(self):
        from insideview.browser import Browser
        br = Browser.__new__(Browser)
        d = Path(tempfile.mkdtemp(prefix="insideview-allow-")).resolve()
        try:
            br.allow_dir = d
            self.assertTrue(br._local_file((d / "x.png").as_uri()))
            self.assertFalse(br._local_file("file://evil-host/share/x.png"))
            self.assertFalse(br._local_file((d.parent / "x.png").as_uri()))
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def test_websocket_refuses_remote_hosts(self):
        from insideview.browser import _WS
        with self.assertRaises(ValueError):
            _WS("192.0.2.1", 9222, "/")

    def test_no_publish_or_upload_code(self):
        rx = re.compile(r"\b(?:gh\s+release|git\s+push|upload|publish)\b", re.I)
        for p in sorted((ROOT / "insideview").glob("*.py")) + [ROOT / "run.py"]:
            self.assertEqual(rx.findall(p.read_text(encoding="utf-8")), [], p.name)

    def test_no_control_characters_in_code(self):
        bad = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f]")
        for p in sorted(ROOT.rglob("*.py")):
            self.assertIsNone(bad.search(p.read_text(encoding="utf-8")), p.name)


@unittest.skipUnless(os.environ.get("INSIDEVIEW_BROWSER_TESTS"), "set by: run.py selftest --browser")
class BrowserTests(unittest.TestCase):
    def test_example_builds_and_checks_in_chrome(self):
        from insideview.export import run
        out = Path(tempfile.mkdtemp(prefix="insideview-out-"))
        try:
            rep = run(EXAMPLE, out, ("html", "svg", "png"), log=lambda *a: None)
            self.assertEqual(rep["blocked_requests"], [])
            self.assertEqual(rep["problems"], [])
            self.assertTrue((out / "sieves-only.png").stat().st_size > 10000)
        finally:
            shutil.rmtree(out, ignore_errors=True)

    def test_page_network_is_blocked_and_recorded(self):
        from insideview.browser import Browser
        d = Path(tempfile.mkdtemp(prefix="insideview-net-"))
        try:
            (d / "p.html").write_text('<img src="http://192.0.2.1/x.png">', encoding="utf-8")
            with Browser(400, 300) as br:
                br.open(d / "p.html")
                br.js("new Promise(r => setTimeout(r, 300))")
                self.assertTrue(any("192.0.2.1" in u for u in br.blocked))
        finally:
            shutil.rmtree(d, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
