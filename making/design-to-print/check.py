"""Printability report for STL files before slicing.

    python check.py part.stl [more.stl ...] [--with inlay.stl ...] [--json]

Files after --with are parts of a multi-material assembly that sit on the first files (a trail on
terrain, raised text): they get the closed-mesh and size checks but not the on-the-bed checks.

Per file: triangles, closed/manifold edges, size, fits the P1S (256 mm cube), sits on z = 0,
bed-contact area, overhang area steeper than 45 deg that is not on the bed (needs support or
redesign), solid volume and solid-PLA mass. Exit code 1 if anything is a hard fail.
"""

import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from render import read_stl  # noqa: E402

BED = 256.0
PLA_DENSITY = 1.24          # g/cm3


def check(path, on_part=False):
    t = read_stl(path)
    v = t.reshape(-1, 3)
    lo, hi = v.min(0), v.max(0)
    n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    a2 = np.linalg.norm(n, axis=1)
    area = a2 / 2
    nz = np.divide(n[:, 2], a2, out=np.zeros_like(a2), where=a2 > 0)
    volume = abs(np.einsum("ij,ij->i", t[:, 0], np.cross(t[:, 1], t[:, 2])).sum()) / 6
    # edge manifoldness: every undirected edge shared by exactly two faces, in opposite directions
    q = np.round(v / 1e-4).astype(np.int64)
    _, vid = np.unique(q, axis=0, return_inverse=True)
    f = vid.reshape(-1, 3)
    e = np.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]])
    und = np.sort(e, axis=1)
    _, cnt = np.unique(und, axis=0, return_counts=True)
    bad_edges = int((cnt != 2).sum())
    _, dcnt = np.unique(e, axis=0, return_counts=True)
    flipped = int((dcnt > 1).sum())
    zmin = lo[2]
    face_z = t[:, :, 2].max(1)
    on_bed = (nz < -0.999) & (face_z - zmin < 0.05)
    overhang = (nz < -np.cos(np.radians(45))) & ~on_bed & (face_z - zmin > 0.3)
    r = {
        "file": str(path), "triangles": len(t),
        "size_mm": [round(float(x), 2) for x in hi - lo],
        "min_z": round(float(zmin), 3),
        "closed": bad_edges == 0 and flipped == 0, "open_or_nonmanifold_edges": bad_edges, "flipped_edges": flipped,
        "fits_p1s": bool(((hi - lo) <= BED).all()),
        "bed_contact_mm2": round(float(area[on_bed].sum()), 1),
        "overhang_mm2_over_45deg": round(float(area[overhang].sum()), 1),
        "volume_cm3": round(volume / 1000, 2), "solid_pla_g": round(volume / 1000 * PLA_DENSITY, 1),
    }
    if on_part:
        r["role"] = "assembly part (bed checks skipped)"
        r["hard_fail"] = ["not closed / non-manifold"] if not r["closed"] else []
        r["warnings"] = []
        return r
    r["hard_fail"] = [m for m, bad in (("not closed / non-manifold", not r["closed"]), ("too big for P1S", not r["fits_p1s"]),
                                       ("not on bed (min z != 0)", abs(zmin) > 0.01), ("no bed contact", r["bed_contact_mm2"] < 1))
                      if bad]
    r["warnings"] = ([f"{r['overhang_mm2_over_45deg']} mm2 overhang > 45 deg: support, chamfer or reorient"]
                     if r["overhang_mm2_over_45deg"] > 5 else [])
    if r["bed_contact_mm2"] and r["bed_contact_mm2"] < 0.05 * max(1, float((hi - lo)[0] * (hi - lo)[1])):
        r["warnings"].append("small bed contact for its footprint: consider a brim or a flat")
    return r


def main(argv):
    as_json = "--json" in argv
    args = [a for a in argv if a != "--json"]
    cut = args.index("--with") if "--with" in args else len(args)
    res = [check(p) for p in args[:cut]] + [check(p, on_part=True) for p in args[cut + 1:]]
    if as_json:
        print(json.dumps(res, indent=1))
    else:
        for r in res:
            s = r["size_mm"]
            print(f"{Path(r['file']).name}: {s[0]} x {s[1]} x {s[2]} mm, {r['triangles']:,} tris, "
                  f"{r['volume_cm3']} cm3 (~{r['solid_pla_g']} g solid PLA), bed contact {r['bed_contact_mm2']} mm2, "
                  f"closed={r['closed']}" + (f"  [{r['role']}]" if "role" in r else ""))
            for m in r["hard_fail"]:
                print("  FAIL", m)
            for m in r["warnings"]:
                print("  warn", m)
    return 1 if any(r["hard_fail"] for r in res) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
