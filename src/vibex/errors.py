"""Errors with messages written for people who don't read code."""


class VibexError(Exception):
    """An expected problem. The message is shown to the user as-is."""


class NotAGitRepo(VibexError):
    def __init__(self, path: str):
        super().__init__(
            f"This folder isn't tracked by git, so I can't see what changed: {path}\n"
            "Fix: open a terminal in your project folder and run `git init`, "
            "then try again."
        )


class GitMissing(VibexError):
    def __init__(self):
        super().__init__(
            "Git isn't installed (or isn't on your PATH), and I need it to see what changed.\n"
            "Fix: install Git from https://git-scm.com/downloads and restart your terminal."
        )


class ProviderError(VibexError):
    """The AI step failed. The report is still written with the code-only facts."""
