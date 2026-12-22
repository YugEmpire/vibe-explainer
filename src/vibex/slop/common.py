"""Checks for any text file: placeholders, hard-coded secrets, unused dependencies."""

from __future__ import annotations

import json
import re
from pathlib import PurePosixPath

from .. import git
from ..models import ChangeSet, Finding

# Notes like TODO only count inside a comment, so a word in a string, a regex or an
# HTML placeholder="" attribute is never flagged.
_NOTE_RE = re.compile(
    r"\b(TODO|FIXME|XXX|HACK)\b|\bplaceholder\b|not (yet )?implemented|implement (this|me)|"
    r"dummy data|fake data|mock data",
    re.IGNORECASE,
)
# Stand-in text that is a problem wherever it appears, comment or not.
_STANDIN_RE = re.compile(r"lorem ipsum|your[-_ ]api[-_ ]key[-_ ]here|replace[-_ ]with[-_ ]your", re.IGNORECASE)

_DOC_EXT = {".md", ".mdx", ".markdown", ".txt", ".rst", ".adoc"}
_COMMENT_TOKENS = {
    ".py": ("#",), ".rb": ("#",), ".sh": ("#",), ".yml": ("#",), ".yaml": ("#",), ".toml": ("#",),
    ".sql": ("--",), ".lua": ("--",), ".html": ("<!--",), ".vue": ("//", "/*", "<!--"),
    ".svelte": ("//", "/*", "<!--"), ".css": ("/*",), ".scss": ("//", "/*"),
}
_DEFAULT_COMMENT = ("//", "/*", "#")


def comment_start(line: str, tokens: tuple[str, ...]) -> int:
    """Index where a comment starts on this line (outside quotes), or -1.
    Lines that continue a block comment (starting with *) count from the start."""
    stripped = line.lstrip()
    if stripped.startswith(("*", "*/")) and "/*" in tokens:
        return len(line) - len(stripped)
    quote = ""
    i = 0
    while i < len(line):
        ch = line[i]
        if quote:
            if ch == "\\":
                i += 2
                continue
            if ch == quote:
                quote = ""
        elif ch in "\"'`":
            quote = ch
        else:
            for tok in tokens:
                if line.startswith(tok, i):
                    if tok == "#" and i > 0 and line[i - 1] in "&$":  # &#39; and $# are not comments
                        continue
                    return i
        i += 1
    return -1


def placeholder_at(path: str, text: str) -> bool:
    suffix = PurePosixPath(path).suffix.lower()
    if suffix in _DOC_EXT or PurePosixPath(path).name.upper().startswith(("CHANGELOG", "README")):
        return False
    if _STANDIN_RE.search(text):
        return True
    m = _NOTE_RE.search(text)
    if not m:
        return False
    start = comment_start(text, _COMMENT_TOKENS.get(suffix, _DEFAULT_COMMENT))
    return start != -1 and any(mm.start() >= start for mm in _NOTE_RE.finditer(text))


