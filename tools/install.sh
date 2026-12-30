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
# The standalone bootstrap download is pinned to an immutable commit and
# verified against this digest. Update both together when the committed
# bootstrap/boofhead-c.c changes.
bootstrap_commit="4f475013729fed45a580aa9f5abafe7d54d5a73b"
bootstrap_url="https://raw.githubusercontent.com/jmkelly/boofhead/$bootstrap_commit/bootstrap/boofhead-c.c"
bootstrap_sha256="d1170556711dff630f24ce3a6f4fbbccb94d33ce4d6f83b39cb175cc73814c03"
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
same file is downloaded from a pinned GitHub commit with curl or wget and
verified against its SHA-256. Set BOOFHEAD_BOOTSTRAP_URL to a URL or a local
file path to override the download; a URL override also needs
BOOFHEAD_BOOTSTRAP_SHA256, and setting that variable verifies a local override
too.

--binary downloads from BOOFHEAD_RELEASE_URL, by default
$default_release_url, and requires the matching .sha256 checksum. Hosts with no
published binary build from source; if an archive download fails, run without
--binary to build from source instead.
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

valid_sha256() {
    case "$1" in
        *[!0-9a-fA-F]*|"") return 1 ;;
    esac
    printf '%s\n' "$1" | grep -Eq '^[0-9a-fA-F]{64}$'
}

verify_sha256() {
    verify_file=$1
    verify_expected=$(printf '%s' "$2" | tr 'A-F' 'a-f')
    verify_label=$3
    if ! valid_sha256 "$verify_expected"; then
        echo "install: invalid sha256 for $verify_label: $2" >&2
        return 1
    fi
    verify_actual=$(sha256_of "$verify_file") || {
        echo "install: no sha256 tool (sha256sum, shasum, or openssl) to verify $verify_label" >&2
        return 1
    }
    if [ "$verify_expected" != "$verify_actual" ]; then
        echo "install: checksum mismatch for $verify_label" >&2
        echo "install: expected $verify_expected, got $verify_actual" >&2
        return 1
    fi
}

# valid_version accepts strict semver (MAJOR.MINOR.PATCH with optional
# -prerelease and +build parts) and nothing that could be a path component.
valid_version() {
    case "$1" in
        ""|*[!0-9A-Za-z.+-]*|*..*) return 1 ;;
    esac
    printf '%s\n' "$1" |
        grep -Eq '^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(-[0-9A-Za-z-]+(\.[0-9A-Za-z-]+)*)?(\+[0-9A-Za-z-]+(\.[0-9A-Za-z-]+)*)?$'
}

valid_tag() {
    case "$1" in
        v*) valid_version "${1#v}" ;;
        *) return 1 ;;
    esac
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

if [ -n "$version" ]; then
    requested_version=$version
    version="${version#v}"
    if ! valid_version "$version"; then
        echo "install: invalid version: $requested_version" >&2
        exit 2
    fi
fi

if [ -n "$use_binary" ]; then
    if target=$(detect_target); then
        workdir=$(mktemp -d)
        release_url="${BOOFHEAD_RELEASE_URL:-$release_url}"
        while [ "${release_url%/}" != "$release_url" ]; do
            release_url="${release_url%/}"
        done

        if [ -n "$version" ]; then
            tag="v$version"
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
            if ! valid_tag "$tag"; then
                echo "install: invalid latest release tag; pass --version=<v>" >&2
                exit 1
            fi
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

        if ! fetch "$asset_url.sha256" "$sum_file" 2>/dev/null; then
            echo "install: no checksum published for $archive" >&2
            echo "install: refusing to install an unverified archive" >&2
            exit 1
        fi
        expected=$(awk '{print $1}' "$sum_file" | head -n 1)
        if ! verify_sha256 "$archive_file" "$expected" "$archive"; then
            exit 1
        fi

        entries_file="$workdir/entries"
        verbose_file="$workdir/verbose"
        if ! tar -tzf "$archive_file" > "$entries_file"; then
            echo "install: cannot read $archive" >&2
            exit 1
        fi
        if ! awk '
            /^\// { bad = 1 }
            {
                n = split($0, part, "/")
                for (i = 1; i <= n; i++)
                    if (part[i] == "..") bad = 1
            }
            END { exit bad }
        ' "$entries_file"; then
            echo "install: $archive contains an unsafe path" >&2
            exit 1
        fi
        if ! tar -tvzf "$archive_file" > "$verbose_file"; then
            echo "install: cannot read $archive" >&2
            exit 1
        fi
        if ! awk '
            substr($0, 1, 1) != "-" && substr($0, 1, 1) != "d" { bad = 1 }
            END { exit bad }
        ' "$verbose_file"; then
            echo "install: $archive contains a non-regular entry" >&2
            exit 1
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
        expected_version="boofhead $version"
        if [ "$got" != "$expected_version" ]; then
            echo "install: downloaded binary reports '$got', expected '$expected_version'" >&2
            exit 1
        fi

        mkdir -p "$prefix/bin"
        cp "$bin" "$prefix/bin/boofhead"
        chmod 755 "$prefix/bin/boofhead"
        installed="$prefix/bin/boofhead"
        got=$("$installed" --version 2>&1) || {
            echo "install: installed binary does not run: $got" >&2
            exit 1
        }
        if [ "$got" != "$expected_version" ]; then
            echo "install: installed binary reports '$got', expected '$expected_version'" >&2
            exit 1
        fi
        echo "installed: $installed"
        exit 0
    else
        echo "install: no prebuilt binary for $(uname -s) $(uname -m); building from source" >&2
    fi
fi

if [ ! -f "$src" ]; then
    bootstrap_override="${BOOFHEAD_BOOTSTRAP_URL:-}"
    bootstrap_src="${bootstrap_override:-$bootstrap_url}"
    if [ -n "${BOOFHEAD_BOOTSTRAP_SHA256:-}" ]; then
        bootstrap_sum="$BOOFHEAD_BOOTSTRAP_SHA256"
    elif [ -z "$bootstrap_override" ]; then
        bootstrap_sum="$bootstrap_sha256"
    else
        bootstrap_sum=""
    fi
    case "$bootstrap_src" in
        *://*)
            if [ -z "$bootstrap_sum" ]; then
                echo "install: BOOFHEAD_BOOTSTRAP_URL needs BOOFHEAD_BOOTSTRAP_SHA256" >&2
                exit 1
            fi
            workdir=$(mktemp -d)
            src="$workdir/boofhead-c.c"
            fetch "$bootstrap_src" "$src" || exit 1
            ;;
        *)
            [ -f "$bootstrap_src" ] || { echo "install: no such file: $bootstrap_src" >&2; exit 1; }
            src="$bootstrap_src"
            ;;
    esac
    if [ -n "$bootstrap_sum" ]; then
        verify_sha256 "$src" "$bootstrap_sum" "bootstrap/boofhead-c.c" || exit 1
    fi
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
