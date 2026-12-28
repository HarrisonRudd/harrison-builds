"""Claims ledger: every number and named fact a figure shows, each traced to a file and line.

A claim is one of:
  FACT     read from a source; `source` names a local file, a 1-based line and a quote that must be on that line.
  DERIVED  computed here from other claims by `formula`; `check` names the value a source states for it, and the
           recomputed value must match within `tolerance`.
  OPEN     a value our analysis assumed because the real one is not published; shown on screen with a marker.
  FIGURE   a drawing parameter (an exaggeration factor, a figure number); its source is the scene file itself.

A URL may be named in `url`, but it is never fetched: the claim still needs a local file and line that records it
(a sources file, a findings note). Nothing here touches the network.
"""
from __future__ import annotations

import ast
import json
import math
import re
from pathlib import Path

STATUSES = ("FACT", "DERIVED", "OPEN", "FIGURE")
OPEN_MARK = "†"   # dagger after an assumed value


class LedgerError(Exception):
    pass


_ALLOWED_FUNCS = {"sqrt": math.sqrt, "atan": math.atan, "tan": math.tan, "degrees": math.degrees,
                  "min": min, "max": max, "abs": abs}


def safe_eval(expr: str, names: dict) -> float:
    """Arithmetic only: numbers, names, + - * / ** and a few math functions. No attributes, calls on names only."""
    tree = ast.parse(expr, mode="eval")

    def ev(node):
        if isinstance(node, ast.Expression):
            return ev(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return node.value
        if isinstance(node, ast.Name):
            if node.id in names:
                return names[node.id]
            raise LedgerError(f"formula names '{node.id}', which is not an input")
        if isinstance(node, ast.BinOp):
            a, b = ev(node.left), ev(node.right)
            if isinstance(node.op, ast.Pow) and (abs(b) > 16 or abs(a) > 1e6):
                raise LedgerError("formula power is out of range")
            ops = {ast.Add: lambda: a + b, ast.Sub: lambda: a - b, ast.Mult: lambda: a * b,
                   ast.Div: lambda: a / b, ast.Pow: lambda: a ** b}
            for k, f in ops.items():
                if isinstance(node.op, k):
                    return f()
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
            v = ev(node.operand)
            return -v if isinstance(node.op, ast.USub) else v
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _ALLOWED_FUNCS \
                and not node.keywords:
            return _ALLOWED_FUNCS[node.func.id](*[ev(a) for a in node.args])
        raise LedgerError(f"formula uses something other than arithmetic: {ast.dump(node)[:80]}")

    return float(ev(tree))


def _norm_ws(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def check_source(src: dict, root: Path) -> str | None:
    """None if the quote is on the named line of the named file, else the reason it is not."""
    if not isinstance(src, dict) or "file" not in src or "line" not in src or "quote" not in src:
        return "source needs file, line and quote"
    rel = Path(src["file"])
    if rel.is_absolute() or ".." in rel.parts:
        return f"source path must be relative to the ledger root, without '..': {src['file']}"
    path = (root / rel).resolve()
    try:
        path.relative_to(root.resolve())
    except ValueError:
        return f"source path leaves the ledger root: {src['file']}"
    if not path.is_file():
        return f"source file not found: {src['file']}"
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    n = int(src["line"])
    if not 1 <= n <= len(lines):
        return f"{src['file']} has {len(lines)} lines, not line {n}"
    if _norm_ws(src["quote"]) not in _norm_ws(lines[n - 1]):
        return f"quote not on {src['file']}:{n}"
    return None


_FORMAT = re.compile(r"[^{}]*\{:[^{}!]*\}[^{}]*")


def fmt_value(claim: dict, value=None) -> str:
    v = claim["value"] if value is None else value
    if isinstance(v, str):
        return v
    f = claim.get("format")
    if f:
        if not _FORMAT.fullmatch(f):
            raise LedgerError(f"format for {claim.get('id')} must be one {{:spec}} field, like {{:.1f}}")
        return f.format(v)
    if float(v).is_integer():
        return str(int(v))
    return ("%.3f" % v).rstrip("0").rstrip(".")


class Ledger:
    def __init__(self, data: dict, path: Path, root: Path):
        self.path, self.root = path, root
        self.claims = {}
        for c in data.get("claims", []):
            if c.get("id") in self.claims:
                raise LedgerError(f"claim id used twice: {c.get('id')}")
            self.claims[c["id"]] = dict(c)
        self.used = set()

    MAX_UP = 4      # a ledger's own root may sit at most this many folders above it

    @classmethod
    def load(cls, path: Path, root: Path | None = None):
        """The root is --root when given. Otherwise the ledger's "root", which must be its own folder or an ancestor
        at most MAX_UP levels up, written as a relative path of '..' steps, so a ledger cannot point the source
        checks at an unrelated part of the disk."""
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        if root:
            return cls(data, Path(path), Path(root).resolve())
        rel = str(data.get("root", "."))
        parts = Path(rel).parts
        if Path(rel).is_absolute() or any(p not in ("..", ".") for p in parts) or parts.count("..") > cls.MAX_UP:
            raise LedgerError(f"ledger root must be '.' or up to {cls.MAX_UP} '..' steps, not {rel!r}; "
                              "pass --root for anything else")
        return cls(data, Path(path), (Path(path).parent / rel).resolve())

    def add_figure_param(self, cid, value, text, scene_path: Path, needle: str, root: Path):
        """Register a drawing parameter whose source is the scene file line that sets it."""
        lines = scene_path.read_text(encoding="utf-8").splitlines()
        line = next((i + 1 for i, l in enumerate(lines) if needle in l), None)
        try:
            rel = scene_path.resolve().relative_to(root.resolve()).as_posix()
        except ValueError:
            rel = scene_path.name
        self.claims[cid] = {"id": cid, "value": value, "status": "FIGURE", "text": text,
                            "source": {"file": rel, "line": line or 1, "quote": needle}}

    def get(self, cid: str) -> dict:
        if cid not in self.claims:
            raise LedgerError(f"no claim '{cid}' in {self.path.name}")
        self.used.add(cid)
        c = self.claims[cid]
        if c.get("status") == "DERIVED" and "value" not in c:
            c["value"] = self._derive(c)
        return c

    def value(self, cid: str):
        return self.get(cid)["value"]

    def _derive(self, c):
        names = {k: self.value(v) for k, v in c.get("inputs", {}).items()}
        return safe_eval(c["formula"], names)

    def display(self, cid: str, with_unit=True, mark_open=True) -> str:
        c = self.get(cid)
        s = fmt_value(c)
        if with_unit and c.get("unit"):
            s += c.get("unit_sep", " ") + c["unit"]
        if mark_open and self.is_open(cid):
            s += OPEN_MARK
        return s

    def is_open(self, cid: str) -> bool:
        """OPEN itself, or DERIVED from anything OPEN: an assumption carries into what is computed from it."""
        c = self.claims.get(cid, {})
        if c.get("status") == "OPEN":
            return True
        if c.get("status") == "DERIVED":
            return any(self.is_open(v) for v in c.get("inputs", {}).values())
        return False

    @staticmethod
    def _unstated(claim, source):
        """Why the quote does not state the value, or None. Text values and explained exemptions are left to the reader."""
        v = claim.get("value")
        if isinstance(v, bool) or not isinstance(v, (int, float)) or str(claim.get("value_exempt", "")).strip():
            return None
        said = [float(n.replace(",", "").replace("\u2212", "-")) for n in re.findall(r"(?<![\w.])[-\u2212]?\d[\d,]*(?:\.\d+)?|(?<=\d-)\d+(?:\.\d+)?", source.get("quote", ""))]
        if any(abs(n - v) <= 1e-9 * max(1.0, abs(v)) for n in said):
            return None
        return f"the quote does not state {v:g}; quote the number, or add value_exempt with the reason"

    def verify(self) -> list:
        """Every problem with the ledger: bad sources, failed recomputes, unknown statuses."""
        problems = []
        for cid, c in sorted(self.claims.items()):
            st = c.get("status")
            if st not in STATUSES:
                problems.append(f"{cid}: status '{st}' is not one of {', '.join(STATUSES)}")
                continue
            if st in ("FACT", "OPEN", "FIGURE"):
                if "value" not in c:
                    problems.append(f"{cid}: no value")
                why = check_source(c.get("source"), self.root)
                if not why and st == "FACT":
                    why = self._unstated(c, c["source"])
                if why:
                    problems.append(f"{cid}: {why}")
            if st == "DERIVED":
                for k in ("formula", "inputs"):
                    if k not in c:
                        problems.append(f"{cid}: DERIVED needs {k}")
                if "formula_source" in c:
                    why = check_source(c["formula_source"], self.root)
                    if why:
                        problems.append(f"{cid} formula: {why}")
                try:
                    got = self._derive(c)
                    c["value"] = got
                except (LedgerError, ArithmeticError, ValueError, TypeError, SyntaxError) as e:
                    problems.append(f"{cid}: cannot compute ({e})")
                    continue
                chk = c.get("check")
                if not chk:
                    if not str(c.get("check_exempt", "")).strip():
                        problems.append(f"{cid}: DERIVED needs a check against a stated value, or check_exempt "
                                        "with the reason no source states one")
                    continue
                why = check_source(chk.get("source"), self.root) or self._unstated(chk, chk["source"])
                if why:
                    problems.append(f"{cid} check: {why}")
                tol = float(chk.get("tolerance", 0.01))
                want = float(chk["value"])
                if abs(got - want) > tol * max(1.0, abs(want)):
                    problems.append(f"{cid}: computed {got:.4g}, source states {want:g} (tolerance {tol:g})")
            if c.get("format"):
                try:
                    fmt_value(dict(c, value=c.get("value", 0.0)))
                except (LedgerError, ValueError) as e:
                    problems.append(f"{cid}: {e}")
            if c.get("url") and not c.get("source"):
                problems.append(f"{cid}: a URL alone is not enough; name the local file and line that records it")
        return problems

    def rows(self, only_used=True):
        out = []
        for cid in sorted(self.claims):
            if only_used and cid not in self.used:
                continue
            c = self.claims[cid]
            src = c.get("source") or (c.get("check") or {}).get("source") or c.get("formula_source") or {}
            where = f"{src['file']}:{src['line']}" if src.get("file") else                 "computed here from " + ", ".join(sorted(c.get("inputs", {}).values()))
            out.append({"id": cid, "shown": self.display(cid), "status": c.get("status"), "text": c.get("text", ""),
                        "where": where, "quote": src.get("quote", ""),
                        "origin": c.get("origin", ""), "url": c.get("url", ""), "formula": c.get("formula", ""),
                        "inputs": c.get("inputs", {}), "check_exempt": c.get("check_exempt", ""),
                        "open": self.is_open(cid)})
        return out
