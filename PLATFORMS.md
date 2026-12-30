# Boofhead host platforms

`.github/workflows/ci.yml` is the build contract. It builds and runs stage 0 on Linux
x86-64, Linux arm64, macOS, and Windows x86-64. `TARGETS.md` owns the `--target` flag
for Linux ELF cross artifacts. This file owns the host setup.

| Host | C toolchain | Release path | CI runner |
| --- | --- | --- | --- |
| Linux x86-64 | `cc`, GCC or Clang | C, plus the native x86-64 dev backend | `ubuntu-latest` |
| Linux arm64 | `cc`, GCC or Clang | C | `ubuntu-24.04-arm` |
| macOS | `cc`, Clang | C | `macos-latest` |
| Windows x86-64 | MSVC through `win32/cc_win.exe` | C | `windows-latest` |

The C emitter is the release path on every host. The native backend writes x86-64
System V assembly for the Linux development loop; `--emit=asm` and `--emit=native` are
Linux x86-64 only and not part of CI. The MSVC shim rejects assembly input. The native
gates in `HANDOFF.md` exercise it.

## Linux and macOS

Install a C compiler on `PATH`, Python 3.10 or newer (CI uses 3.12), and git. A
package manager covers the common Linux distributions. On macOS the command line
tools provide Clang and git, and Python 3.10 or newer comes from Homebrew or
python.org:

```
sudo apt install build-essential python3 git          # Debian, Ubuntu
sudo dnf install gcc python3 git                      # Fedora
sudo pacman -S --needed gcc python git                # Arch
sudo apk add build-base python3 git                   # Alpine
xcode-select --install                                # macOS Clang and git
brew install python                                   # macOS Python 3.10+
```

Node 20 or newer is needed only for `brand/`, whose build also expects a POSIX shell
for `scripts/fetch-fonts.sh`. The first `./boofhead` run builds stage 0 into
`build/boofhead-c` and can take a minute. Later runs reuse it.

```
./boofhead run examples/hello.bh
```

Install the compiler with `sh tools/install.sh --prefix="$HOME/.local"` and add
`$HOME/.local/bin` to `PATH`. Add `--binary` to download a published release archive
instead of building stage 0 (`--version=<v>` pins one, `BOOFHEAD_RELEASE_URL` overrides
the download base); the published `.sha256` file is mandatory, and an unavailable
archive exits rather than falling back. It still needs `cc` on a cache miss, so keep the
C compiler and set `CC` if the default is not the one you want. Workers come from
`BOOFHEAD_WORKERS`, not `--workers=N`.

The Python scripts are invoked as `python3` here. On Windows, invoke them as
`python`.

## Windows

Native Windows needs Windows 10 or 11 x64, Visual Studio 2022 Build Tools with the
"Desktop development with C++" workload, or Visual Studio with that workload, Python
3.10 or newer, and git. Use the Python installer option that puts `python` on `PATH`,
because `cc_win` calls it. Open a Developer PowerShell for Visual Studio 2022 so `cl`,
`INCLUDE`, and `LIB` are set. A normal `cmd` shell also works after `vcvars64.bat` has
run. In `cmd`, set the same variables with `set CC=%CD%\win32\cc_win.exe` and
`set PATH=%CD%\build;%PATH%`.

`.gitattributes` disables line-ending conversion because the bootstrap and corpus
fixtures are compared byte for byte, so no global git setting is needed. A clone made
before that file existed needs a fresh clone, or, with no uncommitted work,
`git rm --cached -r . && git reset --hard` in its root.

`win32/cc_win.exe` translates the driver's GNU-style `cc` flags, calls `cl.exe`, and
force-includes `win32/win32_compat.h`. Keep it beside `win32_compat.h`, `include\`,
and `fix_stmt_expr.py`. The shim reads `BOOFHEAD_VCVARS`; its fallback is
`C:\BuildTools\VC\Auxiliary\Build\vcvars64.bat`. With a non-default Visual Studio
path, set `BOOFHEAD_VCVARS` to your `vcvars64.bat` before building.

Build the shim and the `true` helper. The bootstrap check sets `CC=true`, so a real
`true.exe` is needed on `PATH` for that check.

```
New-Item -ItemType Directory -Force build | Out-Null
cl /nologo /O2 win32\cc_win.c /Fe:win32\cc_win.exe
cl /nologo /O2 win32\true.c /Fe:build\true.exe
```

Build stage 0 through the shim, then run the first program and build the self-hosted
compiler. Set `CC` and `PATH` in each new shell, or set them in the user environment:

```
win32\cc_win.exe -std=gnu11 -O2 -fno-strict-aliasing -pthread -o build\boofhead-c.exe bootstrap\boofhead-c.c -lm

$env:CC = "$PWD\win32\cc_win.exe"
$env:PATH = "$PWD\build;$env:PATH"
build\boofhead-c.exe run examples\hello.bh
build\boofhead-c.exe build selfhost\main.bh -o build\boofhead-selfhost.exe
```

The native backend is unsupported on MSVC. Use the default C path and pass no `--opt`.
The POSIX `boofhead` launcher and `tools/install.sh` do not run in `cmd` or PowerShell.

To install natively, copy `build\boofhead-c.exe` as `boofhead.exe`. Copy
`win32\cc_win.exe`, `win32\win32_compat.h`, `win32\include\`, and
`win32\fix_stmt_expr.py` beside it. Put that directory on `PATH`, set `CC` to the copied
`cc_win.exe`, and set `BOOFHEAD_VCVARS` in the user environment so later shells find
the MSVC toolchain. The installed compiler still needs that toolchain on a cache miss.

## Other architectures

An arm64 Linux host is a CI row: use its own `cc`, and no flag is needed. A riscv64
Linux host is not a CI row: it uses the same C path, and `TARGETS.md` records the
cross artifact check under qemu. To cross-build a Linux ELF artifact from x86-64,
pair the matching cross compiler with the table row:

```
boofhead build hello.bh --cc aarch64-linux-gnu-gcc --target=aarch64-linux -o hello-aarch64
boofhead build hello.bh --cc riscv64-linux-gnu-gcc --target=riscv64-linux -o hello-riscv64
```

`run` and `test` take no target, because a foreign artifact cannot run on the build
host. `TARGETS.md` holds the three rows, the ELF check, and the X gates. Windows and
macOS are host rows in this file, not `--target` rows, because the artifact check
reads Linux ELF headers. 32-bit hosts and 32-bit targets are not supported.

## Checks

`CONTRIBUTING.md` holds the POSIX check block. Linux runs all of it; macOS omits the
strict line, which is a Linux gate. The Windows job only runs the version/hello smoke
test plus the bootstrap check and corpus, with `CC` and `PATH` from the stage 0 block:

```
python tools/bootstrap.py --check --compiler build\boofhead-c.exe
python tools/corpus.py --boofhead build\boofhead-c.exe -j 4
```

The snippet checkers need the POSIX launcher; the strict build, benchmark harness, and
gate scripts are Linux tools. The document linters are plain Python and need no launcher.
