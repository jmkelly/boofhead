#!/usr/bin/env python3
"""Gate X1. `--target` names the artifact, and the label is checked.

`TARGETS.md` measured `--target=aarch64-linux-gnu` exiting 0 and writing an x86-64
binary, because nothing read the flag. This tool holds the fix: `--target` accepts
the table names in `TARGETS.md`, the first 20 bytes of the linked output must agree
with that table, a mismatch is `B0003`, and the executable never reaches `-o`.

What is measured and what is simulated on this host. A cross success row uses a
real cross compiler when one is on PATH, else a stub `cc` that writes a 20 byte ELF
header for `BF_FAKE_MACHINE`. That runs Boofhead's check against real bytes, but it
does not prove a cross compiler's output passes; `TARGETS.md` X2 and X3 are where a
real cross toolchain is measured. Rows say "stub cc" when they use it.

The mismatch rows are real. `--target=aarch64-linux` with the host `cc` links an
x86-64 binary and asks Boofhead to believe it is aarch64, which is exactly the
failure X1 exists to close; the check rejects it on `e_machine`. Other mismatch
rows point the stub at the other machine, give valid x86-64 fields behind bad ELF
magic, or use `CC=true`, which links nothing, so the header read fails. Every one
of them must leave `-o` absent.

Run from the repository root:

  python3 tools/targets.py                                 # check and print
  python3 tools/targets.py --record                        # also write gates/TARGETS.txt
  python3 tools/targets.py --compiler build/boofhead-c     # judge another binary

Exit codes: 0 every check passed, 1 a check failed, 3 a tooling failure.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
COMPILER = ROOT / "boofhead"
HELLO = Path("corpus/runtime/hello/main.bh")
GATE = ROOT / "gates" / "TARGETS.txt"
TIMEOUT = 300

# The table in TARGETS.md Section 3: EI_CLASS, EI_DATA, e_machine.
TARGETS = {
    "x86_64-linux": (2, 1, 62),
    "aarch64-linux": (2, 1, 183),
    "riscv64-linux": (2, 1, 243),
}
CROSS = {
    "aarch64-linux": ["aarch64-linux-gnu-gcc", "aarch64-linux-musl-gcc",
                       "aarch64-linux-gnu-cc"],
    "riscv64-linux": ["riscv64-linux-gnu-gcc", "riscv64-linux-musl-gcc",
                       "riscv64-linux-gnu-cc"],
}
UNKNOWN_TARGET = "powerpc64le-linux"

STUB = '''#!{python}
"""Stands in for a cross toolchain: a 20 byte ELF header for BF_FAKE_MACHINE."""
import os
import sys

with open(os.environ["BF_FAKE_LOG"], "a") as log:
    log.write("run\\n")
args = sys.argv[1:]
out = args[args.index("-o") + 1]
machine = int(os.environ.get("BF_FAKE_MACHINE", "62"))
cls = int(os.environ.get("BF_FAKE_CLASS", "2"))
data = int(os.environ.get("BF_FAKE_DATA", "1"))
magic = bytes.fromhex(os.environ.get("BF_FAKE_MAGIC", "7f454c46"))
head = (magic + bytes([cls, data, 1, 0, 0]) + bytes(7) + bytes([2, 0])
        + machine.to_bytes(2, "little"))
with open(out, "wb") as f:
    f.write(head)
'''

LOG = '''#!{python}
"""Logs every toolchain invocation as compile or link, then runs the real cc."""
import os
import subprocess
import sys

kind = "compile" if "-c" in sys.argv[1:] else "link"
with open(os.environ["BF_FAKE_LOG"], "a") as log:
    log.write(kind + "\\n")
sys.exit(subprocess.run([{cc!r}, *sys.argv[1:]]).returncode)
'''


class Failure(Exception):
    """A command that had to succeed did not."""


def run(argv: list, cwd: Path = ROOT, extra: dict | None = None):
    env = {**os.environ, **(extra or {})}
    try:
        return subprocess.run(
            [str(a) for a in argv], cwd=str(cwd), env=env,
            input=b"", capture_output=True, timeout=TIMEOUT,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Failure(f"cannot run {' '.join(map(str, argv))}: {exc}")


def read_elf_fields(path: Path) -> tuple[int, int, int] | None:
    """EI_CLASS, EI_DATA, and e_machine from the first 20 bytes."""
    with path.open("rb") as stream:
        data = stream.read(20)
    if len(data) < 20 or data[:4] != b"\x7fELF":
        return None
    return data[4], data[5], int.from_bytes(data[18:20], "little")


def elf_fields(path: Path) -> tuple[int, int, int] | None:
    """EI_CLASS, EI_DATA, and e_machine from the first 20 bytes, or None."""
    try:
        return read_elf_fields(path)
    except OSError:
        return None


def refused(done, needles: list[bytes]) -> str:
    """Empty when the run is a `B0003` naming every needle, else why not."""
    if done.returncode != 1:
        return f"exit {done.returncode}, expected 1"
    if b"B0003" not in done.stderr:
        return f"no B0003 in: {done.stderr.decode('utf-8', 'replace').strip()[:200]!r}"
    missing = [n for n in needles if n not in done.stderr]
    if missing:
        return f"diagnostic does not name {missing}: " \
               f"{done.stderr.decode('utf-8', 'replace').strip()[:300]!r}"
    return ""


def write_script(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8")
    path.chmod(0o755)
    return path


def cross_cc(target: str) -> Path | None:
    """A real cross compiler for `target` on PATH, if this host has one."""
    for name in CROSS.get(target, []):
        found = shutil.which(name)
        if found:
            return Path(found)
    return None


def check_fields(lines: list[str], compiler: Path, target: str, cc: Path,
                 extra: dict, label: str) -> bool:
    want = TARGETS[target]
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "hello"
        env = {**extra, "BOOFHEAD_CACHE": str(Path(tmp) / "cache")}
        done = run([compiler, "build", HELLO, "--target=" + target, "-o", out,
                    "--cc", cc], extra=env)
        if done.returncode != 0:
            lines.append(f"target {target}: exit {done.returncode}: "
                         f"{done.stderr.decode('utf-8', 'replace').strip()[:200]}")
            return False
        got = elf_fields(out)
        ok = got == want
        shown = (f"EI_CLASS={got[0]} EI_DATA={got[1]} e_machine={got[2]}"
                 if got else "no ELF header")
        lines.append(f"target {target} ({label}): exit 0, {shown}")
        if got and not ok:
            lines.append(f"  expected EI_CLASS={want[0]} EI_DATA={want[1]} "
                         f"e_machine={want[2]}")
        return ok


def check_mismatch(lines: list[str], compiler: Path, target: str, cc: Path,
                   extra: dict, label: str) -> bool:
    """A target the artifact does not match is `B0003`, and `-o` stays absent."""
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "hello"
        env = {**extra, "BOOFHEAD_CACHE": str(Path(tmp) / "cache")}
        done = run([compiler, "build", HELLO, "--target=" + target, "-o", out,
                    "--cc", cc], extra=env)
        why = refused(done, [b"--target=" + target.encode(), str(out).encode()])
        if not why and out.exists():
            why = f"{out} exists after a refused target"
        message = done.stderr.decode("utf-8", "replace").strip()
        lines.append(f"mismatch {target} ({label}): "
                     + ("exit 1, B0003, no -o" if not why else why))
        if not why:
            lines.append(f"  {message[:300]}")
        return not why


def check_rules(lines: list[str], compiler: Path, extra: dict) -> bool:
    """`--emit=asm`, `run`, and `test` take no target; an unknown flag is `B0003`."""
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "hello"
        rows = [
            ("--emit=asm --target", [compiler, "build", HELLO, "--emit=asm",
                                     "--target=x86_64-linux", "-o", out]),
            ("run --target", [compiler, "run", HELLO, "--target=x86_64-linux"]),
            ("test --target", [compiler, "test", HELLO, "--target=x86_64-linux"]),
            ("check --target", [compiler, "check", HELLO, "--target=x86_64-linux"]),
            ("unknown target", [compiler, "build", HELLO,
                                "--target=" + UNKNOWN_TARGET, "-o", out]),
            ("unknown flag", [compiler, "build", HELLO, "--bogus", "-o", out]),
        ]
        ok = True
        for name, argv in rows:
            done = run(argv, extra=extra)
            why = refused(done, [])
            ok = ok and not why
            lines.append(f"refused {name}: " + ("exit 1, B0003" if not why else why))
        return ok


def check_cache(lines: list[str], compiler: Path, stub: Path, extra: dict) -> bool:
    """All targets in one cache directory keep separate entries.

    The stub writes the machine its environment names, so one `cc` can serve every
    target. The repeat build of the first target must be a cache hit that yields
    the first target's machine: if the target were not in the key, a later build
    would have overwritten the entry and the repeat would be refused.
    """
    with tempfile.TemporaryDirectory() as tmp:
        cache = Path(tmp) / "cache"
        log = Path(tmp) / "cc.log"
        env = {**extra, "BOOFHEAD_CACHE": str(cache), "BF_FAKE_LOG": str(log)}

        def one(target: str, machine: int, out: Path):
            return run([compiler, "build", HELLO, "--target=" + target,
                        "-o", out, "--cc", stub],
                       extra={**env, "BF_FAKE_MACHINE": str(machine)})

        built = []
        for target, (_, _, machine) in TARGETS.items():
            built.append(one(target, machine, Path(tmp) / target))
        runs = len(log.read_text(encoding="utf-8").splitlines())
        entries = sorted(p.name for p in cache.glob("*.bin")) if cache.is_dir() else []
        repeat = one("x86_64-linux", 183, Path(tmp) / "repeat")
        repeat_runs = len(log.read_text(encoding="utf-8").splitlines())
        fields = elf_fields(Path(tmp) / "repeat")
        ok = (all(done.returncode == 0 for done in built)
              and repeat.returncode == 0 and len(entries) == len(TARGETS)
              and repeat_runs == runs and fields is not None
              and fields[2] == TARGETS["x86_64-linux"][2])
        lines.append(
            f"cache: {len(TARGETS)} targets, one cc, one directory: exit "
            f"{'/'.join(str(done.returncode) for done in built)}, "
            f"{len(entries)} entries, repeat build ran the toolchain "
            f"{repeat_runs - runs} time(s)"
        )
        if not ok:
            lines.append(f"  repeat exit {repeat.returncode}, fields {fields}, "
                         f"entries {entries}")
        return ok


def check_plain(lines: list[str], compiler: Path, log_cc: Path,
                extra: dict) -> bool:
    """No target means two compiles and one link, no probe, no repeat calls."""
    with tempfile.TemporaryDirectory() as tmp:
        cache = Path(tmp) / "cache"
        log = Path(tmp) / "cc.log"
        env = {**extra, "BOOFHEAD_CACHE": str(cache), "BF_FAKE_LOG": str(log)}
        first = run([compiler, "build", HELLO, "-o", Path(tmp) / "first",
                     "--cc", log_cc], extra=env)
        cold = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
        second = run([compiler, "build", HELLO, "-o", Path(tmp) / "second",
                      "--cc", log_cc], extra=env)
        calls = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
        repeat = calls[len(cold):]
        compiles, links = cold.count("compile"), cold.count("link")
        fields = elf_fields(Path(tmp) / "first")
        ok = (first.returncode == 0 and second.returncode == 0
              and compiles == 2 and links == 1
              and not repeat
              and fields is not None and fields[2] == TARGETS["x86_64-linux"][2])
        lines.append(
            f"plain build: cold {compiles} compile, {links} link; repeat "
            f"{len(repeat)} call(s), fields {fields}"
        )
        return ok


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="targets.py", description=__doc__)
    parser.add_argument("--record", action="store_true",
                        help="write gates/TARGETS.txt")
    parser.add_argument("--compiler", default=str(COMPILER), metavar="PATH",
                        help="compiler to judge (default: ./boofhead)")
    try:
        opts = parser.parse_args(argv)
    except SystemExit as exc:
        return 0 if not exc.code else 3

    compiler = Path(opts.compiler).resolve()
    if not compiler.exists():
        sys.stderr.write(f"targets: no compiler at {compiler}\n")
        return 3
    if not (ROOT / HELLO).exists():
        sys.stderr.write(f"targets: no program at {HELLO}\n")
        return 3

    lines: list[str] = []
    results: list[bool] = []
    try:
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            python = sys.executable
            stub = write_script(work / "stub-cc", STUB.format(python=python))
            log_cc = write_script(work / "log-cc",
                                  LOG.format(python=python, cc=shutil.which("cc") or "cc"))
            host = {"BF_FAKE_LOG": str(work / "cc.log")}
            host_cc = Path(shutil.which("cc") or "cc")
            results.append(check_fields(lines, compiler, "x86_64-linux",
                                        host_cc, host, "real cc"))
            for target in (name for name in TARGETS if name != "x86_64-linux"):
                real = cross_cc(target)
                label = f"real {real.name}" if real else \
                    "stub cc, no cross toolchain here"
                target_cc = real or stub
                target_env = host if real else {
                    **host, "BF_FAKE_MACHINE": str(TARGETS[target][2]),
                    "BF_FAKE_CLASS": str(TARGETS[target][0]),
                    "BF_FAKE_DATA": str(TARGETS[target][1]),
                }
                results.append(check_fields(lines, compiler, target,
                                            target_cc, target_env, label))
            # The failure X1 exists to close: the host toolchain links x86-64 while
            # the flag claims a cross target.
            results.append(check_mismatch(lines, compiler, "aarch64-linux",
                                          host_cc, host,
                                          "host cc produces x86-64"))
            results.append(check_mismatch(lines, compiler, "riscv64-linux",
                                          host_cc, host,
                                          "host cc produces x86-64"))
            results.append(check_mismatch(lines, compiler, "x86_64-linux", stub,
                                          {**host, "BF_FAKE_MACHINE": "183"},
                                          "stub cc produces aarch64"))
            results.append(check_mismatch(lines, compiler, "x86_64-linux", stub,
                                          {**host, "BF_FAKE_MAGIC": "4e4f5045",
                                           "BF_FAKE_MACHINE": "62",
                                           "BF_FAKE_CLASS": "2",
                                           "BF_FAKE_DATA": "1"},
                                          "stub cc writes bad ELF magic"))
            results.append(check_mismatch(lines, compiler, "aarch64-linux",
                                          Path(shutil.which("true") or "true"), host,
                                          "cc=true links nothing"))
            results.append(check_rules(lines, compiler, host))
            results.append(check_cache(lines, compiler, stub, host))
            results.append(check_plain(lines, compiler, log_cc, host))
    except Failure as exc:
        sys.stderr.write(f"targets: {exc}\n")
        return 3

    met = sum(1 for ok in results if ok)
    lines.append(f"checks: {met} of {len(results)} passed")
    verdict = "the label is honest" if met == len(results) else "gap"
    lines.append(f"verdict: {verdict}")
    text = "\n".join(["TARGETS X1 checked artifact", *lines]) + "\n"
    if opts.record:
        GATE.write_text(text, encoding="utf-8")
        print(f"recorded {GATE.relative_to(ROOT)}")
    print(text)
    return 0 if met == len(results) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
