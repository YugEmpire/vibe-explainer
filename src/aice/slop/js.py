"""JavaScript / TypeScript slop checks.

v1 uses careful pattern matching rather than a full parser, so every rule here
leans towards "check first" unless the evidence is unambiguous.
"""

from __future__ import annotations

import re
from pathlib import PurePosixPath

from .. import git
from .textcode import (blank_strings_and_comments, block_end_line, line_of, line_start, matching_brace,
                       normalise_body)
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


_BODY_START_RE = re.compile(
    r"(?:function\s*\*?\s*(?P<f>[A-Za-z_$][\w$]*)\s*\([^)]*\)\s*(?::[^{=]+)?\{)"
    r"|(?:(?:const|let|var)\s+(?P<a>[A-Za-z_$][\w$]*)\s*(?::[^=]+)?=\s*(?:async\s*)?\([^)]*\)\s*(?::[^=]+)?=>\s*\{)"
    r"|(?:^[ \t]+(?:async\s+|static\s+|private\s+|public\s+|protected\s+)*(?P<m>[A-Za-z_$][\w$]*)\s*\([^)]*\)\s*(?::[^{;]+)?\{)",
    re.MULTILINE,
)
_NOT_METHODS = {"if", "for", "while", "switch", "catch", "function", "return", "with", "else", "do", "try"}
_VAR_RE = re.compile(r"^[ \t]*(?P<export>export\s+)?(?:const|let|var)\s+(?P<name>[A-Za-z_$][\w$]*)\s*(?::[^=]+)?=\s*(?P<rhs>.*)$")
_NOT_IMPLEMENTED_RE = re.compile(r"throw\s+new\s+\w*Error\(\s*['\"`][^'\"`]*(not\s+implemented|todo|implement)", re.I)


def _functions(text: str, clean: str):
    """Yield (name, def_line, body_start, body_end, raw_body) for named functions."""
    for m in _BODY_START_RE.finditer(clean):
        name = m.group("f") or m.group("a") or m.group("m")
        if not name or name in _NOT_METHODS:
            continue
        open_i = m.end() - 1
        close_i = matching_brace(clean, open_i)
        if close_i == -1:
            continue
        yield name, line_of(clean, m.start("f") if m.group("f") else m.start("a") if m.group("a") else m.start("m")), \
            open_i, close_i, text[open_i + 1:close_i]


def _body_checks(f, text: str, added: set[int], bodies: dict, ids) -> list[Finding]:
    out: list[Finding] = []
    clean = blank_strings_and_comments(text, "ts")
    for name, def_line, open_i, close_i, raw_body in _functions(text, clean):
        clean_body = clean[open_i + 1:close_i]
        body_norm = normalise_body(clean_body)
        statements = clean_body.count(";") + clean_body.count("\n")
        if def_line in added:
            if not body_norm or (len(body_norm) < 120 and _NOT_IMPLEMENTED_RE.search(raw_body)):
                out.append(Finding(
                    id=ids(), kind="stub", file=f.path, line=def_line, symbol=name,
                    evidence=f"`{name}` has a name and a shape but no real code inside.",
                    safety="check_first",
                    reason="It looks finished but does nothing, so whatever relies on it won't work.",
                ))
                continue
            if statements >= 2 and len(body_norm) > 40:
                if body_norm in bodies and bodies[body_norm][2] != name:
                    ofile, oline, oname = bodies[body_norm]
                    out.append(Finding(
                        id=ids(), kind="duplicate", file=f.path, line=def_line, symbol=name,
                        evidence=f"`{name}` has exactly the same code inside as `{oname}` ({ofile} line {oline}).",
                        safety="check_first",
                        reason="Two copies of the same code drift apart when only one gets fixed.",
                        related_symbol=oname, related_file=ofile, related_line=oline,
                    ))
                    continue
            if statements >= 2 and len(body_norm) > 40:
                bodies.setdefault(body_norm, (f.path, def_line, name))
    return out


_PURE_CALL_RE = re.compile(
    r"\.(?:slice|map|filter|trim|trimStart|trimEnd|toLowerCase|toUpperCase|split|join|concat|replace|"
    r"replaceAll|includes|indexOf|lastIndexOf|startsWith|endsWith|toFixed|toString|padStart|padEnd|"
    r"at|find|findIndex|some|every|reduce|flat|flatMap|keys|values|entries|charAt|substring|repeat)\s*\("
    r"|\b(?:JSON\.(?:stringify|parse)|Math\.\w+|Object\.(?:keys|values|entries|assign|freeze)|"
    r"Array\.(?:from|isArray)|String|Number|Boolean|parseInt|parseFloat|encodeURIComponent|decodeURIComponent)\s*\("
)


