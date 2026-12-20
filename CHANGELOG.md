# Changelog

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
