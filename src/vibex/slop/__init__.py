"""Node 3 (code): static slop checks on the lines the agent added.

Every finding is a fact found by code. The safety level (safe to remove /
check first / keep) is decided here by fixed rules, never by the AI, which only
puts the finding into plain English.
"""

from __future__ import annotations

from typing import Callable

from ..models import ChangeSet, Finding
from . import common, js, other, python

Scanner = Callable[[ChangeSet, "IdMaker"], list[Finding]]


class IdMaker:
    def __init__(self) -> None:
        self.n = 0

    def __call__(self) -> str:
        self.n += 1
        return f"S{self.n}"


def scan(changes: ChangeSet) -> list[Finding]:
    ids = IdMaker()
    findings: list[Finding] = []
    for scanner in (python.scan, js.scan, other.scan, common.scan):
        try:
            findings.extend(scanner(changes, ids))
        except Exception as exc:  # a broken scanner must not sink the report
            findings.append(
                Finding(
                    id=ids(), kind="scanner_error", file="", line=0, symbol=scanner.__module__,
                    evidence=f"{type(exc).__name__}: {exc}", safety="keep",
                    reason="One of the checks crashed, so some problems may be missing.",
                )
            )
    # One finding per (kind, file, line, symbol).
    seen: set[tuple] = set()
    unique: list[Finding] = []
    for f in findings:
        key = (f.kind, f.file, f.line, f.symbol)
        if key not in seen:
            seen.add(key)
            unique.append(f)
    # A function that is both empty and unused is unfinished work, not something to throw away.
    # Report it once, as one finding, rather than as "never used" plus "empty".
    stubs = {(f.file, f.symbol, f.line): f for f in unique if f.kind == "stub"}
    merged: set[int] = set()
    for f in unique:
        stub = stubs.get((f.file, f.symbol, f.line))
        if f.kind == "never_called" and stub is not None:
            f.safety = "check_first"
            f.evidence = f"`{f.symbol}` is empty (no real code inside) and nothing uses it."
            f.reason = "It's empty and unused, which usually means unfinished work rather than leftovers."
            merged.add(id(stub))
    unique = [f for f in unique if id(f) not in merged]
    unique.sort(key=lambda f: (f.file, f.line))
    return unique
