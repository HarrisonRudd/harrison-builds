# Scene and ledger format

## Ledger (`ledger.json`)

```json
{
 "insideview_ledger": "0.1",
 "root": ".",
 "claims": [
  {"id": "focus", "value": 400, "unit": "mm", "status": "FACT", "text": "Focal length of the head",
   "source": {"file": "notes.md", "line": 48, "quote": "focus 400 mm"},
   "origin": "the paper the note came from", "url": "recorded, never fetched"},
  {"id": "half", "status": "DERIVED", "unit": "mm", "formula": "f/2", "inputs": {"f": "focus"},
   "check": {"value": 200, "tolerance": 0.01, "source": {"file": "...", "line": 12, "quote": "200 mm"}}},
  {"id": "guess", "value": 20, "unit": "mm", "status": "OPEN", "text": "Not published; our assumption",
   "source": {"file": "...", "line": 11, "quote": "swept 10 to 30 mm"}}
 ]
}
```

- `root` is relative to the ledger file; every `source.file` is relative to it and may not leave it.
- `quote` must appear on `line` (whitespace is normalised). The value must appear in it as a number. If the source spells it another way ("three"), add `value_exempt` with the reason.
- `format` is a Python format string for the value (`"{:.1f}"`, `"×{:.1f}"`, `"{:,.0f}"`); `unit_sep` sets the
  space before the unit (use `""` for `%`).
- DERIVED: `formula` is arithmetic over `inputs` (names to claim ids) with `sqrt`, `atan`, `tan`, `degrees`, `min`,
  `max`, `abs`. Give `check` with a stated value, or `check_exempt` with the reason no source states one.
  `formula_source` names the line where the formula itself is written.
- OPEN, and DERIVED from OPEN, show a dagger after the value.
- FIGURE claims are made by the engine for the figure number and the width exaggeration; their source is the scene.

## Scene (`scene.json`)

| Key | Meaning |
| :-- | :-- |
| `id` | lowercase id; output files are named from it |
| `mode` | `real-object` or `concept` |
| `fig`, `title`, `lead`, `caption` | header and caption text (templates) |
| `ledger` | path to the ledger, relative to the scene |
| `camera` | `bearing` (floor angle toward the viewer) and `elevation`, degrees |
| `scale.radial` | widen x and y by this factor; heights stay true; printed in the caption |
| `states` | `{label, default, options: [{id, text}]}`; `$s` in any value or template is the state id |
| `parts` | solids, below |
| `asserts` | `{expr, claims, text}`: `expr >= 0` must hold in every state; part heights are `<id>_z0`, `<id>_z1` |
| `labels` | `{part, side: left or right, text, at: [x, y, z] or at_cyl: {r, angle, z}}`; `angle` is front, back, left, right or degrees |
| `readouts` | panel rows per state: `{big, text}` |
| `legend` | `{ray: reaches, caught or escapes, text}` |
| `timeline.total` | MP4 and loop length in seconds (default 20) |

Text templates: `{id}` shows value and unit, `{id:n}` the value only, `{id:raw}` without the dagger. A digit typed
outside a token is refused.

### Parts

| `kind` | Fields |
| :-- | :-- |
| `lathe` | `z: [z0, z1]`, `r_out: [a, b]`, optional `r_in: [a, b]` (a shell), or `r_in` plus `thickness`; `cut: true` removes the half facing the viewer and draws section faces; `segments` |
| `box` | `x`, `y`, `z` ranges |
| `beam` | `z`, `r: [r0, r1]`; translucent, not physical |
| `rays` | `origin` or `origin_on: <part>` (top centre), `max_angle` (degrees), `per_side`, `length`, `pieces`, `targets` (lathe parts); each ray is classed by the first target it meets (`ray_class` on that part) or `escapes` |

Values: a number, `"@claim_id"`, or `"=expr"` over claim ids. Other part keys: `material` (metal, body, plate,
glass, lens, hot, beam), `form: schematic`, `schematic_fields`, `schematic_note`, `name` (for the caption),
`ground`, `floating: "<reason>"`, `group` (parts in one group may overlap), `physical: false`, `states`, `build`
(assembly order in the MP4).
