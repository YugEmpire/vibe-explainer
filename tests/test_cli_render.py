import io
import json
import subprocess
import sys
from pathlib import Path

from vibex import cli
from vibex.models import ChangeSet
from vibex.pipeline import Report
from vibex.render import to_html, to_markdown
from helpers import changes_between, snap


def hook(monkeypatch, event, data, capsys):
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(data)))
    code = cli.main(["hook", event])
    return code, capsys.readouterr().out


def test_full_hook_flow(repo, monkeypatch, capsys):
    monkeypatch.setenv("VIBEX_SYNC", "1")
    repo.write("app.py", "x = 1\n")
    repo.commit()
    root = str(repo.root)
    code, out = hook(monkeypatch, "capture", {"session_id": "abc", "cwd": root, "prompt": "add y"}, capsys)
    assert code == 0 and out == ""  # capture must print nothing (it would go into Claude's context)
    repo.write("app.py", "x = 1\ny = 2\n")
    code, out = hook(monkeypatch, "stop", {"session_id": "abc", "cwd": root}, capsys)
    assert code == 0
    msg = json.loads(out)["systemMessage"]
    assert ".explainer/reports/" in msg
    reports = list((repo.root / ".explainer" / "reports").glob("*.html"))
    assert len(reports) == 1
    page = reports[0].read_text()
    assert "add y" in page and "y = 2" in page
    assert (repo.root / ".explainer" / "latest.html").exists()
    # our folder never shows up as a change in the user's project
    status = subprocess.run(["git", "status", "--porcelain"], cwd=root, capture_output=True, text=True).stdout
    assert ".explainer" not in status


def test_no_change_no_report(repo, monkeypatch, capsys):
    repo.write("a.txt", "a\n")
    repo.commit()
    root = str(repo.root)
    hook(monkeypatch, "capture", {"session_id": "s", "cwd": root, "prompt": "what is this?"}, capsys)
    code, out = hook(monkeypatch, "stop", {"session_id": "s", "cwd": root}, capsys)
    assert code == 0 and out == ""
    assert not list((repo.root / ".explainer").glob("reports/*.html"))


def test_hooks_are_silent_outside_git_and_when_nested(tmp_path, monkeypatch, capsys):
    code, out = hook(monkeypatch, "capture", {"session_id": "s", "cwd": str(tmp_path), "prompt": "x"}, capsys)
    assert code == 0 and out == ""
    monkeypatch.setenv("VIBEX_NESTED", "1")
    code, out = hook(monkeypatch, "stop", {"session_id": "s", "cwd": str(tmp_path)}, capsys)
    assert code == 0 and out == ""


def test_follow_up_prompts_keep_first_snapshot(repo, monkeypatch, capsys):
    repo.write("a.txt", "a\n")
    repo.commit()
    root = str(repo.root)
    hook(monkeypatch, "capture", {"session_id": "s", "cwd": root, "prompt": "first"}, capsys)
    repo.write("a.txt", "b\n")
    hook(monkeypatch, "capture", {"session_id": "s", "cwd": root, "prompt": "second"}, capsys)
    pending = json.loads((repo.root / ".explainer" / "pending" / "s.json").read_text())
    assert pending["prompts"] == ["first", "second"]


def test_explain_command_without_commits(repo, capsys):
    repo.write("hello.py", "print('hi')\n")
    code = cli.main(["explain", "--prompt", "say hi"])
    out = capsys.readouterr().out
    assert code == 0 and "Report:" in out


def test_explain_nothing_changed(repo, capsys):
    repo.write("a.txt", "a\n")
    repo.commit()
    assert cli.main(["explain"]) == 0
    assert "nothing to explain" in capsys.readouterr().out


def test_explain_outside_git_gives_clear_error(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert cli.main(["explain"]) == 2
    assert "git init" in capsys.readouterr().err


def test_explain_diff_file_any_agent(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    d = tmp_path / "change.diff"
    d.write_text("diff --git a/x.py b/x.py\nnew file mode 100644\n--- /dev/null\n+++ b/x.py\n@@ -0,0 +1 @@\n+x = 1\n")
    out_dir = tmp_path / "out"
    assert cli.main(["explain", "--diff-file", str(d), "--agent", "Cursor", "--out", str(out_dir)]) == 0
    assert list(out_dir.glob("*.html"))


def test_doctor_runs(repo, capsys):
    cli.main(["doctor"])
    assert "Vibe Explainer" in capsys.readouterr().out


def test_report_escapes_html(repo):
    before = snap(repo)
    repo.write("x.html", "<script>alert(1)</script>\n")
    changes = changes_between(repo, before, prompt="<img src=x onerror=alert(1)>")
    r = Report(changes=changes, findings=[], explanation={
        "summary": "<b>bold</b>", "intent": {"you_asked": "", "ai_understood": "<i>", "ai_wrote": "",
                                              "mismatches": []},
        "files": [], "slop_explanations": {}, "glossary": []}, provider="fake", model="m")
    page = to_html(r)
    assert "<script>alert(1)</script>" not in page
    assert "<img src=x" not in page
    assert "&lt;script&gt;" in page
    assert "# What the AI changed" in to_markdown(r)


def test_failed_job_writes_error_page(repo, monkeypatch):
    stem = repo.root / ".explainer" / "reports" / "r1"
    stem.parent.mkdir(parents=True)
    job = stem.with_suffix(".job.json")
    job.write_text(json.dumps({"root": str(repo.root), "before": "nope", "after": "nope", "stem": str(stem)}))
    assert cli.run_job(job) == 1
    assert "couldn" in stem.with_suffix(".html").read_text()
    assert not job.exists()


def test_empty_changeset_report():
    r = Report(changes=ChangeSet(prompts=[], files=[], repo_root="."), findings=[], explanation=None,
               provider="none", model="")
    assert "What the AI changed" in to_html(r)


def test_background_worker_finishes(repo, monkeypatch, capsys):
    import time
    monkeypatch.delenv("VIBEX_SYNC", raising=False)
    repo.write("a.py", "a = 1\n")
    repo.commit()
    root = str(repo.root)
    hook(monkeypatch, "capture", {"session_id": "bg", "cwd": root, "prompt": "add b"}, capsys)
    repo.write("a.py", "a = 1\nb = 2\n")
    code, out = hook(monkeypatch, "stop", {"session_id": "bg", "cwd": root}, capsys)
    assert code == 0 and out
    deadline = time.time() + 30
    md = []
    while time.time() < deadline and not md:
        md = list((repo.root / ".explainer" / "reports").glob("*.md"))
        time.sleep(0.3)
    assert md, "the background worker didn't write the report"
    assert "b = 2" in next((repo.root / ".explainer" / "reports").glob("*.html")).read_text()
