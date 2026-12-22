"""Command line entry point: `vibex`.

  vibex explain            explain your uncommitted changes (any agent, any editor)
  vibex doctor             check your setup
  vibex hook capture|stop  used by the Claude Code plugin; reads hook JSON on stdin
"""

from __future__ import annotations

import argparse
import html
import json
import os
import shutil
import subprocess
import sys
import time
import traceback
import webbrowser
from pathlib import Path

from . import __version__, config, git, store
from .learning import Learner
from .diff import parse_unified_diff
from .errors import VibexError
from .models import ChangeSet
from .pipeline import run
from .providers import NESTED_ENV, AnthropicProvider, ClaudeCliProvider, choose_provider
from .render import to_html, to_index, to_markdown, summary


# ---------------------------------------------------------------- reports

def write_report(changes: ChangeSet, stem: Path) -> Path:
    config.apply(changes.repo_root)
    learner = Learner.load() if config.learning_enabled() else None
    report = run(changes, choose_provider(), learner=learner)
    if learner is not None and report.explanation:
        learner.saw([g["term"] for g in report.explanation.get("glossary", [])])
        try:
            learner.save()
        except OSError as exc:
            report.notes.append(f"Couldn't save what you've learned: {exc}")
    html_path = stem.with_suffix(".html")
    html_path.write_text(to_html(report), encoding="utf-8")
    store.write_json(stem.with_suffix(".json"), summary(report, html_path.name))
    stem.with_suffix(".md").write_text(to_markdown(report), encoding="utf-8")  # written last: marks "done"
    latest = stem.parent.parent / "latest.html"
    page = html_path.read_text(encoding="utf-8")
    latest.write_text(page.replace("href='../index.html'", "href='index.html'"), encoding="utf-8")
    write_index(stem.parent)
    return html_path


def write_index(reports_dir: Path) -> Path:
    items = []
    for p in sorted(reports_dir.glob("*.json")):
        if p.name.endswith(".job.json"):
            continue
        data = store.read_json(p)
        if data:
            items.append(data)
    index = reports_dir.parent / "index.html"
    index.write_text(to_index(items), encoding="utf-8")
    return index


def _placeholder(path: Path, title: str, body: str) -> None:
    path.write_text(
        "<!doctype html><meta charset='utf-8'><meta http-equiv='refresh' content='5'>"
        f"<title>{html.escape(title)}</title><body style='font:16px/1.5 system-ui;max-width:640px;margin:60px auto;padding:0 20px'>"
        f"<h1>{html.escape(title)}</h1><p>{html.escape(body)}</p></body>",
        encoding="utf-8",
    )


# ---------------------------------------------------------------- hooks

def _read_hook_input() -> dict:
    try:
        raw = sys.stdin.read()
        return json.loads(raw) if raw.strip() else {}
    except ValueError:
        return {}


def _disabled() -> bool:
    return bool(os.environ.get(NESTED_ENV) or os.environ.get("VIBEX_DISABLE"))


def hook_capture(data: dict) -> int:
    """UserPromptSubmit: remember the prompt and a snapshot of the code right now."""
    if _disabled():
        return 0
    cwd = data.get("cwd") or os.getcwd()
    try:
        root = git.repo_root(cwd)
    except VibexError:
        return 0  # not a git project: stay silent, never block the user's prompt
    config.apply(root)
    if _disabled():
        return 0
    session = str(data.get("session_id") or "default")
    path = store.pending_path(root, session)
    pending = store.read_json(path)
    prompt = str(data.get("prompt") or "")
    if pending:  # a follow-up while the agent is still working: keep the first snapshot
        pending.setdefault("prompts", []).append(prompt)
    else:
        try:
            tree = git.snapshot(root)
        except VibexError as exc:
            store.log(root, f"capture failed: {exc}")
            return 0
        pending = {"before_tree": tree, "prompts": [prompt], "agent": "Claude Code", "started": time.time()}
    store.write_json(path, pending)
    return 0


def hook_stop(data: dict, sync: bool = False) -> int:
    """Stop: if the agent changed code since the prompt, build the report in the background."""
    if _disabled() or data.get("stop_hook_active"):
        return 0
    cwd = data.get("cwd") or os.getcwd()
    try:
        root = git.repo_root(cwd)
    except VibexError:
        return 0
    config.apply(root)
    if _disabled():
        return 0
    session = str(data.get("session_id") or "default")
    ppath = store.pending_path(root, session)
    pending = store.read_json(ppath)
    if not pending:
        return 0
    try:
        after = git.snapshot(root)
    except VibexError as exc:
        store.log(root, f"stop snapshot failed: {exc}")
        return 0
    ppath.unlink(missing_ok=True)
    if after == pending["before_tree"]:
        return 0  # the agent only talked; nothing to explain

    stem = store.new_report_stem(root)
    job = {"root": root, "before": pending["before_tree"], "after": after,
           "prompts": pending.get("prompts", []), "agent": pending.get("agent", "Claude Code"),
           "stem": str(stem)}
    job_path = stem.with_suffix(".job.json")
    store.write_json(job_path, job)
    html_path = stem.with_suffix(".html")
    _placeholder(html_path, "Explaining the change…",
                 "This page refreshes by itself. The report usually takes under two minutes.")

    if sync or os.environ.get("VIBEX_SYNC"):
        run_job(job_path)
    else:
        _spawn_worker(job_path)
    rel = Path(os.path.relpath(html_path, cwd)).as_posix()
    print(json.dumps({"systemMessage": f"Vibe Explainer: writing a plain-English report of this change to {rel}"}))
    return 0


