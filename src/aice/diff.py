"""Node 2 (code): turn a unified git diff into FileChange objects.

Works on any unified diff, so other agents and a GitHub app can reuse it.
"""

from __future__ import annotations

import re

from .models import DiffLine, FileChange, Hunk

_HUNK_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


def _unquote(path: str) -> str:
    """Undo git's C-style quoting ("a/caf\\303\\251.py")."""
    path = path.strip()
    if len(path) >= 2 and path[0] == '"' and path[-1] == '"':
        raw = path[1:-1].encode("latin-1", "backslashreplace").decode("unicode_escape")
        try:
            path = raw.encode("latin-1").decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            path = raw
    return path


def _strip_prefix(path: str) -> str:
    path = _unquote(path)
    if path == "/dev/null":
        return ""
    if path[:2] in ("a/", "b/"):
        return path[2:]
    return path


def parse_unified_diff(text: str) -> list[FileChange]:
    files: list[FileChange] = []
    cur: FileChange | None = None
    hunk: Hunk | None = None
    old_no = new_no = 0

    for line in text.splitlines():
        if line.startswith("diff --git "):
            cur = FileChange(path="", old_path="", status="modified")
            files.append(cur)
            hunk = None
            # Fallback paths in case there are no ---/+++ lines (binary, mode-only).
            m = re.match(r'^diff --git ("?a/.*?"?) ("?b/.*"?)$', line)
            if m:
                cur.old_path = _strip_prefix(m.group(1))
                cur.path = _strip_prefix(m.group(2))
            continue
        if cur is None:
            continue
        if hunk is None:
            if line.startswith("new file mode"):
                cur.status = "added"
                cur.old_path = ""
            elif line.startswith("deleted file mode"):
                cur.status = "deleted"
                cur.path = ""
            elif line.startswith("rename from "):
                cur.status = "renamed"
                cur.old_path = _unquote(line[len("rename from "):])
            elif line.startswith("rename to "):
                cur.status = "renamed"
                cur.path = _unquote(line[len("rename to "):])
            elif line.startswith("Binary files ") or line.startswith("GIT binary patch"):
                cur.binary = True
            elif line.startswith("--- "):
                cur.old_path = _strip_prefix(line[4:])
            elif line.startswith("+++ "):
                cur.path = _strip_prefix(line[4:])
        m = _HUNK_RE.match(line)
        if m:
            old_no, new_no = int(m.group(1)), int(m.group(3))
            hunk = Hunk(old_start=old_no, new_start=new_no)
            cur.hunks.append(hunk)
            continue
        if hunk is None:
            continue
        if line.startswith("+"):
            hunk.lines.append(DiffLine("add", line[1:], None, new_no))
            new_no += 1
        elif line.startswith("-"):
            hunk.lines.append(DiffLine("del", line[1:], old_no, None))
            old_no += 1
        elif line.startswith(" ") or line == "":
            hunk.lines.append(DiffLine("ctx", line[1:], old_no, new_no))
            old_no += 1
            new_no += 1
        # "\ No newline at end of file" and anything else is ignored.

    for f in files:
        if f.status == "modified" and not f.old_path and f.path:
            f.status = "added"
        elif f.status == "modified" and f.old_path and not f.path:
            f.status = "deleted"
    return files


def numbered_diff(files: list[FileChange], max_chars: int | None = None) -> tuple[str, list[str]]:
    """Render the diff with explicit new-side line numbers for the AI.

    Returns (text, skipped_paths). Files are never cut in half: a file that would
    pass max_chars is left out whole and named in skipped_paths, so the report can
    say so instead of silently explaining part of it.
    """
    out: list[str] = []
    skipped: list[str] = []
    total = 0
    for f in files:
        block = [f"### FILE {f.display_path} ({f.status})"]
        if f.binary:
            block.append("(binary file, contents not shown)")
        for h in f.hunks:
            block.append("@@")
            for ln in h.lines:
                if ln.kind == "add":
                    block.append(f"+{ln.new_no:>5} | {ln.text}")
                elif ln.kind == "del":
                    block.append(f"-  old | {ln.text}")
                else:
                    block.append(f" {ln.new_no:>5} | {ln.text}")
        chunk = "\n".join(block) + "\n"
        if max_chars is not None and total + len(chunk) > max_chars:
            skipped.append(f.display_path)
            continue
        out.append(chunk)
        total += len(chunk)
    return "\n".join(out), skipped
