"""Checks for Go, Rust, Java, Kotlin, C#, PHP, Ruby and Swift.

Table-driven pattern rules on the lines the agent added. Strings and comments
are blanked first, so a pattern inside a string or comment never counts.
Most labels are "check first", because without a full parser we can't be sure.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import PurePosixPath

from .. import git
from ..models import ChangeSet, Finding
from .textcode import blank_strings_and_comments, block_end_line, line_of

EXT = {
    ".go": "go", ".rs": "rs", ".java": "java", ".kt": "kt", ".kts": "kt", ".cs": "cs",
    ".php": "php", ".rb": "rb", ".swift": "swift",
}

LANG_NAME = {"go": "Go", "rs": "Rust", "java": "Java", "kt": "Kotlin", "cs": "C#",
             "php": "PHP", "rb": "Ruby", "swift": "Swift"}


@dataclass
class Rule:
    kind: str
    pattern: re.Pattern
    evidence: str
    safety: str
    reason: str
    on_raw: bool = False  # match against the original text (for message strings)


_SWALLOW = "Problems vanish without a trace, which makes bugs very hard to find."
_STUB = "It looks finished but does nothing, so whatever relies on it won't work."
_DEBUG_SAFE = "It only prints debugging output; the program works the same without it."
_DEBUG_CHECK = "It prints to the screen. That may be debugging left behind, or output the program needs."

_EMPTY_CATCH = re.compile(r"\bcatch\b\s*(?:\([^)]*\))?\s*\{\s*\}")

RULES: dict[str, list[Rule]] = {
    "go": [
        Rule("swallowed_error", re.compile(r"\bif\b[^{\n]*\berr\s*!=\s*nil\s*\{\s*\}"),
             "If an error happens here, the code checks for it and then does nothing.", "check_first", _SWALLOW),
        Rule("swallowed_error", re.compile(r"^\s*_\s*=\s*err\b", re.M),
             "The error is thrown away on purpose (`_ = err`).", "check_first", _SWALLOW),
        Rule("stub", re.compile(r"panic\(\s*\"(?:not implemented|todo|unimplemented)[^\"]*\"\s*\)", re.I),
             "This stops the program with 'not implemented'.", "check_first", _STUB, on_raw=True),
        Rule("debug_leftover", re.compile(r"\bfmt\.Print(?:ln|f)?\("),
             "A fmt.Print line prints to the screen.", "check_first", _DEBUG_CHECK),
    ],
    "rs": [
        Rule("swallowed_error", re.compile(r"Err\(\s*_\w*\s*\)\s*=>\s*(?:\{\s*\}|\(\s*\))"),
             "If an error happens here, the code ignores it and carries on.", "check_first", _SWALLOW),
        Rule("swallowed_error", re.compile(r"^\s*let\s+_\s*=\s*[^;]*\?;?|^\s*let\s+_\s*=\s*[\w:.]+\([^;]*\);", re.M),
             "The result (which may be an error) is thrown away with `let _ =`.", "check_first", _SWALLOW),
        Rule("stub", re.compile(r"\b(?:todo|unimplemented)!\s*\("),
             "This is a `todo!()` or `unimplemented!()`: the program crashes if it runs.", "check_first", _STUB),
        Rule("debug_leftover", re.compile(r"\bdbg!\s*\("),
             "A dbg!() line prints debugging output.", "safe_to_remove", _DEBUG_SAFE),
        Rule("debug_leftover", re.compile(r"\bprintln!\s*\("),
             "A println!() line prints to the screen.", "check_first", _DEBUG_CHECK),
    ],
    "java": [
        Rule("swallowed_error", _EMPTY_CATCH,
             "If something goes wrong here, the error is caught and ignored.", "check_first", _SWALLOW),
        Rule("stub", re.compile(r"throw\s+new\s+(?:UnsupportedOperationException|RuntimeException)\(\s*\"[^\"]*(?:not\s+implemented|todo)", re.I),
             "This throws a 'not implemented' error instead of doing the work.", "check_first", _STUB, on_raw=True),
        Rule("debug_leftover", re.compile(r"\.printStackTrace\(\s*\)"),
             "printStackTrace() dumps an error to the console instead of handling or logging it.", "check_first",
             "Errors should go to the app's log so someone can see them later."),
        Rule("debug_leftover", re.compile(r"\bSystem\.out\.print(?:ln|f)?\("),
             "A System.out.println line prints to the screen.", "check_first", _DEBUG_CHECK),
    ],
    "kt": [
        Rule("swallowed_error", _EMPTY_CATCH,
             "If something goes wrong here, the error is caught and ignored.", "check_first", _SWALLOW),
        Rule("stub", re.compile(r"\bTODO\s*\("),
             "This is a `TODO()`: the app crashes with 'not implemented' if it runs.", "check_first", _STUB),
        Rule("debug_leftover", re.compile(r"(?<![\w.])println\s*\("),
             "A println() line prints to the screen.", "check_first", _DEBUG_CHECK),
    ],
    "cs": [
        Rule("swallowed_error", _EMPTY_CATCH,
             "If something goes wrong here, the error is caught and ignored.", "check_first", _SWALLOW),
        Rule("stub", re.compile(r"throw\s+new\s+NotImplementedException\s*\("),
             "This throws NotImplementedException instead of doing the work.", "check_first", _STUB),
        Rule("debug_leftover", re.compile(r"\b(?:Console\.Write(?:Line)?|Debug\.Write(?:Line)?)\s*\("),
             "A Console.WriteLine or Debug.WriteLine line prints to the screen.", "check_first", _DEBUG_CHECK),
    ],
    "php": [
        Rule("swallowed_error", _EMPTY_CATCH,
             "If something goes wrong here, the error is caught and ignored.", "check_first", _SWALLOW),
        Rule("stub", re.compile(r"throw\s+new\s+\\?\w*Exception\(\s*['\"][^'\"]*not\s+implemented", re.I),
             "This throws a 'not implemented' error instead of doing the work.", "check_first", _STUB, on_raw=True),
        Rule("debug_leftover", re.compile(r"\b(?:var_dump|print_r|dd|dump)\s*\("),
             "A debugging dump (var_dump, print_r, dd) shows raw data on the page.", "safe_to_remove", _DEBUG_SAFE),
    ],
    "rb": [
        Rule("swallowed_error", re.compile(r"\brescue\b[^\n]*\n\s*end\b"),
             "If something goes wrong here, the error is rescued and ignored.", "check_first", _SWALLOW),
        Rule("swallowed_error", re.compile(r"\brescue\s+nil\b"),
             "`rescue nil` hides any error on this line.", "check_first", _SWALLOW),
        Rule("stub", re.compile(r"\braise\s+NotImplementedError\b"),
             "This raises NotImplementedError instead of doing the work.", "check_first", _STUB),
        Rule("debug_leftover", re.compile(r"\b(?:binding\.pry|byebug|binding\.irb|debugger)\b"),
             "A debugger stop is left in the code; the app will freeze here.", "safe_to_remove",
             "It pauses the program for a developer to inspect it, which nobody wants in a finished app."),
    ],
    "swift": [
        Rule("swallowed_error", _EMPTY_CATCH,
             "If something goes wrong here, the error is caught and ignored.", "check_first", _SWALLOW),
        Rule("stub", re.compile(r"fatalError\(\s*\"[^\"]*(?:not\s+implemented|todo)", re.I),
             "This crashes the app with 'not implemented' instead of doing the work.", "check_first", _STUB,
             on_raw=True),
        Rule("debug_leftover", re.compile(r"(?<![\w.])(?:print|debugPrint|dump)\s*\("),
             "A print() line writes to the developer console.", "check_first", _DEBUG_CHECK),
    ],
}

# Function declarations: (pattern, how to judge safety)
FUNC_RE: dict[str, re.Pattern] = {
    "go": re.compile(r"^func\s+(?:\([^)]*\)\s*)?(?P<name>[A-Za-z_]\w*)\s*[\[(]", re.M),
    "rs": re.compile(r"^(?P<indent>[ \t]*)(?P<pub>pub(?:\([^)]*\))?\s+)?(?:const\s+|async\s+|unsafe\s+)*fn\s+(?P<name>[A-Za-z_]\w*)", re.M),
    "kt": re.compile(r"^[ \t]*(?:[\w@]+\s+)*fun\s+(?:<[^>]*>\s*)?(?:[\w.]+\.)?(?P<name>[A-Za-z_]\w*)\s*\(", re.M),
    "php": re.compile(r"^[ \t]*(?:(?:public|private|protected|static|final|abstract)\s+)*function\s+(?P<name>[A-Za-z_]\w*)\s*\(", re.M),
    "rb": re.compile(r"^[ \t]*def\s+(?:self\.)?(?P<name>[A-Za-z_]\w*[!?]?)", re.M),
    "swift": re.compile(r"^[ \t]*(?:@\w+\s+)*(?:(?:private|fileprivate|public|internal|open|static|override|final|mutating)\s+)*func\s+(?P<name>[A-Za-z_]\w*)", re.M),
    "java": re.compile(r"^[ \t]*(?P<mods>(?:(?:public|private|protected|static|final|synchronized|abstract)\s+)+)[\w<>\[\],.? ]+\s+(?P<name>[a-z_]\w*)\s*\([^;{]*\)\s*(?:throws[^{;]+)?\{", re.M),
    "cs": re.compile(r"^[ \t]*(?P<mods>(?:(?:public|private|protected|internal|static|async|virtual|sealed)\s+)+)[\w<>\[\],.? ]+\s+(?P<name>[A-Za-z_]\w*)\s*\([^;{]*\)\s*\{", re.M),
}

_SKIP_NAMES = {"main", "init", "new", "initialize", "toString", "equals", "hashCode", "Main", "ToString",
               "Equals", "GetHashCode", "Dispose", "setUp", "tearDown", "viewDidLoad", "body"}


def _lang(path: str) -> str | None:
    return EXT.get(PurePosixPath(path).suffix.lower())


def _func_safety(lang: str, m: re.Match, name: str, line_text: str) -> tuple[str, str]:
    if lang == "go" and name[0].islower():
        return "safe_to_remove", "It's private to this package (lowercase name) and nothing else mentions it."
    if lang == "rs" and not m.group("pub") and not m.group("indent"):
        return "safe_to_remove", "It's private to this file and nothing else mentions it."
    return "check_first", ("Nothing in your project mentions it, but frameworks and other code can call "
                           "functions in ways a search can't see, and it may be the thing you asked for.")


def scan(changes: ChangeSet, ids) -> list[Finding]:
    findings: list[Finding] = []
    for f in changes.files:
        if f.binary or f.status == "deleted":
            continue
        lang = _lang(f.path)
        if lang is None:
            continue
        added = f.added_line_numbers()
        if not added:
            continue
        text = git.read_file(changes.repo_root, f.path)
        if text is None:
            continue
        clean = blank_strings_and_comments(text, lang)

        for rule in RULES.get(lang, []):
            source = text if rule.on_raw else clean
            for m in rule.pattern.finditer(source):
                # The match must start on, or span into, an added line.
                first, last = line_of(source, m.start()), line_of(source, m.end())
                hit = next((n for n in range(first, last + 1) if n in added), None)
                if hit is None:
                    continue
                if rule.on_raw and not clean[m.start():m.start() + 3].strip():
                    continue  # the match starts inside a comment or string
                findings.append(Finding(
                    id=ids(), kind=rule.kind, file=f.path, line=first, symbol=LANG_NAME[lang],
                    evidence=rule.evidence, safety=rule.safety, reason=rule.reason,
                ))

        rx = FUNC_RE.get(lang)
        if rx is None:
            continue
        lines = text.splitlines()
        for m in rx.finditer(clean):
            name = m.group("name")
            def_line = line_of(clean, m.start("name"))
            if def_line not in added or name in _SKIP_NAMES or name.startswith(("Test", "test", "Benchmark")):
                continue
            line_text = lines[def_line - 1] if def_line - 1 < len(lines) else ""
            prev = lines[def_line - 2] if def_line >= 2 else ""
            if "@Override" in line_text or "@Override" in prev or "override" in line_text.split("fun")[0] \
                    or "#[test]" in prev or "@Test" in prev:
                continue
            end = block_end_line(clean, m.end("name")) if lang != "rb" else None
            refs = git.count_word_outside(changes.repo_root, name, skip=(f.path, def_line, end),
                                          ignore=changes.ignore_paths)
            if refs != 0:
                continue
            safety, reason = _func_safety(lang, m, name, line_text)
            findings.append(Finding(
                id=ids(), kind="never_called", file=f.path, line=def_line, symbol=name,
                evidence=f"The function `{name}` is defined here but never used anywhere.",
                safety=safety, reason=reason,
            ))
    return findings
