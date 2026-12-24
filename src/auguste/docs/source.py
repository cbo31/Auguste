"""Read the installed Houdini help: `$HFS/houdini/help` zip archives and loose pages."""

from __future__ import annotations

import posixpath
import re
import zipfile
from pathlib import Path

# Top-level help folders that are not about using Houdini itself.
SKIPPED_TOP = {
    "licenses", "licensing", "images", "videos", "files", "examples",
    "unity", "unreal", "maya", "3dsmax", "hqueue", "news",
}  # fmt: skip
EXAMPLE_FILES = (".hda", ".otl", ".hip")


class HelpSource:
    """Maps page ids (`nodes/sop/scatter`) to the wiki text of the installed help."""

    def __init__(self, help_dir: Path):
        self.help_dir = help_dir
        self._zips: dict[str, zipfile.ZipFile] = {}
        self._pages: dict[str, tuple[str | None, str]] = {}  # id -> (zip name, member/path)
        for archive in sorted(help_dir.glob("*.zip")):
            if archive.stem in SKIPPED_TOP:
                continue
            self._zips[archive.stem] = zipfile.ZipFile(archive)
            for member in self._zips[archive.stem].namelist():
                if member.endswith(".txt"):
                    self._pages[f"{archive.stem}/{member[:-4]}"] = (archive.stem, member)
        for folder in sorted(p for p in help_dir.iterdir() if p.is_dir()):
            if folder.name in SKIPPED_TOP:
                continue
            for path in sorted(folder.rglob("*.txt")):
                page_id = path.relative_to(help_dir).with_suffix("").as_posix()
                self._pages.setdefault(page_id, (None, str(path)))

    def page_ids(self) -> list[str]:
        """Ids of real pages; `_name` files are include fragments, not pages."""
        return sorted(i for i in self._pages if not any(p.startswith("_") for p in i.split("/")))

    def read(self, page_id: str) -> str | None:
        if page_id not in self._pages:
            return None
        archive, member = self._pages[page_id]
        raw = self._zips[archive].read(member) if archive else Path(member).read_bytes()
        return raw.decode("utf-8-sig", "replace")

    def resolve(self, target: str, from_id: str) -> str | None:
        """Page id for a link/include path written in page `from_id`."""
        if not target:
            return from_id
        base = "" if target.startswith("/") else posixpath.dirname(from_id)
        page_id = posixpath.normpath(posixpath.join(base, target.strip("/")))
        page_id = page_id.removesuffix(".txt")
        for candidate in (page_id, f"{page_id}/index"):
            if candidate in self._pages:
                return candidate
        return None

    def examples(self, page_id: str) -> list[tuple[str, str, str]]:
        """(name, file path relative to the help dir, description) of a node's example files."""
        folder = self.help_dir / "examples" / page_id
        if not folder.is_dir():
            return []
        found = []
        for path in sorted(folder.iterdir()):
            if path.suffix.lower() not in EXAMPLE_FILES:
                continue
            notes = path.with_suffix(".txt")
            text = notes.read_text("utf-8", "replace") if notes.is_file() else ""
            lines = [ln.strip() for ln in text.splitlines() if not re.match(r"\s*[#=]", ln)]
            description = " ".join(" ".join(lines).split())
            found.append((path.stem, path.relative_to(self.help_dir).as_posix(), description))
        return found
