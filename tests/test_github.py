import json
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from vibex import cli, github


def git(root, *args):
    return subprocess.run(["git", *args], cwd=root, check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def fake_github():
    state = {"calls": [], "comments": []}

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, body):
            data = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            state["calls"].append(("GET", self.path, self.headers.get("Authorization")))
            self._send(200, state["comments"])

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["content-length"])))
            state["calls"].append(("POST", self.path, body))
            state["comments"].append({"id": 7, "body": body["body"]})
            self._send(201, {"id": 7})

        def do_PATCH(self):
            body = json.loads(self.rfile.read(int(self.headers["content-length"])))
            state["calls"].append(("PATCH", self.path, body))
            self._send(200, {"id": 7})

    server = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    state["url"] = f"http://127.0.0.1:{server.server_port}"
    yield state
    server.shutdown()


def setup_env(monkeypatch, repo, tmp_path, name, event, api):
    path = tmp_path / "event.json"
    path.write_text(json.dumps(event))
    summary = tmp_path / "summary.md"
    for k, v in {"GITHUB_EVENT_NAME": name, "GITHUB_EVENT_PATH": str(path), "GITHUB_WORKSPACE": str(repo.root),
                 "GITHUB_STEP_SUMMARY": str(summary), "GITHUB_REPOSITORY": "me/app", "GITHUB_RUN_ID": "99",
                 "GITHUB_TOKEN": "tok", "GITHUB_API_URL": api}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    return summary


def test_guess_agent():
    assert github.guess_agent(["gpt-engineer-app[bot]"]) == "Lovable"
    assert github.guess_agent(["someone"]) == "unknown agent"


def test_pull_request_comment_created_then_updated(repo, tmp_path, monkeypatch, fake_github):
    repo.write("a.py", "a = 1\n")
    repo.commit()
    base = git(repo.root, "rev-parse", "HEAD")
    git(repo.root, "checkout", "-qb", "feature")
    repo.write("a.py", "import os\na = 1\n")
    repo.commit()
    head = git(repo.root, "rev-parse", "HEAD")
    event = {"pull_request": {"number": 3, "title": "Add os", "body": "please", "user": {"login": "lovable-dev[bot]"},
                              "base": {"sha": base}, "head": {"sha": head, "ref": "feature"}}}
    summary = setup_env(monkeypatch, repo, tmp_path, "pull_request", event, fake_github["url"])
    assert cli.main(["github"]) == 0
    posts = [c for c in fake_github["calls"] if c[0] == "POST"]
    assert posts and posts[0][1] == "/repos/me/app/issues/3/comments"
    body = posts[0][2]["body"]
    assert github.MARKER in body and "Add os" in body and "actions/runs/99" in body
    assert "Lovable" in summary.read_text()
    # second run updates the same comment instead of adding another
    assert cli.main(["github"]) == 0
    assert any(c[0] == "PATCH" and c[1] == "/repos/me/app/issues/comments/7" for c in fake_github["calls"])
    assert len([c for c in fake_github["calls"] if c[0] == "POST"]) == 1


def test_push_uses_commit_messages_and_summary(repo, tmp_path, monkeypatch, fake_github):
    repo.write("app.js", "const a = 1\n")
    repo.commit()
    before = git(repo.root, "rev-parse", "HEAD")
    repo.write("app.js", "const a = 1\nconsole.log(a)\n")
    repo.commit("Log the value")
    after = git(repo.root, "rev-parse", "HEAD")
    event = {"before": before, "after": after,
             "commits": [{"message": "Log the value", "author": {"name": "Bolt", "email": "x"}}]}
    summary = setup_env(monkeypatch, repo, tmp_path, "push", event, fake_github["url"])
    assert cli.main(["github"]) == 0
    text = summary.read_text()
    assert "Log the value" in text
    assert "debugging" in text.lower()  # the console.log line is flagged
    assert not [c for c in fake_github["calls"] if c[0] == "POST"]  # no commit comment by default


def test_first_push_with_zero_before(repo, tmp_path, monkeypatch, fake_github):
    repo.write("x.py", "x = 1\n")
    repo.commit()
    after = git(repo.root, "rev-parse", "HEAD")
    event = {"before": "0" * 40, "after": after, "commits": []}
    summary = setup_env(monkeypatch, repo, tmp_path, "push", event, fake_github["url"])
    assert cli.main(["github"]) == 0
    assert "x.py" in summary.read_text()


def test_wrong_event_is_a_clear_error(repo, tmp_path, monkeypatch, capsys):
    setup_env(monkeypatch, repo, tmp_path, "issues", {}, "http://127.0.0.1:9")
    assert cli.main(["github"]) == 2
    assert "push and pull_request" in capsys.readouterr().err


def test_long_comment_is_cut_with_a_note():
    body = github.comment_body("x" * 70_000, "https://example.com/run")
    assert len(body) <= github.MAX_COMMENT and "too long for a comment" in body
