"""Settings without environment variables.

Read in this order (later wins): ~/.aice/config.json, then <project>/.aice.json,
then environment variables (AICE_*), which always win.

Example ~/.aice/config.json:
    {"provider": "claude-cli", "model": "claude-opus-5-5", "effort": "medium",
     "disabled": false, "learning": true}
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from .learning import home

KEYS = {
    "provider": "AICE_PROVIDER",
    "model": "AICE_MODEL",
    "effort": "AICE_EFFORT",
    "disabled": "AICE_DISABLE",
    "learning": "AICE_LEARNING",
}
ALLOWED = {
    "provider": {"auto", "anthropic", "claude-cli", "none"},
    "effort": {"low", "medium", "high", "xhigh", "max"},
}


def _read(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def load(project_root: str | None = None) -> dict:
    merged: dict = {}
    merged.update(_read(home() / "config.json"))
    if project_root:
        merged.update(_read(Path(project_root) / ".aice.json"))
    return {k: v for k, v in merged.items() if k in KEYS}


def apply(project_root: str | None = None) -> dict:
    """Copy file settings into AICE_* variables that aren't already set."""
    settings = load(project_root)
    for key, value in settings.items():
        if key in ALLOWED and str(value) not in ALLOWED[key]:
            continue
        env = KEYS[key]
        if env in os.environ:
            continue  # an environment variable always wins
        if isinstance(value, bool):
            if key == "disabled":
                if value:
                    os.environ[env] = "1"
            else:
                os.environ[env] = "1" if value else "0"
        elif isinstance(value, str) and value.strip():
            os.environ[env] = value.strip()
    return settings


def learning_enabled() -> bool:
    return os.environ.get("AICE_LEARNING", "1").strip().lower() not in ("0", "false", "off", "no")
