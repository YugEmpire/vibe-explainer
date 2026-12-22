"""Data contracts passed along the edges of the pipeline.

capture -> ChangeSet -> (slop scan -> Finding[]) -> explain -> Explanation -> verify -> render
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Literal

LineKind = Literal["add", "del", "ctx"]
Safety = Literal["safe_to_remove", "check_first", "keep"]


@dataclass
class DiffLine:
    kind: LineKind
    text: str
    old_no: int | None  # line number before the change (None for added lines)
    new_no: int | None  # line number after the change (None for removed lines)


@dataclass
class Hunk:
    old_start: int
    new_start: int
    lines: list[DiffLine] = field(default_factory=list)


@dataclass
class FileChange:
    path: str  # path after the change ("" if the file was deleted)
    old_path: str  # path before the change ("" if the file is new)
    status: Literal["added", "deleted", "modified", "renamed"]
    binary: bool = False
    hunks: list[Hunk] = field(default_factory=list)

    @property
    def display_path(self) -> str:
        return self.path or self.old_path

    def added_line_numbers(self) -> set[int]:
        return {
            ln.new_no
            for h in self.hunks
            for ln in h.lines
            if ln.kind == "add" and ln.new_no is not None
        }

    def added_code_line_numbers(self) -> set[int]:
        """Added lines that hold something (blank lines need no explanation)."""
        return {
            ln.new_no
            for h in self.hunks
            for ln in h.lines
            if ln.kind == "add" and ln.new_no is not None and ln.text.strip()
        }

    def new_side_line_numbers(self) -> set[int]:
        return {ln.new_no for h in self.hunks for ln in h.lines if ln.new_no is not None}

    def counts(self) -> tuple[int, int]:
        adds = sum(1 for h in self.hunks for ln in h.lines if ln.kind == "add")
        dels = sum(1 for h in self.hunks for ln in h.lines if ln.kind == "del")
        return adds, dels


@dataclass
class ChangeSet:
    prompts: list[str]
    files: list[FileChange]
    repo_root: str
    agent: str = "unknown"
    raw_diff: str = ""
    ignore_paths: list[str] = field(default_factory=list)  # e.g. the --diff-file itself

    def file(self, path: str) -> FileChange | None:
        for f in self.files:
            if f.display_path == path:
                return f
        return None


@dataclass
class Finding:
    id: str
    kind: str  # unused_import, never_called, swallowed_error, stub, duplicate, ...
    file: str
    line: int
    symbol: str
    evidence: str  # one short line of fact, written by code
    safety: Safety
    reason: str  # why that safety level, written by code
    plain_english: str = ""  # filled by the AI step, or by a template offline
    # For duplicates: the existing code this is a copy of.
    related_symbol: str = ""
    related_file: str = ""
    related_line: int = 0

    def to_dict(self) -> dict:
        return asdict(self)
