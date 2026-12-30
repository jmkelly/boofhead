#!/usr/bin/env python3
"""Local regression tests for tools/install.sh.

Fixtures live in temporary directories, so no network access or compiler is
needed. The tests cover checksum enforcement, strict version and tag
validation, archive path-traversal rejection, exact version matching, and the
standalone bootstrap checksum path.
"""

import hashlib
import io
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INSTALL = ROOT / "tools" / "install.sh"


def detect_target():
    system = platform.system()
    machine = platform.machine()
    if system == "Linux":
        if machine in ("x86_64", "amd64"):
            return "x86_64-linux"
        if machine in ("aarch64", "arm64"):
            return "aarch64-linux"
    if system == "Darwin" and machine == "arm64":
        return "arm64-darwin"
    return None


def file_entry(name, text, mode=0o755):
    return ("file", name, text, mode)


def symlink_entry(name, target):
    return ("symlink", name, target, 0o777)


def write_archive(path, entries):
    with tarfile.open(path, "w:gz") as tar:
        for kind, name, payload, mode in entries:
            info = tarfile.TarInfo(name)
            info.mtime = 0
            info.mode = mode
            if kind == "file":
                data = payload.encode("utf-8")
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
            elif kind == "symlink":
                info.type = tarfile.SYMTYPE
                info.linkname = payload
                tar.addfile(info)
            else:
                raise ValueError(kind)


def binary_text(reported):
    return "#!/bin/sh\nprintf '%s\\n' '" + reported + "'\n"


def make_release(root, version, entries, checksum="valid", tag=None, latest=None):
    target = detect_target()
    if target is None:
        raise RuntimeError("no release target fixture for this host")
    tag = tag or ("v" + version)
    release_url = root / "releases"
    asset_dir = release_url / "download" / tag
    asset_dir.mkdir(parents=True)
    archive = f"boofhead-{version}-{target}.tar.gz"
    archive_path = asset_dir / archive
    write_archive(archive_path, entries)
    if checksum == "valid":
        digest = hashlib.sha256(archive_path.read_bytes()).hexdigest()
        (asset_dir / (archive + ".sha256")).write_text(
            f"{digest}  {archive}\n", encoding="utf-8"
        )
    elif checksum == "mismatch":
        (asset_dir / (archive + ".sha256")).write_text(
            f"{'0' * 64}  {archive}\n", encoding="utf-8"
        )
    elif checksum != "missing":
        raise ValueError(checksum)
    if latest is not None:
        (release_url / "latest").write_text(latest, encoding="utf-8")
    return release_url


def run_install(script, args, env=None, cwd=None):
    e = {k: v for k, v in os.environ.items() if not k.startswith("BOOFHEAD_")}
    e.update(env or {})
    return subprocess.run(
        ["sh", str(script), *args],
        cwd=str(cwd or ROOT),
        env=e,
        capture_output=True,
        text=True,
    )


def expect(condition, message):
    if not condition:
        raise AssertionError(message)


def test_syntax():
    result = subprocess.run(["sh", "-n", str(INSTALL)], capture_output=True, text=True)
    expect(result.returncode == 0, f"sh -n failed: {result.stderr}")


def test_bootstrap_pin_is_immutable():
    text = INSTALL.read_text(encoding="utf-8")
    expect("/HEAD/" not in text, "installer still uses a mutable HEAD URL")
    commit = re.search(r'^bootstrap_commit="([0-9a-f]{40})"$', text, re.M)
    digest = re.search(r'^bootstrap_sha256="([0-9a-f]{64})"$', text, re.M)
    expect(commit is not None, "bootstrap_commit is not a full commit SHA")
    expect(digest is not None, "bootstrap_sha256 is not a full SHA-256")
    url_line = text.split("bootstrap_url=", 1)[1].splitlines()[0]
    expect("$bootstrap_commit" in url_line, "bootstrap_url does not use bootstrap_commit")


def test_binary_success():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        release = make_release(
            root,
            "1.2.3",
            [file_entry("boofhead", binary_text("boofhead 1.2.3"))],
        )
        prefix = root / "prefix"
        result = run_install(
            INSTALL,
            ["--binary", "--version", "v1.2.3", "--prefix", str(prefix)],
            {"BOOFHEAD_RELEASE_URL": str(release)},
        )
        expect(result.returncode == 0, result.stderr)
        installed = prefix / "bin" / "boofhead"
        expect(installed.exists(), "binary was not installed")
        version = subprocess.run(
            [str(installed), "--version"], capture_output=True, text=True, check=True
        ).stdout.strip()
        expect(version == "boofhead 1.2.3", f"unexpected installed version: {version}")


