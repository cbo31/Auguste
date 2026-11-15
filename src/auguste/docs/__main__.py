"""CLI: `python -m auguste.docs build --hfs <path>`. No running Houdini needed."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import platformdirs

from auguste.docs.build import build

# $HFS itself, or the macOS application folder that contains it.
HFS_LAYOUTS = ("", "Frameworks/Houdini.framework/Versions/Current/Resources")


def docs_root() -> Path:
    """Per-user folder holding one docs corpus per Houdini version."""
    return Path(platformdirs.user_data_dir("auguste", appauthor=False)) / "docs"


def find_hfs(path: Path) -> Path:
    """Folder that contains `houdini/help`, from $HFS or a Houdini install folder."""
    for layout in HFS_LAYOUTS:
        if (path / layout / "houdini" / "help").is_dir():
            return path / layout
    sys.exit(f"No houdini/help folder under {path}. Pass --hfs <Houdini install folder>.")


def houdini_version(hfs: Path) -> str:
    """Version from the toolkit header, else from the install folder name."""
    header = hfs / "toolkit" / "include" / "SYS" / "SYS_Version.h"
    if header.is_file():
        match = re.search(r'SYS_VERSION_FULL\s+"([\d.]+)"', header.read_text(errors="replace"))
        if match:
            return match[1]
    match = re.search(r"(\d+\.\d+\.\d+)", str(hfs))
    return match[1] if match else "unknown"


def run_enrichment(hfs: Path, out_path: Path) -> None:
    """Dump real parameter names with hython (takes a licence for a minute or two)."""
    hython = hfs / "bin" / ("hython.exe" if os.name == "nt" else "hython")
    script = Path(__file__).with_name("enrich.py")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    print("Reading node types with hython...")
    result = subprocess.run([str(hython), str(script), str(out_path)], capture_output=True, text=True)
    if result.returncode != 0:  # hython prints many harmless warnings; show them only on failure
        sys.exit(f"hython failed:\n{result.stderr[-2000:]}")


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m auguste.docs")
    commands = parser.add_subparsers(dest="command", required=True)
    build_cmd = commands.add_parser("build", help="convert the installed Houdini help to Markdown")
    build_cmd.add_argument("--hfs", default=os.environ.get("HFS"), help="Houdini install folder (default: $HFS)")
    build_cmd.add_argument("--out", type=Path, help="output folder (default: per-user data folder)")
    build_cmd.add_argument("--enrich", action="store_true", help="run hython first to get real parameter names")
    args = parser.parse_args()
    if not args.hfs:
        sys.exit("Pass --hfs <Houdini install folder> or set $HFS.")

    hfs = find_hfs(Path(args.hfs).expanduser())
    version = houdini_version(hfs)
    out_dir = args.out or docs_root() / version
    enrich_path = out_dir.with_name(f"nodetypes-{version}.json")
    if args.enrich:
        run_enrichment(hfs, enrich_path)
    enrichment = json.loads(enrich_path.read_text("utf-8")) if enrich_path.is_file() else None

    start = time.perf_counter()
    stats = build(hfs / "houdini" / "help", out_dir, version, enrichment)
    print(f"Houdini {version} docs -> {out_dir} ({time.perf_counter() - start:.0f}s)")
    print(f"  pages: {stats['pages']}  ({stats['chars'] / 1e6:.1f} MB, ~{stats['tokens'] / 1e6:.1f}M tokens)")
    print(f"  node cards: {stats['cards']}  (~{stats['card_tokens'] // max(stats['cards'], 1)} tokens each)")
    print(f"  parameters with an internal name: {stats['parms_named']}/{stats['parms']}")
    if not enrichment:
        print("  tip: add --enrich to fill missing parameter names with hython")


if __name__ == "__main__":
    main()
