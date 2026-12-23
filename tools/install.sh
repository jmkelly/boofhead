#!/bin/sh
# Install Boofhead. Builds stage 0 (bootstrap/boofhead-c.c) with the system C
# compiler and installs one binary named boofhead. No runtime library, headers,
# or source are installed.
#
# What ships: the built binary. The ./boofhead launcher is repo-only because it
# rebuilds that binary from bootstrap/ when it is missing or stale, so it
# cannot be installed on its own.
set -eu

prefix="$HOME/.local"
bootstrap_url="https://raw.githubusercontent.com/jmkelly/boofhead/HEAD/bootstrap/boofhead-c.c"

usage() {
    cat <<EOF
usage: sh tools/install.sh [--prefix DIR] [--help]

Build stage 0 and install one binary named boofhead into DIR/bin.
Default prefix: \$HOME/.local
The C compiler is \$CC or cc. A C compiler stays necessary afterwards:
a cache miss invokes it. The installed binary reads BOOFHEAD_WORKERS instead
of the launcher's --workers=N flag.

Inside a checkout the local bootstrap/boofhead-c.c is built. Elsewhere the
same file is downloaded from GitHub with curl or wget. Set
BOOFHEAD_BOOTSTRAP_URL to a URL or a local file path to override the download.
EOF
}

while [ $# -gt 0 ]; do
    case "$1" in
        --help|-h)
            usage
            exit 0
            ;;
        --prefix)
            [ $# -ge 2 ] || { echo "install: --prefix requires an argument" >&2; exit 2; }
            prefix="$2"
            shift 2
            ;;
        --prefix=*)
            prefix="${1#--prefix=}"
            shift
            ;;
        *)
            echo "install: unknown option: $1" >&2
            usage >&2
            exit 2
            ;;
    esac
done

[ -n "$prefix" ] || { echo "install: --prefix requires a directory" >&2; exit 2; }

case "$prefix" in
    ~) prefix="$HOME" ;;
    ~/*) prefix="$HOME/${prefix#~/}" ;;
esac

root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
src="$root/bootstrap/boofhead-c.c"
tmp=$(mktemp)
workdir=""
cleanup() {
    rm -f "$tmp"
    if [ -n "$workdir" ]; then
        rm -rf "$workdir"
    fi
}
trap cleanup EXIT HUP INT TERM

if [ ! -f "$src" ]; then
    bootstrap_src="${BOOFHEAD_BOOTSTRAP_URL:-$bootstrap_url}"
    case "$bootstrap_src" in
        *://*)
            workdir=$(mktemp -d)
            src="$workdir/boofhead-c.c"
            if command -v curl >/dev/null 2>&1; then
                curl -fsSL "$bootstrap_src" -o "$src"
            elif command -v wget >/dev/null 2>&1; then
                wget -qO- "$bootstrap_src" > "$src"
            else
                echo "install: curl or wget is needed to download $bootstrap_src" >&2
                exit 1
            fi
            ;;
        *)
            [ -f "$bootstrap_src" ] || { echo "install: no such file: $bootstrap_src" >&2; exit 1; }
            src="$bootstrap_src"
            ;;
    esac
fi

cc_path="${CC:-cc}"
# shellcheck disable=SC2086  # CC may carry flags, as it does for boofhead build
$cc_path -std=gnu11 -O2 -fno-strict-aliasing -pthread -o "$tmp" "$src" -lm

mkdir -p "$prefix/bin"
cp "$tmp" "$prefix/bin/boofhead"
chmod 755 "$prefix/bin/boofhead"

installed="$prefix/bin/boofhead"
"$installed" --version >/dev/null || { echo "install: installed binary does not run" >&2; exit 1; }
echo "installed: $installed"
