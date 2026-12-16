# Contributing to Boofhead

Boofhead is experimental research software. Contributions are welcome under
the MIT License in `LICENSE`.

## Prerequisites

Host setup follows the CI matrix in `.github/workflows/ci.yml`; `PLATFORMS.md`
has the commands for Linux, macOS, Windows, and cross builds, including Windows MSVC.
Python 3.10 or newer and git run the check scripts. Node 20 or newer is needed
only to rebuild the brand assets in `brand/`.

## Build and check

CI is the definition of a green tree. The block below is the POSIX path; Windows
uses `python` and the bootstrap and corpus commands in `PLATFORMS.md`.

```
./boofhead run examples/hello.bh
python3 tools/corpus.py
python3 tools/speclint.py && python3 tools/priming.py
python3 docs/check_guide.py && python3 eval/check_manual.py
python3 tools/bootstrap.py --check
python3 tools/strict.py --cc cc                            # Linux gate
```

On Windows, CI runs the version/hello test, bootstrap check, and corpus, but not the
document, snippet, or strict checks. Run the relevant gate from `HANDOFF.md` before opening
a pull request. The conformance corpus is the contract: a language change needs
corpus cases, and a change to the compiler's own emitted C needs `tools/bootstrap.py`
run to regenerate `bootstrap/boofhead-c.c`.

## Documents

`SPEC.md` is normative. `tools/priming.py` holds a line budget for every
document and fails on duplicated prose. Register a new document there, and
run `python3 tools/priming.py` (or `python` on Windows) after editing any document.

## Pull requests

Open an issue first for anything larger than a fix. Keep changes small, and
say which checks you ran.
