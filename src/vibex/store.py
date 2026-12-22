"""Where things live: <your project>/.explainer/ (kept out of git automatically)."""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

from . import git

FOLDER = ".explainer"


def base(root: str) -> Path:
    p = Path(root) / FOLDER
    p.mkdir(parents=True, exist_ok=True)
    try:
        git.exclude_folder(root, FOLDER + "/")
    except Exception:
        pass  # never block on the exclude file
    return p


def _safe(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]", "_", name or "default")[:80]


def pending_path(root: str, session: str) -> Path:
    d = base(root) / "pending"
    d.mkdir(exist_ok=True)
    return d / f"{_safe(session)}.json"


def write_json(path: Path, data: dict) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def read_json(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def new_report_stem(root: str) -> Path:
    d = base(root) / "reports"
    d.mkdir(exist_ok=True)
    stem = time.strftime("%Y%m%d-%H%M%S")
    candidate = d / stem
    n = 2
    while candidate.with_suffix(".html").exists():
        candidate = d / f"{stem}-{n}"
        n += 1
    return candidate


def log(root: str, message: str) -> None:
    try:
        d = base(root) / "logs"
        d.mkdir(exist_ok=True)
        with (d / "vibex.log").open("a", encoding="utf-8") as fh:
            fh.write(time.strftime("%Y-%m-%d %H:%M:%S ") + message.rstrip() + "\n")
    except OSError:
        pass
