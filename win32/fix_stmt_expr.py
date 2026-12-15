#!/usr/bin/env python3
"""Rewrite GNU statement expressions in Boofhead's emitted C for MSVC.

The old emitter uses `({ ...; expr; })` for the right operand of `and`/`or`.
MSVC has no statement-expression extension, so this script lifts each one to a
static helper returning uint8_t and replaces it with a call. It is a stopgap
for the bootstrap while the emitter itself is made standard-C clean.
"""
from __future__ import annotations

import re
import sys
from dataclasses import dataclass, field


TYPE_RE = re.compile(
    r"(?:const\s+)?"
    r"(?:T_s_[A-Za-z0-9_]+|T_[A-Za-z0-9_]+|boofhead_[a-z0-9_]+|"
    r"u8|u16|u32|u64|i8|i16|i32|i64|f32|f64|"
    r"uint8_t|uint16_t|uint32_t|uint64_t|int8_t|int16_t|int32_t|int64_t|"
    r"int|unsigned|long|char|float|double|size_t|ssize_t|_Bool|bool)"
    r"(?:\s*\*+)?"
)
DECL_LINE_RE = re.compile(
    r"^\s*(?:const\s+)?(?P<base>[A-Za-z_][A-Za-z0-9_]*)"
    r"(?P<stars>\s*\*+)?\s+(?P<name>[A-Za-z_][A-Za-z0-9_]*)"
    r"\s*(?==|;|\[|,)"
)
INNER_DECL_RE = re.compile(
    r"(?<![A-Za-z0-9_])(?P<type>" + TYPE_RE.pattern + r")\s*"
    r"(?P<name>[A-Za-z_][A-Za-z0-9_]*)\s*(?==|;|\[|,)",
)
IDENT_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
KEYWORDS = {
    "if", "else", "while", "for", "switch", "case", "default", "do",
    "return", "break", "continue", "goto", "sizeof", "void", "const",
    "static", "inline", "register", "volatile", "restrict", "typedef",
    "struct", "union", "enum", "extern", "unsigned", "signed", "long",
    "short", "int", "char", "float", "double", "uint8_t", "uint16_t",
    "uint32_t", "uint64_t", "int8_t", "int16_t", "int32_t", "int64_t",
    "u8", "u16", "u32", "u64", "i8", "i16", "i32", "i64", "f32", "f64",
    "size_t", "ssize_t", "bool", "_Bool",
}
NON_TYPE_KEYWORDS = {
    "if", "else", "while", "for", "switch", "case", "default", "do",
    "return", "break", "continue", "goto", "sizeof", "void", "const",
    "static", "inline", "register", "volatile", "restrict", "typedef",
    "struct", "union", "enum", "extern",
}


def mask_source(s: str) -> str:
    """Return a same-length string with strings/chars/comments blanked out."""
    out = list(s)
    i = 0
    n = len(s)
    while i < n:
        c = s[i]
        if c == "/" and i + 1 < n and s[i + 1] == "/":
            j = i
            while j < n and s[j] != "\n":
                out[j] = " "
                j += 1
            i = j
        elif c == "/" and i + 1 < n and s[i + 1] == "*":
            out[i] = out[i + 1] = " "
            i += 2
            while i < n:
                if s[i] == "*" and i + 1 < n and s[i + 1] == "/":
                    out[i] = out[i + 1] = " "
                    i += 2
                    break
                if s[i] != "\n":
                    out[i] = " "
                i += 1
        elif c in ('"', "'"):
            quote = c
            out[i] = " "
            i += 1
            while i < n:
                if s[i] == "\\":
                    out[i] = " "
                    if i + 1 < n and s[i + 1] != "\n":
                        out[i + 1] = " "
                    i += 2
                    continue
                if s[i] == quote:
                    out[i] = " "
                    i += 1
                    break
                if s[i] != "\n":
                    out[i] = " "
                i += 1
        elif c == "\n":
            i += 1
        else:
            i += 1
    return "".join(out)


def preprocessor_mask(masked: str) -> str:
    """Blank preprocessor lines (including continuations) in a masked copy."""
    out = list(masked)
    lines = masked.splitlines(keepends=True)
    off = 0
    cont = False
    for line in lines:
        directive = line.lstrip().startswith("#")
        if directive or cont:
            for k, ch in enumerate(line):
                if ch != "\n":
                    out[off + k] = " "
        cont = line.rstrip("\r\n").endswith("\\")
        off += len(line)
    return "".join(out)


