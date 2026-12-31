#!/usr/bin/env python3
"""Gate X2/X4. Every corpus case and example matches on a cross target under qemu.

`TARGETS.md` X2 says the program is the same on each gated target, and X4 adds a
third table row. The compiler runs on the host, emits C, and links it for
`--target` with the paired `--cc`; the cross artifact runs under the target's
`qemu-*-static` with a musl sysroot taken from its Alpine container. The target
table below is the one place a new row is added: `aarch64-linux` is X2 (default),
and `riscv64-linux` is X4.

For every corpus case and example the runner records the x86_64-linux result and
the selected cross target's result, then compares them:

- acceptance, warning, and example programs are built for both targets and run;
  stdout, stderr, and exit status must match byte for byte.
- diagnostic rejections compare `check --format=json` as a multiset of
  `(code, file, start, end)`, and also the target build's refusal output.
- warning cases compare their diagnostic tuples before running as acceptance.
- `deny_nondet`, `build_flags`, `run_flags`, and `test_flags` are
  target-independent rejections, so their command output and exit status are
  compared byte for byte.

`strict.py` stays a host gate. The cross gcc 15.2 build fails `-Werror` on a
false stringop-overflow warning in the runtime, which is recorded in TARGETS.md.

The container image is built from `tools/x2.Dockerfile` once and reused. The
cross compiler wrapper is cached under `/tmp` by image id so a smoke run can
warm the artifact cache; point `BOOFHEAD_CACHE` at an isolated directory to keep
manual runs away from the default cache.

Run from the repository root:

  python3 tools/x2.py --filter hello          # smoke a few cases on aarch64
  python3 tools/x2.py --record                # full aarch64 run, gates/X2.txt
  python3 tools/x2.py --target=riscv64-linux --record  # full X4 run, gates/X4.txt

Exit codes: 0 no difference, 1 a difference, 3 a tooling failure.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / "tools"
CORPUS = ROOT / "corpus"
EXAMPLES_DIR = ROOT / "examples"
COMPILER = ROOT / "boofhead"
DOCKERFILE = TOOLS / "x2.Dockerfile"
BUILD_TIMEOUT = 600
RUN_TIMEOUT = 300

sys.path.insert(0, str(TOOLS))

import corpus as corpus_mod  # noqa: E402


class Failure(Exception):
    """A prerequisite, container, or command that could not run."""


@dataclass
class Case:
    name: str
    cwd: Path
    arg: str
    kind: str
    stdin: bytes = b""
    args: list[str] = field(default_factory=list)
    flags: list[str] = field(default_factory=list)


@dataclass
class Outcome:
    check: tuple[int, Counter] | None = None
    build: tuple[int, bytes, bytes] | None = None
    test: tuple[int, bytes, bytes] | None = None
    run: tuple[int, bytes, bytes] | None = None


@dataclass(frozen=True)
class CrossTarget:
    name: str
    platform: str
    image: str
    qemu: str
    gate: Path


TARGETS = {
    "aarch64-linux": CrossTarget(
        "aarch64-linux", "linux/arm64", "boofhead-x2-aarch64:3.25",
        "qemu-aarch64-static", ROOT / "gates" / "X2.txt",
    ),
    "riscv64-linux": CrossTarget(
        "riscv64-linux", "linux/riscv64", "boofhead-x2-riscv64:3.25",
        "qemu-riscv64-static", ROOT / "gates" / "X4.txt",
    ),
}
DEFAULT_TARGET = "aarch64-linux"


def invoke(argv: list, cwd: Path = ROOT, env: dict | None = None,
           stdin: bytes | None = None, timeout: int = BUILD_TIMEOUT):
    try:
        return subprocess.run(
            [str(a) for a in argv],
            cwd=str(cwd),
            env=env if env is not None else dict(os.environ),
            input=stdin if stdin is not None else b"",
            capture_output=True,
            timeout=timeout,
        )
    except OSError as exc:
        raise Failure(f"cannot run {argv[0]}: {exc}")
    except subprocess.TimeoutExpired:
        raise Failure(f"{' '.join(map(str, argv))} timed out after {timeout}s")


def first_line(data: bytes) -> str:
    lines = data.decode("utf-8", "replace").strip().splitlines()
    return lines[0] if lines else ""


def ensure_image(target: CrossTarget) -> str:
    """Build the target's toolchain image when absent, then return its image id."""
    if shutil.which("docker") is None:
        raise Failure(f"docker is required for the {target.name} toolchain")
    found = invoke(["docker", "image", "inspect", target.image], timeout=60)
    if found.returncode != 0:
        built = invoke(
            ["docker", "build", "--platform", target.platform,
             "-t", target.image, "-f", str(DOCKERFILE), str(TOOLS)],
            timeout=1200,
        )
        if built.returncode != 0:
            raise Failure(
                "docker build failed\n" +
                (built.stdout + built.stderr).decode("utf-8", "replace").strip()
            )
    info = invoke(
        ["docker", "image", "inspect", target.image, "--format", "{{.Id}}"],
        timeout=60,
    )
    if info.returncode != 0:
        raise Failure(f"docker image inspect {target.image} failed")
    return info.stdout.decode().strip()


