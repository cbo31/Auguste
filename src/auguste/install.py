"""Write the Houdini package file that points Houdini at this copy of Auguste (development).

    python -m auguste.install <houdini packages folder>

Users do not need this: they drop the release (`auguste.json` and the `Auguste` folder,
made by `scripts/make_release.py`) in their Houdini packages folder.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
# In a release the package file finds the folder that sits next to it.
RELEASE_ROOT = "$HOUDINI_PACKAGE_PATH/Auguste"


def package(root: str = REPO_ROOT.as_posix()) -> dict:
    """Package definition: Python paths for the panel and the logic, shelf and panel files."""
    return {
        "env": [
            {"AUGUSTE": root},
            {"PYTHONPATH": {"value": ["$AUGUSTE/houdini/python", "$AUGUSTE/src"], "method": "append"}},
        ],
        "path": "$AUGUSTE/houdini",
    }


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    target = Path(sys.argv[1]).expanduser() / "auguste.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(package(), indent=4) + "\n", "utf-8")
    print(f"Wrote {target}. Restart Houdini, then add the Auguste shelf or open the Auguste pane tab.")


if __name__ == "__main__":
    main()
