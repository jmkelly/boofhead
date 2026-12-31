"""The example programs and the stdout and exit status each one records.

`tools/g5.py` and `tools/strict.py` both build and run them, so the table lives here
and neither tool owns a copy. `examples/` holds one program per feature; SPEC.md and
README.md describe what each one shows.
"""

EXAMPLES = {
    "hello.bh": ("hello, boofhead\n", 0),
    "sum.bh": ("total = 42\n", 0),
    "shapes.bh": ("1 2 27 0\n", 0),
    "tree.bh": ("total = 12\n", 0),
    "scan.bh": ("small total\n", 0),
    "owned.bh": ("1 0\n", 0),
    "arena.bh": ("acc = 2095104\n", 0),
    "parse.bh": ("num 12\nword ab\nnum 7\n", 0),
    "float.bh": (
        "total 7.75 mean 4.375\n"
        "sqrt 2.7838821814150108 floor 4\n"
        "ceil 5 abs 4.375\n"
        "int 4 f32 4.375\n"
        "nan nan inf inf\n",
        0,
    ),
    "di_clock.bh": ("", 0),
    "di_app.bh": ("report tenant=demo items=5 ready=yes\n", 0),
}
