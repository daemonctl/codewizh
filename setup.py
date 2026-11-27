import os
import platform as host
import subprocess
import sys
from pathlib import Path

from setuptools import setup
from setuptools.command.build_py import build_py
from setuptools.command.bdist_wheel import bdist_wheel

ROOT = Path(__file__).resolve().parent


class BuildLanguages(build_py):
    def run(self):
        super().run()
        subprocess.run(
            [
                sys.executable,
                str(ROOT / "tools/build_native.py"),
                str(Path(self.build_lib).resolve() / "codewizh/_native"),
            ],
            check=True,
        )


class PlatformWheel(bdist_wheel):
    def finalize_options(self):
        super().finalize_options()
        self.root_is_pure = False
        if os.environ.get("CODEWIZH_WHEEL_BUILD"):
            self.build_number = os.environ["CODEWIZH_WHEEL_BUILD"]

    def get_tag(self):
        osname = os.environ.get("GOOS") or {"Darwin": "darwin", "Linux": "linux"}.get(host.system())
        machine = os.environ.get("GOARCH") or {
            "arm64": "arm64",
            "aarch64": "arm64",
            "x86_64": "amd64",
        }.get(host.machine())
        tags = {
            ("darwin", "arm64"): "macosx_13_0_arm64",
            ("linux", "arm64"): "manylinux_2_28_aarch64",
            ("linux", "amd64"): "manylinux_2_28_x86_64",
        }
        if (osname, machine) not in tags:
            raise ValueError(f"Unsupported native worker platform: {osname}/{machine}")
        return "py3", "none", tags[osname, machine]


setup(cmdclass={"build_py": BuildLanguages, "bdist_wheel": PlatformWheel})
