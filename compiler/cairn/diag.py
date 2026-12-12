"""Source spans, diagnostics, and the two output formats."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Iterable


@dataclass(frozen=True)
class Span:
    file: str
    start: int
    end: int

    def merge(self, other: "Span") -> "Span":
        if self.file != other.file:
            return self
        return Span(self.file, min(self.start, other.start), max(self.end, other.end))


@dataclass
class Source:
    path: str
    data: bytes

    def __post_init__(self) -> None:
        self.line_starts = [0]
        for i, byte in enumerate(self.data):
            if byte == 0x0A:
                self.line_starts.append(i + 1)
        self.text = self.data.decode("utf-8", errors="replace")

    def line_col(self, offset: int) -> tuple[int, int]:
        """One-based line and byte column."""
        lo, hi = 0, len(self.line_starts) - 1
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if self.line_starts[mid] <= offset:
                lo = mid
            else:
                hi = mid - 1
        return lo + 1, offset - self.line_starts[lo] + 1

    def line_text(self, line: int) -> str:
        start = self.line_starts[line - 1]
        end = self.data.find(b"\n", start)
        if end < 0:
            end = len(self.data)
        return self.data[start:end].decode("utf-8", errors="replace")


@dataclass
class Diagnostic:
    code: str
    severity: str
    span: Span
    message: str
    notes: list[str] = field(default_factory=list)
    fix: str | None = None

    @property
    def is_error(self) -> bool:
        return self.severity == "error"


class Diagnostics:
    def __init__(self) -> None:
        self.sources: dict[str, Source] = {}
        self.items: list[Diagnostic] = []

    def add_source(self, path: str, data: bytes) -> Source:
        source = self.sources.get(path)
        if source is None:
            source = Source(path, data)
            self.sources[path] = source
        return source

    def add(
        self,
        code: str,
        span: Span,
        message: str,
        *,
        notes: Iterable[str] = (),
        fix: str | None = None,
    ) -> Diagnostic:
        severity = "warning" if code.startswith("W") else "error"
        diag = Diagnostic(code, severity, span, message, list(notes), fix)
        self.items.append(diag)
        return diag

    def error(self, code: str, span: Span, message: str, **kw) -> Diagnostic:
        return self.add(code, span, message, **kw)

    def warning(self, code: str, span: Span, message: str, **kw) -> Diagnostic:
        return self.add(code, span, message, **kw)

    @property
    def errors(self) -> int:
        return sum(1 for item in self.items if item.is_error)

    def sorted(self) -> list[Diagnostic]:
        return sorted(self.items, key=lambda d: (d.span.file, d.span.start, d.code))

    def jsonl(self) -> str:
        lines = []
        for diag in self.sorted():
            source = self.sources.get(diag.span.file)
            if source is None:
                line = col = 1
            else:
                line, col = source.line_col(diag.span.start)
            obj = {
                "code": diag.code,
                "severity": diag.severity,
                "file": diag.span.file,
                "line": line,
                "col": col,
                "start": diag.span.start,
                "end": diag.span.end,
                "message": diag.message,
                "notes": diag.notes,
            }
            if diag.fix is not None:
                obj["fix"] = diag.fix
            lines.append(json.dumps(obj, ensure_ascii=False, separators=(",", ":")))
        return "\n".join(lines)

    def text(self) -> str:
        out: list[str] = []
        for diag in self.sorted():
            source = self.sources.get(diag.span.file)
            if source is None:
                line = col = 1
            else:
                line, col = source.line_col(diag.span.start)
            out.append(
                f"{diag.severity}[{diag.code}] {diag.span.file}:{line}:{col}: {diag.message}"
            )
            out.extend(f"  {note}" for note in diag.notes)
            if diag.fix is not None:
                out.append(f"  fix: {diag.fix}")
            if source is not None and 1 <= line <= len(source.line_starts):
                text = source.line_text(line)
                gutter = str(line)
                out.append(f"  {gutter} | {text}")
                width = max(1, diag.span.end - diag.span.start)
                width = min(width, max(1, len(text) - col + 2))
                out.append(f"  {' ' * len(gutter)} | {' ' * (col - 1)}{'^' * width}")
        return "\n".join(out)
