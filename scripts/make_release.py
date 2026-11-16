"""Build the drop-in release: `dist/auguste-<version>.zip`.

    python scripts/make_release.py

The zip holds `auguste.json` and the `Auguste` folder. The user unzips both into their
Houdini packages folder and restarts Houdini:
  Windows  Documents/houdini22.0/packages
  macOS    ~/Library/Preferences/houdini/22.0/packages
  Linux    ~/houdini22.0/packages
"""

import json
import shutil
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT / "src"))

from auguste.install import RELEASE_ROOT, package  # noqa: E402

SHIPPED = ("houdini", "src/auguste", "README.md", "LICENCE.md")
SKIPPED = shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store")


def main() -> None:
    version = tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))["project"]["version"]
    stage = ROOT / "dist" / f"auguste-{version}"
    shutil.rmtree(stage, ignore_errors=True)
    for item in SHIPPED:
        source, target = ROOT / item, stage / "Auguste" / item
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(source, target, ignore=SKIPPED) if source.is_dir() else shutil.copy2(source, target)
    (stage / "Auguste" / "examples").mkdir()  # where the user's example scenes go by default
    (stage / "auguste.json").write_text(json.dumps(package(RELEASE_ROOT), indent=4) + "\n", "utf-8")
    archive = shutil.make_archive(str(stage), "zip", stage)
    print(f"{archive}\nUnzip into the Houdini packages folder, then restart Houdini.")


if __name__ == "__main__":
    main()
