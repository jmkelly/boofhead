"""Lexer for Cairn source text (SPEC.md Section 2)."""

from __future__ import annotations

from . import ast
from .diag import Diagnostics, Source, Span
from .tokens import (
    BYTE,
    EOF,
    FLOAT,
    IDENT,
    INT,
    KEYWORD,
    KEYWORDS,
    LONGEST_FIRST,
    PUNCT,
    RESERVED,
    STR,
    Token,
    UIDENT,
)

_HEX = b"0123456789abcdefABCDEF"
_DIGITS = {2: b"01", 8: b"01234567", 10: b"0123456789", 16: _HEX}


def _is_digit(byte: int) -> bool:
    return 0x30 <= byte <= 0x39


def _is_ident_start(byte: int) -> bool:
    return byte == 0x5F or 0x41 <= byte <= 0x5A or 0x61 <= byte <= 0x7A


def _is_ident_continue(byte: int) -> bool:
    return _is_ident_start(byte) or _is_digit(byte)


def _digits_valid(raw: str, base: int) -> bool:
    if not raw:
        return False
    allowed = {chr(b) for b in _DIGITS[base]}
    if raw[0] == "_" or raw[-1] == "_":
        return False
    previous_underscore = False
    for ch in raw:
        if ch == "_":
            if previous_underscore:
                return False
            previous_underscore = True
            continue
        if ch not in allowed:
            return False
        previous_underscore = False
    return True


