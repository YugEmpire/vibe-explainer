import os
import subprocess
from pathlib import Path

import pytest


def _git(cwd, *args):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


class Repo:
    def __init__(self, root: Path):
        self.root = root

    def write(self, rel: str, text: str) -> None:
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")

    def commit(self, msg: str = "c") -> None:
        _git(self.root, "add", "-A")
        _git(self.root, "commit", "-qm", msg)


@pytest.fixture
def repo(tmp_path, monkeypatch):
    root = tmp_path / "proj"
    root.mkdir()
    _git(root, "init", "-q")
    _git(root, "config", "user.email", "test@example.com")
    _git(root, "config", "user.name", "Test")
    _git(root, "config", "commit.gpgsign", "false")
    monkeypatch.chdir(root)
    for var in ("AICE_NESTED", "AICE_DISABLE", "AICE_SYNC", "AICE_MODEL"):
        monkeypatch.delenv(var, raising=False)
    return Repo(root)


@pytest.fixture(autouse=True)
def _restore_env():
    # Settings files write AICE_* variables; put the environment back after each test.
    saved = dict(os.environ)
    yield
    os.environ.clear()
    os.environ.update(saved)


@pytest.fixture(autouse=True)
def _offline(monkeypatch, tmp_path_factory):
    # Each test gets its own settings and learning memory, never the real ~/.aice.
    monkeypatch.setenv("AICE_HOME", str(tmp_path_factory.mktemp("aice-home")))
    for var in ("AICE_EFFORT", "AICE_LEARNING"):
        monkeypatch.delenv(var, raising=False)
    # Tests never call a real AI unless they inject a fake.
    monkeypatch.setenv("AICE_PROVIDER", os.environ.get("AICE_TEST_PROVIDER", "none"))
    # The fake API server runs on this machine; never send it through a proxy.
    for var in ("NO_PROXY", "no_proxy"):
        monkeypatch.setenv(var, ",".join(filter(None, [os.environ.get(var), "127.0.0.1", "localhost"])))
