"""Test release preparation without touching a remote branch or GitHub."""

import hashlib
import io
import os
import pty
import runpy
import subprocess
import sys
import tarfile
import tomllib
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "prepare-release.py"


@pytest.mark.parametrize(
    ("current", "requested", "expected"),
    [("0.2.3", "", "0.2.4"), ("0.2.9", "0.3.0", "0.3.0"), ("1.9.9", "2.0.0", "2.0.0")],
)
def test_next_version(current: str, requested: str, expected: str) -> None:
    assert runpy.run_path(str(SCRIPT))["next_version"](current, requested) == expected


@pytest.mark.parametrize("payload", [b"{}", b"[]", b'{"releases": []}'])
def test_latest_pypi_version_rejects_malformed_release_data(
    monkeypatch: pytest.MonkeyPatch, payload: bytes
) -> None:
    latest = runpy.run_path(str(SCRIPT))["latest_pypi_version"]
    monkeypatch.setitem(
        latest.__globals__, "urlopen", lambda *_args, **_kwargs: io.BytesIO(payload)
    )
    with pytest.raises(ValueError, match="PyPI response is missing a releases object"):
        latest()


@pytest.mark.parametrize("requested", ["0.2.3", "0.2.2", "v0.3.0", "0.3.0rc1", "00.3.0"])
def test_rejects_old_or_nonstable_versions(requested: str) -> None:
    with pytest.raises(ValueError, match=r"stable version|greater than"):
        runpy.run_path(str(SCRIPT))["next_version"]("0.2.3", requested)


@pytest.mark.parametrize("already_exists", [None, "pr"])
def test_prepare_release_uses_pypi_version_and_only_pushes_release_branch(
    monkeypatch: pytest.MonkeyPatch, already_exists: str | None
) -> None:
    main = runpy.run_path(str(SCRIPT))["main"]
    invocations: list[tuple[str, ...]] = []

    def fake_run(*args: str, cwd: Path | None = None, capture: bool = False) -> str:
        invocations.append(args)
        if args[:2] == ("git", "remote"):
            assert capture
            return "git@github.com:someone/lightspeed-agent-base.git"
        if args[:2] == ("git", "clone"):
            assert args[-2] == "https://github.com/openshift/lightspeed-agent-base.git"
            (Path(args[-1]) / "pyproject.toml").write_text(
                '[project]\nversion = "0.3.0"\n', encoding="utf-8"
            )
        if args[:3] == ("gh", "pr", "list") and already_exists == "pr":
            return "https://github.com/openshift/lightspeed-agent-base/pull/1"
        if args == ("uv", "lock"):
            assert cwd is not None
            with (cwd / "pyproject.toml").open("rb") as project:
                assert tomllib.load(project)["project"]["version"] == "0.2.4"
        return ""

    monkeypatch.delenv("RELEASE_VERSION", raising=False)
    monkeypatch.setitem(main.__globals__, "run", fake_run)
    monkeypatch.setitem(main.__globals__, "latest_pypi_version", lambda: "0.2.3")
    if already_exists:
        with pytest.raises(ValueError, match="already"):
            main()
        assert not any(args[:2] == ("git", "push") for args in invocations)
    else:
        main()
        push = next(args for args in invocations if args[:2] == ("git", "push"))
        assert push[-1] == "HEAD:refs/heads/release/v0.2.4"
        pr = next(args for args in invocations if args[:3] == ("gh", "pr", "create"))
        assert pr[pr.index("--head") + 1] == "someone:release/v0.2.4"


@pytest.mark.parametrize(
    ("filename_version", "metadata_name", "metadata_version", "error"),
    [
        ("0.2.0", "lightspeed-agent-base", "0.2.0", None),
        ("0.1.0", "lightspeed-agent-base", "0.1.0", "filename"),
        ("0.2.0", "lightspeed-agent-base", "0.1.0", "metadata"),
        ("0.2.0", "another-project", "0.2.0", "metadata"),
    ],
)
def test_publish_checks_release_archive_identity(
    tmp_path: Path,
    filename_version: str,
    metadata_name: str,
    metadata_version: str,
    error: str | None,
) -> None:
    project = tmp_path / "pyproject.toml"
    project.write_text('[project]\nname = "lightspeed-agent-base"\nversion = "0.2.0"\n')
    root = f"lightspeed_agent_base-{filename_version}"
    archive = tmp_path / f"{root}.tar.gz"
    metadata = f"Name: {metadata_name}\nVersion: {metadata_version}\n".encode()
    with tarfile.open(archive, "w:gz") as tar:
        info = tarfile.TarInfo(f"{root}/PKG-INFO")
        info.size = len(metadata)
        tar.addfile(info, io.BytesIO(metadata))
    check = runpy.run_path(str(SCRIPT.with_name("check-release-sdist.py")))["check_release_sdist"]
    if error:
        with pytest.raises(ValueError, match=error):
            check(archive, project)
    else:
        check(archive, project)


