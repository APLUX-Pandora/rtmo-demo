import shutil
from pathlib import Path
from setuptools import find_packages, setup
from setuptools.command.build_py import build_py as _build_py

HERE = Path(__file__).resolve().parent
VERSION = (HERE / "VERSION").read_text().strip()


class build_py(_build_py):
    def run(self):
        super().run()
        src_lib = HERE / "lib"
        dst_lib = Path(self.build_lib) / "pandora_rtmo" / "_lib"
        if dst_lib.exists():
            shutil.rmtree(dst_lib)
        shutil.copytree(src_lib, dst_lib)


setup(
    name="pandora-rtmo",
    version=VERSION,
    packages=find_packages(where="python"),
    package_dir={"": "python"},
    include_package_data=True,
    cmdclass={"build_py": build_py},
)
