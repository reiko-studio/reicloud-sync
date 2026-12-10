"""Record when the wheel was built so test builds can be distinguished."""

import os
from datetime import UTC, datetime
from pathlib import Path

from setuptools import setup
from setuptools.command.build_py import build_py


class BuildPy(build_py):
    def run(self):
        super().run()
        # Honor the standard timestamp override for reproducible builds.
        epoch = os.environ.get("SOURCE_DATE_EPOCH")
        timestamp = datetime.now(UTC) if epoch is None else datetime.fromtimestamp(int(epoch), UTC)
        stamp = timestamp.isoformat(timespec="seconds").replace("+00:00", "Z")
        target = Path(self.build_lib) / "reicloud_sync" / "_build_info.py"
        target.write_text(f"BUILD_TIMESTAMP = {stamp!r}\n", encoding="utf-8")


setup(cmdclass={"build_py": BuildPy})
