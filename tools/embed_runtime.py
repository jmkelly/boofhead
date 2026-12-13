#!/usr/bin/env python3
"""Generate `selfhost/runtime_text.crn` from the host runtime C text.

Run from the repository root:

  python3 tools/embed_runtime.py           # regenerate the module
  python3 tools/embed_runtime.py --check   # verify it, then round trip the bytes

The generated module pushes every byte of `compiler/cairn/runtime.py`'s `RUNTIME_C`
into a `Buf`, one `buf.push_str` per runtime line, so the embedded text is the host's
text by construction. `--check` proves it end to end: it regenerates the module in
memory, fails if the copy on disk differs, runs `selfhost/probe_runtime.crn` through
`./cairn run`, and compares stdout byte for byte with `RUNTIME_C`.

`--target` and `--probe` exist so the check can be pointed at a deliberately edited
copy outside the repository. The defaults are the tracked files.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TARGET = ROOT / "selfhost" / "runtime_text.crn"
PROBE = ROOT / "selfhost" / "probe_runtime.crn"
CAIRN = ROOT / "cairn"

sys.path.insert(0, str(ROOT))

from compiler.cairn.runtime import RUNTIME_C  # noqa: E402

HEADER = """\
// Generated from compiler/cairn/runtime.py by tools/embed_runtime.py; do not edit.

use buf;
"""

NEWLINE = b"\n"


def escape(data: bytes) -> str:
    """Escape one string literal body.

    The output is ASCII only. A byte above 0x7E becomes `\\xHH`, which the Cairn lexer
    rejects above 0x7F, so a non-ASCII runtime fails `--check` at compile instead of
    silently embedding different bytes.
    """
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
                f"runtime byte 0x{byte:02x} is non-ASCII; the Cairn lexer spells "
                "`\\xHH` only below 0x80 and there is no other byte escape"
            )
        elif byte < 0x20 or byte == 0x7F:
            out.append(f"\\x{byte:02x}")
        else:
            out.append(chr(byte))
    return "".join(out)


def chunks(text: str) -> list[bytes]:
    """Split the runtime into lines, each carrying its terminator.

    The leading newline of `RUNTIME_C` is its own empty chunk, and the final newline
    belongs to the last chunk, so the concatenation is the original text exactly.
    """
    pieces = text.encode("utf-8").split(b"\n")
    tail = pieces.pop()
    result = [piece + b"\n" for piece in pieces]
    if tail:
        result.append(tail)
    return result


def render(text: str) -> str:
    lines = [HEADER, "fn add(out: mut Buf) -> unit {"]
    for chunk in chunks(text):
        lines.append(f'  call buf.push_str(mut out, "{escape(chunk)}");')
    lines.append("  ret ();")
    lines.append("}")
    return "\n".join(lines) + "\n"


def check(target: Path, probe: Path) -> int:
    expected = render(RUNTIME_C).encode("utf-8")
    on_disk = target.read_bytes() if target.exists() else b""
    if on_disk != expected:
        print(f"{target} differs from a fresh render", file=sys.stderr)
        return 1
    print(f"{target}: current, {len(expected)} bytes, {expected.count(NEWLINE)} lines")

    run = subprocess.run(
        [str(CAIRN), "run", str(probe)],
        cwd=str(ROOT),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if run.returncode != 0:
        sys.stderr.write(run.stderr.decode("utf-8", "replace"))
        print(f"{probe}: exit {run.returncode}", file=sys.stderr)
        return run.returncode
    wanted = RUNTIME_C.encode("utf-8")
    got = run.stdout
    if got != wanted:
        where = next(
            (i for i in range(min(len(got), len(wanted))) if got[i] != wanted[i]),
            min(len(got), len(wanted)),
        )
        print(
            f"runtime round trip differs at byte {where}:"
            f" expected {len(wanted)} bytes, got {len(got)}",
            file=sys.stderr,
        )
        return 1
    print(f"runtime round trip: {len(got)} bytes match RUNTIME_C")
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

    text = render(RUNTIME_C)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    print(f"wrote {target}: {text.count(chr(10))} lines, {len(RUNTIME_C)} runtime bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
