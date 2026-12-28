import tempfile
import unittest
from pathlib import Path

import collect


class DesignFacts(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = Path(d.name).resolve()

    def test_finds_leads_and_leaves_the_source_alone(self):
        page = self.dir / "a.css"
        page.write_text("a{outline:none;background:linear-gradient(red,blue)}")
        before = page.read_bytes()
        facts = str(collect.collect([self.dir]))
        self.assertIn("outline-none", facts)
        self.assertIn("gradient", facts)
        self.assertEqual(page.read_bytes(), before)

    def test_skips_files_that_look_secret(self):
        for name in ("secret.js", "passwords.js", "api_keys.ts", "private-key.js", "auth-token.js"):
            (self.dir / name).write_text("console.log('do-not-read')")
        self.assertNotIn("do-not-read", str(collect.collect([self.dir])))

    def test_never_writes_inside_what_it_reads(self):
        old = collect.Path.home
        home = Path(tempfile.mkdtemp())
        collect.Path.home = staticmethod(lambda: home)
        try:
            out = collect.run_dir("x", [self.dir], self.dir / "report")
        finally:
            collect.Path.home = old
        self.assertNotIn(self.dir, out.parents)


if __name__ == "__main__":
    unittest.main()
