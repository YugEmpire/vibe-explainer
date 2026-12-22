"""`vibex github`: run inside a GitHub Action on a push or pull request.

For repos written by Lovable, Bolt or any agent that pushes to GitHub:
- pull_request: explains base..head, using the PR title and description as "what you asked";
  posts (or updates) one comment on the PR.
- push: explains before..after, using the commit messages as "what you asked";
  writes the report to the run's summary page (and optionally a commit comment).
Both upload the full HTML report as a downloadable artifact (done by action.yml).
"""

from __future__ import annotations

import json
import os
import subprocess
import urllib.error
import urllib.request
from pathlib import Path

from . import git, store
from .diff import parse_unified_diff
from .errors import VibexError
from .models import ChangeSet

MARKER = "<!-- vibe-explainer -->"
OLD_MARKER = "<!-- ai-code-explainer -->"  # comments made before the rename get updated too
MAX_COMMENT = 60_000  # GitHub allows 65,536 characters
ZEROS = "0" * 40

AGENT_HINTS = [
    ("lovable", "Lovable"), ("gpt-engineer", "Lovable"), ("bolt", "Bolt"), ("stackblitz", "Bolt"),
    ("replit", "Replit"), ("cursor", "Cursor"), ("claude", "Claude"), ("codex", "Codex"),
    ("copilot", "GitHub Copilot"), ("devin", "Devin"),
]


def guess_agent(names: list[str]) -> str:
    joined = " ".join(n.lower() for n in names if n)
    for hint, label in AGENT_HINTS:
        if hint in joined:
            return label
    return "unknown agent"


def _run_git(args: list[str], root: str) -> tuple[int, str]:
    p = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    return p.returncode, p.stdout


def _ensure_commit(root: str, sha: str) -> bool:
    if _run_git(["cat-file", "-e", f"{sha}^{{commit}}"], root)[0] == 0:
        return True
    _run_git(["fetch", "--no-tags", "--depth=100", "origin", sha], root)
    return _run_git(["cat-file", "-e", f"{sha}^{{commit}}"], root)[0] == 0


def changes_from_event(event_name: str, event: dict, root: str) -> ChangeSet:
    if event_name in ("pull_request", "pull_request_target"):
        pr = event.get("pull_request") or {}
        base, head = pr.get("base", {}).get("sha"), pr.get("head", {}).get("sha")
        prompt = "\n\n".join(x for x in [pr.get("title") or "", pr.get("body") or ""] if x.strip())
        agent = guess_agent([(pr.get("user") or {}).get("login", ""), pr.get("head", {}).get("ref", ""),
                             pr.get("title", "")])
        if base and head and _ensure_commit(root, base) and _ensure_commit(root, head):
            # Like GitHub's own "Files changed": compare head with where it branched off.
            code, mb = _run_git(["merge-base", base, head], root)
            before = mb.strip() if code == 0 and mb.strip() else base
            return _changes(root, before, head, [prompt] if prompt else [], agent)
        raise VibexError("Couldn't find the pull request's commits. Use actions/checkout with fetch-depth: 0.")
    if event_name == "push":
        before, after = event.get("before") or "", event.get("after") or ""
        commits = event.get("commits") or []
        prompts = [c.get("message", "").strip() for c in commits if c.get("message", "").strip()]
        agent = guess_agent([(c.get("author") or {}).get("name", "") for c in commits]
                            + [(c.get("author") or {}).get("email", "") for c in commits]
                            + [(event.get("pusher") or {}).get("name", "")])
        if not after or after == ZEROS:
            raise VibexError("This push deleted a branch, so there's nothing to explain.")
        if not before or before == ZEROS or not _ensure_commit(root, before):
            code, parent = _run_git(["rev-parse", f"{after}^"], root)
            before = parent.strip() if code == 0 and parent.strip() else git.EMPTY_TREE
        return _changes(root, before, after, prompts[-20:], agent)
    raise VibexError(f"vibex github runs on push and pull_request events, not '{event_name}'.")


def _changes(root: str, before: str, after: str, prompts: list[str], agent: str) -> ChangeSet:
    b = before if before == git.EMPTY_TREE else git.resolve_tree(root, before)
    a = git.resolve_tree(root, after)
    diff = git.diff_trees(root, b, a)
    return ChangeSet(prompts=prompts, files=parse_unified_diff(diff), repo_root=root, agent=agent, raw_diff=diff)


