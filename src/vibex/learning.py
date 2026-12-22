"""Learning memory: explains less as the person understands more.

Stored on the person's own computer in ~/.vibex/learning.json (or $VIBEX_HOME).
- Every word in a report's glossary counts as "seen" once.
- A word seen 3+ times is "familiar": the AI defines it only if it really matters.
- A word the person marks as known (`vibex learn WORD`, or the button in a report)
  is never defined again.
- The level (beginner → getting there → confident) tells the AI how much detail to give.
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path

FAMILIAR_AFTER = 3
LEVELS = [(0, "beginner"), (15, "getting there"), (40, "confident")]

LEVEL_GUIDE = {
    "beginner": "Explain every block, assume no programming knowledge, and define every technical word.",
    "getting there": "Keep explanations short. Skip definitions of words they know, and group simple, "
                     "related lines into one block.",
    "confident": "Be brief: one sentence per block, group boring lines (imports, styling, simple settings) "
                 "into one block, and spend your words on logic, risks and mismatches.",
}


def home() -> Path:
    return Path(os.environ.get("VIBEX_HOME") or Path.home() / ".vibex")


def old_home() -> Path:
    """Where the old name (AI Code Explainer) kept its files. Read, never written."""
    return Path(os.environ.get("AICE_HOME") or Path.home() / ".aice")


def home_file(name: str) -> Path:
    """The file in the new home, or in the old home if only that one exists."""
    new = home() / name
    if not new.exists() and not os.environ.get("VIBEX_HOME"):
        old = old_home() / name
        if old.exists():
            return old
    return new


def _norm(term: str) -> str:
    return " ".join(term.strip().lower().split())


@dataclass
class Learner:
    terms: dict[str, dict] = field(default_factory=dict)
    path: Path | None = None

    # ---- loading and saving
    @classmethod
    def load(cls, path: Path | None = None) -> "Learner":
        save_to = path or home() / "learning.json"
        path = path or home_file("learning.json")  # reads the old file once; saves go to the new home
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            terms = data.get("terms", {}) if isinstance(data, dict) else {}
        except (OSError, ValueError):
            terms = {}
        clean = {k: v for k, v in terms.items() if isinstance(v, dict)}
        return cls(terms=clean, path=save_to)

    def save(self) -> None:
        if self.path is None:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"version": 1, "terms": self.terms}, indent=1, sort_keys=True),
                       encoding="utf-8")
        os.replace(tmp, self.path)

    # ---- facts
    def known(self) -> list[str]:
        return sorted(t for t, v in self.terms.items() if v.get("known"))

    def familiar(self) -> list[str]:
        return sorted(t for t, v in self.terms.items()
                      if not v.get("known") and v.get("seen", 0) >= FAMILIAR_AFTER)

    def points(self) -> float:
        return len(self.known()) + 0.5 * len(self.familiar())

    def level(self) -> str:
        name = LEVELS[0][1]
        for threshold, label in LEVELS:
            if self.points() >= threshold:
                name = label
        return name

    def is_known(self, term: str) -> bool:
        return bool(self.terms.get(_norm(term), {}).get("known"))

    # ---- changes
    def saw(self, terms: list[str]) -> None:
        now = int(time.time())
        for term in {_norm(t) for t in terms if t.strip()}:
            entry = self.terms.setdefault(term, {"seen": 0, "known": False, "first": now})
            entry["seen"] = int(entry.get("seen", 0)) + 1
            entry["last"] = now

    def mark(self, terms: list[str], known: bool = True) -> list[str]:
        now = int(time.time())
        done = []
        for term in {_norm(t) for t in terms if t.strip()}:
            entry = self.terms.setdefault(term, {"seen": 0, "known": False, "first": now})
            entry["known"] = known
            entry["last"] = now
            done.append(term)
        return sorted(done)

    def prompt_block(self, limit: int = 150) -> str:
        known = self.known()[:limit]
        familiar = self.familiar()[:limit]
        lvl = self.level()
        return (
            f"Level: {lvl}. {LEVEL_GUIDE[lvl]}\n"
            f"Words they already understand (never define these, never put them in the glossary): "
            f"{', '.join(known) or 'none yet'}\n"
            f"Words they have seen several times (define only if central to this change): "
            f"{', '.join(familiar) or 'none yet'}"
        )
