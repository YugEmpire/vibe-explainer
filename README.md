# AI Code Explainer

Explains code written by AI coding agents in plain English, for people who can't read code.

After every Claude Code turn that changes your files, it writes a report you open in your browser:

1. **Did it do what you asked?** What you asked, what the AI understood, and what it actually wrote, side by side, with any mismatch flagged in plain English.
2. **Line by line.** Every changed line, grouped into small blocks, each explained in plain English.
3. **Things to clean up.** Unused imports, functions nothing calls, copies of existing code, empty placeholder functions, hidden errors, leftover debug lines, secrets written into code and unused packages. Each one is labelled **Safe to remove**, **Check first** or **Keep (needs fixing, not deleting)**, with the reason.

It works with any git project. Claude Code is the first agent it plugs into; the `aice explain` command works with any agent (Cursor, Lovable, Bolt, Codex…) or any diff.

## Install (Claude Code plugin)

You need Python 3.10 or newer and Git.

In Claude Code 2.1.275 or later, one step:

```
/plugin install ai-code-explainer --marketplace YugEmpire/ai-code-explainer
```

On older versions:

```
/plugin marketplace add YugEmpire/ai-code-explainer
/plugin install ai-code-explainer@ai-code-explainer
```

Then restart Claude Code and keep working as usual. When Claude changes code, you'll see a line like

```
AI Code Explainer: writing a plain-English report of this change to .explainer/reports/20261220-104512.html
```

Open that file in your browser. `.explainer/latest.html` always holds the newest report.

You can also run `/ai-code-explainer:explain` at any time to explain all your uncommitted changes.

## Install (command line, any agent)

```
pip install "ai-code-explainer[api] @ git+https://github.com/YugEmpire/ai-code-explainer"
```

Then, inside your project folder:

```
aice explain --prompt "what you asked the AI to do" --open
```

| Command | What it does |
|---|---|
| `aice explain` | Explain everything that changed since your last commit |
| `aice explain --base main` | Explain everything that changed since the `main` branch |
| `aice explain --diff-file change.diff --agent Cursor` | Explain any diff file, no git needed |
| `aice explain --prompt-file ask.txt` | Read what you asked from a file |
| `aice doctor` | Check that Python, Git and the AI connection are set up |

## Where the AI explanations come from

The clean-up list comes from code checks and always works offline. The plain-English explanations need an AI. The tool tries these in order:

1. **The Anthropic API**, if the `anthropic` Python package is installed and you're signed in (`ant auth login`) or have set `ANTHROPIC_API_KEY`.
2. **Your Claude Code login**, through the `claude` command. No API key needed. This uses your Claude plan's usage.
3. **No AI.** You still get the report with the code checks, plus a note on how to turn explanations on.

Settings (environment variables):

| Variable | Meaning | Default |
|---|---|---|
| `AICE_PROVIDER` | `auto`, `anthropic`, `claude-cli` or `none` | `auto` |
| `AICE_MODEL` | Claude model for explanations | `claude-opus-5-5` (API), your Claude Code default (CLI) |
| `AICE_EFFORT` | How hard the model thinks (API only): `low`, `medium`, `high` | `medium` |
| `AICE_DISABLE` | Set to `1` to switch the plugin off | off |

Every change that gets explained costs one AI call (two if the first answer fails the checks). Set `AICE_DISABLE=1` when you don't want that.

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
| `src/aice/diff.py` | Reads a git diff into files, hunks and line numbers |
| `src/aice/slop/` | Code checks: `python.py` (uses Python's own parser), `js.py` (JavaScript/TypeScript), `common.py` (any file) |
| `src/aice/prompt.py` | The AI instructions and the answer format |
| `src/aice/providers.py` | Anthropic API, Claude Code CLI, or none |
| `src/aice/verify.py` | Checks the AI's answer against the real change |
| `src/aice/render.py` | HTML and Markdown reports |
| `src/aice/cli.py` | The `aice` command and the Claude Code hooks |
| `.claude-plugin/`, `hooks/`, `bin/`, `commands/` | The Claude Code plugin |

## Limits in v0.1

- Python checks are thorough; JavaScript/TypeScript checks use pattern matching and lean towards "Check first".
- Very large changes (over about 100,000 tokens of diff) are explained up to that limit; the remaining files are listed without explanations.
- Planned: a learning memory that explains less as you understand more, and a GitHub app for Lovable and Bolt repos.
