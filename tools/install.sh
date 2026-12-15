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

usage() {
    cat <<EOF
usage: sh tools/install.sh [--prefix DIR] [--help]

Build stage 0 and install one binary named boofhead into DIR/bin.
Default prefix: \$HOME/.local
The C compiler is \$CC or cc. A C compiler stays necessary afterwards:
every boofhead build invokes it. The installed binary reads
BOOFHEAD_WORKERS instead of the launcher's --workers=N flag.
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
trap 'rm -f "$tmp"' EXIT HUP INT TERM

cc_path="${CC:-cc}"
# shellcheck disable=SC2086  # CC may carry flags, as it does for boofhead build
$cc_path -std=gnu11 -O2 -fno-strict-aliasing -pthread -o "$tmp" "$src" -lm

mkdir -p "$prefix/bin"
cp "$tmp" "$prefix/bin/boofhead"
chmod 755 "$prefix/bin/boofhead"

installed="$prefix/bin/boofhead"
"$installed" --version >/dev/null || { echo "install: installed binary does not run" >&2; exit 1; }
echo "installed: $installed"
