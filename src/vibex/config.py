"""Settings without environment variables.

Read in this order (later wins): ~/.vibex/config.json, then <project>/.vibex.json,
then environment variables (VIBEX_*), which always win.
Files and variables from the old name still work: ~/.aice/config.json,
<project>/.aice.json and AICE_* are read when the new ones aren't there.

Example ~/.vibex/config.json:
    {"provider": "claude-cli", "model": "claude-opus-5-5", "effort": "medium",
     "disabled": false, "learning": true}
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from . import adopt_old_settings
from .learning import home_file

KEYS = {
    "provider": "VIBEX_PROVIDER",
    "model": "VIBEX_MODEL",
    "effort": "VIBEX_EFFORT",
    "disabled": "VIBEX_DISABLE",
    "learning": "VIBEX_LEARNING",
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
    merged.update(_read(home_file("config.json")))
    if project_root:
        new = Path(project_root) / ".vibex.json"
        merged.update(_read(new if new.exists() else Path(project_root) / ".aice.json"))
    return {k: v for k, v in merged.items() if k in KEYS}


def apply(project_root: str | None = None) -> dict:
    """Copy file settings into VIBEX_* variables that aren't already set."""
    adopt_old_settings()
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
    return os.environ.get("VIBEX_LEARNING", "1").strip().lower() not in ("0", "false", "off", "no")
