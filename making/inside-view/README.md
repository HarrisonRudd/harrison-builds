# Inside view

**What does this object look like cut open, and where did each number come from?**

Technical drawings often carry numbers nobody can trace. Here, each number has to point to a line in a source file. If the source doesn't say it, the figure doesn't build.

![A drawn stack of sieves with each count labeled](../../docs/images/inside-view.png)

## How it works

You write two small files. One describes the shapes. The other lists each number and the exact line it came from. The tool checks the sources, does any arithmetic itself, draws the object and lists the sources. A value you had to assume is marked as assumed on the drawing.

## Try it

```
python3 run.py build examples/sieves/scene.json --out out
```

Open `out/sieves.html`. The [file format](references/format.md) lists everything a drawing can contain.

## Limits

- It needs Chrome, Chromium or Edge for the final check and for pictures. Set `INSIDEVIEW_CHROME` if it can't find one.
- A video (`--formats html,mp4`) needs ffmpeg.
- It draws simple solids. It isn't a CAD program.
- A source line can itself be wrong. The tool proves where a number came from, not that it's true.
