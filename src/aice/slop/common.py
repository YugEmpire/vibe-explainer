"""Checks for any text file: placeholders, hard-coded secrets, unused dependencies."""

from __future__ import annotations

import json
import re
from pathlib import PurePosixPath

from .. import git
from ..models import ChangeSet, Finding

_PLACEHOLDER_RE = re.compile(
    r"\b(TODO|FIXME|XXX|HACK)\b|placeholder|lorem ipsum|your[-_ ]api[-_ ]key|"
    r"not (yet )?implemented|implement (this|me)|dummy data|fake data|mock data",
    re.IGNORECASE,
)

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
                elif name not in _LOCKFILES and _PLACEHOLDER_RE.search(ln.text):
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
            hits = git.files_mentioning(changes.repo_root, pkg)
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
            hits = git.files_mentioning(changes.repo_root, module)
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
