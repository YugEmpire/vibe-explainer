"""Regression tests for the problems the v0.2.2 live-AI test found."""

import json
import shutil
import subprocess
from pathlib import Path

from vibex import cli, providers, slop
from vibex.render import summary
from helpers import changes_between, snap


def _fake_claude(monkeypatch, logged_in):
    """Pretend `claude` is installed and answers `claude auth status` like this."""
    real_which, real_run = shutil.which, subprocess.run
    monkeypatch.setattr(shutil, "which", lambda name, *a, **k: "/usr/bin/claude" if name == "claude"
                        else real_which(name, *a, **k))

    def run(cmd, **kw):
        if cmd[0] != "/usr/bin/claude":
            return real_run(cmd, **kw)  # git and friends run for real
        assert cmd[1:] == ["auth", "status"], cmd
        out = json.dumps({"loggedIn": logged_in, "authMethod": "claude.ai" if logged_in else "none"})
        return subprocess.CompletedProcess(cmd, 0 if logged_in else 1, out, "")

    monkeypatch.setattr(providers.subprocess, "run", run)
    monkeypatch.setattr(providers.AnthropicProvider, "available", lambda self: False)


def test_doctor_says_fix_when_claude_code_is_signed_out(repo, monkeypatch, capsys):
    _fake_claude(monkeypatch, False)
    code = cli.main(["doctor"])
    out = capsys.readouterr().out
    assert code == 1
    assert "FIX" in out and "not signed in" in out and "claude auth login" in out


def test_doctor_ok_when_claude_code_is_signed_in(repo, monkeypatch, capsys):
    _fake_claude(monkeypatch, True)
    code = cli.main(["doctor"])
    out = capsys.readouterr().out
    assert code == 0 and "is signed in" in out


def test_auto_skips_signed_out_claude_code(monkeypatch):
    _fake_claude(monkeypatch, False)
    monkeypatch.setenv("VIBEX_PROVIDER", "auto")
    assert providers.choose_provider().name == "none"  # code checks only, with a clear note
    _fake_claude(monkeypatch, True)
    assert providers.choose_provider().name == "claude-cli"


def test_signed_out_error_at_runtime_says_how_to_fix():
    def run(cmd, **kw):
        return subprocess.CompletedProcess(cmd, 1, "", "Invalid API key · Please run /login")

    try:
        providers.ClaudeCliProvider(runner=run).complete("hi")
    except providers.ProviderError as exc:
        assert "claude auth login" in str(exc)
    else:
        raise AssertionError("expected an error")


PY_BASE = "def used():\n    return 1\n\nprint(used())\n"
PY_NEW = PY_BASE + "\n\ndef orphan_helper():\n    return 2\n\n\ndef future_sync():\n    pass\n"


def _report_json(repo, capsys, *args):
    assert cli.main(["explain", *args]) == 0
    capsys.readouterr()
    jsons = sorted((repo.root / ".explainer" / "reports").glob("*.json"))
    return json.loads(jsons[-1].read_text())


def _explain_findings(repo, monkeypatch, capsys, *args):
    """Run `explain` through the CLI and return the findings it reported."""
    seen = {}
    real = cli.run

    def spy(changes, provider, **kw):
        report = real(changes, provider, **kw)
        seen["findings"] = {(f.kind, f.symbol) for f in report.findings}
        return report

    monkeypatch.setattr(cli, "run", spy)
    assert cli.main(["explain", *args]) == 0
    capsys.readouterr()
    return seen["findings"]


def test_diff_file_in_the_project_does_not_count_as_usage(repo, monkeypatch, capsys):
    repo.write("app.py", PY_BASE)
    repo.write("package.json", '{\n  "dependencies": {\n  }\n}\n')
    repo.commit()
    repo.write("app.py", PY_NEW)
    repo.write("package.json", '{\n  "dependencies": {\n    "lodash": "^4.0.0"\n  }\n}\n')
    repo.commit("feature")
    by_base = _explain_findings(repo, monkeypatch, capsys, "--base", "HEAD~1")
    diff = subprocess.run(["git", "diff", "HEAD~1"], cwd=repo.root, capture_output=True, text=True).stdout
    (repo.root / "change.diff").write_text(diff)  # untracked, inside the project
    (repo.root / "old.patch").write_text(diff)
    by_file = _explain_findings(repo, monkeypatch, capsys, "--diff-file", "change.diff")
    assert ("never_called", "orphan_helper") in by_base
    assert any("lodash" in sym for _k, sym in by_base)
    assert by_file == by_base


def test_diff_file_named_anything_is_ignored(repo, monkeypatch, capsys):
    repo.write("app.py", PY_BASE)
    repo.commit()
    repo.write("app.py", PY_NEW)
    repo.commit("feature")
    diff = subprocess.run(["git", "diff", "HEAD~1"], cwd=repo.root, capture_output=True, text=True).stdout
    (repo.root / "my-change.txt").write_text(diff)
    kinds = _explain_findings(repo, monkeypatch, capsys, "--diff-file", "my-change.txt")
    assert ("never_called", "orphan_helper") in kinds


def test_empty_unused_function_is_one_finding(repo):
    repo.write("app.py", PY_BASE)
    repo.commit()
    before = snap(repo)
    repo.write("app.py", PY_NEW)
    found = [f for f in slop.scan(changes_between(repo, before)) if f.symbol == "future_sync"]
    assert len(found) == 1
    assert found[0].kind == "never_called" and found[0].safety == "check_first"
    assert "empty" in found[0].evidence and "unfinished" in found[0].reason


def test_function_own_text_is_not_a_use(repo):
    repo.write("panel.ts", "export const x = 1;\n")
    repo.commit()
    before = snap(repo)
    repo.write("panel.ts", (
        "export const x = 1;\n\n"
        "function safeParseMetadata(raw: string) {\n"
        '  console.log("DEBUG safeParseMetadata " + raw);\n'
        "  return JSON.parse(raw);\n"
        "}\n\n"
        "const quick = (n: number) => n + 1\n"
        "export const y = quick(2)\n"
    ))
    found = {(f.kind, f.symbol) for f in slop.scan(changes_between(repo, before))}
    assert ("never_called", "safeParseMetadata") in found
    assert ("never_called", "quick") not in found  # used on the next line, outside its own body


def test_python_function_own_text_is_not_a_use(repo):
    repo.write("app.py", PY_BASE)
    repo.commit()
    before = snap(repo)
    repo.write("app.py", PY_BASE + '\n\ndef lonely():\n    """lonely does a thing"""\n    return "lonely"\n')
    found = {(f.kind, f.symbol) for f in slop.scan(changes_between(repo, before))}
    assert ("never_called", "lonely") in found


def test_kotlin_expression_body_does_not_hide_later_uses(repo):
    repo.write("seed.kt", "val seed = 1\n")
    repo.commit()
    before = snap(repo)
    repo.write("app.kt", "fun double(x: Int) = x * 2\n\nfun run() {\n    println(double(2))\n}\n")
    found = {(f.kind, f.symbol) for f in slop.scan(changes_between(repo, before))}
    assert ("never_called", "double") not in found


def test_report_json_lists_every_changed_path(repo, capsys):
    repo.write("seed.txt", "x\n")
    repo.commit()
    for name in ("a.py", "b.py", "c.py", "d.py"):
        repo.write(name, "x = 1\n")
    data = _report_json(repo, capsys)
    assert data["files"] == 4 and len(data["paths"]) == 4