def match_pair(masked: str, start: int) -> int:
    """start points at '(', '{', or '['; return index of its match."""
    opener = masked[start]
    closer = {"(": ")", "{": "}", "[": "]"}[opener]
    depth = 0
    i = start
    while i < len(masked):
        c = masked[i]
        if c == opener:
            depth += 1
        elif c == closer:
            depth -= 1
            if depth == 0:
                return i
        i += 1
    raise ValueError(f"unmatched {opener} at {start}")


@dataclass
class Func:
    start: int            # start of declaration header
    body_open: int
    body_close: int
    params: dict[str, str]
    locals: dict[str, str]


@dataclass
class Node:
    start: int
    end: int              # exclusive, points after '})'
    inner_start: int
    inner_end: int        # exclusive, before '})'
    children: list["Node"] = field(default_factory=list)
    parent: "Node | None" = None
    replacement: str = ""
    helper_name: str = ""
    free: list[str] = field(default_factory=list)


def find_functions(src: str, masked: str) -> list[Func]:
    pm = preprocessor_mask(masked)
    funcs: list[Func] = []
    depth = 0
    i = 0
    n = len(pm)
    while i < n:
        c = pm[i]
        if c == "{":
            if depth == 0:
                # A top-level brace preceded by ')' is a function definition.
                j = i - 1
                while j >= 0 and pm[j].isspace():
                    j -= 1
                if j >= 0 and pm[j] == ")":
                    # Find the matching '(' of the final parameter list.
                    p = j
                    pdepth = 0
                    while p >= 0:
                        if pm[p] == ")":
                            pdepth += 1
                        elif pm[p] == "(":
                            pdepth -= 1
                            if pdepth == 0:
                                break
                        p -= 1
                    if p < 0:
                        i += 1
                        continue
                    # Header start: after the last top-level ; or } before '{'.
                    h = p
                    brace_depth = 0
                    while h >= 0:
                        ch = pm[h]
                        if ch == "}" and brace_depth == 0:
                            break
                        if ch == "}":
                            brace_depth += 1
                        elif ch == "{":
                            if brace_depth == 0:
                                break
                            brace_depth -= 1
                        elif ch == ";" and brace_depth == 0:
                            break
                        h -= 1
                    start = h + 1
                    while start < i and (src[start].isspace() or src[start] == "/"):
                        # Skip whitespace and comments before the declaration.
                        if src.startswith("//", start):
                            nl = src.find("\n", start)
                            if nl < 0:
                                break
                            start = nl + 1
                        elif src.startswith("/*", start):
                            end = src.find("*/", start + 2)
                            if end < 0:
                                break
                            start = end + 2
                        else:
                            start += 1
                    # If a preprocessor directive sits right before the header,
                    # leave it in place and start after it.
                    while start < i:
                        line_end = src.find("\n", start)
                        if line_end < 0 or line_end >= i:
                            break
                        line = src[start:line_end].lstrip()
                        if line.startswith("#"):
                            start = line_end + 1
                            while start < i and src[start].isspace():
                                start += 1
                        else:
                            break
                    header = src[start:i]
                    raw_params = src[p + 1:j]
                    params = parse_params(raw_params)
                    close = match_pair(pm, i)
                    funcs.append(Func(start, i, close, params, {}))
                    i = close + 1
                    continue
            depth += 1
        elif c == "}":
            depth -= 1
        i += 1
    return funcs


def split_top(text: str, sep: str = ",") -> list[str]:
    masked = mask_source(text)
    parts = []
    start = 0
    depth = 0
    for i, c in enumerate(masked):
        if c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
        elif c == sep and depth == 0:
            parts.append(text[start:i])
            start = i + 1
    parts.append(text[start:])
    return parts


