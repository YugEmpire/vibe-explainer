"""Vibe Explainer: plain-English reports on code written by AI coding agents."""

__version__ = "0.2.3"


def adopt_old_settings() -> None:
    """The project used to be called AI Code Explainer (command `aice`).
    Settings made with the old AICE_* names still work; the new VIBEX_* names win."""
    import os

    for key, value in list(os.environ.items()):
        if key.startswith("AICE_"):
            os.environ.setdefault("VIBEX_" + key[len("AICE_"):], value)


adopt_old_settings()