def test_missing_checksum_fails():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        release = make_release(
            root,
            "1.2.3",
            [file_entry("boofhead", binary_text("boofhead 1.2.3"))],
            checksum="missing",
        )
        prefix = root / "prefix"
        result = run_install(
            INSTALL,
            ["--binary", "--version=1.2.3", "--prefix", str(prefix)],
            {"BOOFHEAD_RELEASE_URL": str(release)},
        )
        expect(result.returncode != 0, "missing checksum was accepted")
        expect("no checksum published" in result.stderr, result.stderr)
        expect(not (prefix / "bin" / "boofhead").exists(), "unverified binary installed")


def test_bad_checksum_fails():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        release = make_release(
            root,
            "1.2.3",
            [file_entry("boofhead", binary_text("boofhead 1.2.3"))],
            checksum="mismatch",
        )
        prefix = root / "prefix"
        result = run_install(
            INSTALL,
            ["--binary", "--version=1.2.3", "--prefix", str(prefix)],
            {"BOOFHEAD_RELEASE_URL": str(release)},
        )
        expect(result.returncode != 0, "bad checksum was accepted")
        expect("checksum mismatch" in result.stderr, result.stderr)
        expect(not (prefix / "bin" / "boofhead").exists(), "corrupt binary installed")


def test_bad_versions_fail():
    bad_versions = [
        "../1.2.3",
        "1.2.3/evil",
        "1.2.3\\evil",
        "1.2",
        "1.2.3.4",
        "1.2.03.0",
        "1.2.3-",
        "1.2.3..4",
        "v1.2.3-rc/../../x",
    ]
    for bad in bad_versions:
        result = run_install(
            INSTALL,
            ["--binary", "--version=" + bad, "--prefix", "/nonexistent"],
            {"BOOFHEAD_RELEASE_URL": "/nonexistent"},
        )
        expect(result.returncode == 2, f"{bad!r}: exit {result.returncode}, {result.stderr}")
        expect("invalid version" in result.stderr, f"{bad!r}: {result.stderr}")


def test_bad_latest_tags_fail():
    for latest in ["../1.2.3\n", '{"tag_name":"v1.2.3/evil"}\n', '{"tag_name":"v1.2"}\n']:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            release = root / "releases"
            release.mkdir()
            (release / "latest").write_text(latest, encoding="utf-8")
            result = run_install(
                INSTALL,
                ["--binary", "--prefix", str(root / "prefix")],
                {"BOOFHEAD_RELEASE_URL": str(release)},
            )
            expect(result.returncode != 0, f"bad latest tag accepted: {latest!r}")
            expect("latest release tag" in result.stderr, result.stderr)


def test_archive_traversal_fails():
    for bad_name in ["../escape", "pkg/../../escape"]:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            release = make_release(
                root,
                "1.2.3",
                [
                    file_entry("boofhead", binary_text("boofhead 1.2.3")),
                    file_entry(bad_name, "escaped\n"),
                ],
            )
            prefix = root / "prefix"
            work = root / "work"
            work.mkdir()
            result = run_install(
                INSTALL,
                ["--binary", "--version=1.2.3", "--prefix", str(prefix)],
                {"BOOFHEAD_RELEASE_URL": str(release)},
                cwd=work,
            )
            expect(result.returncode != 0, f"{bad_name}: unsafe archive accepted")
            expect("unsafe path" in result.stderr, result.stderr)
            expect(not (root / "escape").exists(), "archive escaped the extraction tree")
            expect(not (prefix / "bin" / "boofhead").exists(), "unsafe archive installed")


def test_archive_symlink_fails():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        release = make_release(
            root,
            "1.2.3",
            [
                file_entry("boofhead", binary_text("boofhead 1.2.3")),
                symlink_entry("link", "/etc/passwd"),
            ],
        )
        result = run_install(
            INSTALL,
            ["--binary", "--version=1.2.3", "--prefix", str(root / "prefix")],
            {"BOOFHEAD_RELEASE_URL": str(release)},
        )
        expect(result.returncode != 0, "symlink entry was accepted")
        expect("non-regular entry" in result.stderr, result.stderr)