def parse_params(raw: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for part in split_top(raw):
        p = part.strip()
        if not p or p == "void" or p == "...":
            continue
        # Drop array suffix from the declarator for the name search.
        pname = re.sub(r"\[[^\]]*\]\s*$", "", p).strip()
        ids = list(IDENT_RE.finditer(pname))
        if not ids:
            continue
        last = ids[-1]
        name = last.group(0)
        if name in KEYWORDS:
            continue
        typ = pname[:last.start()].strip()
        if typ:
            out[name] = typ
    return out


def parse_locals(body: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in body.splitlines():
        m = DECL_LINE_RE.match(line)
        if not m:
            continue
        base = m.group("base")
        name = m.group("name")
        if base in NON_TYPE_KEYWORDS:
            continue
        if name in KEYWORDS:
            continue
        stars = (m.group("stars") or "").strip()
        typ = base + (" " + stars if stars else "")
        out[name] = typ
    return out


def extract_inner(body: str) -> dict[str, str]:
    """Declarations made inside a statement-expression body."""
    out: dict[str, str] = {}
    masked = mask_source(body)
    for m in INNER_DECL_RE.finditer(masked):
        # Use the source slice to keep the type text intact; masked has the
        # same length and same identifiers outside strings.
        typ = " ".join(m.group("type").split())
        name = m.group("name")
        if name in KEYWORDS:
            continue
        out[name] = typ
    return out


def skip_ws(s: str, i: int, masked: str | None = None) -> int:
    n = len(s)
    while i < n:
        if s[i].isspace():
            i += 1
            continue
        if s.startswith("//", i):
            j = s.find("\n", i)
            i = n if j < 0 else j + 1
            continue
        if s.startswith("/*", i):
            j = s.find("*/", i + 2)
            i = n if j < 0 else j + 2
            continue
        break
    return i


def parse_simple(s: str, masked: str, start: int) -> int:
    """Return the index just after the next top-level ';'."""
    depth = 0
    i = start
    while i < len(masked):
        c = masked[i]
        if c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
        elif c == ";" and depth == 0:
            return i + 1
        i += 1
    raise ValueError("statement expression without final ';' at %d" % start)


def parse_control(masked: str, start: int) -> int:
    """Parse one control statement beginning at start; return its end."""
    m = IDENT_RE.match(masked, start)
    if not m:
        return parse_simple("", masked, start)
    kw = m.group(0)
    i = skip_ws_raw(masked, m.end())
    if kw in ("if", "while", "for", "switch"):
        if i >= len(masked) or masked[i] != "(":
            return parse_simple("", masked, start)
        close = match_pair(masked, i)
        i = skip_ws_raw(masked, close + 1)
        i = parse_one_statement(masked, i)
        if kw == "if":
            j = skip_ws_raw(masked, i)
            m2 = IDENT_RE.match(masked, j)
            if m2 and m2.group(0) == "else":
                j = skip_ws_raw(masked, m2.end())
                i = parse_one_statement(masked, j)
        return i
    if kw == "do":
        i = parse_one_statement(masked, i)
        i = skip_ws_raw(masked, i)
        m2 = IDENT_RE.match(masked, i)
        if not m2 or m2.group(0) != "while":
            raise ValueError("do without while")
        j = skip_ws_raw(masked, m2.end())
        close = match_pair(masked, j)
        j = skip_ws_raw(masked, close + 1)
        if j >= len(masked) or masked[j] != ";":
            raise ValueError("do-while without ';'")
        return j + 1
    return parse_simple("", masked, start)


def skip_ws_raw(s: str, i: int) -> int:
    n = len(s)
    while i < n:
        if s[i].isspace():
            i += 1
            continue
        if s.startswith("//", i):
            j = s.find("\n", i)
            i = n if j < 0 else j + 1
            continue
        if s.startswith("/*", i):
            j = s.find("*/", i + 2)
            i = n if j < 0 else j + 2
            continue
        break
    return i


def parse_one_statement(masked: str, start: int) -> int:
    i = skip_ws_raw(masked, start)
    if i >= len(masked):
        return i
    if masked[i] == "{":
        return match_pair(masked, i) + 1
    if masked[i] == ";":
        return i + 1
    m = IDENT_RE.match(masked, i)
    if m and m.group(0) in ("if", "while", "for", "switch", "do"):
        return parse_control(masked, i)
    return parse_simple("", masked, i)


def split_body(inner: str) -> tuple[list[str], str]:
    masked = mask_source(inner)
    statements: list[str] = []
    i = 0
    n = len(inner)
    final_expr = ""
    while True:
        i = skip_ws_raw(masked, i)
        if i >= n:
            break
        m = IDENT_RE.match(masked, i)
        is_control = bool(m and m.group(0) in ("if", "while", "for", "switch", "do"))
        if is_control:
            end = parse_one_statement(masked, i)
            statements.append(inner[i:end].strip())
            i = end
            continue
        end = parse_simple("", masked, i)
        text = inner[i:end - 1].strip()
        rest = skip_ws_raw(masked, end)
        if rest >= n:
            final_expr = text
            i = end
            break
        statements.append(text + ";")
        i = end
    if not final_expr:
        raise ValueError("no final expression in statement expression: " + inner[:160])
    return statements, final_expr


def free_variables(text: str, decls: dict[str, str], local_names: set[str]) -> list[str]:
    masked = mask_source(text)
    out: list[str] = []
    seen: set[str] = set()
    for m in IDENT_RE.finditer(masked):
        name = m.group(0)
        if name in seen or name in local_names or name not in decls:
            continue
        # Skip member names after '.' or '->'.
        j = m.start() - 1
        while j >= 0 and masked[j].isspace():
            j -= 1
        if j >= 0 and masked[j] == ".":
            continue
        if j >= 1 and masked[j - 1:j + 1] == "->":
            continue
        # Skip function/macro names called with '('.
        k = m.end()
        while k < len(masked) and masked[k].isspace():
            k += 1
        if k < len(masked) and masked[k] == "(":
            # A variable used as a callable is not in the generated code, but
            # a cast/type name is not in decls either. Keep variables only if
            # the name looks like a generated binding and is not a function.
            pass
        seen.add(name)
        out.append(name)
    return out


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print("usage: fix_stmt_expr.py IN.c OUT.c", file=sys.stderr)
        return 2
    src = open(argv[1], "r", encoding="utf-8", errors="surrogateescape").read()
    masked = mask_source(src)
    funcs = find_functions(src, masked)
    # Map each node to its enclosing function by position.
    starts = sorted((f.start, f) for f in funcs)

    def enclosing_func(pos: int) -> Func:
        for st, f in starts:
            if f.body_open < pos < f.body_close:
                return f
        raise ValueError("statement expression outside function at %d" % pos)

    # Find all statement expressions using the masked source.
    nodes: list[Node] = []
    p = 0
    while True:
        k = masked.find("({", p)
        if k < 0:
            break
        # Exclude compound literals: `({` is only a statement expression; a
        # compound literal is `(TYPE){`, never `({`.
        end_paren = match_pair(masked, k)
        if end_paren <= k + 2 or masked[end_paren - 1] != "}":
            raise ValueError("unexpected ({ at %d" % k)
        # The statement expression ends with '})'; end_paren is the ')'.
        node = Node(k, end_paren + 1, k + 2, end_paren - 1)
        nodes.append(node)
        # Keep scanning after '(' so nested statement expressions are found
        # too; the nesting tree below attaches them to this node.
        p = k + 2
    # Build nesting tree.
    nodes.sort(key=lambda nd: nd.start)
    stack: list[Node] = []
    roots: list[Node] = []
    for nd in nodes:
        while stack and nd.start >= stack[-1].end:
            stack.pop()
        if stack:
            nd.parent = stack[-1]
            stack[-1].children.append(nd)
        else:
            roots.append(nd)
        stack.append(nd)

    helpers_by_func: dict[int, list[str]] = {}
    counter = 0
    for nd in nodes:
        nd.func = enclosing_func(nd.start)  # type: ignore[attr-defined]
    needed_funcs = {id(nd.func): nd.func for nd in nodes}
    for f in needed_funcs.values():
        f.locals = parse_locals(src[f.body_open + 1:f.body_close])
    # Classify free variables after children are known, so do the work in a
    # post-order pass below.

    def transform(nd: Node) -> str:
        nonlocal counter
        func: Func = nd.func  # type: ignore[attr-defined]
        inner = src[nd.inner_start:nd.inner_end]
        child_map: dict[tuple[int, int], str] = {}
        for ch in nd.children:
            child_map[(ch.start, ch.end)] = transform(ch)
        # Replace children in inner text (right-to-left).
        if nd.children:
            pieces = []
            pos = nd.inner_start
            for ch in sorted(nd.children, key=lambda c: c.start):
                pieces.append(src[pos:ch.start])
                pieces.append(child_map[(ch.start, ch.end)])
                pos = ch.end
            pieces.append(src[pos:nd.inner_end])
            inner = "".join(pieces)
        local_decls = extract_inner(inner)
        local_names = set(local_decls)
        decls = dict(func.params)
        decls.update(func.locals)
        decls.update(local_decls)  # inner declarations are local, not parameters
        statements, final_expr = split_body(inner)
        # Free variables from statements and final expression. Drop names in
        # local_decls because they belong to the helper body.
        free: list[str] = []
        seen: set[str] = set()
        for t in statements + [final_expr]:
            for name in free_variables(t, decls, local_names):
                if name in local_names:
                    continue
                if name not in seen:
                    seen.add(name)
                    free.append(name)
        for name in free:
            if name not in func.params and name not in func.locals:
                if re.match(r"^[vt]\d+$", name):
                    raise ValueError(
                        f"could not resolve local type for {name} near {nd.start}")
        counter += 1
        hname = f"__bh_se_{counter}"
        params = []
        for name in free:
            typ = decls[name]
            params.append(f"{typ} {name}".strip())
        param_text = ", ".join(params) if params else "void"
        lines = [f"static uint8_t {hname}({param_text}) {{"]
        for st in statements:
            lines.append(f"  {st}")
        lines.append(f"  return ((uint8_t)({final_expr}));")
        lines.append("}")
        helper = "\n".join(lines)
        helpers_by_func.setdefault(func.body_open, []).append(helper)
        call = f"{hname}({', '.join(free)})"
        nd.replacement = call
        return call

    for nd in roots:
        transform(nd)

    # Apply root replacements and helper insertions descending by position.
    events: list[tuple[int, int, str]] = []
    for nd in roots:
        events.append((nd.start, nd.end, nd.replacement))
    # Build helper insertion text per function.
    func_by_open = {f.body_open: f for f in funcs}
    for body_open, helpers in helpers_by_func.items():
        f = func_by_open[body_open]
        events.append((f.start, f.start, "\n".join(helpers) + "\n\n"))
    events.sort(key=lambda e: (e[0], e[1]), reverse=True)
    out = src
    for start, end, text in events:
        out = out[:start] + text + out[end:]
    # The stage 0 compiler in bootstrap/ carries the old POSIX-only spawn in
    # its embedded runtime string until it is rebuilt. Patch that fragment so
    # programs it emits also link on Windows.
    old_spawn = '''int boofhead_os_spawn(boofhead_slice argv, int32_t *status) {
    char **args;
    uint64_t i;
    pid_t pid;
    int wstatus = 0;
    pid_t waited;
    if (argv.len == 0) return EINVAL;
    if (argv.len > (uint64_t)SIZE_MAX / sizeof(char *) - 1) return E2BIG;
    args = (char **)boofhead_alloc((argv.len + 1) * (uint64_t)sizeof(char *), 16);
    for (i = 0; i < argv.len; i++) {
        boofhead_str s;
        memcpy(&s, (const uint8_t *)argv.data + i * sizeof(boofhead_str),
               sizeof(s));
        args[i] = boofhead_cstring(s);
    }
    args[argv.len] = NULL;
    pid = fork();
    if (pid < 0) return errno ? errno : EAGAIN;
    if (pid == 0) {
        execvp(args[0], args);
        _exit(127);
    }
    do {
        waited = waitpid(pid, &wstatus, 0);
    } while (waited < 0 && errno == EINTR);
    if (waited < 0) return errno ? errno : ECHILD;
    if (WIFEXITED(wstatus)) {
        if (status) *status = (int32_t)WEXITSTATUS(wstatus);
    } else if (WIFSIGNALED(wstatus)) {
        if (status) *status = (int32_t)(128 + WTERMSIG(wstatus));
    } else if (status) {
        *status = 1;
    }
    return 0;
}'''
    new_spawn = '''int boofhead_os_spawn(boofhead_slice argv, int32_t *status) {
    char **args;
    uint64_t i;
    if (argv.len == 0) return EINVAL;
    if (argv.len > (uint64_t)SIZE_MAX / sizeof(char *) - 1) return E2BIG;
    args = (char **)boofhead_alloc((argv.len + 1) * (uint64_t)sizeof(char *), 16);
    for (i = 0; i < argv.len; i++) {
        boofhead_str s;
        memcpy(&s, (const uint8_t *)argv.data + i * sizeof(boofhead_str),
               sizeof(s));
        args[i] = boofhead_cstring(s);
    }
    args[argv.len] = NULL;
#ifdef _WIN32
    {
        intptr_t r = _spawnvp(_P_WAIT, args[0], (const char *const *)args);
        if (r < 0) return errno ? errno : EINVAL;
        if (status) *status = (int32_t)r;
        return 0;
    }
#else
    {
        pid_t pid = fork();
        int wstatus = 0;
        pid_t waited;
        if (pid < 0) return errno ? errno : EAGAIN;
        if (pid == 0) {
            execvp(args[0], args);
            _exit(127);
        }
        do {
            waited = waitpid(pid, &wstatus, 0);
        } while (waited < 0 && errno == EINTR);
        if (waited < 0) return errno ? errno : ECHILD;
        if (WIFEXITED(wstatus)) {
            if (status) *status = (int32_t)WEXITSTATUS(wstatus);
        } else if (WIFSIGNALED(wstatus)) {
            if (status) *status = (int32_t)(128 + WTERMSIG(wstatus));
        } else if (status) {
            *status = 1;
        }
        return 0;
    }
#endif
}'''
    if old_spawn in out:
        out = out.replace(old_spawn, new_spawn)
    open(argv[2], "w", encoding="utf-8", errors="surrogateescape", newline="").write(out)
    print(f"rewrote {len(nodes)} statement expressions into helpers -> {argv[2]}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
