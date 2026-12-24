"""Example part: an L-bracket with two M4 clearance holes per leg.

Run:  python parts/bracket.py
Writes exports/bracket.{step,stl,3mf}
"""

from pathlib import Path

from build123d import (
    Axis, BuildPart, Box, Cylinder, Locations, Mode,
    export_step, export_stl, Mesher, fillet,
)

OUT = Path(__file__).resolve().parent.parent / "exports"
OUT.mkdir(exist_ok=True)

# Parameters (mm)
WIDTH = 30.0       # along X
LEG = 40.0         # length of each leg
THICK = 4.0        # wall thickness
HOLE_D = 4.4       # M4 clearance
INNER_FILLET = 3.0

with BuildPart() as bracket:
    # base leg on the bed (prints flat, no supports)
    Box(WIDTH, LEG, THICK)
    # upright leg
    with Locations((0, -LEG / 2 + THICK / 2, LEG / 2)):
        Box(WIDTH, THICK, LEG)
    # inner corner fillet for strength
    inner_edge = (
        bracket.edges()
        .filter_by(Axis.X)
        .sort_by(Axis.Z)
        .filter_by(lambda e: abs(e.center().Z - THICK / 2) < 1e-6
                   and abs(e.center().Y - (-LEG / 2 + THICK)) < 1e-6)
    )
    fillet(inner_edge, radius=INNER_FILLET)
    # holes in base leg
    with Locations((-WIDTH / 4, LEG / 6, 0), (WIDTH / 4, LEG / 6, 0)):
        Cylinder(HOLE_D / 2, THICK * 3, mode=Mode.SUBTRACT)
    # holes in upright leg
    with Locations((-WIDTH / 4, -LEG / 2 + THICK / 2, LEG * 0.65),
                   (WIDTH / 4, -LEG / 2 + THICK / 2, LEG * 0.65)):
        Cylinder(HOLE_D / 2, THICK * 3, rotation=(90, 0, 0), mode=Mode.SUBTRACT)

part = bracket.part
# put it on the build plate (z >= 0)
part = part.moved(part.location).translate((0, 0, -part.bounding_box().min.Z))

export_step(part, OUT / "bracket.step")
export_stl(part, OUT / "bracket.stl")
mesher = Mesher()
mesher.add_shape(part)
mesher.write(OUT / "bracket.3mf")

bb = part.bounding_box()
print(f"volume={part.volume:.1f} mm^3  size={bb.size.X:.1f} x {bb.size.Y:.1f} x {bb.size.Z:.1f} mm")
print("wrote", *(p.name for p in sorted(OUT.glob("bracket.*"))))
