#!/usr/bin/env python3
"""Generate `selfhost/grammar_text.bh` from the machine readable grammar.

Run from the repository root:

  python3 tools/embed_grammar.py           # regenerate the module
  python3 tools/embed_grammar.py --check   # verify it, then round trip the bytes

`boofhead-c grammar` prints the EBNF text, and `boofhead-c` is one binary with no search
path back to the repository, so the text is embedded the same way the runtime is.
One `buf.push_str` per grammar line means the embedded bytes are the file's bytes by
construction. `--check` proves it end to end: it regenerates the module in memory,
fails if the copy on disk differs, runs `selfhost/probe_grammar.bh` through `./boofhead
run`, and compares stdout byte for byte with the grammar file.

`--target` and `--probe` exist so the check can be pointed at a deliberately edited
copy outside the repository. The defaults are the tracked files.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GRAMMAR = ROOT / "grammar" / "boofhead.ebnf"
TARGET = ROOT / "selfhost" / "grammar_text.bh"
PROBE = ROOT / "selfhost" / "probe_grammar.bh"
BOOFHEAD = ROOT / "boofhead"

HEADER = """\
// Generated from grammar/boofhead.ebnf by tools/embed_grammar.py; do not edit.

use buf;

fn ebnf_text() -> str {
  let out: Buf = buf.init();
"""

FOOTER = """\
  ret buf.str(out);
}
"""

NEWLINE = b"\n"


def escape(data: bytes) -> str:
    """Escape one string literal body. ASCII only, like the runtime text generator."""
    out = []
    for byte in data:
        if byte == 0x5C:
            out.append("\\\\")
        elif byte == 0x22:
            out.append('\\"')
        elif byte == 0x09:
            out.append("\\t")
        elif byte == 0x0D:
            out.append("\\r")
        elif byte == 0x0A:
            out.append("\\n")
        elif 0x7F <= byte <= 0xFF:
            raise ValueError(
                f"grammar byte 0x{byte:02x} is non-ASCII; the Boofhead lexer spells "
                "`\\xHH` only below 0x80 and there is no other byte escape"
            )
        elif byte < 0x20 or byte == 0x7F:
            out.append(f"\\x{byte:02x}")
        else:
            out.append(chr(byte))
    return "".join(out)


def chunks(text: str) -> list[bytes]:
    """Split the grammar into lines, each keeping its terminator."""
    pieces = text.encode("utf-8").split(b"\n")
    tail = pieces.pop()
    result = [piece + b"\n" for piece in pieces]
    if tail:
        result.append(tail)
    return result


def render(text: str) -> str:
    lines = [HEADER.rstrip("\n")]
    for chunk in chunks(text):
        lines.append(f'  call buf.push_str(mut out, "{escape(chunk)}");')
    lines.append(FOOTER.rstrip("\n"))
    return "\n".join(lines) + "\n"


def check(target: Path, probe: Path) -> int:
    expected = render(GRAMMAR.read_text(encoding="utf-8")).encode("utf-8")
    on_disk = target.read_bytes() if target.exists() else b""
    if on_disk != expected:
        print(f"{target} differs from a fresh render", file=sys.stderr)
        return 1
    print(f"{target}: current, {len(expected)} bytes, {expected.count(NEWLINE)} lines")

    run = subprocess.run(
        [str(BOOFHEAD), "run", str(probe)],
        cwd=str(ROOT),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if run.returncode != 0:
        sys.stderr.write(run.stderr.decode("utf-8", "replace"))
        print(f"{probe}: exit {run.returncode}", file=sys.stderr)
        return run.returncode
    wanted = GRAMMAR.read_bytes()
    if run.stdout != wanted:
        print(
            f"grammar round trip differs: expected {len(wanted)} bytes, "
            f"got {len(run.stdout)}",
            file=sys.stderr,
        )
        return 1
    print(f"grammar round trip: {len(wanted)} bytes match the EBNF file")
    return 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true",
                        help="verify the module on disk and round trip the bytes")
    parser.add_argument("--target", default=str(TARGET), metavar="PATH",
                        help="generated module to write or verify")
    parser.add_argument("--probe", default=str(PROBE), metavar="PATH",
                        help="probe program the check runs")
    opts = parser.parse_args(argv)

    target = Path(opts.target)
    if opts.check:
        return check(target, Path(opts.probe))

    text = render(GRAMMAR.read_text(encoding="utf-8"))
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    print(f"wrote {target}: {text.count(chr(10))} lines, {GRAMMAR.stat().st_size} "
          "grammar bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
