# Design to print

**Will this part print?**

A failed 3D print can cost hours. These two scripts catch common problems first: gaps in the model, a part too big for the printer, too little contact with the bed, and steep overhangs.

![Four views of an L-shaped bracket](../../docs/images/design-to-print.png)

## Try it

```
pip install -r requirements.txt
python3 parts/bracket.py
python3 check.py exports/bracket.stl
python3 render.py bracket.png exports/bracket.stl --title "Bracket"
```

The bracket passes, with one warning about a small steep area.

## Limits

- The size check is for a 256 mm printer bed.
- The weight assumes solid PLA plastic.
- It checks shape only. It doesn't predict strength or fit.
