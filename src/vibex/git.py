"""Git plumbing. Snapshots never touch the user's staging area or branches.

A snapshot is a git *tree* of the whole working folder (tracked + untracked,
.gitignore respected), built with a throwaway index file. Two snapshots can then
be diffed exactly, whatever the agent did in between.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from .errors import VibexError, GitMissing, NotAGitRepo

EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"  # git's built-in empty tree


def _git(args: list[str], cwd: str, env: dict | None = None, check: bool = True) -> str:
    if shutil.which("git") is None:
        raise GitMissing()
    full_env = dict(os.environ)
    full_env.update({"GIT_OPTIONAL_LOCKS": "0", "LC_ALL": "C"})
    if env:
        full_env.update(env)
    proc = subprocess.run(
        ["git", "-c", "core.quotePath=false", *args],
        cwd=cwd,
        env=full_env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if check and proc.returncode != 0:
        raise VibexError(f"git {' '.join(args[:2])} failed: {proc.stderr.strip()}")
    return proc.stdout


def repo_root(path: str) -> str:
    if shutil.which("git") is None:
        raise GitMissing()
    proc = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"],
        cwd=path,
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise NotAGitRepo(path)
    return proc.stdout.strip()


def has_head(root: str) -> bool:
    proc = subprocess.run(
        ["git", "rev-parse", "--verify", "-q", "HEAD"], cwd=root, capture_output=True
    )
    return proc.returncode == 0


def snapshot(root: str) -> str:
    """Return the tree id of the working folder as it is right now."""
    fd, index_path = tempfile.mkstemp(prefix="vibex-index-")
    os.close(fd)
    os.unlink(index_path)  # git wants to create the index file itself
    env = {"GIT_INDEX_FILE": index_path}
    try:
        if has_head(root):
            _git(["read-tree", "HEAD"], root, env)
        _git(["add", "-A", "--", "."], root, env)
        return _git(["write-tree"], root, env).strip()
    finally:
        if os.path.exists(index_path):
            os.unlink(index_path)


def diff_trees(root: str, before: str, after: str) -> str:
    return _git(
        ["diff", "--no-color", "--no-ext-diff", "-M", "-U3", before, after], root
    )


def resolve_tree(root: str, ref: str) -> str:
    return _git(["rev-parse", f"{ref}^{{tree}}"], root).strip()


# Never count these as "code that uses something": our reports, and saved diffs/patches,
# which mention every changed name.
_EXCLUDES = [":(exclude).explainer", ":(exclude,glob)**/*.diff", ":(exclude,glob)**/*.patch"]


def _excludes(ignore=()) -> list[str]:
    return _EXCLUDES + [f":(exclude,literal){p}" for p in ignore if p]


def count_word_outside(root: str, word: str, skip: tuple | None = None, ignore=()) -> int:
    """Count lines in the working folder (tracked + untracked, not ignored)
    that mention `word` as a whole word. `skip` = (path, line) or (path, first, last)
    lines to ignore (the definition itself); `ignore` = extra paths to leave out."""
    proc = subprocess.run(
        ["git", "-c", "core.quotePath=false", "grep", "-n", "-w", "-I",
         "--untracked", "-F", "-e", word, "--", ".", *_excludes(ignore)],
        cwd=root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode not in (0, 1):
        return -1  # unknown
    count = 0
    for line in proc.stdout.splitlines():
        parts = line.split(":", 2)
        if len(parts) < 3:
            continue
        if skip and parts[0] == skip[0] and parts[1].isdigit() \
                and skip[1] <= int(parts[1]) <= (skip[2] if len(skip) > 2 and skip[2] else skip[1]):
            continue
        count += 1
    return count


def read_file(root: str, rel: str) -> str | None:
    p = Path(root) / rel
    try:
        if p.stat().st_size > 2_000_000:
            return None
        return p.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def exclude_folder(root: str, name: str = ".explainer/") -> None:
    """Keep our own reports out of the user's commits (local-only exclude)."""
    git_dir = _git(["rev-parse", "--git-dir"], root).strip()
    exclude = Path(root) / git_dir / "info" / "exclude"
    exclude.parent.mkdir(parents=True, exist_ok=True)
    existing = exclude.read_text(encoding="utf-8") if exclude.exists() else ""
    if name not in existing.splitlines():
        with exclude.open("a", encoding="utf-8") as fh:
            if existing and not existing.endswith("\n"):
                fh.write("\n")
            fh.write(name + "\n")


def files_mentioning(root: str, text: str, ignore=()) -> list[str] | None:
    """Files in the working folder that contain `text` (plain substring).
    None if the search itself failed."""
    proc = subprocess.run(
        ["git", "-c", "core.quotePath=false", "grep", "-l", "-I", "--untracked",
         "-F", "-e", text, "--", ".", *_excludes(ignore)],
        cwd=root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode not in (0, 1):
        return None
    return [p for p in proc.stdout.splitlines() if p]


def list_files(root: str, suffixes: tuple[str, ...], limit: int = 400) -> list[str]:
    """Tracked and untracked (not ignored) files with these endings, at most `limit`."""
    proc = subprocess.run(
        ["git", "-c", "core.quotePath=false", "ls-files", "--cached", "--others", "--exclude-standard",
         "--", ".", ":(exclude).explainer"],
        cwd=root, capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    if proc.returncode != 0:
        return []
    out = [p for p in dict.fromkeys(proc.stdout.splitlines()) if p.lower().endswith(suffixes)]
    return out[:limit]
