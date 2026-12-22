"""The project is now Vibe Explainer (command `vibex`). Old setups made under the
name AI Code Explainer (command `aice`) must keep working."""

import json
import os
import subprocess
import sys
import re
from pathlib import Path

from vibex import adopt_old_settings, cli, config, github
from vibex.learning import Learner, home
from vibex.providers import choose_provider
from test_github import fake_github, git, setup_env  # noqa: F401 (fixture)

ROOT = Path(__file__).resolve().parents[1]


def test_both_commands_are_installed():
    text = (ROOT / "pyproject.toml").read_text()
    block = text.split("[project.scripts]")[1].split("[")[0]
    scripts = dict(re.findall(r'^(\w+) = "([^"]+)"', block, re.M))
    assert scripts == {"vibex": "vibex.cli:main", "aice": "vibex.cli:main"}


def test_names_in_plugin_and_action():
    plugin = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text())
    assert plugin["name"] == "vibe-explainer" and plugin["displayName"] == "Vibe Explainer"
    assert plugin["license"] == "MIT" and (ROOT / "LICENSE").exists()
    assert "Vibe Explainer" in (ROOT / "action.yml").read_text()


def test_old_environment_names_still_work(monkeypatch):
    monkeypatch.delenv("VIBEX_PROVIDER", raising=False)
    monkeypatch.setenv("AICE_PROVIDER", "none")
    adopt_old_settings()
    assert choose_provider().name == "none"
    monkeypatch.setenv("VIBEX_EFFORT", "high")
    monkeypatch.setenv("AICE_EFFORT", "low")
    adopt_old_settings()
    assert os.environ["VIBEX_EFFORT"] == "high"  # the new name wins


def test_old_learning_file_is_read_then_saved_to_the_new_home(tmp_path, monkeypatch):
    fake_home = tmp_path / "me"
    (fake_home / ".aice").mkdir(parents=True)
    (fake_home / ".aice" / "learning.json").write_text(json.dumps({"terms": {"import": {"known": True}}}))
    monkeypatch.delenv("VIBEX_HOME", raising=False)
    monkeypatch.delenv("AICE_HOME", raising=False)
    monkeypatch.setattr(Path, "home", lambda: fake_home)
    learner = Learner.load()
    assert learner.known() == ["import"]
    learner.save()
    assert (fake_home / ".vibex" / "learning.json").exists() and home() == fake_home / ".vibex"


def test_old_project_settings_file_is_read(repo, monkeypatch):
    monkeypatch.delenv("VIBEX_EFFORT", raising=False)
    repo.write(".aice.json", '{"effort": "low"}')
    config.apply(str(repo.root))
    assert os.environ["VIBEX_EFFORT"] == "low"
    repo.write(".vibex.json", '{"effort": "high"}')
    monkeypatch.delenv("VIBEX_EFFORT")
    config.apply(str(repo.root))
    assert os.environ["VIBEX_EFFORT"] == "high"  # the new file wins when both exist


def test_comment_from_before_the_rename_is_updated(repo, tmp_path, monkeypatch, fake_github):
    fake_github["comments"].append({"id": 7, "body": "<!-- ai-code-explainer -->\nold report"})
    repo.write("a.py", "a = 1\n")
    repo.commit()
    base = git(repo.root, "rev-parse", "HEAD")
    repo.write("a.py", "import os\na = 1\n")
    repo.commit()
    head = git(repo.root, "rev-parse", "HEAD")
    event = {"pull_request": {"number": 3, "title": "Add os", "body": "", "user": {"login": "me"},
                              "base": {"sha": base}, "head": {"sha": head, "ref": "main"}}}
    setup_env(monkeypatch, repo, tmp_path, "pull_request", event, fake_github["url"])
    assert cli.main(["github"]) == 0
    assert not [c for c in fake_github["calls"] if c[0] == "POST"]
    patches = [c for c in fake_github["calls"] if c[0] == "PATCH"]
    assert patches and github.MARKER in patches[0][2]["body"]


def test_plugin_script_runs(repo):
    out = subprocess.run([sys.executable, str(ROOT / "scripts" / "vibex"), "--version"],
                         capture_output=True, text=True, cwd=repo.root)
    assert out.returncode == 0 and "vibex 0.2.3" in out.stdout
