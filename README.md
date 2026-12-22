# Vibe Explainer

Explains code written by AI coding agents in plain English, for people who can't read code.

After every Claude Code turn that changes your files, it writes a report you open in your browser:

1. **Did it do what you asked?** What you asked, what the AI understood, and what it actually wrote, side by side, with any mismatch flagged in plain English.
2. **Line by line.** Every changed line, grouped into small blocks, each explained in plain English.
3. **Things to clean up.** Unused imports, functions nothing calls, copies of existing code, empty placeholder functions, hidden errors, leftover debug lines, values nobody reads, secrets written into code and unused packages. Each one is labelled **Safe to remove**, **Check first** or **Keep (needs fixing, not deleting)**, with the reason.

It learns as you do: words you mark as known are never explained again, and reports get shorter as your level rises (beginner → getting there → confident).

Three ways to use it:

| Where your code is written | What to use |
|---|---|
| Claude Code | The plugin (below) |
| Lovable, Bolt or anything that pushes to GitHub | The GitHub Action (below) |
| Anything else (Cursor, Codex, a diff file) | The `vibex` command (below) |

## Install (Claude Code plugin)

You need Python 3.10 or newer and Git.

In Claude Code 2.1.275 or later, one step:

```
/plugin install vibe-explainer --marketplace YugEmpire/vibe-explainer
```

On older versions:

```
/plugin marketplace add YugEmpire/vibe-explainer
/plugin install vibe-explainer@vibe-explainer
```

While this repo is private, these commands only work on a computer that's signed in to GitHub with access to it.

Then restart Claude Code and keep working as usual. When Claude changes code, you'll see a line like

```
Vibe Explainer: writing a plain-English report of this change to .explainer/reports/20261220-104512.html
```

Open that file in your browser. `.explainer/latest.html` always holds the newest report.

`.explainer/index.html` lists every report, newest first.

Inside Claude Code you can also run:

- `/vibe-explainer:explain` to explain all your uncommitted changes now.
- `/vibe-explainer:learned import function` to say you understand those words.

## Install (GitHub Action, for Lovable and Bolt repos)

Lovable and Bolt save your app to GitHub. This Action explains every push and pull request there, on GitHub's own computers.

1. **Let your other repos use this one.** In this repo (vibe-explainer) on GitHub: Settings → Actions → General → Access → "Accessible from repositories owned by the user". This is only needed while this repo is private.
2. **Add your Anthropic API key to the app's repo.** Create an API key in the Claude Console, where API usage is billed per use, separately from a Claude plan. In the app's repo: Settings → Secrets and variables → Actions → New repository secret, named `ANTHROPIC_API_KEY`. You can skip this step: the Action then gives code checks only.
3. **Add the workflow.** Copy [`examples/explain-ai-changes.yml`](examples/explain-ai-changes.yml) into the app's repo as `.github/workflows/explain-ai-changes.yml`.

After that:

- **Pull requests** get one comment with the report, which updates when new commits arrive.
- **Pushes to main** (how Lovable and Bolt usually save) get the report on the run's summary page: Actions tab → the run → Summary.
- Every run has the full HTML report to download as **vibe-explainer-report**.

Action options: `model`, `effort`, `comment-on-pr` (default `true`), `comment-on-commit` (default `false`, needs `contents: write`).

## Install (command line, any agent)

```
pip install "vibe-explainer[api] @ git+https://github.com/YugEmpire/vibe-explainer"
```

Then, inside your project folder:

```
vibex explain --prompt "what you asked the AI to do" --open
```

| Command | What it does |
|---|---|
| `vibex explain` | Explain everything that changed since your last commit |
| `vibex explain --base main` | Explain everything that changed since the `main` branch |
| `vibex explain --diff-file change.diff --agent Cursor` | Explain any diff file, no git needed |
| `vibex explain --prompt-file ask.txt` | Read what you asked from a file |
| `vibex open` / `vibex open --all` | Open the newest report / the list of all reports |
| `vibex learn import function` | Tell it you understand these words |
| `vibex learn` | Show your level and the words you know |
| `vibex learn --forget import` | Start explaining a word again |
| `vibex doctor` | Check that Python, Git and the AI connection are set up, including that Claude Code is signed in |

## Where the AI explanations come from

The clean-up list comes from code checks and always works offline. The plain-English explanations need an AI. The tool tries these in order:

1. **The Anthropic API**, if the `anthropic` Python package is installed and you're signed in (`ant auth login`) or have set `ANTHROPIC_API_KEY`.
2. **Your Claude Code login**, through the `claude` command. No API key needed. This uses your Claude plan's usage. It's skipped if Claude Code isn't signed in (`claude auth login` fixes that).
3. **No AI.** You still get the report with the code checks, plus a note on how to turn explanations on.

## Settings

Put settings in `~/.vibex/config.json` (all projects) or `.vibex.json` in a project (that project only). For example:

```json
{"provider": "claude-cli", "effort": "medium", "learning": true, "disabled": false}
```