def _has_side_effect(rhs: str) -> bool:
    """True if removing `const x = <rhs>` could change what the program does.
    Calls known to only compute a value (like .slice() or JSON.stringify()) don't count."""
    if re.search(r"\b(?:await|new|yield)\b|\+\+|--", rhs):
        return True
    without_pure = _PURE_CALL_RE.sub(" ", rhs)
    return "(" in without_pure


def _unused_vars(f, text: str, added: set[int], ids) -> list[Finding]:
    out: list[Finding] = []
    clean = blank_strings_and_comments(text, "ts")
    lines = text.splitlines()
    for no in sorted(added):
        if no - 1 >= len(lines):
            continue
        m = _VAR_RE.match(lines[no - 1])
        if not m or m.group("export") or m.group("name").startswith("_"):
            continue
        name = m.group("name")
        uses = len(re.findall(rf"(?<![\w$.]){re.escape(name)}(?![\w$])", clean))
        if uses <= 1:  # only the declaration itself
            has_call = _has_side_effect(m.group("rhs"))
            out.append(Finding(
                id=ids(), kind="unused_variable", file=f.path, line=no, symbol=name,
                evidence=f"`{name}` is given a value but never used.",
                safety="check_first" if has_call else "safe_to_remove",
                reason=("Removing the whole line would also stop the call on its right-hand side from running."
                        if has_call else "Nothing in this file reads it."),
            ))
    return out


def _collect_existing(changes: ChangeSet, bodies: dict) -> None:
    """Remember functions that already exist in the project, so new copies of them get caught."""
    added_by_path = {f.path: f.added_line_numbers() for f in changes.files if _is_js(f)}
    for path in git.list_files(changes.repo_root, tuple(JS_EXT)):
        if "node_modules/" in path or path.endswith((".min.js", ".d.ts")):
            continue
        text = git.read_file(changes.repo_root, path)
        if text is None or len(text) > 300_000:
            continue
        added = added_by_path.get(path, set())
        clean = blank_strings_and_comments(text, "ts")
        for name, def_line, open_i, close_i, _raw in _functions(text, clean):
            if def_line in added:
                continue
            body = clean[open_i + 1:close_i]
            norm = normalise_body(body)
            if body.count(";") + body.count("\n") >= 2 and len(norm) > 40:
                bodies.setdefault(norm, (path, def_line, name))


def _body_end(clean: str, line_index: int, m: re.Match) -> int | None:
    """Last line of the function's own body, so its own text (e.g. its log message)
    doesn't count as somebody using it."""
    if m.re is _ARROW_RE:
        pos = line_index + m.end()
        if not clean[pos:pos + 200].lstrip().startswith("{"):
            return None
        return block_end_line(clean, pos)
    return block_end_line(clean, line_index + m.end() - 1)  # start at the "(" of the parameters


def scan(changes: ChangeSet, ids) -> list[Finding]:
    findings: list[Finding] = []
    bodies: dict[str, tuple[str, int, str]] = {}
    _collect_existing(changes, bodies)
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
        clean = blank_strings_and_comments(text, "ts")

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
                    end = _body_end(clean, line_start(clean, no), m)
                    refs = git.count_word_outside(changes.repo_root, name, skip=(f.path, no, end),
                                                  ignore=changes.ignore_paths)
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

        # 4. Empty or copied functions, values nobody reads
        findings.extend(_body_checks(f, text, added, bodies, ids))
        findings.extend(_unused_vars(f, text, added, ids))

        # 5. Errors that disappear silently
        clean_all = blank_strings_and_comments(text, "ts")
        for rx in (_EMPTY_CATCH_RE, _PROMISE_CATCH_RE):
            for m in rx.finditer(clean_all if rx is _EMPTY_CATCH_RE else text):
                line_no = _line_of(text, m.start())
                if line_no in added:
                    findings.append(Finding(
                        id=ids(), kind="swallowed_error", file=f.path, line=line_no, symbol="catch",
                        evidence="If something goes wrong here, the error is caught and ignored.",
                        safety="check_first",
                        reason="Problems vanish without a trace, which makes bugs very hard to find.",
                    ))
    return findings
