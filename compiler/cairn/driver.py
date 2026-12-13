"""Command line driver: check, build, run, test, fmt, grammar.

Exit codes are part of the contract. 0 success, 1 diagnostics, 2 usage,
3 internal error. Diagnostics sort by (file, start, code) and JSON is one
object per line on stdout.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile

from . import checker, codegen, grammar
from .diag import Diagnostics

USAGE = """usage:
  cairn check <root.crn> [--format=json]
  cairn build <root.crn> [-o PATH] [--emit=c] [--cc CC]
  cairn run   <root.crn> [-- ARGS...]
  cairn test  <root.crn> [--deny=nondet]
  cairn fmt   <root.crn> [--check]
  cairn grammar
"""


class UsageError(Exception):
    pass


def split_flags(argv: list[str]) -> tuple[list[str], list[str], list[str]]:
    """Return positional args, flags, and the tail after `--`."""
    positional: list[str] = []
    flags: list[str] = []
    tail: list[str] = []
    i = 0
    while i < len(argv):
        arg = argv[i]
        if arg == "--":
            tail = argv[i + 1:]
            break
        if arg.startswith("-") and arg != "-":
            if arg == "-o" and i + 1 < len(argv):
                flags.append(arg)
                flags.append(argv[i + 1])
                i += 2
                continue
            flags.append(arg)
        else:
            positional.append(arg)
        i += 1
    return positional, flags, tail


def flag_value(flags: list[str], name: str) -> str | None:
    prefix = name + "="
    for i, flag in enumerate(flags):
        if flag.startswith(prefix):
            return flag[len(prefix):]
        if flag == name and i + 1 < len(flags):
            return flags[i + 1]
    return None


def fail_usage(message: str) -> int:
    sys.stderr.write(f"cairn: {message}\n")
    sys.stderr.write(USAGE)
    return 2


def emit_diagnostics(diags: Diagnostics, as_json: bool) -> None:
    if not diags.items:
        return
    if as_json:
        text = diags.jsonl()
        if text:
            sys.stdout.write(text + "\n")
            sys.stdout.flush()
    else:
        text = diags.text()
        if text:
            sys.stderr.write(text + "\n")
            sys.stderr.flush()


def parse_root(path: str, diags: Diagnostics):
    from . import parser

    try:
        with open(path, "rb") as handle:
            data = handle.read()
    except OSError as exc:
        sys.stderr.write(f"cairn: cannot open {path}: {exc.strerror}\n")
        return None
    shown = checker.display_path(path)
    diags.add_source(shown, data)
    return parser.parse_file(shown, data, diags)


def check_file(path: str, diags: Diagnostics):
    program = checker.check_root(path, diags)
    return program


def cmd_check(argv: list[str]) -> int:
    positional, flags, _tail = split_flags(argv)
    if len(positional) != 1:
        return fail_usage("check takes one root file")
    as_json = "--format=json" in flags
    diags = Diagnostics()
    check_file(positional[0], diags)
    emit_diagnostics(diags, as_json)
    if diags.errors:
        return 1
    if "--format" in flags:
        return format_check(positional[0])
    return 0


def print_diff(shown: str, source, text: str) -> None:
    import difflib

    diff = difflib.unified_diff(
        source.text.splitlines(keepends=True),
        text.splitlines(keepends=True),
        fromfile=shown,
        tofile=shown + " (canonical)",
    )
    sys.stdout.writelines(diff)


def format_check(path: str) -> int:
    from . import fmt, parser

    diags = Diagnostics()
    try:
        with open(path, "rb") as handle:
            data = handle.read()
    except OSError as exc:
        sys.stderr.write(f"cairn: cannot open {path}: {exc.strerror}\n")
        return 3
    shown = checker.display_path(path)
    source = diags.add_source(shown, data)
    module = parser.parse_file(shown, data, diags)
    if module is None or diags.errors:
        emit_diagnostics(diags, False)
        return 1
    text = fmt.format_module(module, source)
    if text == source.text:
        return 0
    print_diff(shown, source, text)
    return 1


def diagnostics_failed(diags: Diagnostics, as_json: bool = False) -> bool:
    emit_diagnostics(diags, as_json)
    return diags.errors > 0


def emit_c(path: str) -> tuple[str, str]:
    """Check, emit C, and return (c_source, program) or raise SystemExit."""
    diags = Diagnostics()
    program = check_file(path, diags)
    if diags.errors:
        emit_diagnostics(diags, False)
        raise SystemExit(1)
    text = codegen.generate(program, diags)
    return text, program


def cc_command(cc: str, c_path: str, out_path: str) -> list[str]:
    return [cc, "-std=gnu11", "-O2", "-fno-strict-aliasing", "-lm",
            "-o", out_path, c_path]


def cmd_build(argv: list[str]) -> int:
    positional, flags, _tail = split_flags(argv)
    if len(positional) != 1:
        return fail_usage("build takes one root file")
    emit = flag_value(flags, "--emit") or "c"
    if emit != "c":
        diags = Diagnostics()
        diags.error("B0003", _zero_span(positional[0]), "`--emit" + f"={emit}` is not in Cairn-0")
        return 1 if diagnostics_failed(diags) else 0
    if flag_value(flags, "--opt") is not None:
        diags = Diagnostics()
        diags.error("B0003", _zero_span(positional[0]), "`--opt` is not in Cairn-0")
        return 1 if diagnostics_failed(diags) else 0
    root = positional[0]
    cc = flag_value(flags, "--cc") or os.environ.get("CC") or "cc"
    out = flag_value(flags, "-o")
    if out is None:
        base = os.path.basename(root)
        stem = base[:-4] if base.endswith(".crn") else base
        out = os.path.join(os.path.dirname(root), stem)
    digest, _program = emit_c(root)
    handle, c_path = tempfile.mkstemp(suffix=".c", prefix="cairn-")
    os.close(handle)
    try:
        with open(c_path, "w", encoding="utf-8") as stream:
            stream.write(digest)
        keep = os.environ.get("CAIRN_KEEP_C") == "1"
        command = cc_command(cc, c_path, out)
        result = subprocess.run(command, capture_output=True, text=True)
        if result.returncode != 0:
            sys.stderr.write(result.stderr)
            sys.stderr.write(f"cairn: cc failed, generated C kept at {c_path}\n")
            return 3
        if keep:
            sys.stdout.write(f"{c_path}\n")
        return 0
    finally:
        if os.environ.get("CAIRN_KEEP_C") != "1":
            try:
                os.unlink(c_path)
            except OSError:
                pass


def _zero_span(path: str):
    from .diag import Span

    return Span(checker.display_path(path), 0, 0)


def cmd_run(argv: list[str]) -> int:
    positional, flags, tail = split_flags(argv)
    if len(positional) != 1:
        return fail_usage("run takes one root file")
    return run_program(positional[0], tail, flags)


def cmd_test(argv: list[str]) -> int:
    positional, flags, tail = split_flags(argv)
    if len(positional) != 1:
        return fail_usage("test takes one root file")
    if "--deny=nondet" in flags:
        diags = Diagnostics()
        program = check_file(positional[0], diags)
        if diags.errors:
            emit_diagnostics(diags, False)
            return 1
        banned = {"os", "time", "rand"}
        for leaf, imported in program.imports.items():
            for name in sorted(imported & banned):
                diags.error(
                    "B0002", _zero_span(positional[0]),
                    f"`--deny=nondet` rejects the import of `{name}`",
                )
        for target in program.call_targets.values():
            if getattr(target, "module", None) == "io" and getattr(
                target, "name", None
            ) == "stdin_bytes":
                diags.error(
                    "B0002", _zero_span(positional[0]),
                    "`--deny=nondet` rejects `io.stdin_bytes`, "
                    "which reads nondeterministic input",
                )
        if diags.errors:
            emit_diagnostics(diags, False)
            return 1
    return run_program(positional[0], tail, flags)


def run_program(root: str, args: list[str], flags: list[str]) -> int:
    _text, _program = emit_c(root)
    with tempfile.TemporaryDirectory(prefix="cairn-run-") as tmp:
        out = os.path.join(tmp, "program")
        cc = os.environ.get("CC") or "cc"
        c_path = os.path.join(tmp, "program.c")
        with open(c_path, "w", encoding="utf-8") as stream:
            stream.write(_text)
        result = subprocess.run(cc_command(cc, c_path, out), capture_output=True,
                                text=True)
        if result.returncode != 0:
            sys.stderr.write(result.stderr)
            return 3
        child = subprocess.run([out] + args)
        return child.returncode


def cmd_fmt(argv: list[str]) -> int:
    positional, flags, _tail = split_flags(argv)
    if len(positional) != 1:
        return fail_usage("fmt takes one root file")
    from . import fmt, parser

    diags = Diagnostics()
    try:
        with open(positional[0], "rb") as handle:
            data = handle.read()
    except OSError as exc:
        sys.stderr.write(f"cairn: cannot open {positional[0]}: {exc.strerror}\n")
        return 3
    shown = checker.display_path(positional[0])
    source = diags.add_source(shown, data)
    module = parser.parse_file(shown, data, diags)
    if diags.errors or module is None:
        emit_diagnostics(diags, False)
        return 1
    text = fmt.format_module(module, source)
    if "--check" in flags:
        if text != source.text:
            print_diff(shown, source, text)
            return 1
        return 0
    sys.stdout.write(text)
    return 0


def cmd_grammar(_argv: list[str]) -> int:
    sys.stdout.write(grammar.grammar_json() + "\n")
    return 0


COMMANDS = {
    "check": cmd_check,
    "build": cmd_build,
    "run": cmd_run,
    "test": cmd_test,
    "fmt": cmd_fmt,
    "grammar": cmd_grammar,
}


def main(argv: list[str]) -> int:
    if not argv or argv[0] in ("-h", "--help", "help"):
        sys.stdout.write(USAGE)
        return 0 if argv else 2
    command = COMMANDS.get(argv[0])
    if command is None:
        return fail_usage(f"unknown command `{argv[0]}`")
    try:
        return command(argv[1:])
    except SystemExit as exc:
        return int(exc.code or 0)
    except FileNotFoundError as exc:
        sys.stderr.write(f"cairn: {exc}\n")
        return 3
    except Exception as exc:  # internal error, never a silent traceback
        import traceback

        traceback.print_exc()
        sys.stderr.write(f"cairn: internal error: {exc}\n")
        return 3