def toolchain_record(target: CrossTarget, image_id: str) -> tuple[str, str]:
    done = invoke(
        ["docker", "run", "--rm", "--platform", target.platform, target.image,
         "sh", "-c",
         "gcc --version | head -1; head -1 /etc/alpine-release; "
         "apk info -v | grep -E '^(gcc|musl|binutils)-' | sort"],
        timeout=120,
    )
    if done.returncode != 0:
        raise Failure(f"cannot query the {target.name} toolchain\n" +
                      done.stderr.decode("utf-8", "replace"))
    lines = done.stdout.decode("utf-8", "replace").strip().splitlines()
    gcc = lines[0] if lines else "gcc unknown"
    versions = [line for line in lines[1:] if line]
    alpine = next((v for v in versions if v[0].isdigit()), "alpine unknown")
    packages = [v for v in versions if "-" in v and v[0].isalpha()]
    return gcc, f"{target.image} image={image_id}; Alpine {alpine}; " + ", ".join(packages)


def extract_sysroot(dest: Path, target: CrossTarget) -> None:
    created = invoke(
        ["docker", "create", "--platform", target.platform, target.image, "true"],
        timeout=60,
    )
    if created.returncode != 0:
        raise Failure("cannot create a toolchain container:\n" +
                      created.stderr.decode("utf-8", "replace"))
    container = created.stdout.decode().strip()
    try:
        (dest / "lib").mkdir(parents=True, exist_ok=True)
        (dest / "usr" / "lib").mkdir(parents=True, exist_ok=True)
        for src, dst in (("/lib/.", dest / "lib"),
                         ("/usr/lib/.", dest / "usr" / "lib")):
            copied = invoke(["docker", "cp", f"{container}:{src}", str(dst)],
                            timeout=120)
            if copied.returncode != 0:
                raise Failure(f"cannot copy {src} from the toolchain image")
    finally:
        invoke(["docker", "rm", "-f", container], timeout=60)


def make_cross_cc(image_id: str, target: CrossTarget) -> Path:
    """A stable cc path per image id, so the artifact cache is keyed by it."""
    tag = image_id.split(":")[-1][:16]
    path = Path("/tmp") / f"boofhead-x2-cc-{tag}"
    text = (
        "#!/bin/sh\n"
        f"exec docker run --rm --platform {target.platform} --network none "
        '--user "$(id -u):$(id -g)" -e HOME=/tmp -v /tmp:/tmp '
        f"{target.image} gcc \"$@\"\n"
    )
    if path.exists() and path.read_text(encoding="utf-8") == text:
        return path
    temp = path.with_name(f"{path.name}.{os.getpid()}")
    temp.write_text(text, encoding="utf-8")
    temp.chmod(0o755)
    os.replace(temp, path)
    return path


def base_env(cache: Path) -> dict[str, str]:
    env = dict(os.environ)
    env["BOOFHEAD_CACHE"] = str(cache)
    env.pop("BOOFHEAD_KEEP_C", None)
    return env