| Setting | Environment variable | Meaning | Default |
|---|---|---|---|
| `provider` | `VIBEX_PROVIDER` | `auto`, `anthropic`, `claude-cli` or `none` | `auto` |
| `model` | `VIBEX_MODEL` | Claude model for explanations | `claude-opus-5-5` (API), your Claude Code default (CLI) |
| `effort` | `VIBEX_EFFORT` | How hard the model thinks (API only): `low`, `medium`, `high` | `medium` |
| `learning` | `VIBEX_LEARNING` | Use the learning memory | `true` |
| `disabled` | `VIBEX_DISABLE` | Switch the plugin off | `false` |

Environment variables beat the project file, which beats the home file.

Every change that gets explained costs one AI call (two if the first answer fails the checks). Set `"disabled": true` when you don't want that.

## Learning memory

- Stored only on your computer, in `~/.vibex/learning.json`.
- Each word in a report's "Words used above" section counts as seen. After 3 sightings it's "familiar" and only defined when it really matters.
- Press **I know this** next to a word in a report and paste what it copies into Claude Code (`/vibe-explainer:learned "word"`), or run `vibex learn WORD`. Either way it's never defined again.
- Your level sets how much detail you get: **beginner** (every line, every word), **getting there** (shorter, related lines grouped), **confident** (one sentence per block, focus on logic, risks and mismatches).
- The intent check and the clean-up list stay complete at every level.

## Privacy

- Your code and prompt are sent only to the AI you set up above, the same place Claude Code already sends them.
- Anything that looks like a password or secret key is masked before it's sent, and in the report.
- Reports stay on your computer in `.explainer/`, which is added to `.git/info/exclude` so it never ends up in your commits.

## How it works

```
prompt ─► CAPTURE (snapshot of your files) ─► agent works ─► DIFF (exactly which lines changed)
                                                               │
                                                SLOP SCAN (code checks, decides the labels)
                                                               │
                                                EXPLAIN (the one AI step)
                                                               │
                                                VERIFY (drops anything pointing at lines that didn't
                                                        change, or problems the checks didn't find; 1 retry max)
                                                               │
                                                REPORT (.explainer/reports/*.html and *.md)
```

- Snapshots are made with a temporary git index, so your staging area, branches and commits are never touched.
- The AI never decides what's safe to remove: fixed rules in code do. The AI only explains.
- The report is built in the background, so Claude Code never waits for it.

## Development

```
pip install -e ".[api,dev]"
pytest
```

| Path | What's there |
|---|---|
| `src/vibex/diff.py` | Reads a git diff into files, hunks and line numbers |
| `src/vibex/slop/` | Code checks: `python.py` (Python's own parser), `js.py` (JavaScript/TypeScript), `other.py` (Go, Rust, Java, Kotlin, C#, PHP, Ruby, Swift), `common.py` (any file) |
| `src/vibex/learning.py` | The learning memory |
| `src/vibex/config.py` | Settings files |
| `src/vibex/github.py`, `action.yml` | The GitHub Action |
| `src/vibex/prompt.py` | The AI instructions and the answer format |
| `src/vibex/providers.py` | Anthropic API, Claude Code CLI, or none |
| `src/vibex/verify.py` | Checks the AI's answer against the real change |
| `src/vibex/render.py` | HTML and Markdown reports |
| `src/vibex/cli.py` | The `vibex` command and the Claude Code hooks |
| `.claude-plugin/`, `hooks/`, `scripts/`, `commands/` | The Claude Code plugin |

## What each language gets

| Language | Checks |
|---|---|
| Python | Unused imports, functions/classes nothing uses, copies of existing functions (anywhere in the project), empty stubs, hidden errors, leftover print()/breakpoint(), broken syntax |
| JavaScript / TypeScript | Unused imports, functions nothing uses, copies of existing functions, empty or "not implemented" functions, values nobody reads, hidden errors, leftover console.log, unused npm packages |
| Go, Rust, Java, Kotlin, C#, PHP, Ruby, Swift | Hidden errors, unfinished stubs (todo!, TODO(), NotImplemented…), leftover debug output, functions nothing uses |
| Any file | Placeholders and TODO notes, passwords and keys written into code |

Every language gets the AI explanation and the intent check.

## Used the old name?

This project was called AI Code Explainer, with the command `aice`. Nothing you set up breaks:

- `aice` still works and does the same as `vibex`.
- `~/.aice/config.json`, `~/.aice/learning.json`, `.aice.json` and `AICE_*` variables are still read. New saves go to `~/.vibex/`.
- To move the Claude Code plugin to the new name, uninstall `ai-code-explainer` and install `vibe-explainer` as above.

## Limits

- Only Python is read with a real parser. The other languages use careful pattern matching, so their labels lean towards "Check first".
- Very large changes (over about 100,000 tokens of diff) are explained up to that limit; the remaining files are listed without explanations.
- The GitHub Action needs an Anthropic API key for explanations; your Claude plan's login only works on your own computer.

## License

MIT, see [LICENSE](LICENSE).