@pytest.mark.parametrize(
    "case",
    [
        "bad-hash",
        "wrong-project",
        "stale",
        "valid",
        "wrong-version-dry-run",
        "declined",
        "noninteractive",
    ],
)
def test_quay_publish_target_gates_upload(tmp_path: Path, case: str) -> None:
    repo = SCRIPT.parents[1]
    project = tomllib.loads((repo / "pyproject.toml").read_text())["project"]
    version = project["version"]
    archive_version = "0.0.0" if case == "wrong-version-dry-run" else version
    root = f"lightspeed_agent_base-{archive_version}"
    archive = tmp_path / f"{root}.tar.gz"
    name = "wrong-project" if case == "wrong-project" else project["name"]
    metadata = f"Name: {name}\nVersion: {archive_version}\n".encode()
    with tarfile.open(archive, "w:gz") as tar:
        info = tarfile.TarInfo(f"{root}/PKG-INFO")
        info.size = len(metadata)
        tar.addfile(info, io.BytesIO(metadata))
    digest = "0" * 64 if case == "bad-hash" else hashlib.sha256(archive.read_bytes()).hexdigest()
    oras = tmp_path / "oras"
    oras.write_text('#!/bin/sh\n[ "$1" = pull ] && [ "$2" = -o ] && cp "$TEST_ARCHIVE" "$3/"\n')
    oras.chmod(0o755)
    uv = tmp_path / "uv"
    uv.write_text(
        f"#!{sys.executable}\n"
        "import io, json, os, runpy, sys, urllib.request\n"
        "command, *args = sys.argv[5:] if sys.argv[3] == '--group' else sys.argv[3:]\n"
        "if command == 'python':\n"
        "    urllib.request.urlopen = lambda *a, **k: io.StringIO(json.dumps(\n"
        "        {'releases': {os.environ['TEST_PYPI_VERSION']: [{}]}}))\n"
        "    sys.argv = args\n"
        "    runpy.run_path(args[0], run_name='__main__')\n"
        "elif command == 'twine' and args[0] == 'upload':\n"
        "    open(os.environ['TEST_UPLOAD'], 'w').close()\n"
        "elif command != 'twine' or args[0] != 'check':\n"
        "    raise SystemExit('unexpected command')\n"
    )
    uv.chmod(0o755)
    uploaded = tmp_path / "uploaded"
    controller, terminal = pty.openpty()
    try:
        os.write(controller, b"no\n" if case == "declined" else b"yes\n")
        result = subprocess.run(  # noqa: S603 - fixed test command with local stubs
            [  # noqa: S607 - make is supplied by the test environment
                "make",
                "publish-pypi-from-quay",
                f"UV={uv}",
                f"OCI_REF=quay.io/example/base@sha256:{'a' * 64}",
                f"SDIST_SHA256={digest}",
                f"DRY_RUN={int(case == 'wrong-version-dry-run')}",
            ],
            cwd=repo,
            env={
                **os.environ,
                "PATH": f"{tmp_path}:{os.environ['PATH']}",
                "TEST_ARCHIVE": str(archive),
                "TEST_PYPI_VERSION": version if case == "stale" else "0.0.0",
                "TEST_UPLOAD": str(uploaded),
            },
            stdin=subprocess.DEVNULL if case == "noninteractive" else terminal,
            capture_output=True,
            text=True,
            check=False,
        )
    finally:
        os.close(terminal)
        os.close(controller)
    if case == "valid":
        assert result.returncode == 0, result.stderr
        assert uploaded.exists()
    else:
        assert result.returncode != 0
        assert not uploaded.exists()
        expected = {
            "bad-hash": "checksum",
            "wrong-project": "metadata",
            "stale": "greater than",
            "wrong-version-dry-run": "expected sdist filename",
            "declined": "upload cancelled",
            "noninteractive": "requires interactive confirmation",
        }
        assert expected[case] in (result.stdout + result.stderr).lower()