def discover(filter_text: str) -> list[Case]:
    cases: list[Case] = []
    for case_dir in corpus_mod.discover(CORPUS, ""):
        rel = corpus_mod.display_name(CORPUS, case_dir)
        name = f"corpus/{rel}"
        if filter_text and filter_text not in name:
            continue
        if (case_dir / "build_flags").exists():
            kind = "build_flags"
        elif (case_dir / "run_flags").exists():
            kind = "run_flags"
        elif (case_dir / "test_flags").exists():
            kind = "test_flags"
        elif (case_dir / "deny_nondet").exists():
            kind = "deny_nondet"
        elif (case_dir / "expect.jsonl").exists():
            expected = corpus_mod.read_jsonl(
                (case_dir / "expect.jsonl").read_text(encoding="utf-8"),
                "expect.jsonl",
            )
            kind = "warning" if expected and all(
                str(item["code"]).startswith("W") for item in expected
            ) else "diag_reject"
        else:
            kind = "accept"
        args = []
        if (case_dir / "args.json").exists():
            raw = json.loads(
                (case_dir / "args.json").read_text(encoding="utf-8")
            )
            if not isinstance(raw, list) or not all(isinstance(a, str) for a in raw):
                raise Failure(f"{name}: args.json must be an array of strings")
            args = raw
        flags = []
        if kind in ("build_flags", "run_flags", "test_flags"):
            flags = (case_dir / kind).read_text(encoding="utf-8").split()
        cases.append(Case(
            name=name,
            cwd=case_dir,
            arg="main.bh",
            kind=kind,
            stdin=corpus_mod.read_bytes(case_dir / "stdin"),
            args=args,
            flags=flags,
        ))
    for path in sorted(EXAMPLES_DIR.glob("*.bh")):
        name = f"examples/{path.name}"
        if filter_text and filter_text not in name:
            continue
        cases.append(Case(
            name=name,
            cwd=ROOT,
            arg=f"examples/{path.name}",
            kind="example",
        ))
    return cases


def program_env(case: Case, target: str, sysroot: Path) -> dict[str, str]:
    env = corpus_mod.run_env(case.cwd) if case.kind != "example" else dict(os.environ)
    env.pop("QEMU_LD_PREFIX", None)
    if target != "x86_64-linux":
        env["QEMU_LD_PREFIX"] = str(sysroot)
    return env


def check_json(case: Case, compiler: Path, env: dict) -> tuple[int, Counter]:
    done = invoke([compiler, "check", "--format=json", case.arg],
                  cwd=case.cwd, env=env, timeout=120)
    if done.returncode not in (0, 1):
        raise Failure(
            f"{case.name}: check exited {done.returncode}: "
            f"{done.stderr.decode('utf-8', 'replace').strip()[:300]}"
        )
    items = corpus_mod.read_jsonl(
        done.stdout.decode("utf-8", "replace"), "check output"
    )
    keys = Counter(corpus_mod.diagnostic_key(case.cwd, item) for item in items)
    return done.returncode, keys


def observe(case: Case, target: str, compiler: Path, cache: Path,
            cc: Path, qemu: str, sysroot: Path, work: Path) -> Outcome:
    env = base_env(cache)
    out = Outcome()
    if case.kind in ("accept", "warning", "diag_reject", "deny_nondet"):
        out.check = check_json(case, compiler, env)

    if case.kind in ("accept", "warning", "diag_reject", "example"):
        out_path = work / target / (case.name.replace("/", "__") + ".exe")
        out_path.parent.mkdir(parents=True, exist_ok=True)
        built = invoke(
            [compiler, "build", case.arg, "--target=" + target,
             "--cc", str(cc), "-o", str(out_path)],
            cwd=case.cwd, env=env, timeout=BUILD_TIMEOUT,
        )
        out.build = (built.returncode, built.stdout, built.stderr)
        if built.returncode == 0 and case.kind in ("accept", "warning", "example"):
            ran = invoke(
                ([qemu, str(out_path)] if target != "x86_64-linux"
                 else [str(out_path)]) + case.args,
                cwd=case.cwd,
                env=program_env(case, target, sysroot),
                stdin=case.stdin,
                timeout=RUN_TIMEOUT,
            )
            out.run = (ran.returncode, ran.stdout, ran.stderr)

    if case.kind == "deny_nondet":
        done = invoke([compiler, "test", case.arg, "--deny=nondet"],
                      cwd=case.cwd, env=env, timeout=120)
        out.test = (done.returncode, done.stdout, done.stderr)

    if case.kind == "build_flags":
        out_path = work / target / (case.name.replace("/", "__") + ".exe")
        out_path.parent.mkdir(parents=True, exist_ok=True)
        done = invoke([compiler, "build", case.arg, *case.flags,
                       "-o", str(out_path)],
                      cwd=case.cwd, env=env, timeout=120)
        out.build = (done.returncode, done.stdout, done.stderr)

    if case.kind == "run_flags":
        done = invoke([compiler, "run", case.arg, *case.flags],
                      cwd=case.cwd, env=env, timeout=120)
        out.run = (done.returncode, done.stdout, done.stderr)

    if case.kind == "test_flags":
        done = invoke([compiler, "test", case.arg, *case.flags],
                      cwd=case.cwd, env=env, timeout=120)
        out.test = (done.returncode, done.stdout, done.stderr)

    return out


