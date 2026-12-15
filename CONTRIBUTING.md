# Contributing to Boofhead

Boofhead is experimental research software. Contributions are welcome under
the MIT License in `LICENSE`.

## Prerequisites

Linux with a C compiler (`cc`), Python 3, and git. The `boofhead` launcher
builds the committed stage 0 compiler on first use, which can take a minute.
Node 20 or newer is needed only to rebuild the brand assets in `brand/`.

## Build and check

```
./boofhead run examples/hello.bh
python3 tools/corpus.py
python3 tools/speclint.py && python3 tools/priming.py
python3 docs/check_guide.py && python3 eval/check_manual.py
python3 tools/bootstrap.py --check
```

Run the relevant gate from `HANDOFF.md` before opening a pull request. The
conformance corpus is the contract: a language change needs corpus cases,
and a change to the compiler's own emitted C needs `tools/bootstrap.py` run
to regenerate `bootstrap/boofhead-c.c`.

## Documents

`SPEC.md` is normative. `tools/priming.py` holds a line budget for every
document and fails on duplicated prose. Register a new document there, and
run `python3 tools/priming.py` after editing any document.

## Pull requests

Open an issue first for anything larger than a fix. Keep changes small, and
say which checks you ran.
