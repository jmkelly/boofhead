#!/usr/bin/env python3
"""The runtime costs CONCURRENCY.md quotes, measured, not asserted.

Builds bench/par/proto.c and bench/par/micro.c, runs each on the CPUs this
process is allowed, and prints the numbers the design turns on: thread
creation, a parallel region, per-chunk dispatch, a task switch, region
allocation, a compute kernel's speedup, a memory bound kernel's speedup, and
false sharing at a chunk boundary.

    python3 tools/parcost.py
    python3 tools/parcost.py --record

`--record` writes the report to gates/par.txt. The machine and its load average
are part of the header, because the box is shared and a busy box inflates every
row that involves a wake.
"""

import argparse
import os
import platform
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build" / "parcost"
SOURCES = {
    "proto": ["bench/par/proto.c"],
    "micro": ["bench/par/micro.c", "bench/par/switch.S"],
}
FLAGS = ["-O2", "-std=gnu11", "-pthread", "-lm"]


def run(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


def fail(msg):
    print(f"parcost: {msg}", file=sys.stderr)
    sys.exit(1)


def allowed_cpus():
    try:
        return len(os.sched_getaffinity(0))
    except AttributeError:
        return os.cpu_count() or 1


def cpu_model():
    try:
        with open("/proc/cpuinfo", encoding="utf-8") as f:
            for line in f:
                if line.startswith("model name"):
                    return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return platform.processor() or "unknown"


def load_average():
    try:
        return f"{os.getloadavg()[0]:.2f}"
    except OSError:
        return "unknown"


def build():
    BUILD.mkdir(parents=True, exist_ok=True)
    out = {}
    for name, sources in SOURCES.items():
        binary = BUILD / name
        cc = os.environ.get("CC", "cc")
        done = run([cc, *FLAGS, *sources, "-o", str(binary)])
        if done.returncode != 0:
            fail(f"cc failed on {' '.join(sources)}: {done.stderr[:400]}")
        out[name] = binary
    return out


def measure(binary, workers):
    """Run one probe, pinned to the first `workers` allowed CPUs when possible."""
    cpus = sorted(os.sched_getaffinity(0))
    cmd = [str(binary)]
    if "proto" in binary.name:
        cmd.append("200")
    if cpus and hasattr(os, "sched_setaffinity"):
        cmd = ["taskset", "-c", ",".join(str(c) for c in cpus[:workers]), *cmd]
    done = run(cmd)
    if done.returncode != 0:
        fail(f"{binary.name} exit {done.returncode}: {done.stderr[:400]}")
    return done.stdout.rstrip().splitlines()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--record", action="store_true")
    parser.add_argument("--cpus", type=int, default=8,
                        help="CPUs to pin a probe to (default 8)")
    args = parser.parse_args()

    binaries = build()
    lines = [
        "concurrency cost probe",
        f"  machine: {cpu_model()}",
        f"  allowed cpus: {allowed_cpus()}, pinned to {args.cpus}",
        f"  load average at start: {load_average()}",
        f"  cc: {os.environ.get('CC', 'cc')}, flags: {' '.join(FLAGS)}",
        "",
    ]
    for name in ("micro", "proto"):
        lines.append(f"[{name}]")
        lines.extend("  " + line for line in measure(binaries[name], args.cpus))
        lines.append("")
    lines.append(f"  load average at end: {load_average()}")

    report = "\n".join(lines)
    print(report)
    if args.record:
        path = ROOT / "gates" / "par.txt"
        path.write_text(report + "\n", encoding="utf-8")
        print(f"\nrecorded {path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