class _Lexer:
    def __init__(self, source: Source, diags: Diagnostics) -> None:
        self.source = source
        self.diags = diags
        self.data = source.data
        self.size = len(self.data)
        self.path = source.path
        self.tokens: list[Token] = []
        self.pending: list[ast.Comment] = []
        self.last_end = 0
        self.valid_utf8 = True

    # ------------------------------------------------------------------ helpers

    def span(self, start: int, end: int) -> Span:
        return Span(self.path, start, end)

    def error(self, code: str, start: int, end: int, message: str) -> None:
        self.diags.error(code, self.span(start, end), message)

    def emit(
        self,
        kind: str,
        text: str,
        start: int,
        end: int,
        value: object = None,
        bad: bool = False,
    ) -> Token:
        token = Token(kind, text, self.span(start, end), value, bad)
        token.leading = self.pending
        self.pending = []
        self.tokens.append(token)
        self.last_end = end
        return token

    def seq_len(self, at: int) -> int:
        """Length of one UTF-8 sequence, or 1 when the byte is not a lead."""
        lead = self.data[at]
        if lead < 0x80:
            return 1
        if 0xC2 <= lead <= 0xDF:
            want = 2
        elif 0xE0 <= lead <= 0xEF:
            want = 3
        elif 0xF0 <= lead <= 0xF4:
            want = 4
        else:
            return 1
        if at + want > self.size:
            return 1
        for k in range(1, want):
            if not 0x80 <= self.data[at + k] <= 0xBF:
                return 1
        return want

    # ------------------------------------------------------------------- escapes

    def escape(self, at: int, in_byte: bool) -> tuple[bytes, int]:
        """Decode one escape starting at the backslash. Returns bytes and next index."""
        self.data[at]
        i = at + 1
        if i >= self.size:
            self.error("E0007", at, i, "unterminated escape sequence")
            return b"", i
        ch = self.data[i]
        simple = {
            ord("\\"): b"\\",
            ord('"'): b'"',
            ord("n"): b"\n",
            ord("r"): b"\r",
            ord("t"): b"\t",
            ord("0"): b"\0",
        }
        if ch in simple:
            return simple[ch], i + 1
        if in_byte and ch == ord("'"):
            return b"'", i + 1
        if ch == ord("x"):
            j = i + 1
            if j + 2 <= self.size and self.data[j] in _HEX and self.data[j + 1] in _HEX:
                value = int(self.data[j : j + 2], 16)
                if value >= 0x80:
                    self.error(
                        "E0005",
                        at,
                        j + 2,
                        "\\x escape must be below 0x80; use \\u{...}",
                    )
                return bytes([value]), j + 2
            self.error("E0007", at, min(i + 1, self.size), "invalid \\x escape")
            return b"", min(i + 1, self.size)
        if ch == ord("u") and i + 1 < self.size and self.data[i + 1] == ord("{"):
            j = i + 2
            k = j
            while k < self.size and self.data[k] != ord("}"):
                k += 1
            if k < self.size:
                digits = self.data[j:k]
                try:
                    codepoint = int(digits, 16) if digits else -1
                except ValueError:
                    codepoint = -1
                if (
                    0 <= codepoint <= 0x10FFFF
                    and not 0xD800 <= codepoint <= 0xDFFF
                ):
                    return chr(codepoint).encode("utf-8"), k + 1
            self.error("E0007", at, min(k + 1, self.size), "invalid \\u{...} escape")
            return b"", min(k + 1, self.size)
        self.error("E0007", at, i + 1, f"unknown escape `\\{chr(ch)}`")
        return b"", i + 1

    # ------------------------------------------------------------------- tokens

    def string(self, at: int) -> int:
        errors_before = len(self.diags.items)
        i = at + 1
        out = bytearray()
        closed = False
        while i < self.size:
            byte = self.data[i]
            if byte == 0x22:
                i += 1
                closed = True
                break
            if byte in (0x0A, 0x0D):
                break
            if byte == 0x5C:
                decoded, i = self.escape(i, False)
                out.extend(decoded)
                continue
            length = self.seq_len(i)
            out.extend(self.data[i : i + length])
            i += length
        if not closed:
            self.error("E0003", at, i, "unterminated string literal")
        text = self.data[at:i].decode("utf-8", errors="replace")
        bad = not closed or len(self.diags.items) > errors_before
        self.emit(STR, text, at, i, bytes(out), bad=bad)
        return i

    def byte_literal(self, at: int) -> int:
        errors_before = len(self.diags.items)
        i = at + 2
        out = bytearray()
        if i < self.size and self.data[i] == 0x27:
            i += 1
        elif i < self.size:
            if self.data[i] == 0x5C:
                decoded, i = self.escape(i, True)
                out.extend(decoded)
            else:
                length = self.seq_len(i)
                out.extend(self.data[i : i + length])
                i += length
            if i < self.size and self.data[i] == 0x27:
                i += 1
            else:
                self.error("E0003", at, i, "unterminated byte literal")
        if len(out) != 1 or out[0] > 0x7F:
            self.error(
                "E0005",
                at,
                i,
                "byte literal must be one character in 0x00..0x7f",
            )
        value = out[0] if out and out[0] <= 0x7F else 0
        text = self.data[at:i].decode("utf-8", errors="replace")
        self.emit(BYTE, text, at, i, value, bad=len(self.diags.items) > errors_before)
        return i

    def number(self, at: int) -> int:
        i = at
        if (
            self.data[i] == 0x30
            and i + 1 < self.size
            and self.data[i + 1] in b"xXoObB"
        ):
            marker = self.data[i + 1]
            base = {ord("x"): 16, ord("X"): 16, ord("o"): 8, ord("O"): 8,
                    ord("b"): 2, ord("B"): 2}[marker]
            j = i + 2
            k = j
            while k < self.size and (
                self.data[k] == 0x5F or self.data[k] in _DIGITS[base]
            ):
                k += 1
            while k < self.size and _is_ident_continue(self.data[k]):
                k += 1
            raw = self.data[j:k].decode("ascii")
            if not _digits_valid(raw, base):
                self.error("E0001", at, k, "malformed integer literal")
            try:
                value = int(raw.replace("_", ""), base)
            except ValueError:
                value = 0
            text = self.data[at:k].decode("ascii")
            self.emit(INT, text, at, k, value)
            return k

        j = i
        while j < self.size and (self.data[j] == 0x5F or _is_digit(self.data[j])):
            j += 1
        is_float = False
        if (
            j < self.size
            and self.data[j] == 0x2E
            and j + 1 < self.size
            and _is_digit(self.data[j + 1])
        ):
            is_float = True
            j += 1
            while j < self.size and (self.data[j] == 0x5F or _is_digit(self.data[j])):
                j += 1
        if j < self.size and self.data[j] in b"eE":
            k = j + 1
            if k < self.size and self.data[k] in b"+-":
                k += 1
            if k < self.size and _is_digit(self.data[k]):
                is_float = True
                j = k
                while j < self.size and (
                    self.data[j] == 0x5F or _is_digit(self.data[j])
                ):
                    j += 1
        raw = self.data[at:j].decode("ascii")
        if is_float:
            clean = raw.replace("_", "")
            valid = all(
                ch != "_"
                or (0 < index < len(raw) - 1 and raw[index - 1].isdigit() and raw[index + 1].isdigit())
                for index, ch in enumerate(raw)
            )
            if not valid:
                self.error("E0001", at, j, "malformed float literal")
            try:
                value = float(clean)
            except ValueError:
                self.error("E0001", at, j, "malformed float literal")
                value = 0.0
            self.emit(FLOAT, raw, at, j, value)
            return j
        if not _digits_valid(raw, 10):
            self.error("E0001", at, j, "malformed integer literal")
        try:
            value = int(raw.replace("_", ""), 10)
        except ValueError:
            value = 0
        self.emit(INT, raw, at, j, value)
        return j

    def ident(self, at: int) -> int:
        j = at
        while j < self.size and _is_ident_continue(self.data[j]):
            j += 1
        word = self.data[at:j].decode("ascii")
        if word in KEYWORDS:
            self.emit(KEYWORD, word, at, j)
        elif word in RESERVED:
            self.error(
                "E0001",
                at,
                j,
                f"`{word}` is reserved and cannot be used (SPEC.md 16.3)",
            )
            self.emit(IDENT, word, at, j, word)
        elif word[0].isupper():
            self.emit(UIDENT, word, at, j, word)
        else:
            self.emit(IDENT, word, at, j, word)
        return j

    def punctuation(self, at: int) -> int | None:
        if self.data[at : at + 2] == b"=>":
            self.emit(PUNCT, "=>", at, at + 2)
            return at + 2
        for punct in LONGEST_FIRST:
            raw = punct.encode("ascii")
            if self.data.startswith(raw, at):
                self.emit(PUNCT, punct, at, at + len(raw))
                return at + len(raw)
        return None

    def comment(self, at: int) -> int:
        j = at + 2
        while j < self.size and self.data[j] not in (0x0A, 0x0D):
            j += 1
        own_line = True
        if self.tokens:
            gap = self.data[self.last_end : at]
            own_line = b"\n" in gap or b"\r" in gap
        text = self.data[at:j].decode("utf-8", errors="replace")
        self.pending.append(ast.Comment(text, self.span(at, j), own_line))
        return j

    def bad(self, at: int, end: int, message: str | None) -> int:
        if message is not None:
            self.error("E0001", at, end, message)
        text = self.data[at:end].decode("utf-8", errors="replace")
        self.emit("bad", text, at, end, None, bad=True)
        return end

    # ---------------------------------------------------------------------- run

    def run(self) -> list[Token]:
        try:
            self.data.decode("utf-8")
        except UnicodeDecodeError as exc:
            self.valid_utf8 = False
            self.error("E0004", exc.start, exc.start + 1, "source is not valid UTF-8")

        i = 0
        while i < self.size:
            byte = self.data[i]
            if byte == 0x0A:
                i += 1
                continue
            if byte == 0x0D:
                if i + 1 < self.size and self.data[i + 1] == 0x0A:
                    i += 2
                else:
                    self.error("E0001", i, i + 1, "lone carriage return")
                    i += 1
                continue
            if byte in (0x20, 0x09):
                i += 1
                continue
            if byte == 0x2F and i + 1 < self.size and self.data[i + 1] == 0x2F:
                i = self.comment(i)
                continue
            if byte == 0x22:
                i = self.string(i)
                continue
            if byte == 0x62 and i + 1 < self.size and self.data[i + 1] == 0x27:
                i = self.byte_literal(i)
                continue
            if _is_digit(byte):
                i = self.number(i)
                continue
            if _is_ident_start(byte):
                i = self.ident(i)
                continue
            if byte >= 0x80:
                length = self.seq_len(i)
                if self.valid_utf8:
                    i = self.bad(
                        i,
                        i + length,
                        "non-ASCII character outside a string or comment",
                    )
                else:
                    i = self.bad(i, i + length, None)
                continue
            next_at = self.punctuation(i)
            if next_at is not None:
                i = next_at
                continue
            i = self.bad(i, i + 1, f"unexpected character `{chr(byte)}`")

        self.emit(EOF, "", self.size, self.size)
        return self.tokens


def lex(source: Source, diags: Diagnostics) -> list[Token]:
    return _Lexer(source, diags).run()