def _spawn_worker(job_path: Path) -> None:
    cmd = [sys.executable, "-m", "vibex.cli", "worker", str(job_path)]
    env = dict(os.environ)
    src = str(Path(__file__).resolve().parent.parent)
    env["PYTHONPATH"] = src + os.pathsep + env.get("PYTHONPATH", "")
    kwargs: dict = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env)
    if os.name == "nt":
        kwargs["creationflags"] = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    else:
        kwargs["start_new_session"] = True
    subprocess.Popen(cmd, **kwargs)


def run_job(job_path: Path) -> int:
    job = store.read_json(job_path)
    if not job:
        return 1
    root, stem = job["root"], Path(job["stem"])
    try:
        diff_text = git.diff_trees(root, job["before"], job["after"])
        changes = ChangeSet(prompts=job.get("prompts", []), files=parse_unified_diff(diff_text),
                            repo_root=root, agent=job.get("agent", "unknown"), raw_diff=diff_text)
        write_report(changes, stem)
        store.log(root, f"report written: {stem.with_suffix('.html')}")
        return 0
    except Exception as exc:  # the report page must never be left spinning
        store.log(root, "report failed:\n" + traceback.format_exc())
        _placeholder(stem.with_suffix(".html"), "The report couldn't be made",
                     f"{exc}. Details are in .explainer/logs/vibex.log.")
        return 1
    finally:
        job_path.unlink(missing_ok=True)


# ---------------------------------------------------------------- explain (manual)

def cmd_explain(args) -> int:
    cwd = os.getcwd()
    try:
        config.apply(git.repo_root(cwd))
    except VibexError:
        config.apply(None)
    prompt = args.prompt or ""
    if args.prompt_file:
        prompt = Path(args.prompt_file).read_text(encoding="utf-8")
    if args.diff_file:
        diff_text = Path(args.diff_file).read_text(encoding="utf-8")
        try:
            root = git.repo_root(cwd)
        except VibexError:
            root = cwd
    else:
        root = git.repo_root(cwd)
        if git.has_head(root):
            before = git.resolve_tree(root, args.base)
        else:
            before = git.EMPTY_TREE  # no commits yet: everything counts as new
        diff_text = git.diff_trees(root, before, git.snapshot(root))
    changes = ChangeSet(prompts=[prompt] if prompt else [], files=parse_unified_diff(diff_text),
                        repo_root=root, agent=args.agent, raw_diff=diff_text)
    if args.diff_file:
        try:
            rel = Path(args.diff_file).resolve().relative_to(Path(root).resolve())
            changes.ignore_paths.append(rel.as_posix())
        except ValueError:
            pass  # the diff file lives outside the project, so the search never sees it
    if not changes.files:
        print("Nothing has changed since " + (args.base if not args.diff_file else "that diff") + ", so there's nothing to explain.")
        return 0
    stem = Path(args.out) / time.strftime("%Y%m%d-%H%M%S") if args.out else store.new_report_stem(root)
    stem.parent.mkdir(parents=True, exist_ok=True)
    print(f"Explaining {len(changes.files)} changed file(s)…", file=sys.stderr)
    if not prompt:
        print("Tip: add --prompt \"what you asked for\" so the report can check the AI did what you asked.",
              file=sys.stderr)
    html_path = write_report(changes, stem)
    print(f"Report: {html_path}")
    if args.open:
        webbrowser.open(html_path.resolve().as_uri())
    return 0


# ---------------------------------------------------------------- learning memory

def cmd_learn(args) -> int:
    learner = Learner.load()
    if args.forget:
        done = learner.mark(args.forget, known=False)
        learner.save()
        print("I'll explain these again: " + ", ".join(done))
        return 0
    if args.words:
        done = learner.mark(args.words, known=True)
        learner.save()
        print("Got it, I won't explain these again: " + ", ".join(done))
        print(f"Your level: {learner.level()}.")
        return 0
    known, familiar = learner.known(), learner.familiar()
    print(f"Your level: {learner.level()}")
    print(f"Words you know ({len(known)}): " + (", ".join(known) or "none yet"))
    print(f"Words you've seen a few times ({len(familiar)}): " + (", ".join(familiar) or "none yet"))
    if learner.path is not None and learner.path.exists():
        print(f"Stored in {learner.path}")
    else:
        print(f"Nothing saved yet. It will be stored in {learner.path} once you mark a word "
              "or a report with AI explanations is made.")
    return 0


