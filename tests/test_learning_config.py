import json
import os

from vibex import cli, config
from vibex.learning import Learner
from vibex.pipeline import run
from vibex.render import to_html
from helpers import changes_between, snap
from test_verify_pipeline import FakeProvider, good_answer


def test_levels_and_marks(tmp_path):
    lr = Learner.load(tmp_path / "l.json")
    assert lr.level() == "beginner"
    lr.saw(["Import", "function"] * 1)
    for _ in range(3):
        lr.saw(["API"])
    assert lr.familiar() == ["api"]
    lr.mark([f"word{i}" for i in range(16)])
    assert lr.level() == "getting there"
    lr.save()
    again = Learner.load(tmp_path / "l.json")
    assert again.is_known("WORD3") and again.level() == "getting there"
    again.mark(["word3"], known=False)
    assert not again.is_known("word3")


def test_corrupt_memory_file_is_ignored(tmp_path):
    p = tmp_path / "l.json"
    p.write_text("{not json")
    assert Learner.load(p).terms == {}


def test_known_words_reach_the_prompt_and_leave_the_glossary(repo, tmp_path):
    before = snap(repo)
    repo.write("app.py", "import os\n\ndef greet(name):\n    return 'hi ' + name\n")
    changes = changes_between(repo, before)
    lr = Learner.load(tmp_path / "l.json")
    lr.mark(["import"])
    provider = FakeProvider([good_answer(), good_answer()])
    report = run(changes, provider, learner=lr)
    assert "<learner>" in provider.calls[0] and "import" in provider.calls[0]
    assert all(g["term"] != "import" for g in report.explanation["glossary"])
    assert report.level == "beginner"
    assert "Explained for: beginner" in to_html(report)


def test_learn_command(capsys):
    assert cli.main(["learn", "import", "function"]) == 0
    assert "won't explain" in capsys.readouterr().out
    assert cli.main(["learn"]) == 0
    out = capsys.readouterr().out
    assert "function, import" in out
    assert cli.main(["learn", "--forget", "import"]) == 0
    assert not Learner.load().is_known("import")


def test_settings_file_and_env_priority(repo, monkeypatch):
    home = os.environ["VIBEX_HOME"]
    with open(os.path.join(home, "config.json"), "w") as fh:
        json.dump({"model": "from-home", "effort": "high", "provider": "bogus-value", "disabled": True}, fh)
    (repo.root / ".vibex.json").write_text(json.dumps({"model": "from-project"}))
    monkeypatch.delenv("VIBEX_MODEL", raising=False)
    monkeypatch.delenv("VIBEX_DISABLE", raising=False)
    monkeypatch.setenv("VIBEX_EFFORT", "low")
    config.apply(str(repo.root))
    assert os.environ["VIBEX_MODEL"] == "from-project"   # project beats home
    assert os.environ["VIBEX_EFFORT"] == "low"            # environment beats files
    assert os.environ["VIBEX_PROVIDER"] == "none"         # invalid value ignored (test default stays)
    assert os.environ["VIBEX_DISABLE"] == "1"


def test_disabled_in_settings_stops_hooks(repo, monkeypatch, capsys):
    import io, sys
    (repo.root / ".vibex.json").write_text(json.dumps({"disabled": True}))
    repo.write("a.txt", "a\n")
    repo.commit()
    monkeypatch.delenv("VIBEX_DISABLE", raising=False)
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({"session_id": "s", "cwd": str(repo.root), "prompt": "x"})))
    cli.main(["hook", "capture"])
    assert not (repo.root / ".explainer" / "pending" / "s.json").exists()


def test_index_and_latest_links(repo, capsys):
    repo.write("a.py", "a = 1\n")
    assert cli.main(["explain", "--prompt", "alpha change"]) == 0
    repo.write("a.py", "a = 2\n")
    assert cli.main(["explain", "--prompt", "beta change"]) == 0
    index = (repo.root / ".explainer" / "index.html").read_text()
    assert index.index("beta change") < index.index("alpha change")  # newest first
    assert "href='reports/" in index
    latest = (repo.root / ".explainer" / "latest.html").read_text()
    assert "href='index.html'" in latest and "beta change" in latest


def test_open_without_reports(repo, capsys):
    assert cli.main(["open"]) == 1
    assert "no reports" in capsys.readouterr().out
