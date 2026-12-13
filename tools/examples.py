"""The nine example programs and the stdout and exit status each one records.

`tools/g5.py` and `tools/strict.py` both build and run them, so the table lives here
and neither tool owns a copy. `examples/` holds one program per feature; SPEC.md and
README.md describe what each one shows.
"""

EXAMPLES = {
    "hello.crn": ("hello, cairn\n", 0),
    "sum.crn": ("total = 42\n", 0),
    "shapes.crn": ("1 2 27 0\n", 0),
    "tree.crn": ("total = 12\n", 0),
    "scan.crn": ("small total\n", 0),
    "owned.crn": ("1 0\n", 0),
    "arena.crn": ("acc = 2095104\n", 0),
    "parse.crn": ("num 12\nword ab\nnum 7\n", 0),
    "float.crn": (
        "total 7.75 mean 4.375\n"
        "sqrt 2.7838821814150108 floor 4\n"
        "ceil 5 abs 4.375\n"
        "int 4 f32 4.375\n"
        "nan nan inf inf\n",
        0,
    ),
}
