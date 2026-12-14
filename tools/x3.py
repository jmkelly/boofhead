#!/usr/bin/env python3
"""Gate X3. The compiler is the same on aarch64 under qemu.

`TARGETS.md` X3 says the committed stage 0 C cross-builds `boofhead-c`, that binary
checks its own source, and its emit for `selfhost/main.bh` is byte identical to the
x86_64 stage 0 emit. The C is compiled inside the arm64 Alpine image from
`tools/x2.Dockerfile` with gcc 15.2.0 and musl 1.2.6, then run under
`qemu-aarch64-static` with a musl sysroot taken from the image. The compiler build
passes `-Werror`, which keeps the aarch64 `boofhead_u64_decimal` warning settled.

The full run is a recorded gate, not a per-push check: the emulated gcc build is the
cost, and `gates/X3.txt` holds the measured time, self-check result, and byte
comparison.

Run from the repository root:

  python3 tools/x3.py                 # check and print
  python3 tools/x3.py --record        # full run, write gates/X3.txt

Exit codes: 0 the compiler is the same, 1 a difference, 3 a tooling failure.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / "tools"
BOOTSTRAP = ROOT / "bootstrap" / "boofhead-c.c"
SOURCE = "selfhost/main.bh"
COMPILER = ROOT / "boofhead"
GATE = ROOT / "gates" / "X3.txt"
IMAGE = "boofhead-x2-aarch64:3.25"
QEMU_NAME = "qemu-aarch64-static"
CROSS_FLAGS = ["-std=gnu11", "-O2", "-fno-strict-aliasing", "-Werror", "-lm"]
BUILD_TIMEOUT = 1800
RUN_TIMEOUT = 1800

sys.path.insert(0, str(TOOLS))

from x2 import (  # noqa: E402
    Failure,
    ensure_image,
    extract_sysroot,
    first_line,
    invoke,
    toolchain_record,
)


def emit_bytes(compiler: list[str], work: Path, env: dict[str, str],
               timeout: int) -> tuple[bytes, float]:
    """The C the compiler emits for its own source, through BOOFHEAD_KEEP_C."""
    keep_env = {**env, "BOOFHEAD_KEEP_C": "1", "CC": "true"}
    started = time.monotonic()
    done = invoke([*compiler, "build", SOURCE, "-o", str(work / "unused")],
                  cwd=ROOT, env=keep_env, timeout=timeout)
    elapsed = time.monotonic() - started
    if done.returncode != 0:
        raise Failure(
            f"{' '.join(compiler)} build {SOURCE} exited {done.returncode}: "
            + (done.stdout + done.stderr).decode("utf-8", "replace").strip()[:500]
        )
    printed = done.stdout.decode("utf-8", "replace").split()
    if len(printed) != 1:
        raise Failure(f"{' '.join(compiler)} printed {len(printed)} C paths: "
                      + (done.stdout + done.stderr).decode("utf-8", "replace").strip()[:300])
    path = Path(printed[0])
    try:
        return (path if path.is_absolute() else ROOT / path).read_bytes(), elapsed
    except OSError as exc:
        raise Failure(f"{printed[0]} is unreadable: {exc}")


def docker_build(image: str, work: Path, timeout: int) -> tuple[float, str]:
    """Cross-build the committed stage 0 C inside the arm64 container."""
    name = f"boofhead-x3-{os.getpid()}"
    out = work / "boofhead-c"
    argv = [
        "docker", "run", "--rm", "--platform", "linux/arm64", "--network", "none",
        "--name", name, "--user", f"{os.getuid()}:{os.getgid()}",
        "-e", "HOME=/tmp", "-v", f"{ROOT}:/src:ro", "-v", f"{work}:/work",
        "-w", "/src", image, "gcc", *CROSS_FLAGS,
        "-o", "/work/boofhead-c", "bootstrap/boofhead-c.c",
    ]
    started = time.monotonic()
    try:
        done = subprocess.run(
            argv, cwd=str(ROOT), input=b"", capture_output=True, timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=60)
        raise Failure(f"aarch64 gcc build timed out after {timeout}s")
    except OSError as exc:
        raise Failure(f"cannot run docker: {exc}")
    elapsed = time.monotonic() - started
    if done.returncode != 0:
        raise Failure(
            f"aarch64 gcc rejected the bootstrap C (exit {done.returncode}):\n"
            + (done.stdout + done.stderr).decode("utf-8", "replace").strip()[:2000]
        )
    if not out.exists():
        raise Failure("aarch64 gcc wrote no boofhead-c")
    return elapsed, " ".join(["gcc", *CROSS_FLAGS])


def elf_fields(path: Path) -> tuple[int, int, int] | None:
    data = path.read_bytes()[:20]
    if len(data) < 20 or data[:4] != b"\x7fELF":
        return None
    return data[4], data[5], int.from_bytes(data[18:20], "little")


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()[:16]


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="x3.py", description=__doc__.splitlines()[0])
    parser.add_argument("--record", action="store_true", help="write gates/X3.txt")
    parser.add_argument("--compiler", default=str(COMPILER), metavar="PATH",
                        help="x86_64 stage 0 compiler or launcher (default: ./boofhead)")
    opts = parser.parse_args(argv)

    compiler = Path(opts.compiler).resolve()
    if not compiler.exists():
        sys.stderr.write(f"x3: no compiler at {compiler}\n")
        return 3
    qemu = shutil.which(QEMU_NAME)
    if qemu is None:
        sys.stderr.write(f"x3: no {QEMU_NAME} on PATH\n")
        return 3

    started = time.monotonic()
    work: Path | None = None
    try:
        image_id = ensure_image()
        gcc_line, toolchain_line = toolchain_record(image_id)
        qemu_version = first_line(invoke([qemu, "--version"], timeout=60).stdout)
        host_cc = shutil.which("cc") or "cc"
        host_version = first_line(invoke([host_cc, "--version"], timeout=60).stdout)
        preflight = invoke([compiler, "--version"], timeout=BUILD_TIMEOUT)
        if preflight.returncode != 0:
            raise Failure("compiler preflight failed:\n"
                          + preflight.stderr.decode("utf-8", "replace"))

        work = Path(tempfile.mkdtemp(prefix="boofhead-x3-", dir="/tmp"))
        sysroot = work / "sysroot"
        extract_sysroot(sysroot)
        cache = (Path(os.environ["BOOFHEAD_CACHE"])
                 if os.environ.get("BOOFHEAD_CACHE") else work / "cache")
        cache = cache.resolve()
        cache.mkdir(parents=True, exist_ok=True)
        env = {**os.environ, "BOOFHEAD_CACHE": str(cache)}
        env.pop("BOOFHEAD_KEEP_C", None)

        host_emit, host_emit_time = emit_bytes(
            [str(compiler)], work, env, RUN_TIMEOUT)

        build_time, build_flags = docker_build(IMAGE, work, BUILD_TIMEOUT)
        cross_bin = work / "boofhead-c"
        fields = elf_fields(cross_bin)
        if fields != (2, 1, 183):
            raise Failure(f"cross-built binary has ELF fields {fields}, "
                          "expected EI_CLASS=2 EI_DATA=1 e_machine=183")

        cross_run_env = {**env, "QEMU_LD_PREFIX": str(sysroot)}
        started_check = time.monotonic()
        checked = invoke([qemu, str(cross_bin), "check", SOURCE],
                         cwd=ROOT, env=cross_run_env, timeout=RUN_TIMEOUT)
        check_time = time.monotonic() - started_check

        cross_emit, cross_emit_time = emit_bytes(
            [qemu, str(cross_bin)], work, cross_run_env, RUN_TIMEOUT)
        same = cross_emit == host_emit
        source_bytes = BOOTSTRAP.read_bytes()

        elapsed = time.monotonic() - started
        check_detail = (
            f"exit {checked.returncode}, {check_time:.2f}s"
            + ("" if not (checked.stdout or checked.stderr) else
               f", output {((checked.stdout + checked.stderr).decode('utf-8', 'replace').strip())[:200]!r}")
        )
        lines = [
            "TARGETS X3 cross-built compiler",
            f"host: x86_64-linux, {host_version}",
            f"toolchain: {toolchain_line}; {gcc_line}",
            f"qemu: {qemu}, {qemu_version}",
            f"source: {BOOTSTRAP.relative_to(ROOT)} "
            f"({len(source_bytes)} bytes, "
            f"{source_bytes.count(b'\n')} lines)",
            f"cross build: {build_time:.2f}s, {build_flags}, "
            f"ELF EI_CLASS={fields[0]} EI_DATA={fields[1]} e_machine={fields[2]}, "
            f"{cross_bin.stat().st_size} bytes",
            f"x86_64 stage 0 emit: {len(host_emit)} bytes, "
            f"{host_emit.count(b'\n')} lines, sha256 {digest(host_emit)}, "
            f"{host_emit_time:.2f}s",
            f"self-check: {check_detail}",
            f"aarch64 emit: {len(cross_emit)} bytes, "
            f"{cross_emit.count(b'\n')} lines, sha256 {digest(cross_emit)}, "
            f"{cross_emit_time:.2f}s",
            "comparison: " + ("byte identical" if same else
                              f"differ ({len(host_emit)} vs {len(cross_emit)} bytes)"),
            f"elapsed: {elapsed:.2f}s",
        ]
        ok = checked.returncode == 0 and same
        lines.append(f"verdict: {'the compiler is the same' if ok else 'gap'}")
        text = "\n".join(lines) + "\n"
        if opts.record:
            if not ok:
                sys.stderr.write("x3: --record needs a passing run\n")
                print(text, end="")
                return 1
            GATE.write_text(text, encoding="utf-8")
            print(f"recorded {GATE.relative_to(ROOT)}")
        print(text, end="")
        return 0 if ok else 1
    except Failure as exc:
        sys.stderr.write(f"x3: {exc}\n")
        return 3
    finally:
        if work is not None:
            shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
