"""`cairn grammar` output, assembled from the spec tables and the EBNF file."""

from __future__ import annotations

import json
from pathlib import Path

from .tokens import KEYWORDS

ROOT = Path(__file__).resolve().parents[2]

CODES = {
    "E0001": "unexpected token",
    "E0002": "missing semicolon",
    "E0003": "unterminated string",
    "E0004": "source is not valid UTF-8",
    "E0005": "literal out of range for its type or character",
    "E0006": "struct literal in a condition must be parenthesised",
    "E0007": "unknown string escape",
    "E0101": "type mismatch, or a value with no expected type",
    "E0102": "implicit numeric conversion is not allowed",
    "E0103": "invalid `as` cast",
    "E0104": "array length does not match its type",
    "E0105": "missing type annotation",
    "E0106": "`unit` used where a value is required",
    "E0107": "function pointer arity or type mismatch",
    "E0201": "unresolved name",
    "E0203": "module used without `use`",
    "E0204": "duplicate module leaf name in one program",
    "E0205": "unused `use`",
    "E0206": "import cycle",
    "E0207": "duplicate definition in one scope",
    "E0208": "case rule violated",
    "E0301": "value escapes its region",
    "E0302": "value at a deeper depth stored into a shallower place",
    "E0311": "assignment to a read-only place",
    "E0312": "`let` of a view type",
    "E0313": "view returned from a function",
    "E0401": "two `mut` accesses to one root in one statement",
    "E0402": "`mut` and a view of one root in one call",
    "E0410": "use of a moved value",
    "E0411": "move out of a field or element",
    "E0412": "copy or iteration of an affine value",
    "E0501": "non-exhaustive match",
    "E0502": "unreachable pattern",
    "E0503": "match subject type is not matchable",
    "W0001": "unused binding, unless its name begins with `_`",
    "W0002": "unused constant",
    "B0001": "f32, f64, floats, and float arithmetic are not in Cairn-0",
    "B0002": "math, time, and rand are not in Cairn-0",
    "B0003": "native emission, optimisation, and the cache are not in Cairn-0",
    "B0004": "JSON diagnostics are not in Cairn-0",
    "B0005": "sort.u64, sort.i64, and sort.str are not in Cairn-0",
}

TRAPS = {
    "T0001": "index out of range",
    "T0002": "integer overflow",
    "T0003": "division by zero or overflow",
    "T0004": "explicit trap",
    "T0005": "stack exhausted",
    "T0006": "shift amount too large",
    "T0007": "float to integer out of range",
}


def grammar_object() -> dict:
    ebnf = (ROOT / "grammar" / "cairn.ebnf").read_text(encoding="utf-8")
    return {
        "keywords": sorted(KEYWORDS),
        "grammar": ebnf,
        "codes": CODES,
        "traps": TRAPS,
    }


def grammar_json() -> str:
    return json.dumps(grammar_object(), ensure_ascii=False, indent=2)
