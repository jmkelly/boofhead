#!/usr/bin/env python3
"""Check canonical layout and permitted niches against both backends.

The probe pins the SPEC 4.6 order and the two niche encodings. The emitted C
typedefs are inspected for field order, compiled to check size and offsets, and
the probe is run through C and native levels 0, 1, and 2 for identical output.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BOOFHEAD = ROOT / "boofhead"

PROBE = """use io;
use vec;

struct Mixed {
  a: u8,
  b: f64,
  c: u16,
  d: f32
}

struct Nested {
  flag: bool,
  inner: Mixed,
  tail: u8
}

struct Carries {
  ob: Opt[bool],
  os: Opt[str],
  z: u8
}

fn name(o: Opt[str]) -> str {
  match o {
    Some(s) => { ret s; },
    None => { ret "-"; }
  }
  ret "-";
}

fn flag(o: Opt[bool]) -> u8 {
  match o {
    Some(v) => {
      if v {
        ret 1;
      }
      ret 0;
    },
    None => { ret 2; }
  }
  ret 3;
}

fn main() -> i32 {
  let m: Mixed = Mixed { a: 7, b: 1.5, c: 300, d: 2.5 };
  let n: Nested = Nested { flag: true, inner: m, tail: 9 };
  call io.print(m.a, " ", m.b, " ", m.c, " ", m.d, "\\n");
  call io.print(n.flag, " ", n.inner.b, " ", n.tail, "\\n");
  let c: Carries = Carries { ob: Some(true), os: Some("x"), z: 4 };
  call io.print(flag(c.ob), " ", name(c.os), " ", c.z, "\\n");
  call io.print(flag(None), " ", name(None), "\\n");
  let vb: Vec[bool] = vec.with_cap(1);
  call vec.push(mut vb, false);
  match vec.pop(mut vb) { Some(v) => { call io.print("p ", v, "\\n"); }, None => { call io.print("pe\\n"); } }
  match vec.pop(mut vb) { Some(v) => { call io.print("bad ", v, "\\n"); }, None => { call io.print("pn\\n"); } }
  ret 0;
}
"""

EXPECTED = "7 1.5 300 2.5\ntrue 1.5 9\n1 x 4\n2 -\np false\npn\n"


def run(argv, **kw):
    return subprocess.run([str(a) for a in argv], capture_output=True, **kw)


def fail(msg):
    print(f"layout: {msg}", file=sys.stderr)
    sys.exit(1)


def field_order(text: str, name: str) -> list[str]:
    m = re.search(r"typedef struct " + re.escape(name) + r" \{ ([^}]*) \} " + re.escape(name) + r";", text)
    if not m:
        fail(f"missing emitted C struct {name}")
    return re.findall(r"f_([A-Za-z0-9_]+);", m.group(1))


def main() -> int:
    work = Path(tempfile.mkdtemp(prefix="boofhead-layout-"))
    src = work / "probe.bh"
    src.write_text(PROBE)
    env = {**os.environ, "BOOFHEAD_KEEP_C": "1", "CC": "true"}
    emitted = run([BOOFHEAD, "build", src, "-o", work / "unused"], env=env, text=True)
    if emitted.returncode != 0:
        fail(emitted.stderr.strip())
    paths = emitted.stdout.split()
    if len(paths) != 1:
        fail(f"emitter printed {len(paths)} paths")
    cpath = Path(paths[0])
    if not cpath.is_absolute():
        cpath = ROOT / cpath
    text = cpath.read_text()
    checks = []
    if field_order(text, "T_s_Mixed") != ["b", "d", "c", "a"]:
        fail(f"Mixed field order is {field_order(text, 'T_s_Mixed')}")
    if field_order(text, "T_s_Nested") != ["inner", "flag", "tail"]:
        fail(f"Nested field order is {field_order(text, 'T_s_Nested')}")
    if field_order(text, "T_s_Carries") != ["os", "ob", "z"]:
        fail(f"Carries field order is {field_order(text, 'T_s_Carries')}")
    if "typedef uint8_t T_opt_bool;" not in text:
        fail("Opt[bool] is not the one-byte niche typedef")
    if "typedef boofhead_str T_opt_str;" not in text:
        fail("Opt[str] is not the str niche typedef")
    checks.append("field order and niche typedefs")

    decls = []
    for line in text.splitlines():
        if re.match(r"typedef (struct )?T_[A-Za-z0-9_]+", line) or re.match(r"typedef (uint8_t|boofhead_str) T_opt_", line):
            if line not in decls:
                decls.append(line)
    prelude = (
        "#include <stdint.h>\n#include <stddef.h>\n"
        "typedef int8_t i8; typedef uint8_t u8; typedef int16_t i16; typedef uint16_t u16;\n"
        "typedef int32_t i32; typedef uint32_t u32; typedef int64_t i64; typedef uint64_t u64;\n"
        "typedef float f32; typedef double f64;\n"
        "typedef struct { const uint8_t *data; uint64_t len; } boofhead_str;\n"
    )
    body = prelude + "\n".join(decls) + """
#include <stdio.h>
int main(void) {
  printf("%zu %zu %zu %zu %zu %zu %zu %zu %zu %zu %zu\\n",
    sizeof(T_s_Mixed), offsetof(T_s_Mixed, f_b), offsetof(T_s_Mixed, f_d),
    offsetof(T_s_Mixed, f_c), offsetof(T_s_Mixed, f_a),
    sizeof(T_s_Nested), offsetof(T_s_Nested, f_inner), offsetof(T_s_Nested, f_tail),
    sizeof(T_s_Carries), sizeof(T_opt_bool), sizeof(T_opt_str));
  return 0;
}
"""
    check_c = work / "check.c"
    check_c.write_text(body)
    cc = os.environ.get("CC", "cc")
    built = run([cc, "-std=gnu11", "-O2", "-o", work / "check", check_c], text=True)
    if built.returncode != 0:
        fail(f"layout declarations did not compile:\n{built.stderr}")
    ran = run([work / "check"], text=True)
    if ran.returncode != 0:
        fail(f"layout check exited {ran.returncode}")
    got = [int(x) for x in ran.stdout.split()]
    want = [16, 0, 8, 12, 14, 24, 0, 17, 24, 1, 16]
    if got != want:
        fail(f"C layout {got}, want {want}")
    checks.append("C sizes and offsets")

    for label, argv in (
        ("c", [BOOFHEAD, "run", src, "--emit=c"]),
        ("asm0", [BOOFHEAD, "run", src, "--emit=asm", "--opt=0"]),
        ("asm1", [BOOFHEAD, "run", src, "--emit=asm", "--opt=1"]),
        ("asm2", [BOOFHEAD, "run", src, "--emit=asm", "--opt=2"]),
    ):
        done = run(argv, text=True)
        if done.returncode != 0 or done.stdout != EXPECTED:
            fail(f"{label} probe exited {done.returncode}: {done.stdout!r} {done.stderr!r}")
    checks.append("C and native levels 0/1/2 agree")
    print("layout: " + "; ".join(checks))
    return 0


if __name__ == "__main__":
    sys.exit(main())
