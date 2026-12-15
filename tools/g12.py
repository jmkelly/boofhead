#!/usr/bin/env python3
"""Gate G12: parallel overhead is within 20 percent of the OpenMP twin.

Eight kernels in `bench/par` each have a `clang -O2` OpenMP twin of the same
algorithm. Both arms are built, their stdout and exit status are compared byte
for byte, and then both are timed as whole processes over alternating rounds.
The report records the median of each arm, the Boofhead/OpenMP ratio, and the
named limiter for every row.

A row passes when the Boofhead median is at most 1.20 times the twin median.
Rows where Boofhead is faster also pass; their limiter still names the dominant
cost in the pair. `--record` writes `gates/G12.txt` with the host, load average,
CPU pinning, worker count, build flags, and OpenMP runtime in the header.

The C twins are built with clang `-fopenmp`; the Arch `openmp` package supplies
`libomp`, which this machine keeps out of the default search path. Set
`G12_OMP_LIB` to a directory containing `libomp.so` (or pass `--omp-lib`), or
install the `openmp` package. Boofhead builds through `./boofhead build --cc
clang`, using an isolated cache under `build/g12/cache` unless BOOFHEAD_CACHE is
already set.

Run from the repository root:

  python3 tools/g12.py                 # build, verify, time, print
  python3 tools/g12.py --runs 5        # fewer samples while iterating
  python3 tools/g12.py --filter sine   # one or more matching pairs
  python3 tools/g12.py --record        # write gates/G12.txt
  python3 tools/g12.py --omp-lib DIR   # libomp.so directory

Exit codes: 0 every row within 20 percent, 1 a row missed, 3 a tooling failure.
"""

from __future__ import annotations

import argparse
import os
import platform
import re
import shutil
import statistics
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BENCH = ROOT / "bench" / "par"
GATES = ROOT / "gates"
G12_FILE = GATES / "G12.txt"
BUILD = ROOT / "build" / "g12"
BOOFHEAD = ROOT / "boofhead"
RUNS_DEFAULT = 7
PASS_RATIO = 1.20
TIMEOUT = 300

# name, algorithm note, named limiter
KERNELS = [
    (
        "map_sine",
        "par.map f64 six-term harmonic synthesis (1M elements, 10 regions)",
        "libm compute + element callback",
    ),
    (
        "map_mix",
        "par.map u64 32-round SplitMix avalanche (1M elements, 8 regions)",
        "element callback + integer compute",
    ),
    (
        "map_tiles",
        "par.map over 256-element tiles of a frozen 32 MiB array (120 regions)",
        "memory bandwidth + tile dispatch",
    ),
    (
        "update_sine",
        "par.update in-place f64 transcendental wave (1M elements, 24 regions)",
        "libm compute + element callback",
    ),
    (
        "update_sigmoid",
        "par.update in-place exponential gate plus cosine (1M elements, 12 regions)",
        "libm exp/cos compute + element callback",
    ),
    (
        "chunks_sum",
        "par.chunks f64 sum over a frozen 64 MiB array (32 chunks per region)",
        "memory bandwidth",
    ),
    (
        "chunks_dot",
        "par.chunks f64 dot over two frozen 16 MiB streams (16 chunks per region)",
        "memory bandwidth (two read streams)",
    ),
    (
        "chunks_alloc",
        "par.chunks scratch Vec allocation and 8-round hash fold (1024 chunks per region)",
        "Vec push/bounds + hash compute (chunk allocation/dispatch amortized)",
    ),
]


class Failure(Exception):
    """A build, usage, or tooling failure. Reported, then exit 3."""