SECRET_PATTERNS = [
    re.compile(r"sk-ant-[A-Za-z0-9_\-]{20,}"),
    re.compile(r"sk-(?:proj-)?[A-Za-z0-9_\-]{20,}"),
    re.compile(r"[sr]k_(?:live|test)_[A-Za-z0-9]{16,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"gh[pousr]_[A-Za-z0-9]{30,}"),
    re.compile(r"xox[abpr]-[A-Za-z0-9\-]{10,}"),
    re.compile(r"AIza[0-9A-Za-z_\-]{35}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(
        r"""(?i)\b(?:api[_-]?key|secret|password|passwd|token|auth)\b\s*[:=]\s*['"][^'"\s]{8,}['"]"""
    ),
    re.compile(  # NAME_KEY = "long value with a digit", e.g. STRIPE_KEY = "..."
        r"""(?i)\b\w*(?:key|secret|token|password)\w*\s*[:=]\s*['"](?=[^'"\s]*\d)[^'"\s]{16,}['"]"""
    ),
]

_LOCKFILES = {"package.json", "package-lock.json", "yarn.lock", "pnpm-lock.yaml", "bun.lockb",
              "requirements.txt", "poetry.lock", "uv.lock", "Pipfile.lock"}


def mask_secrets(text: str) -> str:
    """Replace anything that looks like a secret with a masked version."""
    def _mask(m: re.Match) -> str:
        s = m.group(0)
        return s[:4] + "…[hidden]" if len(s) > 8 else "[hidden]"
    for rx in SECRET_PATTERNS:
        text = rx.sub(_mask, text)
    return text


def _is_text_change(f) -> bool:
    return not f.binary and f.status != "deleted"


def scan(changes: ChangeSet, ids) -> list[Finding]:
    findings: list[Finding] = []
    for f in changes.files:
        if not _is_text_change(f):
            continue
        name = PurePosixPath(f.path).name
        for h in f.hunks:
            for ln in h.lines:
                if ln.kind != "add" or ln.new_no is None:
                    continue
                if any(rx.search(ln.text) for rx in SECRET_PATTERNS):
                    findings.append(Finding(
                        id=ids(), kind="hardcoded_secret", file=f.path, line=ln.new_no, symbol="",
                        evidence="This line seems to contain a password or secret key written straight into the code.",
                        safety="keep",
                        reason="Don't just delete it: move it to a .env file or your host's secret settings, "
                               "and replace the key if this code was ever shared or pushed.",
                    ))
                elif name not in _LOCKFILES and placeholder_at(f.path, ln.text):
                    findings.append(Finding(
                        id=ids(), kind="placeholder", file=f.path, line=ln.new_no, symbol="",
                        evidence="This line is a note or stand-in for unfinished work.",
                        safety="check_first",
                        reason="The AI left something unfinished or fake here.",
                    ))
        if name == "package.json":
            findings.extend(_unused_npm_deps(changes, f, ids))
        elif name == "requirements.txt":
            findings.extend(_unused_pip_deps(changes, f, ids))
    return findings


def _scripts_text(root: str, rel: str) -> str:
    text = git.read_file(root, rel) or ""
    try:
        return json.dumps(json.loads(text).get("scripts", {}))
    except (ValueError, AttributeError):
        return ""


def _unused_npm_deps(changes: ChangeSet, f, ids) -> list[Finding]:
    out: list[Finding] = []
    scripts = _scripts_text(changes.repo_root, f.path)
    for h in f.hunks:
        for ln in h.lines:
            if ln.kind != "add":
                continue
            m = re.match(r'\s*"(@?[\w.\-/]+)"\s*:\s*"[~^<>=*\d.\w:/\-#+ |]*"\s*,?\s*$', ln.text)
            if not m:
                continue
            pkg = m.group(1)
            if pkg.startswith("@types/") or pkg in ("name", "version", "main", "type", "private",
                                                     "description", "license", "module", "types"):
                continue
            if pkg in scripts:
                continue
            hits = git.files_mentioning(changes.repo_root, pkg, ignore=changes.ignore_paths)
            if hits is None:
                continue
            others = [p for p in hits if PurePosixPath(p).name not in _LOCKFILES]
            if not others:
                out.append(Finding(
                    id=ids(), kind="unused_dependency", file=f.path, line=ln.new_no or 0, symbol=pkg,
                    evidence=f"The package `{pkg}` was added, but no file in your project uses it.",
                    safety="check_first",
                    reason="Unused packages make installs slower and bigger; some tools are used "
                           "only from config files, so check before removing.",
                ))
    return out


def _unused_pip_deps(changes: ChangeSet, f, ids) -> list[Finding]:
    out: list[Finding] = []
    for h in f.hunks:
        for ln in h.lines:
            if ln.kind != "add":
                continue
            m = re.match(r"\s*([A-Za-z0-9][A-Za-z0-9._\-]*)", ln.text)
            if not m or ln.text.strip().startswith(("#", "-")):
                continue
            pkg = m.group(1)
            module = pkg.lower().replace("-", "_")
            hits = git.files_mentioning(changes.repo_root, module, ignore=changes.ignore_paths)
            if hits is None:
                continue
            others = [p for p in hits if PurePosixPath(p).name not in _LOCKFILES]
            if not others:
                out.append(Finding(
                    id=ids(), kind="unused_dependency", file=f.path, line=ln.new_no or 0, symbol=pkg,
                    evidence=f"The package `{pkg}` was added, but no file seems to import it.",
                    safety="check_first",
                    reason="Some packages are imported under a different name (for example "
                           "beautifulsoup4 is imported as bs4), so check before removing.",
                ))
    return out
