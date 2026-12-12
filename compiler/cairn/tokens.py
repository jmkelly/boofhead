"""Token kinds and reserved word tables. Shared by the lexer and parser."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .diag import Span

KEYWORDS = frozenset(
    "and as break call const cont else enum false fn for if in let match "
    "mut not or region ret set struct true use view while".split()
)

# SPEC.md 16.3. These are not identifiers. The lexer reports the reserved-word
# rejection with E0001 rather than falling through to an identifier.
RESERVED = frozenset(
    "async await unsafe impl trait dyn pub mod type loop do goto yield defer "
    "try catch throw new self Self static extern macro gen var".split()
)

PUNCTUATION = (
    "->", "..", "==", "!=", "<=", ">=", "<<", ">>", "+%", "-%", "*%",
    "(", ")", "{", "}", "[", "]", ",", ";", ":", ".", "=", "+", "-", "*",
    "/", "%", "<", ">", "&", "|", "^", "~",
)

# LONGEST_FIRST is only used by the lexer's maximal munch.
LONGEST_FIRST = tuple(sorted(PUNCTUATION, key=len, reverse=True))

IDENT = "ident"
UIDENT = "uident"
INT = "int"
FLOAT = "float"
STR = "str"
BYTE = "byte"
KEYWORD = "kw"
PUNCT = "punct"
EOF = "eof"


@dataclass
class Token:
    kind: str
    text: str
    span: Span
    value: Any = None
    # For diagnostics after a lexer error; the parser still sees the token.
    bad: bool = False
    leading: list = field(default_factory=list)

    def is_kw(self, word: str) -> bool:
        return self.kind == KEYWORD and self.text == word

    def is_punct(self, text: str) -> bool:
        return self.kind == PUNCT and self.text == text

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"Token({self.kind}, {self.text!r})"
