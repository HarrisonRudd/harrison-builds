import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent


class Build(unittest.TestCase):
    def test_script_is_loaded_whole_and_safely(self):
        with tempfile.TemporaryDirectory() as d:
            src, out = Path(d) / "talk.md", Path(d) / "talk.html"
            text = "# Talk\n\nSAY: Hello </script><b>there</b> <!-- <script> note.\n"
            src.write_text(text, encoding="utf-8")
            subprocess.run([sys.executable, str(HERE / "build.py"), str(src), "--out", str(out)], check=True, capture_output=True)
            page = out.read_text(encoding="utf-8")
        found = re.search(r'id="prompter-preload">(.*?)</script>', page, re.S).group(1)
        self.assertEqual(json.loads(found)["text"], text)

    def test_page_loads_nothing_from_the_internet(self):
        page = (HERE / "prompter.html").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r'(?:src|href)=["\']https?://', page), [])
        self.assertNotIn("https://", page)


if __name__ == "__main__":
    unittest.main()
