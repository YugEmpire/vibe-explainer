"""JavaScript / TypeScript slop checks.

v1 uses careful pattern matching rather than a full parser, so every rule here
leans towards "check first" unless the evidence is unambiguous.
"""

from __future__ import annotations

import re
from pathlib import PurePosixPath

from .. import git
from ..models import ChangeSet, FileChange, Finding

JS_EXT = {".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs"}

_IMPORT_RE = re.compile(
    r"^[ \t]*import\s+(?P<type>type\s+)?(?P<clause>[^'\";]*?)\s+from\s+['\"](?P<src>[^'\"]+)['\"]",
    re.MULTILINE | re.DOTALL,
)
_FUNC_RE = re.compile(
    r"^[ \t]*(?P<export>export\s+)?(?P<default>default\s+)?(?:async\s+)?function\s*\*?\s*(?P<name>[A-Za-z_$][\w$]*)\s*\(",
)
_ARROW_RE = re.compile(
    r"^[ \t]*(?P<export>export\s+)?(?:const|let|var)\s+(?P<name>[A-Za-z_$][\w$]*)\s*(?::[^=]+)?=\s*(?:async\s*)?(?:\([^)]*\)|[A-Za-z_$][\w$]*)\s*(?::\s*[^=]+)?=>",
)
_EMPTY_CATCH_RE = re.compile(r"catch\s*(?:\([^)]*\))?\s*\{(?:\s|//[^\n]*\n|/\*.*?\*/)*\}", re.DOTALL)
_PROMISE_CATCH_RE = re.compile(r"\.catch\(\s*(?:\(\s*\w*\s*\)|\w+)\s*=>\s*(?:\{\s*\}|null|undefined)\s*\)")
_CONSOLE_RE = re.compile(r"\bconsole\.(log|debug)\s*\(")

# Names frameworks call on their own (Next.js, Remix, SvelteKit, route handlers...)
_FRAMEWORK_NAMES = {
    "getServerSideProps", "getStaticProps", "getStaticPaths", "generateMetadata",
    "generateStaticParams", "loader", "action", "middleware", "load", "handler",
    "GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS", "default",
}


def _is_js(f: FileChange) -> bool:
    return not f.binary and f.status != "deleted" and PurePosixPath(f.path).suffix in JS_EXT


def _line_of(text: str, index: int) -> int:
    return text.count("\n", 0, index) + 1


def _bound_names(clause: str) -> list[str]:
    names: list[str] = []
    clause = clause.strip()
    braces = re.search(r"\{(.*)\}", clause, re.DOTALL)
    if braces:
        for part in braces.group(1).split(","):
            part = re.sub(r"^\s*type\s+", "", part.strip())
            if not part:
                continue
            names.append(part.split(" as ")[-1].strip())
        clause = clause[: braces.start()] + clause[braces.end():]
    star = re.search(r"\*\s+as\s+([A-Za-z_$][\w$]*)", clause)
    if star:
        names.append(star.group(1))
        clause = clause[: star.start()] + clause[star.end():]
    for part in clause.split(","):
        part = part.strip()
        if re.fullmatch(r"[A-Za-z_$][\w$]*", part):
            names.append(part)
    return [n for n in names if re.fullmatch(r"[A-Za-z_$][\w$]*", n)]


def scan(changes: ChangeSet, ids) -> list[Finding]:
    findings: list[Finding] = []
    for f in changes.files:
        if not _is_js(f):
            continue
        added = f.added_line_numbers()
        if not added:
            continue
        text = git.read_file(changes.repo_root, f.path)
        if text is None:
            continue
        lines = text.splitlines()

        # 1. Imports nothing uses
        for m in _IMPORT_RE.finditer(text):
            start_line = _line_of(text, m.start())
            end_line = _line_of(text, m.end())
            if not any(n in added for n in range(start_line, end_line + 1)):
                continue
            rest = text[: m.start()] + text[m.end():]
            for name in _bound_names(m.group("clause")):
                if re.search(rf"(?<![\w$.]){re.escape(name)}(?![\w$])", rest):
                    continue
                jsx_runtime = name == "React"
                findings.append(Finding(
                    id=ids(), kind="unused_import", file=f.path, line=start_line, symbol=name,
                    evidence=f"`{name}` is imported from '{m.group('src')}' but never used in this file.",
                    safety="check_first" if jsx_runtime else "safe_to_remove",
                    reason=("Older React setups need React imported for JSX to work."
                            if jsx_runtime else "Nothing in this file uses it."),
                ))

        for no in sorted(added):
            if no - 1 >= len(lines):
                continue
            line = lines[no - 1]
            # 2. Functions nothing calls
            m = _FUNC_RE.match(line) or _ARROW_RE.match(line)
            if m:
                name = m.group("name")
                exported = bool(m.group("export"))
                is_default = "default" in m.groupdict() and bool(m.groupdict().get("default"))
                if not is_default and name not in _FRAMEWORK_NAMES:
                    refs = git.count_word_outside(changes.repo_root, name, skip=(f.path, no))
                    if refs == 0:
                        findings.append(Finding(
                            id=ids(), kind="never_called", file=f.path, line=no, symbol=name,
                            evidence=f"The function `{name}` is defined here but never used anywhere.",
                            safety="check_first" if exported else "safe_to_remove",
                            reason=("Nothing in your project uses it, but it is exported, so a framework or another project could."
                                    if exported else "Nothing else in your project mentions it."),
                        ))
            # 3. Leftover debug printing
            if _CONSOLE_RE.search(line):
                alone = re.fullmatch(r"\s*console\.(log|debug)\(.*\);?\s*", line) is not None
                findings.append(Finding(
                    id=ids(), kind="debug_leftover", file=f.path, line=no, symbol="console.log",
                    evidence="A console.log line prints to the developer console.",
                    safety="safe_to_remove" if alone else "check_first",
                    reason=("It only prints debugging text; the app works the same without it."
                            if alone else "It's mixed into other code on the same line, so remove it carefully."),
                ))

        # 4. Errors that disappear silently
        for rx in (_EMPTY_CATCH_RE, _PROMISE_CATCH_RE):
            for m in rx.finditer(text):
                line_no = _line_of(text, m.start())
                if line_no in added:
                    findings.append(Finding(
                        id=ids(), kind="swallowed_error", file=f.path, line=line_no, symbol="catch",
                        evidence="If something goes wrong here, the error is caught and ignored.",
                        safety="check_first",
                        reason="Problems vanish without a trace, which makes bugs very hard to find.",
                    ))
    return findings
