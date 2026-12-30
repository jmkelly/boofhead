#!/usr/bin/env python3
"""Regression checks for compiler streaming I/O and temporary path races.

Issue #25: the streamed C and assembly emitters must propagate write, read, and
close failures without publishing partial output, and their temporary paths must
not collide across concurrent builds. Run from the repository root:

    python3 tools/compiler_io.py -j 8
"""

from __future__ import annotations

import argparse
import os
import platform
import re
import signal
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BOOFHEAD = ROOT / "boofhead"
TMP_NAME = re.compile(r"^boofhead-[0-9a-f]{16}\.(?:c|o|p[0-9]+\.s)$")


class Failure(Exception):
    pass


def run(argv: list[str], env: dict[str, str], preexec=None) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(
            [str(a) for a in argv],
            cwd=str(ROOT),
            env=env,
            capture_output=True,
            timeout=300,
            preexec_fn=preexec,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Failure(f"cannot run {argv[0]}: {exc}") from exc


def entries(root: Path) -> list[str]:
    if not root.exists():
        return []
    return sorted(p.relative_to(root).as_posix() for p in root.rglob("*"))


def compiler_env(tmp: Path, cache: Path) -> dict[str, str]:
    tmp.mkdir(parents=True, exist_ok=True)
    cache.mkdir(parents=True, exist_ok=True)
    return {**os.environ, "BOOFHEAD_TMPDIR": str(tmp), "BOOFHEAD_CACHE": str(cache)}


def check_stress(compiler: Path, jobs: int, asm: bool) -> None:
    with tempfile.TemporaryDirectory(prefix="boofhead-io-stress-") as raw:
        work = Path(raw)
        tmp = work / "tmp"
        cache = work / "cache"
        env = compiler_env(tmp, cache)
        outs = [work / f"out-{i}" for i in range(jobs)]

        def build(i: int):
            command = [str(compiler), "build", "examples/sum.bh"]
            if asm:
                command += ["--emit=asm"]
            command += ["-o", str(outs[i])]
            return i, run(command, env)

        with ThreadPoolExecutor(max_workers=jobs) as pool:
            results = list(pool.map(build, range(jobs)))
        for i, done in results:
            if done.returncode != 0:
                raise Failure(
                    f"concurrent {'asm' if asm else 'C'} build {i} exited "
                    f"{done.returncode}: {done.stderr.decode('utf-8', 'replace').strip()}"
                )
            if not outs[i].exists():
                raise Failure(f"concurrent build {i} wrote no output")
        first = outs[0].read_bytes()
        for i, out in enumerate(outs[1:], 1):
            if out.read_bytes() != first:
                raise Failure(f"concurrent build {i} differs from build 0")
        leftovers = entries(tmp)
        bad = [name for name in leftovers if not TMP_NAME.match(name)]
        if bad:
            raise Failure(f"staging files left behind after build: {bad}")
        label = "asm" if asm else "c"
        print(f"stress {label}: {jobs} concurrent builds agreed, staging cleaned")


def check_io_failure(compiler: Path) -> None:
    if os.name != "posix":
        print("io failure: skipped (POSIX RLIMIT_FSIZE is unavailable)")
        return
    import resource
    if not hasattr(resource, "RLIMIT_FSIZE"):
        print("io failure: skipped (POSIX RLIMIT_FSIZE is unavailable)")
        return

    def limit_files():
        resource.setrlimit(resource.RLIMIT_FSIZE, (512, 512))
        signal.signal(signal.SIGXFSZ, signal.SIG_IGN)

    with tempfile.TemporaryDirectory(prefix="boofhead-io-failure-") as raw:
        work = Path(raw)
        tmp = work / "tmp"
        cache = work / "cache"
        env = compiler_env(tmp, cache)
        out = work / "out"
        done = run([str(compiler), "build", "examples/sum.bh", "-o", str(out)],
                   env, preexec=limit_files)
        if done.returncode == 0:
            raise Failure("failed write build exited 0")
        if out.exists():
            raise Failure("failed write published the output file")
        if entries(cache):
            raise Failure(f"failed write cached an artifact: {entries(cache)}")
        if entries(tmp):
            raise Failure(f"failed write published or left temp files: {entries(tmp)}")

        # A cached runtime makes the next failure land in program body or
        # prelude emission rather than runtime publication.
        warm = run([str(compiler), "build", "examples/hello.bh",
                    "-o", str(work / "warm")], env)
        if warm.returncode != 0:
            raise Failure(
                f"warmup build exited {warm.returncode}: "
                f"{warm.stderr.decode('utf-8', 'replace').strip()}"
            )
        before_tmp = entries(tmp)
        before_cache = entries(cache)
        out2 = work / "out2"
        done = run([str(compiler), "build", "examples/sum.bh", "-o", str(out2)],
                   env, preexec=limit_files)
        if done.returncode == 0:
            raise Failure("failed program write build exited 0")
        if out2.exists():
            raise Failure("failed program write published the output file")
        if entries(tmp) != before_tmp or entries(cache) != before_cache:
            raise Failure("failed program write left new temp or cache artifacts")

        if hasattr(os, "geteuid") and os.geteuid() != 0:
            ro = work / "readonly"
            ro.mkdir()
            ro.chmod(0o555)
            try:
                env_ro = {**os.environ, "BOOFHEAD_TMPDIR": str(ro),
                          "BOOFHEAD_CACHE": str(cache)}
                done = run([str(compiler), "build", "examples/hello.bh",
                            "-o", str(work / "out3")], env_ro)
                if done.returncode == 0 or (work / "out3").exists():
                    raise Failure("unwritable temp root did not fail cleanly")
            finally:
                ro.chmod(0o755)
        print("io failure: write failures returned nonzero and published nothing")

        if platform.system() == "Linux" and platform.machine() in ("x86_64", "AMD64"):
            tmp_asm = work / "tmp-asm"
            cache_asm = work / "cache-asm"
            env_asm = compiler_env(tmp_asm, cache_asm)
            done = run([str(compiler), "build", "examples/hello.bh", "--emit=asm",
                        "-o", str(work / "out-asm")], env_asm, preexec=limit_files)
            if done.returncode == 0 or (work / "out-asm").exists():
                raise Failure("failed asm write did not fail cleanly")
            if entries(tmp_asm) or entries(cache_asm):
                raise Failure("failed asm write published or left temp files")
            print("io failure: asm write failure published nothing")


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="compiler_io.py", description=__doc__)
    parser.add_argument("--boofhead", default=str(BOOFHEAD), metavar="PATH")
    parser.add_argument("-j", "--jobs", type=int, default=8, metavar="N")
    opts = parser.parse_args(argv)
    compiler = Path(opts.boofhead).resolve()
    if not compiler.exists():
        print(f"compiler_io: no compiler at {compiler}", file=sys.stderr)
        return 2
    if opts.jobs < 1:
        print("compiler_io: jobs must be at least 1", file=sys.stderr)
        return 2
    try:
        check_stress(compiler, opts.jobs, False)
        if platform.system() == "Linux" and platform.machine() in ("x86_64", "AMD64"):
            check_stress(compiler, opts.jobs, True)
        check_io_failure(compiler)
    except Failure as exc:
        print(f"compiler_io: {exc}", file=sys.stderr)
        return 1
    print("compiler_io: passed")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
