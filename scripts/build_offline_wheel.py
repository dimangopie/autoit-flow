"""Build release wheels with bundled assets and an offline all-in-one wheel.

The regular wheel keeps the normal ``Requires-Dist`` metadata and bundles the
YOLO model, Agent skill and AutoIt interpreter.  The ``+offline`` wheel is a
single-file, ABI-specific wheel with every Python dependency vendored under
``autoit_flow/_vendor/site-packages`` and no ``Requires-Dist`` entries, so it
can be installed and used with no network access.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import importlib.metadata as metadata
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

from packaging.markers import default_environment
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "src" / "autoit_flow"
RUNTIME_DEPENDENCIES = [
    "Pillow>=9",
    "numpy>=1.24",
    "onnxruntime>=1.17",
    "rapidocr-onnxruntime",
    "remotefunc>=0.1.0,<0.2",
]
YOLO_MODEL = "yolo11n"
YOLO_SHA256 = "634279b40c07c6391472c51ad45b81ebc48706a9a1fe72dd3396322acd0c053b"
YOLO_SIZE = 10930182


def project_version() -> str:
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    match = re.search(r'(?m)^version\s*=\s*"([^"]+)"', text)
    if not match:
        raise RuntimeError("version not found in pyproject.toml")
    return match.group(1)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def find_model(explicit: str | None) -> Path:
    candidates = []
    if explicit:
        candidates.append(Path(explicit))
    env_model = os.environ.get("AF_OFFLINE_MODEL")
    if env_model:
        candidates.append(Path(env_model))
    candidates.append(ROOT / "artifacts" / "tmp" / "yolo11n.onnx")
    appdata = os.environ.get("APPDATA")
    if appdata:
        candidates.append(Path(appdata) / "autoit-flow" / "models" / "yolo11n.onnx")
    for candidate in candidates:
        candidate = candidate.expanduser().resolve()
        if candidate.is_file():
            if candidate.stat().st_size != YOLO_SIZE or sha256_file(candidate).lower() != YOLO_SHA256:
                raise RuntimeError(f"YOLO model checksum/size mismatch: {candidate}")
            return candidate
    raise RuntimeError(
        "yolo11n.onnx not found; run a detect call first or pass --model PATH "
        "(searched artifacts/tmp/yolo11n.onnx and %APPDATA%/autoit-flow/models/yolo11n.onnx)"
    )


def find_autoit(explicit: str | None) -> Path:
    candidates = []
    if explicit:
        candidates.append(Path(explicit))
    env_autoit = os.environ.get("AF_AUTOIT")
    if env_autoit:
        candidates.append(Path(env_autoit))
    local = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    candidates.extend([
        Path(local) / "Programs" / "AutoIt3" / "AutoIt3.exe",
        Path(r"C:\Program Files (x86)\AutoIt3\AutoIt3.exe"),
        Path(r"C:\Program Files\AutoIt3\AutoIt3.exe"),
    ])
    for candidate in candidates:
        candidate = candidate.expanduser().resolve()
        if candidate.is_file():
            include = candidate.parent / "Include"
            if not include.is_dir():
                raise RuntimeError(f"AutoIt Include directory not found: {include}")
            return candidate
    raise RuntimeError("AutoIt3.exe not found; pass --autoit PATH or set AF_AUTOIT")


def copy_tree(src: Path, dst: Path) -> None:
    shutil.copytree(
        src,
        dst,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo"),
        dirs_exist_ok=True,
        copy_function=shutil.copyfile,
    )


def remove_tree(path: Path) -> None:
    if not path.exists():
        return

    def make_writable(function, name, _exc_info):
        os.chmod(name, stat.S_IWRITE)
        function(name)

    shutil.rmtree(path, onerror=make_writable)


def dependency_distributions(dependencies: list[str]) -> dict[str, metadata.Distribution]:
    distributions = {canonicalize_name(d.metadata["Name"]): d for d in metadata.distributions()}
    env = default_environment()
    env["extra"] = ""
    found: dict[str, metadata.Distribution] = {}
    stack = list(dependencies)
    while stack:
        requirement_text = stack.pop()
        requirement = Requirement(requirement_text)
        if requirement.marker and not requirement.marker.evaluate(env):
            continue
        name = canonicalize_name(requirement.name)
        if name in found:
            continue
        distribution = distributions.get(name)
        if distribution is None:
            raise RuntimeError(f"Dependency is not installed in the build Python: {name}")
        found[name] = distribution
        for raw in distribution.requires or []:
            dep = Requirement(raw)
            if dep.marker and not dep.marker.evaluate(env):
                continue
            stack.append(dep.name)
    return found


def vendored_files() -> tuple[dict[str, Path], dict[str, metadata.Distribution]]:
    distributions = dependency_distributions(RUNTIME_DEPENDENCIES)
    files: dict[str, Path] = {}
    for name, distribution in sorted(distributions.items()):
        for file_entry in distribution.files or []:
            relative = Path(str(file_entry))
            if relative.is_absolute() or ".." in relative.parts:
                continue
            if "__pycache__" in relative.parts or relative.suffix.lower() in (".pyc", ".pyo"):
                continue
            if relative.name == "RECORD" and ".dist-info" in relative.parts:
                continue
            source_file = Path(distribution.locate_file(file_entry))
            if not source_file.is_file():
                continue
            files[relative.as_posix()] = source_file
    return files, distributions


def record_digest(data: bytes) -> str:
    return "sha256=" + base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode("ascii")


def inject_vendored_dependencies(wheel_path: Path) -> None:
    """Add site-packages files to an already-built wheel.

    Doing this directly in the zip avoids setuptools copying thousands of
    deeply nested files through a long temporary build path on Windows.
    """
    files, distributions = vendored_files()
    temp_path = wheel_path.with_suffix(".tmp.whl")
    with zipfile.ZipFile(wheel_path, "r") as source, zipfile.ZipFile(temp_path, "w", zipfile.ZIP_DEFLATED) as target:
        names = source.namelist()
        init_entry = next(n for n in names if n.endswith("autoit_flow/__init__.py"))
        package_root = init_entry[: -len("autoit_flow/__init__.py")]
        wheel_entry = next(n for n in names if n.endswith(".dist-info/WHEEL"))
        dist_info_root = wheel_entry[: -len("WHEEL")]
        old_record = dist_info_root + "RECORD"
        records: list[str] = []

        def copy_entry(info: zipfile.ZipInfo, data_stream) -> None:
            hasher = hashlib.sha256()
            size = 0
            with target.open(info, "w") as out:
                while True:
                    chunk = data_stream.read(1024 * 1024)
                    if not chunk:
                        break
                    out.write(chunk)
                    hasher.update(chunk)
                    size += len(chunk)
            digest = base64.urlsafe_b64encode(hasher.digest()).rstrip(b"=").decode("ascii")
            records.append(f"{info.filename},sha256={digest},{size}")

        for info in source.infolist():
            if info.filename == old_record:
                continue
            new_info = zipfile.ZipInfo(info.filename, info.date_time)
            new_info.compress_type = info.compress_type
            new_info.external_attr = info.external_attr
            with source.open(info, "r") as stream:
                copy_entry(new_info, stream)

        prefix = package_root + "autoit_flow/_vendor/site-packages/"
        for relative, source_file in sorted(files.items()):
            arcname = prefix + relative
            new_info = zipfile.ZipInfo(arcname)
            new_info.compress_type = zipfile.ZIP_DEFLATED
            with source_file.open("rb") as stream:
                copy_entry(new_info, stream)

        record_info = zipfile.ZipInfo(old_record)
        record_info.compress_type = zipfile.ZIP_DEFLATED
        record_text = "\n".join(records + [f"{old_record},,"]) + "\n"
        target.writestr(record_info, record_text.encode("utf-8"))
    os.replace(temp_path, wheel_path)
    print("vendored dependencies:", ", ".join(f"{n}=={d.version}" for n, d in sorted(distributions.items())))
    print("vendored files:", len(files))


def prepare_project(project: Path, version: str, dependencies: list[str], offline: bool,
                    model: Path, autoit: Path) -> None:
    if project.exists():
        remove_tree(project)
    package = project / "src" / "autoit_flow"
    copy_tree(SOURCE, package)
    resources = package / "resources"
    copy_tree(ROOT / "docs" / "skills" / "autoit-flow", resources / "skills" / "autoit-flow")
    (resources / "models").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(model, resources / "models" / "yolo11n.onnx")
    (resources / "autoit").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(autoit, resources / "autoit" / "AutoIt3.exe")
    copy_tree(autoit.parent / "Include", resources / "autoit" / "Include")
    notice = (
        "AutoIt3.exe is part of AutoIt v3 (freeware) by Jonathan Bennett and the AutoIt Team.\n"
        "Project: https://www.autoitscript.com/autoit3/\n"
        "License: https://www.autoitscript.com/autoit3/docs/license.htm\n"
    )
    (resources / "autoit" / "NOTICE.txt").write_text(notice, encoding="utf-8")
    deps_text = ", ".join(f'"{item}"' for item in dependencies)
    project.joinpath("pyproject.toml").write_text(
        f'''[build-system]
requires = ["setuptools>=61"]
build-backend = "setuptools.build_meta"

[project]
name = "autoit-flow"
version = "{version}"
description = "Python API library for structured Windows desktop automation"
requires-python = ">=3.10"
dependencies = [{deps_text}]

[tool.setuptools]
package-dir = {{"" = "src"}}
include-package-data = true

[tool.setuptools.packages.find]
where = ["src"]

[tool.setuptools.package-data]
autoit_flow = ["**/*"]
''',
        encoding="utf-8",
    )
    project.joinpath("MANIFEST.in").write_text("recursive-include src/autoit_flow *\n", encoding="utf-8")
    project.joinpath("setup.py").write_text(
        f'''from setuptools import setup
try:
    from setuptools.command.bdist_wheel import bdist_wheel as _bdist_wheel
except ImportError:
    from wheel.bdist_wheel import bdist_wheel as _bdist_wheel
import sys

OFFLINE = {offline!r}


class bdist_wheel(_bdist_wheel):
    def finalize_options(self):
        super().finalize_options()
        self.root_is_pure = False

    def get_tag(self):
        if OFFLINE:
            tag = f"cp{{sys.version_info.major}}{{sys.version_info.minor}}"
            return tag, tag, "win_amd64"
        return "py3", "none", "win_amd64"


setup(cmdclass={{"bdist_wheel": bdist_wheel}})
''',
        encoding="utf-8",
    )


def build_wheel(project: Path, output: Path, python: str) -> Path:
    output.mkdir(parents=True, exist_ok=True)
    build_output = Path(tempfile.mkdtemp(prefix="afw-out-"))
    env = os.environ.copy()
    env["PIP_NO_INDEX"] = "1"
    try:
        proc = subprocess.run(
            [python, "-m", "pip", "wheel", str(project), "--no-deps", "--no-build-isolation",
             "--disable-pip-version-check", "-w", str(build_output)],
            cwd=str(ROOT), env=env, text=True, capture_output=True,
        )
        if proc.returncode != 0:
            sys.stderr.write(proc.stdout)
            sys.stderr.write(proc.stderr)
            raise RuntimeError(f"wheel build failed for {project}")
        produced = sorted(build_output.glob("*.whl"), key=lambda p: p.stat().st_mtime, reverse=True)
        if not produced:
            raise RuntimeError(f"no wheel produced for {project}")
        target = output / produced[0].name
        shutil.copyfile(produced[0], target)
        return target
    finally:
        remove_tree(build_output)


def has_wheel_tools(python: str) -> bool:
    proc = subprocess.run(
        [python, "-c", "import setuptools; import wheel; print('ok')"],
        text=True, capture_output=True,
    )
    return proc.returncode == 0


def choose_build_python(explicit: str | None) -> str:
    candidates = []
    if explicit:
        candidates.append(explicit)
    env_python = os.environ.get("AF_BUILD_PYTHON")
    if env_python:
        candidates.append(env_python)
    candidates.extend([
        str(ROOT / ".venv" / "Scripts" / "python.exe"),
        sys.executable,
    ])
    for candidate in candidates:
        if candidate != sys.executable and not Path(candidate).exists():
            continue
        if has_wheel_tools(candidate):
            return candidate
    raise RuntimeError(
        "No build Python with setuptools and wheel found; pass --python PATH "
        "or set AF_BUILD_PYTHON"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", default=project_version())
    parser.add_argument("--python", help="Python interpreter used for pip wheel (default: .venv if usable, else current Python)")
    parser.add_argument("--model")
    parser.add_argument("--autoit")
    parser.add_argument("--output-dir", default=str(ROOT / "dist"))
    args = parser.parse_args()

    model = find_model(args.model)
    autoit = find_autoit(args.autoit)
    build_python = choose_build_python(args.python)
    print("build Python:", build_python)
    output = Path(args.output_dir).resolve()
    # Keep the staging prefix short so deeply nested vendored files stay
    # below Windows' legacy MAX_PATH limit during setuptools builds.
    work = Path(tempfile.mkdtemp(prefix="afw-"))

    standard_project = work / "standard-project"
    prepare_project(standard_project, args.version, RUNTIME_DEPENDENCIES, False, model, autoit)
    standard_wheel = build_wheel(standard_project, output, build_python)
    print(f"standard wheel: {standard_wheel} ({standard_wheel.stat().st_size / 1024 / 1024:.1f} MB)")

    offline_version = f"{args.version}+offline"
    offline_project = work / "offline-project"
    prepare_project(offline_project, offline_version, [], True, model, autoit)
    offline_wheel = build_wheel(offline_project, output, build_python)
    inject_vendored_dependencies(offline_wheel)
    print(f"offline wheel:  {offline_wheel} ({offline_wheel.stat().st_size / 1024 / 1024:.1f} MB)")

    # Remove the very large staging tree; the wheels are the deliverables.
    remove_tree(work)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
