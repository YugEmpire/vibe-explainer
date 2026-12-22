"""Python slop checks, using Python's own parser (ast) on the file after the change."""

from __future__ import annotations

import ast
from pathlib import PurePosixPath

from .. import git
from ..models import ChangeSet, FileChange, Finding


def _is_py(f: FileChange) -> bool:
    return (
        not f.binary
        and f.status != "deleted"
        and PurePosixPath(f.path).suffix in (".py", ".pyi")
    )


def _node_lines(node: ast.AST) -> range:
    start = getattr(node, "lineno", 0)
    end = getattr(node, "end_lineno", start) or start
    return range(start, end + 1)


def _touches(node: ast.AST, added: set[int]) -> bool:
    return any(n in added for n in _node_lines(node))


def _used_names(tree: ast.AST) -> set[str]:
    used: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            used.add(node.id)
        elif isinstance(node, ast.Attribute):
            base = node
            while isinstance(base, ast.Attribute):
                base = base.value
            if isinstance(base, ast.Name):
                used.add(base.id)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            # names in __all__ and in string type hints ("Foo")
            for part in node.value.replace("[", " ").replace("]", " ").replace(",", " ").split():
                if part.isidentifier():
                    used.add(part)
    return used


def _body_without_docstring(body: list[ast.stmt]) -> list[ast.stmt]:
    if body and isinstance(body[0], ast.Expr) and isinstance(getattr(body[0], "value", None), ast.Constant) \
            and isinstance(body[0].value.value, str):
        return body[1:]
    return body


def _is_empty_stmt(stmt: ast.stmt) -> bool:
    if isinstance(stmt, (ast.Pass, ast.Continue)):
        return True
    if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant) and stmt.value.value is Ellipsis:
        return True
    return False


def _raises_not_implemented(stmt: ast.stmt) -> bool:
    if not isinstance(stmt, ast.Raise) or stmt.exc is None:
        return False
    exc = stmt.exc.func if isinstance(stmt.exc, ast.Call) else stmt.exc
    return isinstance(exc, ast.Name) and exc.id == "NotImplementedError"


def _is_abstract(fn: ast.AST) -> bool:
    for dec in getattr(fn, "decorator_list", []):
        name = dec.attr if isinstance(dec, ast.Attribute) else getattr(dec, "id", "")
        if name in ("abstractmethod", "overload"):
            return True
    return False


