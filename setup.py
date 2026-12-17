"""Setuptools hook that marks the wheel as Windows x64-only.

AutoIt Flow is a pure-Python package, but the wheel bundles Windows x64
native runtime DLLs, so it must not be published as a universal
``py3-none-any`` wheel.
"""

from setuptools import setup
from wheel.bdist_wheel import bdist_wheel as _bdist_wheel


class bdist_wheel(_bdist_wheel):
    def finalize_options(self):
        super().finalize_options()
        self.root_is_pure = False

    def get_tag(self):
        # Python code is version-independent (py3), but the bundled DLLs are
        # Windows x64.
        return "py3", "none", "win_amd64"


setup(cmdclass={"bdist_wheel": bdist_wheel})