def run(argv, cwd=ROOT, extra=None, timeout=TIMEOUT):
    try:
        return subprocess.run(
            [str(arg) for arg in argv],
            cwd=str(cwd),
            env={**os.environ, **(extra or {})},
            capture_output=True,
            timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Failure(f"cannot run {argv[0]}: {exc}")


def fail(msg):
    raise Failure(msg)


def today():
    epoch = os.environ.get("SOURCE_DATE_EPOCH", "")
    if epoch.isdigit():
        return time.strftime("%Y-%m-%d", time.gmtime(int(epoch)))
    return time.strftime("%Y-%m-%d")


def cpu_model():
    try:
        with open("/proc/cpuinfo", encoding="utf-8", errors="replace") as f:
            for line in f:
                if line.startswith("model name"):
                    return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return platform.processor() or "unknown"


def allowed_cpus():
    try:
        return sorted(os.sched_getaffinity(0))
    except AttributeError:
        return list(range(os.cpu_count() or 1))


def load_average():
    try:
        return " ".join(f"{v:.2f}" for v in os.getloadavg())
    except OSError:
        return "unknown"


def cc_version(cc):
    done = run([cc, "--version"])
    if done.returncode != 0:
        return "unknown"
    lines = done.stdout.decode("utf-8", "replace").splitlines()
    return lines[0] if lines else "unknown"


def boofhead_version():
    done = run([BOOFHEAD, "--version"])
    if done.returncode != 0:
        return "unknown"
    return done.stdout.decode("utf-8", "replace").strip() or "unknown"


def find_omp_lib(explicit):
    """Return a directory containing libomp.so, or fail with the search tried."""
    checked = []

    def acceptable(path):
        p = Path(path)
        if p.is_file():
            p = p.parent
        checked.append(str(p))
        if not p.is_dir():
            return None
        for name in ("libomp.so", "libomp.so.5", "libomp.so.1"):
            if (p / name).exists():
                return p.resolve()
        return None

    raw = explicit or os.environ.get("G12_OMP_LIB", "")
    if raw:
        found = acceptable(raw)
        if found:
            return found
        fail(f"G12_OMP_LIB/--omp-lib has no libomp.so: {raw}")

    # ldconfig is the authoritative source on a normal install.
    try:
        done = run(["ldconfig", "-p"])
    except Failure:
        done = None
    if done is not None and done.returncode == 0:
        for line in done.stdout.decode("utf-8", "replace").splitlines():
            if "libomp.so" in line and "=>" in line:
                found = acceptable(line.split("=>", 1)[1].strip())
                if found:
                    return found

    candidates = [
        "/usr/lib",
        "/usr/lib64",
        "/usr/local/lib",
        "/usr/lib/x86_64-linux-gnu",
        "/usr/lib/aarch64-linux-gnu",
        str(ROOT / "build" / "g12-libomp" / "usr" / "lib"),
        str(ROOT / "build" / "g12-libomp" / "usr" / "lib" / "x86_64-linux-gnu"),
        str(ROOT / "build" / "g12-libomp" / "usr" / "lib" / "aarch64-linux-gnu"),
    ]
    for pattern in ("/usr/lib/llvm*/lib", "/usr/lib/llvm*/lib64"):
        for p in sorted(Path("/").glob(pattern.lstrip("/"))):
            candidates.append(str(p))
    for cand in candidates:
        found = acceptable(cand)
        if found:
            return found
    fail(
        "clang OpenMP runtime libomp.so was not found (install openmp or set "
        "G12_OMP_LIB to its directory); searched: " + ", ".join(checked)
    )


def build_pair(name, cc, omp_dir):
    bh = BENCH / f"{name}.bh"
    c = BENCH / f"{name}.c"
    if not bh.exists() or not c.exists():
        fail(f"missing bench/par/{name}.bh or .c")
    bh_bin = BUILD / f"{name}-boofhead"
    c_bin = BUILD / f"{name}-openmp"
    cache = os.environ.get("BOOFHEAD_CACHE") or str(BUILD / "cache")
    Path(cache).mkdir(parents=True, exist_ok=True)
    done = run(
        [BOOFHEAD, "build", f"bench/par/{name}.bh", "--cc", cc, "-o", bh_bin],
        extra={"BOOFHEAD_CACHE": cache},
    )
    if done.returncode != 0:
        fail(f"boofhead build bench/par/{name}.bh:\n"
             f"{done.stderr.decode('utf-8', 'replace').strip()}")
    flags = [
        cc,
        "-O2",
        "-std=gnu11",
        "-fno-strict-aliasing",
        "-fopenmp",
        "-o",
        str(c_bin),
        str(c),
        "-lm",
        f"-L{omp_dir}",
        f"-Wl,-rpath,{omp_dir}",
    ]
    done = run(flags)
    if done.returncode != 0:
        fail(f"{cc} on bench/par/{name}.c:\n"
             f"{done.stderr.decode('utf-8', 'replace').strip()}")
    return bh_bin, c_bin


def pin_prefix(cpus):
    taskset = shutil.which("taskset")
    if not taskset or not cpus:
        return []
    return [taskset, "-c", ",".join(str(c) for c in cpus)]


def verify(name, bh_bin, c_bin, pin, env):
    outs = {}
    for arm, binary in (("boofhead", bh_bin), ("openmp", c_bin)):
        done = run([*pin, binary], extra=env)
        if done.returncode != 0:
            fail(f"{name} {arm} exited {done.returncode}:\n"
                 f"{done.stderr.decode('utf-8', 'replace')}")
        outs[arm] = done.stdout
    if outs["boofhead"] != outs["openmp"]:
        fail(f"{name}: output differs\n"
             f"  boofhead: {outs['boofhead']!r}\n"
             f"  openmp:   {outs['openmp']!r}")
    return outs["boofhead"].decode("utf-8", "replace").strip()


def timed(argv, env):
    started = time.perf_counter()
    done = run(argv, extra=env)
    elapsed = time.perf_counter() - started
    if done.returncode != 0:
        fail(f"{argv[-1]} exited {done.returncode}:\n"
             f"{done.stderr.decode('utf-8', 'replace')}")
    return elapsed


def timed_pair(name, bh_bin, c_bin, pin, env, runs):
    sides = {
        "boofhead": [*pin, bh_bin],
        "openmp": [*pin, c_bin],
    }
    # One warm-up per arm, then alternate which arm goes first each round.
    for arm in ("boofhead", "openmp"):
        timed(sides[arm], env)
    seconds = {"boofhead": [], "openmp": []}
    for round_index in range(runs):
        order = ("boofhead", "openmp") if round_index % 2 == 0 \
            else ("openmp", "boofhead")
        for arm in order:
            seconds[arm].append(timed(sides[arm], env))
    return seconds


def stats(values):
    return {
        "min": min(values),
        "median": statistics.median(values),
        "max": max(values),
        "spread": (max(values) - min(values)) / statistics.median(values) * 100.0,
    }


def ms(seconds):
    return seconds * 1000.0


def report(rows, runs, args, cc, omp_dir, cpus, workers, load_start, load_end,
           started):
    passed = sum(1 for row in rows if row["ratio"] <= PASS_RATIO)
    failed = len(rows) - passed
    lines = [
        "G12 parallel overhead within 20 percent",
        f"date: {today()}",
        f"command: python3 tools/g12.py {' '.join(args)}".rstrip(),
        f"host: {cpu_model()}",
        f"kernel: {os.uname().release}",
        f"allowed cpus: {len(allowed_cpus())}, pinned to "
        f"{','.join(str(c) for c in cpus) if cpus else 'none'}",
        f"workers: {workers} (BOOFHEAD_WORKERS={workers}, OMP_NUM_THREADS={workers}, "
        "OMP_DYNAMIC=false)",
        f"load at start: {load_start}",
        f"boofhead: {boofhead_version()}, build --emit=c --cc {cc}",
        f"openmp: {cc} ({cc_version(cc)}), libomp dir {omp_dir}",
        f"build flags: boofhead ./boofhead build --emit=c --cc {cc}; "
        f"{cc} -O2 -std=gnu11 -fno-strict-aliasing -fopenmp -lm",
        f"method: median of {runs} runs after one warm-up per arm; whole process "
        "wall time; arms alternate first each round; outputs compared byte for byte",
        "sizing: each kernel repeats enough work per region to amortize the 8.9 us "
        "wake and 39 ns dispatch measured in gates/par.txt; the limiter names the "
        "residual cost in each pair",
        f"pairs: {len(rows)}, outputs matched: {len(rows)} of {len(rows)}",
        "",
        f"{'name':<16}{'boofhead ms':>12}{'openmp ms':>12}{'ratio':>8}  "
        f"{'status':<10} limiter",
    ]
    for row in rows:
        b = ms(row["boofhead"]["median"])
        c = ms(row["openmp"]["median"])
        state = "pass" if row["ratio"] <= PASS_RATIO else "miss"
        lines.append(
            f"{row['name']:<16}{b:12.2f}{c:12.2f}{row['ratio']:8.3f}  "
            f"{state:<10} {row['limiter']}"
        )
    lines.append("")
    lines.append("ratio is boofhead median / openmp median; pass is ratio <= 1.20")
    lines.append("")
    lines.append("details:")
    for row in rows:
        b = row["boofhead"]
        c = row["openmp"]
        lines.append(
            f"{row['name']}: boofhead {ms(b['min']):.2f} / {ms(b['median']):.2f} / "
            f"{ms(b['max']):.2f} ms (spread {b['spread']:.1f}%), openmp "
            f"{ms(c['min']):.2f} / {ms(c['median']):.2f} / {ms(c['max']):.2f} ms "
            f"(spread {c['spread']:.1f}%), ratio {row['ratio']:.3f}"
        )
        lines.append(f"  shape: {row['note']}")
        lines.append(f"  limiter: {row['limiter']}")
        lines.append(f"  output: {row['output']}")
    lines.extend([
        "",
        f"passed: {passed} of {len(rows)} within 20 percent",
        f"missed: {failed}",
        f"load at end: {load_end}",
        f"elapsed {time.monotonic() - started:.2f}s",
        "verdict: " + (
            "all eight pairs within 20 percent" if failed == 0
            else f"{failed} pair(s) miss the 20 percent bound"
        ),
    ])
    return lines, failed


def main(argv):
    global BOOFHEAD
    parser = argparse.ArgumentParser(prog="g12.py", description=__doc__)
    parser.add_argument("--record", action="store_true",
                        help="write gates/G12.txt")
    parser.add_argument("--filter", default="", metavar="TEXT",
                        help="only names containing TEXT")
    parser.add_argument("--runs", type=int, default=RUNS_DEFAULT, metavar="N",
                        help=f"timed runs per arm (default {RUNS_DEFAULT})")
    parser.add_argument("--cpus", type=int, default=8, metavar="N",
                        help="number of allowed CPUs to pin both arms to "
                             "(default 8)")
    parser.add_argument("--cc", default="clang", metavar="PATH",
                        help="C compiler for both arms (default clang)")
    parser.add_argument("--omp-lib", default="", metavar="DIR",
                        help="directory containing libomp.so")
    parser.add_argument("--compiler", default=str(BOOFHEAD), metavar="PATH",
                        help="Boofhead launcher or compiler binary")
    try:
        opts = parser.parse_args(argv)
    except SystemExit as exc:
        return 0 if not exc.code else 3
    BOOFHEAD = Path(opts.compiler).resolve()
    if opts.runs < 1:
        parser.error("--runs must be at least 1")
    if opts.record and opts.filter:
        parser.error("--record writes all eight pairs; leave --filter off")
    if opts.record and opts.runs < 5:
        parser.error("--record needs at least 5 runs per arm")
    if not BOOFHEAD.exists():
        fail(f"{BOOFHEAD} is missing")
    started = time.monotonic()
    load_start = load_average()
    try:
        cc = shutil.which(opts.cc) or opts.cc
        omp_dir = find_omp_lib(opts.omp_lib)
        allowed = allowed_cpus()
        cpus = allowed[:max(1, min(opts.cpus, len(allowed)))] if allowed else []
        workers = len(cpus) if cpus else opts.cpus
        pin = pin_prefix(cpus)
        env = {
            "BOOFHEAD_WORKERS": str(workers),
            "OMP_NUM_THREADS": str(workers),
            "OMP_DYNAMIC": "false",
        }
        names = [(n, note, lim) for n, note, lim in KERNELS
                 if opts.filter.lower() in n.lower()]
        if not names:
            fail(f"no G12 pair matches {opts.filter!r}")
        BUILD.mkdir(parents=True, exist_ok=True)
        rows = []
        for name, note, limiter in names:
            bh_bin, c_bin = build_pair(name, cc, omp_dir)
            output = verify(name, bh_bin, c_bin, pin, env)
            seconds = timed_pair(name, bh_bin, c_bin, pin, env, opts.runs)
            bstats = stats(seconds["boofhead"])
            cstats = stats(seconds["openmp"])
            ratio = bstats["median"] / cstats["median"]
            rows.append({
                "name": name,
                "note": note,
                "limiter": limiter,
                "output": output,
                "boofhead": bstats,
                "openmp": cstats,
                "ratio": ratio,
            })
    except Failure as exc:
        sys.stderr.write(f"g12: {exc}\n")
        return 3
    load_end = load_average()
    lines, failed = report(
        rows, opts.runs, argv, cc, omp_dir, cpus, workers, load_start, load_end,
        started
    )
    text = "\n".join(lines) + "\n"
    if opts.record:
        GATES.mkdir(parents=True, exist_ok=True)
        G12_FILE.write_text(text, encoding="utf-8")
        print(f"recorded {G12_FILE.relative_to(ROOT)}")
    print(text, end="")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