def compare_diagnostics(name: str, left: tuple[int, Counter],
                        right: tuple[int, Counter], cross: str) -> list[str]:
    diffs: list[str] = []
    if left[0] != right[0]:
        diffs.append(f"{name}: check exit x86_64={left[0]} {cross}={right[0]}")
    want, have = left[1], right[1]
    for key, count in sorted((want - have).items()):
        diffs.append(
            f"{name}: x86_64-only diagnostic {count}x {key[0]} {key[1]} "
            f"{key[2]}..{key[3]}"
        )
    for key, count in sorted((have - want).items()):
        diffs.append(
            f"{name}: {cross}-only diagnostic {count}x {key[0]} {key[1]} "
            f"{key[2]}..{key[3]}"
        )
    return diffs


def compare_bytes(name: str, field_name: str, left: bytes,
                  right: bytes, cross: str) -> list[str]:
    if left == right:
        return []
    return [f"{name}: {field_name} x86_64={left!r} {cross}={right!r}"]


def compare_case(case: Case, left: Outcome, right: Outcome, cross: str) -> list[str]:
    diffs: list[str] = []
    if left.check is not None or right.check is not None:
        if left.check is None or right.check is None:
            diffs.append(f"{case.name}: check missing on one target")
        else:
            diffs.extend(compare_diagnostics(case.name, left.check, right.check, cross))
    for field_name in ("build", "test", "run"):
        lv = getattr(left, field_name)
        rv = getattr(right, field_name)
        if (lv is None) != (rv is None):
            diffs.append(f"{case.name}: {field_name} missing on one target")
            continue
        if lv is None:
            continue
        if lv[0] != rv[0]:
            diffs.append(
                f"{case.name}: {field_name} exit x86_64={lv[0]} {cross}={rv[0]}"
            )
        # A successful build's warnings are the C toolchain's, not the program's;
        # the cross gcc 15.2 false stringop-overflow warning is recorded in TARGETS.
        if field_name == "build" and case.kind in ("accept", "warning", "example") \
                and lv[0] == 0 and rv[0] == 0:
            continue
        diffs.extend(compare_bytes(case.name, f"{field_name} stdout", lv[1], rv[1],
                                   cross))
        diffs.extend(compare_bytes(case.name, f"{field_name} stderr", lv[2], rv[2],
                                   cross))
    if case.kind in ("accept", "warning", "example"):
        for target, obs in (("x86_64-linux", left), (cross, right)):
            if obs.build is None or obs.build[0] != 0:
                diffs.append(
                    f"{case.name}: {target} build failed with exit "
                    f"{obs.build[0] if obs.build else 'missing'}"
                )
            elif obs.run is None:
                diffs.append(f"{case.name}: {target} did not run")
    return diffs


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="x2.py", description=__doc__.splitlines()[0])
    parser.add_argument("--record", action="store_true",
                        help="write the target's gate file under gates/")
    parser.add_argument("--target", default=DEFAULT_TARGET, choices=sorted(TARGETS),
                        help=f"cross target to check (default: {DEFAULT_TARGET})")
    parser.add_argument("--filter", default="", metavar="SUBSTR",
                        help="only run cases whose name contains SUBSTR")
    parser.add_argument("--compiler", default=str(COMPILER), metavar="PATH",
                        help="compiler or launcher (default: ./boofhead)")
    parser.add_argument("-j", "--jobs", type=int, default=0, metavar="N",
                        help="parallel cases, default min(12, cpu count)")
    opts = parser.parse_args(argv)

    if opts.record and opts.filter:
        sys.stderr.write("x2: --record needs the full set, not --filter\n")
        return 3
    compiler = Path(opts.compiler).resolve()
    if not compiler.exists():
        sys.stderr.write(f"x2: no compiler at {compiler}\n")
        return 3
    target = TARGETS[opts.target]
    qemu = shutil.which(target.qemu)
    if qemu is None:
        sys.stderr.write(f"x2: no {target.qemu} on PATH\n")
        return 3

    started = time.monotonic()
    work: Path | None = None
    try:
        image_id = ensure_image(target)
        gcc_line, toolchain_line = toolchain_record(target, image_id)
        qemu_version = first_line(invoke([qemu, "--version"], timeout=60).stdout)
        host_cc = shutil.which("cc") or "cc"
        host_version = first_line(invoke([host_cc, "--version"], timeout=60).stdout)
        preflight = invoke([compiler, "--version"], timeout=BUILD_TIMEOUT)
        if preflight.returncode != 0:
            raise Failure("compiler preflight failed:\n" +
                          preflight.stderr.decode("utf-8", "replace"))
        cases = discover(opts.filter)
        if not cases:
            raise Failure("no cases selected")

        work = Path(tempfile.mkdtemp(prefix="boofhead-x2-", dir="/tmp"))
        sysroot = work / "sysroot"
        extract_sysroot(sysroot, target)
        cross_cc = make_cross_cc(image_id, target)
        cache = Path(os.environ["BOOFHEAD_CACHE"]) if os.environ.get("BOOFHEAD_CACHE") \
            else work / "cache"
        cache = cache.resolve()
        cache.mkdir(parents=True, exist_ok=True)

        def run_one(case: Case):
            left = observe(case, "x86_64-linux", compiler, cache, Path(host_cc),
                           qemu, sysroot, work)
            right = observe(case, target.name, compiler, cache, cross_cc,
                            qemu, sysroot, work)
            return case, compare_case(case, left, right, target.name)

        jobs = opts.jobs if opts.jobs > 0 else min(12, os.cpu_count() or 1)
        differences: list[str] = []
        with ThreadPoolExecutor(max_workers=jobs) as pool:
            futures = [pool.submit(run_one, case) for case in cases]
            for future in as_completed(futures):
                case, diffs = future.result()
                if diffs:
                    print(f"FAIL {case.name}", flush=True)
                    for diff in diffs:
                        print(f"  {diff}", flush=True)
                else:
                    print(f"ok   {case.name}", flush=True)
                differences.extend(diffs)

        corpus_cases = [c for c in cases if c.name.startswith("corpus/")]
        example_cases = [c for c in cases if c.kind == "example"]
        counts = Counter(c.kind for c in cases)
        elapsed = time.monotonic() - started
        gate_name = target.gate.stem.upper()
        lines = [
            f"TARGETS {gate_name} cross-target conformance",
            f"target: {target.name}",
            f"host: x86_64-linux, {host_version}",
            f"toolchain: {toolchain_line}; {gcc_line}",
            f"qemu: {qemu}, {qemu_version}",
            f"cases: {len(corpus_cases)} corpus, {len(example_cases)} examples, "
            f"{len(cases)} total",
            f"kinds: {counts.get('accept', 0)} accept, {counts.get('warning', 0)} warning, "
            f"{counts.get('diag_reject', 0)} diagnostic, "
            f"{counts.get('deny_nondet', 0)} deny_nondet, "
            f"{counts.get('build_flags', 0)} build_flags, "
            f"{counts.get('run_flags', 0)} run_flags, "
            f"{counts.get('test_flags', 0)} test_flags, "
            f"{counts.get('example', 0)} example",
            f"elapsed: {elapsed:.2f}s (j={jobs})",
        ]
        if differences:
            lines.append(f"differences: {len(differences)}")
            lines.extend(f"difference: {diff}" for diff in differences)
            verdict = "gap"
        else:
            lines.append("differences: none")
            verdict = "the program is the same"
        lines.append(f"verdict: {verdict}")
        text = "\n".join(lines) + "\n"
        if opts.record:
            target.gate.write_text(text, encoding="utf-8")
            print(f"recorded {target.gate.relative_to(ROOT)}")
        print(text, end="")
        return 1 if differences else 0
    except Failure as exc:
        sys.stderr.write(f"x2: {exc}\n")
        return 3
    finally:
        if work is not None:
            shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
