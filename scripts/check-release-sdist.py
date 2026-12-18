"""Verify a release archive identifies the project and version in this checkout."""

import argparse
import runpy
import tarfile
import tomllib
from email.parser import BytesParser
from pathlib import Path


def check_release_sdist(archive: Path, project_file: Path) -> str:
    """Reject an archive with the wrong filename or project metadata."""
    project = tomllib.loads(project_file.read_text(encoding="utf-8"))["project"]
    name, version = project["name"], project["version"]
    root = f"{name.replace('-', '_')}-{version}"
    if archive.name != f"{root}.tar.gz":
        raise ValueError(f"Expected sdist filename {root}.tar.gz")
    with tarfile.open(archive, "r:gz") as tar:
        matches = [member for member in tar if member.name == f"{root}/PKG-INFO"]
        if len(matches) != 1 or not matches[0].isfile():
            raise ValueError("Expected exactly one regular PKG-INFO file in the sdist")
        metadata_file = tar.extractfile(matches[0])
        if metadata_file is None:
            raise ValueError("Could not read sdist metadata")
        with metadata_file:
            metadata = BytesParser().parse(metadata_file)
    if metadata.get_all("Name") != [name] or metadata.get_all("Version") != [version]:
        raise ValueError(f"Expected sdist metadata for {name} {version}")
    return version


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--metadata-only", action="store_true", help="Skip the PyPI version check")
    args = parser.parse_args()
    try:
        script = Path(__file__).resolve()
        version = check_release_sdist(args.archive, script.parents[1] / "pyproject.toml")
        if not args.metadata_only:
            release = runpy.run_path(str(script.with_name("prepare-release.py")))
            release["next_version"](release["latest_pypi_version"](), version)
    except (OSError, ValueError, tarfile.TarError) as exc:
        raise SystemExit(f"Cannot publish sdist: {exc}") from None
