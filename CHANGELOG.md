# Changelog

## 0.2.3 (2026-12-22)

New name: **Vibe Explainer** (it was AI Code Explainer).

- The command is now `vibex`. `aice` still works.
- The Claude Code plugin is `vibe-explainer`, with `/vibe-explainer:explain` and `/vibe-explainer:learned`.
- Settings moved to `~/.vibex/` and `.vibex.json`, and the variables to `VIBEX_*`. The old `~/.aice/`, `.aice.json` and `AICE_*` are still read.
- Pull request comments made under the old name are updated in place, not duplicated.
- Reports stay in `.explainer/`.

Fixes from the first full test with live AI:

- `vibex doctor` checks that Claude Code is signed in, not only installed, and says to run `claude auth login` when it isn't. With the default `auto` setting, a signed-out Claude Code is skipped instead of failing later.
- With `--diff-file`, the diff file itself (and any `.diff` or `.patch` file in the project) no longer counts as code that uses something, so results match `--base`.
- An empty function that nothing uses is one finding, not two.
- A function's own text, such as its log message or docstring, no longer counts as something using it.
- The report's `.json` lists every changed file, not just the first three.
- Added an MIT license, which the Claude plugin directory requires.
- The slash commands may now run only this plugin's own script, not any `python3` command.
- The plugin's scripts moved from `bin/` to `scripts/`, because claude.ai won't install plugins that have a `bin/` folder.

## 0.2.2 (2026-12-22)

- Fix: the Python checks could stop with an error when a changed file had a function call (like `print()`) before any new function, so that file's Python findings went missing. Found by this repo's own GitHub Action on PR #3.

## 0.2.1 (2026-12-22)

Fixes from the first full test pass:

- Python: leftover `print()`, `breakpoint()` and `pdb.set_trace()` are flagged. A lone `print("DEBUG …")` is safe to remove; other prints are "check first".
- A copied function now shows which function it copies and where, with a link when that one is in the same report.
- The list of all reports shows "to keep and fix" as its own badge instead of counting it as "to check".
- An empty function that nothing uses is labelled as unfinished work, whether its name is public or private.
- A value nobody reads that comes from a call that only computes something (like `.slice()` or `JSON.stringify()`) is now "safe to remove".
- `aice learn` no longer says the memory file is saved before it exists.
- Reports made without `--prompt` are titled by the files they cover, and `aice explain` suggests adding `--prompt`.

## 0.2.0 (2026-12-20)

- Learning memory: words you mark as known (button in the report, `aice learn`, or `/ai-code-explainer:learned`) are never defined again; words seen 3+ times count as familiar; your level (beginner, getting there, confident) sets how much detail you get.
- GitHub Action for Lovable, Bolt and any repo on GitHub: explains every pull request (one comment, kept up to date) and every push (run summary), with the full report as a download.
- JavaScript/TypeScript: empty and "not implemented" functions, copies of existing functions, values nobody reads.
- New languages: Go, Rust, Java, Kotlin, C#, PHP, Ruby and Swift (hidden errors, stubs, debug leftovers, functions nothing uses).
- Copies are now found against functions anywhere in the project, not only in changed files.
- Settings files (`~/.aice/config.json`, `.aice.json`), a list of all reports (`.explainer/index.html`), `aice open`, and a plugin icon.

## 0.1.0 (2026-12-20)

First release.

- Claude Code plugin: captures each prompt and a snapshot of the code, then writes a report in the background when Claude finishes a turn that changed files.
- `aice explain` command for any agent or any diff file; `aice doctor` setup check.
- Report: intent check (asked / understood / wrote, with mismatches), line-by-line explanations, clean-up list with safety labels, glossary.
- Code checks: unused imports, never-called functions and classes, duplicates, empty stubs, swallowed errors, broken Python syntax, leftover console.log, placeholders, hard-coded secrets, unused npm and pip packages.
- AI step through the Anthropic API or the Claude Code CLI, with structured output, server-side refusal fallback and one bounded retry; works without AI too.
- Verify step drops any AI claim about lines that didn't change or problems the code checks didn't find.
- Secrets are masked before sending and in the report; reports stay out of git.