def _api(method: str, url: str, token: str, body: dict | None = None) -> tuple[int, object]:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={
        "Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "vibe-explainer",
        **({"Content-Type": "application/json"} if data else {}),
    })
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read()
            return resp.status, json.loads(raw) if raw else None
    except urllib.error.HTTPError as exc:
        return exc.code, None
    except urllib.error.URLError:
        return 0, None


def comment_body(markdown: str, run_url: str) -> str:
    footer = f"\n\n[Full report with line-by-line view]({run_url}) (download **vibe-explainer-report** there)." \
        if run_url else ""
    if len(markdown) + len(footer) + len(MARKER) + 2 > MAX_COMMENT:
        cut = MAX_COMMENT - len(footer) - len(MARKER) - 200
        markdown = markdown[:cut] + "\n\n_The rest is too long for a comment; it's in the full report._"
    return f"{MARKER}\n{markdown}{footer}"


def post_pr_comment(api: str, repo: str, number: int, token: str, body: str) -> str:
    """Create the explainer's comment, or update it if it's already there."""
    existing = None
    for page in range(1, 11):
        status, items = _api("GET", f"{api}/repos/{repo}/issues/{number}/comments?per_page=100&page={page}", token)
        if status != 200 or not items:
            break
        existing = next((c for c in items if MARKER in (c.get("body") or "")
                         or OLD_MARKER in (c.get("body") or "")), None) or existing
        if len(items) < 100:
            break
    if existing:
        status, _ = _api("PATCH", f"{api}/repos/{repo}/issues/comments/{existing['id']}", token, {"body": body})
        return "updated" if status == 200 else f"failed ({status})"
    status, _ = _api("POST", f"{api}/repos/{repo}/issues/{number}/comments", token, {"body": body})
    return "created" if status == 201 else f"failed ({status})"


def run_github(write_report) -> int:
    env = os.environ
    event_name = env.get("GITHUB_EVENT_NAME", "")
    event_path = env.get("GITHUB_EVENT_PATH", "")
    root = git.repo_root(env.get("GITHUB_WORKSPACE") or os.getcwd())
    try:
        event = json.loads(Path(event_path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise VibexError(f"Couldn't read the GitHub event ({exc}). This command only works inside GitHub Actions.")

    changes = changes_from_event(event_name, event, root)
    if not changes.files:
        print("No file changes to explain.")
        return 0
    if not (env.get("ANTHROPIC_API_KEY") or env.get("ANTHROPIC_AUTH_TOKEN")) and env.get("VIBEX_PROVIDER") != "none":
        os.environ["VIBEX_PROVIDER"] = "none"
        print("::warning::No ANTHROPIC_API_KEY secret, so the report has code checks only.")

    stem = store.new_report_stem(root)
    html_path = write_report(changes, stem)
    markdown = stem.with_suffix(".md").read_text(encoding="utf-8")
    print(f"Report: {html_path}")

    summary_file = env.get("GITHUB_STEP_SUMMARY")
    if summary_file:
        with open(summary_file, "a", encoding="utf-8") as fh:
            fh.write(markdown + "\n")

    server = env.get("GITHUB_SERVER_URL", "https://github.com")
    run_url = f"{server}/{env.get('GITHUB_REPOSITORY', '')}/actions/runs/{env.get('GITHUB_RUN_ID', '')}" \
        if env.get("GITHUB_RUN_ID") else ""
    token = env.get("GITHUB_TOKEN") or env.get("INPUT_GITHUB_TOKEN") or ""
    api = env.get("GITHUB_API_URL", "https://api.github.com")
    repo = env.get("GITHUB_REPOSITORY", "")
    body = comment_body(markdown, run_url)

    if event_name.startswith("pull_request") and env.get("VIBEX_COMMENT", "true") == "true":
        number = (event.get("pull_request") or {}).get("number")
        if token and repo and number:
            result = post_pr_comment(api, repo, int(number), token, body)
            print(f"PR comment {result}.")
            if result.startswith("failed"):
                print("::warning::Couldn't comment on the PR. Give the workflow `pull-requests: write` permission.")
    elif event_name == "push" and env.get("VIBEX_COMMIT_COMMENT", "false") == "true" and token and repo:
        status, _ = _api("POST", f"{api}/repos/{repo}/commits/{event.get('after')}/comments", token, {"body": body})
        print("Commit comment created." if status == 201 else
              f"::warning::Couldn't comment on the commit ({status}). It needs `contents: write` permission.")
    return 0
