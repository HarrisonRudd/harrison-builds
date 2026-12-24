"""Checks the printability report on a 20 mm cube, whole and with one face missing."""
import struct
import tempfile
import unittest
from pathlib import Path

try:
    import numpy as np
    import check
except ImportError:
    np = None

FACES = [(0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7), (0, 1, 5), (0, 5, 4), (1, 2, 6), (1, 6, 5), (2, 3, 7), (2, 7, 6), (3, 0, 4), (3, 4, 7)]


def cube(path, faces, s=20.0):
    p = [(0, 0, 0), (s, 0, 0), (s, s, 0), (0, s, 0), (0, 0, s), (s, 0, s), (s, s, s), (0, s, s)]
    body = b"".join(struct.pack("<12fH", 0, 0, 0, *p[a], *p[b], *p[c], 0) for a, b, c in faces)
    path.write_bytes(b"\0" * 80 + struct.pack("<I", len(faces)) + body)


@unittest.skipIf(np is None, "needs numpy and pillow: pip install -r requirements.txt")
class Check(unittest.TestCase):
    def report(self, faces):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "cube.stl"
            cube(f, faces)
            return check.check(str(f))

    def test_whole_cube(self):
        text = str(self.report(FACES))
        self.assertRegex(text, r"8\.0")          # 20 mm cube = 8 cm3
        self.assertIn("True", text)

    def test_missing_face_is_caught(self):
        self.assertNotEqual(str(self.report(FACES)), str(self.report(FACES[:-1])))
        self.assertIn("False", str(self.report(FACES[:-1])))


if __name__ == "__main__":
    unittest.main()
