#!/usr/bin/env python3
"""Validate an AutoIt Flow automation project before it is packaged as a skill.

The validator checks the directory structure, the standard README.md front
matter, the required README sections and the entry script. It uses only the
Python standard library and can be run from any working directory:

    python validate_skill.py <automation-project-dir> [--json]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


REQUIRED_DIRS = (
    "automation",
    "scripts",
    "templates",
    "docs/apps",
    "docs/scripts",
    "tests",
)
REQUIRED_FIELDS = ("name", "version", "description", "entry")
REQUIRED_SECTIONS = (
    "Features",
    "Environment and Dependencies",
    "Script List",
    "Usage Example",
    "Input and Output",
    "Safety and Permissions",
    "Limitations",
)

# DSH skill names are kebab-case; the version is also used in the zip filename.
NAME_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
VERSION_RE = re.compile(r"^[0-9A-Za-z][0-9A-Za-z._+-]*$")


class ReadmeFormatError(ValueError):
    """The README does not follow the autoit-flow skill README standard."""


@dataclass
class ValidationResult:
    project: str
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    name: str | None = None
    version: str | None = None
    description: str | None = None
    entry: str | None = None
    body: str = field(default="", repr=False)

    @property
    def ok(self) -> bool:
        return not self.errors

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "project": self.project,
            "name": self.name,
            "version": self.version,
            "description": self.description,
            "entry": self.entry,
            "errors": list(self.errors),
            "warnings": list(self.warnings),
        }


def _parse_scalar(raw: str, line_no: int) -> str:
    raw = raw.strip()
    if raw.startswith('"'):
        try:
            value = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ReadmeFormatError(
                f"front matter line {line_no}: invalid double-quoted value ({exc})"
            ) from exc
        if not isinstance(value, str):
            raise ReadmeFormatError(
                f"front matter line {line_no}: value must be a string"
            )
        return value
    if raw.startswith("'"):
        if len(raw) < 2 or not raw.endswith("'"):
            raise ReadmeFormatError(
                f"front matter line {line_no}: unterminated single-quoted value"
            )
        return raw[1:-1].replace("''", "'")
    return raw


def parse_front_matter(text: str) -> tuple[dict[str, str], str]:
    """Return (fields, body) from a README.md front matter block.

    The supported YAML subset is intentionally small: one ``key: value`` line
    per field, with plain, single-quoted or double-quoted scalar values.
    """
    text = text.lstrip("\ufeff")
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        raise ReadmeFormatError("README.md must start with a YAML front matter block delimited by ---")
    closing = None
    for index in range(1, len(lines)):
        if lines[index].strip() == "---":
            closing = index
            break
    if closing is None:
        raise ReadmeFormatError("README.md front matter has no closing ---")

    fields: dict[str, str] = {}
    for index in range(1, closing):
        line = lines[index]
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        match = re.match(r"^([A-Za-z_][A-Za-z0-9_-]*):(?:[ \t]*(.*))?$", line)
        if not match:
            raise ReadmeFormatError(
                f"front matter line {index + 1} must be a single 'key: value' line"
            )
        key = match.group(1)
        if key in fields:
            raise ReadmeFormatError(f"front matter field '{key}' is duplicated")
        fields[key] = _parse_scalar(match.group(2) or "", index + 1)

    body = "\n".join(lines[closing + 1:])
    return fields, body


def _scan_sections(body: str) -> list[tuple[str, str]]:
    """Return (H2 heading, content) pairs, ignoring headings inside code fences."""
    sections: list[tuple[str, str]] = []
    current_name: str | None = None
    current_lines: list[str] = []
    in_fence = False
    fence_marker = ""

    def flush() -> None:
        if current_name is not None:
            sections.append((current_name, "\n".join(current_lines)))

    for line in body.splitlines():
        stripped = line.strip()
        if in_fence:
            if stripped.startswith(fence_marker):
                in_fence = False
            if current_name is not None:
                current_lines.append(line)
            continue
        if stripped.startswith("```") or stripped.startswith("~~~"):
            in_fence = True
            fence_marker = stripped[:3]
            if current_name is not None:
                current_lines.append(line)
            continue
        if line.startswith("## "):
            flush()
            current_name = line[3:].strip()
            current_lines = []
            continue
        if current_name is not None:
            current_lines.append(line)
    flush()
    return sections


def validate_project(project_dir: str | Path) -> ValidationResult:
    """Validate *project_dir* as an automation project that can become a skill."""
    project = Path(project_dir).expanduser().resolve()
    result = ValidationResult(project=str(project))

    if not project.is_dir():
        result.errors.append(f"project directory not found: {project}")
        return result

    for relative in REQUIRED_DIRS:
        if not (project / relative).is_dir():
            result.errors.append(f"missing required directory: {relative}/")

    readme_path = project / "README.md"
    if not readme_path.is_file():
        result.errors.append("missing required file: README.md")
        return result

    try:
        text = readme_path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        result.errors.append(f"cannot read README.md: {exc}")
        return result
    except UnicodeDecodeError as exc:
        result.errors.append(f"README.md must be valid UTF-8: {exc}")
        return result

    try:
        fields, body = parse_front_matter(text)
    except ReadmeFormatError as exc:
        result.errors.append(str(exc))
        return result

    result.body = body
    for key in REQUIRED_FIELDS:
        if key not in fields:
            result.errors.append(f"README.md front matter is missing required field: {key}")
        elif not fields[key].strip():
            result.errors.append(f"README.md front matter field '{key}' must not be empty")

    name = fields.get("name", "").strip()
    version = fields.get("version", "").strip()
    description = fields.get("description", "").strip()
    entry = fields.get("entry", "").strip()
    result.name = name or None
    result.version = version or None
    result.description = description or None
    result.entry = entry or None

    if name and not NAME_RE.fullmatch(name):
        result.errors.append(
            "README.md name must be kebab-case (lowercase letters/digits separated by '-')"
        )
    if version and not VERSION_RE.fullmatch(version):
        result.errors.append(
            "README.md version must use only letters, digits, '.', '_', '+' or '-'"
        )
    if entry:
        entry_rel = Path(entry)
        if entry_rel.is_absolute():
            result.errors.append("README.md entry must be a project-relative path")
        else:
            entry_path = (project / entry_rel).resolve()
            if not entry_path.is_relative_to(project):
                result.errors.append("README.md entry must stay inside the project")
            elif not entry_path.is_file():
                result.errors.append(f"README.md entry file does not exist: {entry}")
            elif not entry_rel.parts or entry_rel.parts[0].lower() != "scripts":
                result.errors.append("README.md entry must be under scripts/")

    sections = _scan_sections(body)
    seen_counts: dict[str, int] = {}
    for section_name, _content in sections:
        seen_counts[section_name] = seen_counts.get(section_name, 0) + 1

    required_found = True
    for required in REQUIRED_SECTIONS:
        count = seen_counts.get(required, 0)
        if count == 0:
            result.errors.append(f"README.md is missing required section: ## {required}")
            required_found = False
        elif count > 1:
            result.errors.append(f"README.md has duplicate required section: ## {required}")
            required_found = False
        else:
            content = next(text for heading, text in sections if heading == required)
            if not any(line.strip() for line in content.splitlines()):
                result.errors.append(f"README.md section '## {required}' has no content")
                required_found = False

    if required_found:
        ordered = [heading for heading, _content in sections if heading in REQUIRED_SECTIONS]
        if ordered != list(REQUIRED_SECTIONS):
            result.errors.append(
                "README.md required sections must appear in this order: "
                + ", ".join(REQUIRED_SECTIONS)
            )

    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Validate an AutoIt Flow automation project before building a skill zip."
    )
    parser.add_argument("project", help="automation subproject directory")
    parser.add_argument("--json", action="store_true", help="print machine-readable JSON")
    args = parser.parse_args(argv)

    result = validate_project(args.project)
    if args.json:
        print(json.dumps(result.to_dict(), ensure_ascii=False, indent=2))
    elif result.ok:
        print(f"OK: {result.name} {result.version} ({result.project})")
        for warning in result.warnings:
            print(f"WARNING: {warning}")
    else:
        print(f"INVALID: {result.project}")
        for error in result.errors:
            print(f"ERROR: {error}")
        for warning in result.warnings:
            print(f"WARNING: {warning}")
    return 0 if result.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
