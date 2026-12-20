"""Small helpers for languages we read without a full parser.

`blank_strings_and_comments` replaces the inside of strings and comments with
spaces (keeping every newline), so patterns and brace matching don't trip over
a `{` inside a string or a `catch {}` inside a comment. Line numbers stay valid.
"""

from __future__ import annotations

import re

C_LIKE = {"js", "ts", "go", "rs", "java", "kt", "cs", "php", "swift"}


def blank_strings_and_comments(text: str, lang: str) -> str:
    out = list(text)
    i, n = 0, len(text)
    hash_comments = lang in ("rb", "php")
    # JS template literals hold code in ${...}, so they stay visible; Go raw strings are blanked.
    backtick_strings = lang == "go"
    while i < n:
        c = text[i]
        nxt = text[i + 1] if i + 1 < n else ""
        if c == "/" and nxt == "/" or (hash_comments and c == "#"):
            j = text.find("\n", i)
            j = n if j == -1 else j
            for k in range(i, j):
                out[k] = " "
            i = j
            continue
        if c == "/" and nxt == "*":
            j = text.find("*/", i + 2)
            j = n if j == -1 else j + 2
            for k in range(i, j):
                if text[k] != "\n":
                    out[k] = " "
            i = j
            continue
        if c in "\"'" or (c == "`" and backtick_strings):
            if lang == "rs" and c == "'":
                # Rust lifetimes ('a) and chars ('x'); only blank a char literal.
                m = re.match(r"'(\\.|[^\\'])'", text[i:i + 4])
                if not m:
                    i += 1
                    continue
            j = i + 1
            while j < n and text[j] != c:
                if text[j] == "\\":
                    j += 1
                elif text[j] == "\n" and c != "`":
                    break
                j += 1
            for k in range(i + 1, min(j, n)):
                if text[k] != "\n":
                    out[k] = " "
            i = j + 1
            continue
        i += 1
    return "".join(out)


def matching_brace(clean: str, open_index: int) -> int:
    """Index of the `}` that closes the `{` at open_index, or -1."""
    depth = 0
    for k in range(open_index, len(clean)):
        ch = clean[k]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return k
    return -1


def line_of(text: str, index: int) -> int:
    return text.count("\n", 0, index) + 1


def normalise_body(body: str) -> str:
    return re.sub(r"\s+", " ", body).strip()
