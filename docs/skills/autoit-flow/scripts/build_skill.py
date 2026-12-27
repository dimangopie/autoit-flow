#!/usr/bin/env python3
"""Build a DSH-loadable skill zip from an AutoIt Flow automation project.

The project README.md is the source manifest. The generated archive contains:

    SKILL.md        (generated: front matter + README body)
    README.md
    automation/
    scripts/
    templates/
    docs/

It excludes tests/ and release/ and writes to
``<project>/release/skill-<name>-<version>.zip`` by default.
"""
from __future__ import annotations

import argparse
import json
import sys
import zipfile
from pathlib import Path
from typing import Iterable

sys.dont_write_bytecode = True  # keep the skill directory free of __pycache__

try:
    from .validate_skill import ValidationResult, validate_project
except ImportError:
    from validate_skill import ValidationResult, validate_project


PACKAGED_DIRS = ("automation", "scripts", "templates", "docs")
REQUIRED_DIR_ENTRIES = (
    "automation/",
    "scripts/",
    "templates/",
    "docs/",
    "docs/apps/",
    "docs/scripts/",
)
SKIP_DIRECTORY_NAMES = {"__pycache__", ".pytest_cache"}
SKIP_FILE_NAMES = {".DS_Store", "Thumbs.db"}
SKIP_SUFFIXES = {".pyc", ".pyo"}


def _yaml_string(value: str) -> str:
    """Quote a string for the small YAML front matter we generate."""
    return json.dumps(value, ensure_ascii=False)


def generate_skill_md(result: ValidationResult) -> str:
    """Create SKILL.md content from the validated README metadata and body."""
    if not result.name or not result.description:
        raise ValueError("the validation result is missing the skill name or description")
    body = result.body.lstrip()
    if not body.startswith("# "):
        body = f"# {result.name}\n\n{body}"
    front_matter = "\n".join([
        "---",
        f"name: {result.name}",
        f"description: {_yaml_string(result.description)}",
        "---",
        "",
    ])
    return front_matter + body.rstrip() + "\n"


def _packaged_files(project: Path) -> Iterable[tuple[Path, str]]:
    for directory in PACKAGED_DIRS:
        base = project / directory
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*"), key=lambda item: item.as_posix().lower()):
            if not path.is_file():
                continue
            relative = path.relative_to(project)
            if any(part in SKIP_DIRECTORY_NAMES for part in relative.parts):
                continue
            if path.name in SKIP_FILE_NAMES or path.suffix.lower() in SKIP_SUFFIXES:
                continue
            yield path, relative.as_posix()


def _write_directory_entry(archive: zipfile.ZipFile, name: str) -> None:
    info = zipfile.ZipInfo(name)
    info.external_attr = (0o40755 << 16) | 0x10
    archive.writestr(info, b"")


def build_skill(project_dir: str | Path, output: str | Path | None = None) -> Path:
    """Validate *project_dir* and return the generated skill zip path."""
    project = Path(project_dir).expanduser().resolve()
    result = validate_project(project)
    if not result.ok:
        raise ValueError("validation failed:\n" + "\n".join(f"- {error}" for error in result.errors))

    if not result.name or not result.version:
        raise ValueError("the validation result is missing the skill name or version")
    destination = (
        Path(output).expanduser()
        if output is not None
        else project / "release" / f"skill-{result.name}-{result.version}.zip"
    )
    destination.parent.mkdir(parents=True, exist_ok=True)
    partial = destination.with_name(destination.name + ".tmp")
    try:
        with zipfile.ZipFile(partial, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for entry in REQUIRED_DIR_ENTRIES:
                _write_directory_entry(archive, entry)
            archive.writestr("SKILL.md", generate_skill_md(result).encode("utf-8"))
            archive.write(project / "README.md", "README.md")
            for path, arcname in _packaged_files(project):
                archive.write(path, arcname)
        partial.replace(destination)
    finally:
        if partial.exists():
            partial.unlink()
    return destination


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Validate an automation project and build a DSH skill zip."
    )
    parser.add_argument("project", help="automation subproject directory")
    parser.add_argument("--output", help="override the output zip path")
    args = parser.parse_args(argv)

    try:
        output = build_skill(args.project, args.output)
    except ValueError as exc:
        print(f"BUILD FAILED: {exc}", file=sys.stderr)
        return 1
    print(f"BUILT: {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