def test_version_must_match_exactly():
    for reported in ["boofhead 1.2.3-extra", "boofhead 01.2.3", "boofhead 1.2.30"]:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            release = make_release(
                root,
                "1.2.3",
                [file_entry("boofhead", binary_text(reported))],
            )
            prefix = root / "prefix"
            result = run_install(
                INSTALL,
                ["--binary", "--version=1.2.3", "--prefix", str(prefix)],
                {"BOOFHEAD_RELEASE_URL": str(release)},
            )
            expect(result.returncode != 0, f"{reported!r} was accepted as version 1.2.3")
            expect("expected 'boofhead 1.2.3'" in result.stderr, result.stderr)
            expect(not (prefix / "bin" / "boofhead").exists(), "wrong binary installed")


def make_fake_cc(path):
    path.write_text(
        "#!/bin/sh\n"
        'out=""\n'
        'while [ $# -gt 0 ]; do\n'
        '  if [ "$1" = "-o" ]; then out=$2; shift 2; else shift; fi\n'
        "done\n"
        '[ -n "$out" ] || exit 1\n'
        'printf \'#!/bin/sh\\necho "boofhead 9.9.9"\\n\' > "$out"\n'
        'chmod 755 "$out"\n',
        encoding="utf-8",
    )
    path.chmod(0o755)


def test_standalone_bootstrap_override():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        script = root / "standalone" / "tools" / "install.sh"
        script.parent.mkdir(parents=True)
        shutil.copy2(INSTALL, script)
        source = root / "fake-bootstrap.c"
        source.write_text("/* fixture */\n", encoding="utf-8")
        cc = root / "fake-cc"
        make_fake_cc(cc)
        digest = hashlib.sha256(source.read_bytes()).hexdigest()

        prefix = root / "prefix1"
        result = run_install(
            script,
            ["--prefix", str(prefix)],
            {"BOOFHEAD_BOOTSTRAP_URL": str(source), "CC": str(cc)},
        )
        expect(result.returncode == 0, result.stderr)
        expect((prefix / "bin" / "boofhead").exists(), "local override did not install")

        prefix = root / "prefix2"
        result = run_install(
            script,
            ["--prefix", str(prefix)],
            {"BOOFHEAD_BOOTSTRAP_URL": str(source), "CC": str(cc),
             "BOOFHEAD_BOOTSTRAP_SHA256": digest},
        )
        expect(result.returncode == 0, result.stderr)

        prefix = root / "prefix3"
        result = run_install(
            script,
            ["--prefix", str(prefix)],
            {"BOOFHEAD_BOOTSTRAP_URL": str(source), "CC": str(cc),
             "BOOFHEAD_BOOTSTRAP_SHA256": "0" * 64},
        )
        expect(result.returncode != 0, "bad bootstrap checksum was accepted")
        expect("checksum mismatch" in result.stderr, result.stderr)
        expect(not (prefix / "bin" / "boofhead").exists(), "unverified bootstrap installed")

        prefix = root / "prefix4"
        result = run_install(
            script,
            ["--prefix", str(prefix)],
            {"BOOFHEAD_BOOTSTRAP_URL": "https://example.invalid/boofhead-c.c",
             "CC": str(cc)},
        )
        expect(result.returncode != 0, "URL override without checksum was accepted")
        expect("BOOFHEAD_BOOTSTRAP_SHA256" in result.stderr, result.stderr)


TESTS = [
    ("sh -n", test_syntax),
    ("bootstrap pin", test_bootstrap_pin_is_immutable),
    ("binary success", test_binary_success),
    ("missing checksum", test_missing_checksum_fails),
    ("bad checksum", test_bad_checksum_fails),
    ("bad versions", test_bad_versions_fail),
    ("bad latest tags", test_bad_latest_tags_fail),
    ("archive traversal", test_archive_traversal_fails),
    ("archive symlink", test_archive_symlink_fails),
    ("exact version", test_version_must_match_exactly),
    ("standalone bootstrap override", test_standalone_bootstrap_override),
]


def main():
    failed = 0
    for name, test in TESTS:
        try:
            test()
        except (AssertionError, RuntimeError, subprocess.CalledProcessError) as error:
            failed += 1
            print(f"FAIL {name}: {error}")
        else:
            print(f"ok   {name}")
    if failed:
        print(f"install tests: {failed} failed")
        return 1
    print(f"install tests: {len(TESTS)} passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
