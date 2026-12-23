#!/bin/sh
# Install Boofhead. By default it builds stage 0 (bootstrap/boofhead-c.c) with
# the system C compiler and installs one binary named boofhead. With --binary it
# downloads the matching release archive instead. No runtime library, headers,
# or source are installed.
#
# What ships: the built binary. The ./boofhead launcher is repo-only because it
# rebuilds that binary from bootstrap/ when it is missing or stale, so it
# cannot be installed on its own.
set -eu

prefix="$HOME/.local"
bootstrap_url="https://raw.githubusercontent.com/jmkelly/boofhead/HEAD/bootstrap/boofhead-c.c"
default_release_url="https://github.com/jmkelly/boofhead/releases"
release_url="$default_release_url"
latest_api="https://api.github.com/repos/jmkelly/boofhead/releases/latest"
use_binary=""
version=""

usage() {
    cat <<EOF
usage: sh tools/install.sh [--prefix DIR] [--binary] [--version VERSION] [--help]

Build stage 0 and install one binary named boofhead into DIR/bin.
Default prefix: \$HOME/.local

  --binary           download a published release archive instead of building
  --version VERSION  pin the release to install (default: the latest release)

The C compiler is \$CC or cc. A C compiler stays necessary afterwards:
a cache miss invokes it. The installed binary reads BOOFHEAD_WORKERS instead
of the launcher's --workers=N flag.

Inside a checkout the local bootstrap/boofhead-c.c is built. Elsewhere the
same file is downloaded from GitHub with curl or wget. Set
BOOFHEAD_BOOTSTRAP_URL to a URL or a local file path to override the download.

--binary downloads from BOOFHEAD_RELEASE_URL, by default
$default_release_url, and falls back to the
source build when no archive is published for this platform.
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
        --binary)
            use_binary=1
            shift
            ;;
        --version)
            [ $# -ge 2 ] || { echo "install: --version requires an argument" >&2; exit 2; }
            version="$2"
            shift 2
            ;;
        --version=*)
            version="${1#--version=}"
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
if [ -n "$version" ] && [ -z "$use_binary" ]; then
    echo "install: --version requires --binary" >&2
    exit 2
fi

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

# fetch SRC DEST copies a local file or downloads a URL, so an overridden
# BOOFHEAD_RELEASE_URL or BOOFHEAD_BOOTSTRAP_URL can be a directory on disk.
fetch() {
    case "$1" in
        *://*)
            if command -v curl >/dev/null 2>&1; then
                curl -fsSL "$1" -o "$2"
            elif command -v wget >/dev/null 2>&1; then
                wget -qO "$2" "$1"
            else
                echo "install: curl or wget is needed to download $1" >&2
                return 1
            fi
            ;;
        *)
            [ -f "$1" ] || { echo "install: no such file: $1" >&2; return 1; }
            cp "$1" "$2"
            ;;
    esac
}

sha256_of() {
    if command -v sha256sum >/dev/null 2>&1; then
        sha256sum "$1" | awk '{print $1}'
    elif command -v shasum >/dev/null 2>&1; then
        shasum -a 256 "$1" | awk '{print $1}'
    elif command -v openssl >/dev/null 2>&1; then
        openssl dgst -sha256 "$1" | awk '{print $NF}'
    else
        return 1
    fi
}

# detect_target names the release asset for this host. Only the rows the
# release workflow publishes are named; anything else falls back to source.
detect_target() {
    os=$(uname -s)
    arch=$(uname -m)
    case "$os" in
        Linux)
            case "$arch" in
                x86_64|amd64) echo x86_64-linux ;;
                aarch64|arm64) echo aarch64-linux ;;
                *) return 1 ;;
            esac
            ;;
        Darwin)
            case "$arch" in
                arm64) echo arm64-darwin ;;
                *) return 1 ;;
            esac
            ;;
        *) return 1 ;;
    esac
}

if [ -n "$use_binary" ]; then
    if target=$(detect_target); then
        workdir=$(mktemp -d)
        release_url="${BOOFHEAD_RELEASE_URL:-$release_url}"
        while [ "${release_url%/}" != "$release_url" ]; do
            release_url="${release_url%/}"
        done

        if [ -n "$version" ]; then
            tag="v${version#v}"
        else
            latest_file="$workdir/latest"
            if [ "$release_url" = "$default_release_url" ]; then
                latest_src="$latest_api"
            else
                latest_src="$release_url/latest"
            fi
            if ! fetch "$latest_src" "$latest_file"; then
                echo "install: cannot resolve the latest release; pass --version=<v>" >&2
                exit 1
            fi
            tag=$(tr -d ' \t\r\n' < "$latest_file" |
                sed -n 's/.*"tag_name"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p')
            if [ -z "$tag" ]; then
                # An overridden release root may hold a bare tag, not JSON.
                bare=$(tr -d ' \t\r\n' < "$latest_file")
                case "$bare" in
                    v[0-9]*)
                        case "$bare" in
                            *[!0-9A-Za-z._-]*) ;;
                            *) tag="$bare" ;;
                        esac
                        ;;
                esac
            fi
            case "$tag" in
                v[0-9]*) ;;
                *)
                    echo "install: cannot read the latest release tag; pass --version=<v>" >&2
                    exit 1
                    ;;
            esac
        fi
        version="${tag#v}"
        archive="boofhead-$version-$target.tar.gz"
        asset_url="$release_url/download/$tag/$archive"
        archive_file="$workdir/$archive"
        sum_file="$archive_file.sha256"

        if ! fetch "$asset_url" "$archive_file"; then
            echo "install: no $target archive at $asset_url" >&2
            echo "install: omit --binary to build from source" >&2
            exit 1
        fi

        if fetch "$asset_url.sha256" "$sum_file" 2>/dev/null; then
            expected=$(awk '{print $1}' "$sum_file" | head -n 1)
            actual=$(sha256_of "$archive_file") || {
                echo "install: no sha256 tool (sha256sum, shasum, or openssl) to verify $archive" >&2
                exit 1
            }
            if [ "$expected" != "$actual" ]; then
                echo "install: checksum mismatch for $archive" >&2
                echo "install: expected $expected, got $actual" >&2
                exit 1
            fi
        else
            echo "install: no checksum published for $archive; skipping verification" >&2
        fi

        mkdir -p "$workdir/tree"
        tar -xzf "$archive_file" -C "$workdir/tree"
        bin="$workdir/tree/boofhead"
        if [ ! -f "$bin" ]; then
            bin=$(find "$workdir/tree" -type f -name boofhead | head -n 1)
        fi
        if [ -z "$bin" ] || [ ! -f "$bin" ]; then
            echo "install: $archive does not contain a boofhead binary" >&2
            exit 1
        fi
        chmod 755 "$bin"
        got=$("$bin" --version 2>&1) || {
            echo "install: downloaded binary does not run: $got" >&2
            exit 1
        }
        case "$got" in
            *"$version"*) ;;
            *)
                echo "install: downloaded binary reports '$got', expected version $version" >&2
                exit 1
                ;;
        esac

        mkdir -p "$prefix/bin"
        cp "$bin" "$prefix/bin/boofhead"
        chmod 755 "$prefix/bin/boofhead"
        installed="$prefix/bin/boofhead"
        "$installed" --version >/dev/null || { echo "install: installed binary does not run" >&2; exit 1; }
        echo "installed: $installed"
        exit 0
    else
        echo "install: no prebuilt binary for $(uname -s) $(uname -m); building from source" >&2
    fi
fi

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