def cmd_open(args) -> int:
    root = git.repo_root(os.getcwd())
    folder = Path(root) / store.FOLDER
    target = folder / ("index.html" if args.all else "latest.html")
    if not target.exists():
        print("There are no reports in this project yet.")
        return 1
    webbrowser.open(target.resolve().as_uri())
    print(f"Opened {target}")
    return 0


# ---------------------------------------------------------------- doctor

def cmd_doctor(_args) -> int:
    ok = True

    def line(good: bool, text: str) -> None:
        nonlocal ok
        ok = ok and good
        print(("  OK   " if good else "  FIX  ") + text)

    print(f"Vibe Explainer {__version__}")
    try:
        config.apply(git.repo_root(os.getcwd()))
    except VibexError:
        config.apply(None)
    line(sys.version_info >= (3, 10), f"Python {sys.version.split()[0]} (needs 3.10 or newer)")
    has_git = shutil.which("git") is not None
    line(has_git, "Git is installed" if has_git else "Git is missing: install it from https://git-scm.com/downloads")
    if has_git:
        try:
            line(True, f"This folder is a git project: {git.repo_root(os.getcwd())}")
        except VibexError:
            line(False, "This folder isn't a git project: run `git init` here")
    api = AnthropicProvider()
    cli = ClaudeCliProvider()
    print(("  OK   " if api.available() else "  --   ") + "Anthropic API (SDK + key or `ant auth login`)")
    if shutil.which("claude") is None:
        print("  --   Claude Code CLI (`claude`) not found (optional: it lets explanations use your Claude login)")
    else:
        state = cli.signed_in()
        if state is True:
            line(True, "Claude Code CLI (`claude`) is signed in, so explanations can use your Claude login")
        elif state is False:
            text = "Claude Code CLI (`claude`) is installed but not signed in: run `claude auth login`"
            if api.available():
                print("  --   " + text + " (not needed while the Anthropic API works)")
            else:
                line(False, text)
        else:
            print("  ??   Claude Code CLI (`claude`) found, but its sign-in couldn't be checked: "
                  "run `claude auth status`")
    try:
        p = choose_provider()
        print(f"  ->   AI explanations will use: {p.name}" + ("" if p.name != "none" else
              " (no AI found: you'll get code checks only)"))
    except VibexError as exc:
        line(False, str(exc))
    return 0 if ok else 1


# ---------------------------------------------------------------- main

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="vibex", description="Explain AI-written code in plain English.")
    parser.add_argument("--version", action="version", version=f"vibex {__version__}")
    sub = parser.add_subparsers(dest="cmd")

    ex = sub.add_parser("explain", help="explain the changes in this git project")
    ex.add_argument("--prompt", help="what you asked the AI for")
    ex.add_argument("--prompt-file", help="read the prompt from a file")
    ex.add_argument("--base", default="HEAD", help="compare against this commit (default: HEAD)")
    ex.add_argument("--diff-file", help="explain this unified diff instead of the working folder")
    ex.add_argument("--agent", default="unknown", help="which AI wrote the code (shown in the report)")
    ex.add_argument("--out", help="folder for the report (default: .explainer/reports)")
    ex.add_argument("--open", action="store_true", help="open the report in your browser")

    sub.add_parser("doctor", help="check your setup")
    ln = sub.add_parser("learn", help="tell the explainer which words you already understand")
    ln.add_argument("words", nargs="*", help="words you understand, e.g. import function")
    ln.add_argument("--forget", nargs="+", metavar="WORD", help="words to explain again")
    sub.add_parser("github", help="explain a push or pull request inside a GitHub Action")
    op = sub.add_parser("open", help="open the newest report in your browser")
    op.add_argument("--all", action="store_true", help="open the list of all reports instead")
    hk = sub.add_parser("hook", help="(used by the Claude Code plugin)")
    hk.add_argument("event", choices=["capture", "stop"])
    wk = sub.add_parser("worker", help=argparse.SUPPRESS)
    wk.add_argument("job")

    args = parser.parse_args(argv)
    try:
        if args.cmd == "explain":
            return cmd_explain(args)
        if args.cmd == "doctor":
            return cmd_doctor(args)
        if args.cmd == "learn":
            return cmd_learn(args)
        if args.cmd == "open":
            return cmd_open(args)
        if args.cmd == "github":
            from .github import run_github
            return run_github(write_report)
        if args.cmd == "hook":
            data = _read_hook_input()
            try:
                return hook_capture(data) if args.event == "capture" else hook_stop(data)
            except Exception:  # a hook must never break the user's session
                return 0
        if args.cmd == "worker":
            return run_job(Path(args.job))
        parser.print_help()
        return 0
    except VibexError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
