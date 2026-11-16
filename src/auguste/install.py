"""Write the Houdini package file that makes Auguste available in Houdini.

    python -m auguste.install <houdini packages folder>

Example folder: ~/Library/Preferences/houdini/22.0/packages (macOS),
~/houdini22.0/packages (Linux), Documents/houdini22.0/packages (Windows).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


def package() -> dict:
    """Package definition: Python paths for the panel and the logic, shelf and panel files."""
    return {
        "env": [
            {"AUGUSTE": REPO_ROOT.as_posix()},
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
