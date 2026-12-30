#!/usr/bin/env python3
"""Regression checks for `boofhead new`.

The command creates its target directory exclusively with os.mkdir, writes the
two starter files, refuses existing files and directories without overwriting
them, and removes anything it created if a later step fails. It must also treat
path bytes literally on every platform (no shell interpolation).

Run from the repository root:

  python3 tools/new_cmd.py
  python3 tools/new_cmd.py --boofhead PATH
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_BOOFHEAD = ROOT / "boofhead"
MAIN_TEXT = (
    'use io;\n\nfn main() -> i32 {\n'
    '  call io.print("hello, boofhead\\n");\n'
    '  ret 0;\n}\n'
)
TEST_TEXT = "fn main() -> i32 {\n  ret 0;\n}\n"
TIMEOUT = 300


class Failure(Exception):
    pass


def run(compiler: Path, args: list[str], cwd: Path, env: dict[str, str]):
    try:
        return subprocess.run(
            [str(compiler), *args],
            cwd=str(cwd),
            env=env,
            capture_output=True,
            timeout=TIMEOUT,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Failure(f"cannot run {' '.join(args)}: {exc}")


def text(data: bytes) -> str:
    return data.decode("utf-8", "replace")


def expect(condition: bool, message: str, problems: list[str]) -> None:
    if not condition:
        problems.append(message)


def deep_target(root: Path, total_len: int, name_len: int = 64) -> Path:
    """A path of exactly total_len bytes below root/deepnew, with no dirs made."""
    name = "t" * name_len
    base = str(root / "deepnew")
    wanted_parent = total_len - 1 - len(name)
    parts = [base]
    current = len(base)
    while current < wanted_parent:
        remaining = wanted_parent - current
        if remaining == 1:
            name_len -= 1
            name = "t" * name_len
            wanted_parent = total_len - 1 - len(name)
            remaining = wanted_parent - current
        if remaining > 256:
            segment = "d" * 200
        else:
            segment = "d" * (remaining - 1)
        parts.append(segment)
        current += 1 + len(segment)
    path = Path(os.path.join(*parts)) / name
    if len(str(path).encode("utf-8")) != total_len:
        raise Failure(f"deep path length {len(str(path))} != {total_len}")
    return path


def check_existing_file(compiler: Path, root: Path, env: dict[str, str],
                        problems: list[str]) -> None:
    target = root / "existing.txt"
    target.write_text("keep\n", encoding="utf-8")
    done = run(compiler, ["new", "existing.txt"], root, env)
    expect(done.returncode == 2, f"existing file exit {done.returncode}, expected 2",
           problems)
    expect(target.is_file() and target.read_text(encoding="utf-8") == "keep\n",
           "existing file was modified", problems)
    expect(not target.is_dir(), "existing file became a directory", problems)


def check_existing_dir(compiler: Path, root: Path, env: dict[str, str],
                       problems: list[str]) -> None:
    target = root / "occupied"
    target.mkdir()
    starter = target / "main.bh"
    starter.write_text("keep\n", encoding="utf-8")
    done = run(compiler, ["new", "occupied"], root, env)
    expect(done.returncode == 2, f"existing dir exit {done.returncode}, expected 2",
           problems)
    expect(starter.read_text(encoding="utf-8") == "keep\n",
           "existing directory's main.bh was overwritten", problems)
    expect(not (target / "main_test.bh").exists(),
           "existing directory gained a starter file", problems)


def check_fresh(compiler: Path, root: Path, env: dict[str, str],
                problems: list[str]) -> None:
    done = run(compiler, ["new", "fresh"], root, env)
    expect(done.returncode == 0, f"fresh new exit {done.returncode}: "
           f"{text(done.stderr).strip()}", problems)
    target = root / "fresh"
    expect((target / "main.bh").is_file()
           and (target / "main.bh").read_text(encoding="utf-8") == MAIN_TEXT,
           "fresh main.bh missing or wrong", problems)
    expect((target / "main_test.bh").is_file()
           and (target / "main_test.bh").read_text(encoding="utf-8") == TEST_TEXT,
           "fresh main_test.bh missing or wrong", problems)
    ran = run(compiler, ["run", str(target / "main.bh")], root, env)
    expect(ran.returncode == 0 and ran.stdout == b"hello, boofhead\n",
           "fresh main.bh does not run", problems)
    tested = run(compiler, ["test", str(target / "main_test.bh")], root, env)
    expect(tested.returncode == 0, f"fresh main_test.bh exit {tested.returncode}",
           problems)


def check_nested(compiler: Path, root: Path, env: dict[str, str],
                 problems: list[str]) -> None:
    relative = str(Path("one") / "two" / "proj")
    done = run(compiler, ["new", relative], root, env)
    expect(done.returncode == 0, f"nested new exit {done.returncode}: "
           f"{text(done.stderr).strip()}", problems)
    target = root / "one" / "two" / "proj"
    expect((target / "main.bh").is_file() and
           (target / "main_test.bh").is_file(),
           "nested new did not write both starters", problems)


def check_metacharacters(compiler: Path, root: Path, env: dict[str, str],
                         problems: list[str]) -> None:
    name = "scaffold & friends"
    done = run(compiler, ["new", name], root, env)
    expect(done.returncode == 0, f"metachar path exit {done.returncode}: "
           f"{text(done.stderr).strip()}", problems)
    target = root / name
    expect((target / "main.bh").is_file() and
           (target / "main_test.bh").is_file(),
           "path with shell metacharacters was not created literally", problems)


def check_race(compiler: Path, root: Path, env: dict[str, str],
               problems: list[str]) -> None:
    argv = [str(compiler), "new", "race"]
    procs = [
        subprocess.Popen(argv, cwd=str(root), env=env,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        for _ in range(12)
    ]
    codes = []
    for proc in procs:
        try:
            proc.communicate(timeout=TIMEOUT)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate()
            problems.append("concurrent new timed out")
            return
        codes.append(proc.returncode)
    winners = sum(1 for code in codes if code == 0)
    losers = sum(1 for code in codes if code == 2)
    expect(winners == 1 and losers == len(codes) - 1,
           f"concurrent new results {codes}, expected one 0 and rest 2", problems)
    target = root / "race"
    names = sorted(p.name for p in target.iterdir()) if target.is_dir() else []
    expect(names == ["main.bh", "main_test.bh"],
           f"concurrent new left {names!r}", problems)
    if (target / "main.bh").is_file() and (target / "main_test.bh").is_file():
        expect((target / "main.bh").read_text(encoding="utf-8") == MAIN_TEXT
               and (target / "main_test.bh").read_text(encoding="utf-8") == TEST_TEXT,
               "concurrent new produced wrong starter contents", problems)


def check_failure_cleanup(compiler: Path, root: Path, env: dict[str, str],
                          problems: list[str]) -> None:
    try:
        limit = os.pathconf(str(root), "PC_PATH_MAX") - 1
    except (AttributeError, OSError, ValueError):
        return
    if limit < 300:
        return
    # main.bh path is target+8, main_test.bh is target+13.  This length lets
    # mkdir and the first write succeed and makes the second write fail with
    # ENAMETOOLONG, so cleanup must remove the file, target, and new parents.
    target = deep_target(root, limit - 10)
    done = run(compiler, ["new", str(target)], root, env)
    expect(done.returncode == 3,
           f"failure cleanup exit {done.returncode}, expected 3: "
           f"{text(done.stderr).strip()}", problems)
    expect(not target.exists(), "failed new left its target directory", problems)
    expect(not (root / "deepnew").exists(),
           "failed new left directories it created", problems)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="new_cmd.py", description=__doc__)
    parser.add_argument("--boofhead", default=str(DEFAULT_BOOFHEAD), metavar="PATH")
    opts = parser.parse_args(argv)
    compiler = Path(opts.boofhead)
    if not compiler.is_absolute():
        compiler = (Path.cwd() / compiler).resolve()
    else:
        compiler = compiler.resolve()
    if not compiler.exists():
        print(f"new_cmd: no such compiler {compiler}", file=sys.stderr)
        return 3

    with tempfile.TemporaryDirectory(prefix="boofhead-new-") as tmp:
        base = Path(tmp)
        env = dict(os.environ)
        env["BOOFHEAD_CACHE"] = str(base / "cache")
        env["BOOFHEAD_TMPDIR"] = str(base / "work")
        (base / "work").mkdir()
        work = base / "work"
        try:
            first = run(compiler, ["--version"], ROOT, env)
            if first.returncode != 0:
                raise Failure(
                    f"--version exited {first.returncode}: {text(first.stderr).strip()}"
                )
            problems: list[str] = []
            for check in (check_existing_file, check_existing_dir, check_fresh,
                          check_nested, check_metacharacters, check_race,
                          check_failure_cleanup):
                before = len(problems)
                check(compiler, work, env, problems)
                status = "ok" if len(problems) == before else "FAIL"
                print(f"{check.__name__}: {status}")
        except Failure as exc:
            print(f"new_cmd: {exc}", file=sys.stderr)
            return 3

    if problems:
        for problem in problems:
            print(f"FAIL {problem}")
        print(f"new_cmd: {len(problems)} failure(s)")
        return 1
    print("new_cmd: all checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