def scan(changes: ChangeSet, ids) -> list[Finding]:
    findings: list[Finding] = []
    bodies: dict[str, tuple[str, int, str]] = {}  # dumped body -> (file, line, name)

    parsed: list[tuple[FileChange, set[int], str, ast.AST]] = []
    for f in changes.files:
        if not _is_py(f):
            continue
        added = f.added_line_numbers()
        if not added:
            continue
        source = git.read_file(changes.repo_root, f.path)
        if source is None:
            continue
        try:
            tree = ast.parse(source, filename=f.path)
        except SyntaxError as exc:
            findings.append(Finding(
                id=ids(), kind="broken_syntax", file=f.path, line=exc.lineno or 0, symbol="",
                evidence=f"Python can't read this file: {exc.msg}", safety="keep",
                reason="The file won't run at all until this is fixed.",
            ))
            continue
        parsed.append((f, added, source, tree))

    # Remember functions that already exist anywhere in the project, so new copies get caught.
    added_by_path = {f.path: a for f, a, _s, _t in parsed}
    trees_by_path = {f.path: t for f, _a, _s, t in parsed}
    for path in git.list_files(changes.repo_root, (".py",)):
        tree = trees_by_path.get(path)
        if tree is None:
            src = git.read_file(changes.repo_root, path)
            if src is None or len(src) > 300_000:
                continue
            try:
                tree = ast.parse(src)
            except SyntaxError:
                continue
        added = added_by_path.get(path, set())
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.lineno not in added:
                body = _body_without_docstring(node.body)
                if len(body) >= 2:
                    bodies.setdefault(ast.dump(ast.Module(body=body, type_ignores=[])),
                                      (path, node.lineno, node.name))

    for f, added, source, tree in parsed:
        lines = source.splitlines()
        used = _used_names(tree)
        is_init = PurePosixPath(f.path).name == "__init__.py"
        test_file = "/test" in f.path or f.path.startswith("test") or PurePosixPath(f.path).name.startswith("test_")
        parents: dict[ast.AST, ast.AST] = {}
        for parent in ast.walk(tree):
            for child in ast.iter_child_nodes(parent):
                parents[child] = parent

        for node in ast.walk(tree):
            # 1. Imports nothing uses
            if isinstance(node, (ast.Import, ast.ImportFrom)) and _touches(node, added):
                if isinstance(node, ast.ImportFrom) and node.module == "__future__":
                    continue
                line_text = lines[node.lineno - 1] if node.lineno - 1 < len(lines) else ""
                if "noqa" in line_text:
                    continue
                for alias in node.names:
                    if alias.name == "*":
                        continue
                    bound = alias.asname or alias.name.split(".")[0]
                    if bound in used:
                        continue
                    findings.append(Finding(
                        id=ids(), kind="unused_import", file=f.path, line=node.lineno, symbol=bound,
                        evidence=f"`{bound}` is imported but never used in this file.",
                        safety="check_first" if is_init else "safe_to_remove",
                        reason=("Files named __init__.py often import things so other files can use them."
                                if is_init else "Nothing in this file uses it."),
                    ))

            # 2. Functions/classes nothing calls; 3. stubs
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.lineno in added:
                name = node.name
                parent = parents.get(node)
                is_method = isinstance(parent, ast.ClassDef)
                is_dunder = name.startswith("__") and name.endswith("__")
                is_test = name.startswith(("test_", "Test")) or "/test" in f.path or f.path.startswith("test")
                if not (is_dunder or is_test):
                    refs = git.count_word_outside(
                        changes.repo_root, name,
                        skip=(f.path, node.lineno, getattr(node, "end_lineno", None)),
                        ignore=changes.ignore_paths)
                    if refs == 0:
                        decorated = bool(getattr(node, "decorator_list", []))
                        private = name.startswith("_")
                        safe = private and not (decorated or is_method or is_init)
                        why = ("It's marked private (the name starts with _) and nothing else in your project mentions it."
                               if safe else
                               "Nothing in your project mentions it, but " + (
                                   "it has a decorator (an @ line), so a framework may call it for you."
                                   if decorated else
                                   "it belongs to a class, and some code calls methods in ways a search can't see."
                                   if is_method else
                                   "it's in an __init__.py file, which other projects may import from."
                                   if is_init else
                                   "if it's the thing you asked for, it may just not be connected to the rest of your app yet."))
                        kind_word = "class" if isinstance(node, ast.ClassDef) else "function"
                        findings.append(Finding(
                            id=ids(), kind="never_called", file=f.path, line=node.lineno, symbol=name,
                            evidence=f"The {kind_word} `{name}` is defined here but never used anywhere.",
                            safety="safe_to_remove" if safe else "check_first", reason=why,
                        ))
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and not _is_abstract(node) \
                        and not is_test:
                    body = _body_without_docstring(node.body)
                    if not body or all(_is_empty_stmt(s) for s in body) or (
                        len(body) == 1 and _raises_not_implemented(body[0])
                    ):
                        findings.append(Finding(
                            id=ids(), kind="stub", file=f.path, line=node.lineno, symbol=name,
                            evidence=f"`{name}` has a name and a shape but no real code inside.",
                            safety="check_first",
                            reason="It looks finished but does nothing, so whatever relies on it won't work.",
                        ))
                    elif len(body) >= 2 or len(ast.dump(ast.Module(body=body, type_ignores=[]))) > 120:
                        key = ast.dump(ast.Module(body=body, type_ignores=[]))
                        if key in bodies and bodies[key][2] != name:
                            ofile, oline, oname = bodies[key]
                            findings.append(Finding(
                                id=ids(), kind="duplicate", file=f.path, line=node.lineno, symbol=name,
                                evidence=f"`{name}` has exactly the same code inside as `{oname}` ({ofile} line {oline}).",
                                safety="check_first",
                                reason="Two copies of the same code drift apart when only one gets fixed.",
                                related_symbol=oname, related_file=ofile, related_line=oline,
                            ))
                        else:
                            bodies.setdefault(key, (f.path, node.lineno, name))

            # 5. Leftover debug output: print(), breakpoint(), pdb.set_trace()
            if isinstance(node, ast.Call) and node.lineno in added and not test_file:
                fn = node.func
                fname = fn.id if isinstance(fn, ast.Name) else (
                    f"{fn.value.id}.{fn.attr}" if isinstance(fn, ast.Attribute) and isinstance(fn.value, ast.Name)
                    else "")
                if fname in ("breakpoint", "pdb.set_trace", "ipdb.set_trace"):
                    findings.append(Finding(
                        id=ids(), kind="debug_leftover", file=f.path, line=node.lineno, symbol=fname,
                        evidence=f"`{fname}()` stops the program here so a developer can inspect it.",
                        safety="safe_to_remove",
                        reason="It pauses the program for debugging, which nobody wants in a finished app.",
                    ))
                elif fname == "print":
                    alone = isinstance(parents.get(node), ast.Expr)
                    words = " ".join(
                        str(v.value) for a in node.args for v in ast.walk(a)
                        if isinstance(v, ast.Constant) and isinstance(v.value, str))
                    debug_text = "debug" in words.lower()
                    findings.append(Finding(
                        id=ids(), kind="debug_leftover", file=f.path, line=node.lineno, symbol="print",
                        evidence="A print() line writes to the screen.",
                        safety="safe_to_remove" if (alone and debug_text) else "check_first",
                        reason=("It prints a debugging message; the program works the same without it."
                                if (alone and debug_text) else
                                "It prints to the screen. That may be debugging left behind, or output the program needs."),
                    ))

            # 4. Errors that disappear silently
            if isinstance(node, ast.ExceptHandler) and node.lineno in added:
                if all(_is_empty_stmt(s) for s in node.body):
                    caught = ast.unparse(node.type) if node.type is not None else "every error"
                    findings.append(Finding(
                        id=ids(), kind="swallowed_error", file=f.path, line=node.lineno, symbol=caught,
                        evidence=f"If {caught} happens here, the code ignores it and carries on.",
                        safety="check_first",
                        reason="Problems vanish without a trace, which makes bugs very hard to find.",
                    ))

    return findings
