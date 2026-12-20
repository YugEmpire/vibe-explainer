# Changelog

## 0.1.0 (2026-12-20)

First release.

- Claude Code plugin: captures each prompt and a snapshot of the code, then writes a report in the background when Claude finishes a turn that changed files.
- `aice explain` command for any agent or any diff file; `aice doctor` setup check.
- Report: intent check (asked / understood / wrote, with mismatches), line-by-line explanations, clean-up list with safety labels, glossary.
- Code checks: unused imports, never-called functions and classes, duplicates, empty stubs, swallowed errors, broken Python syntax, leftover console.log, placeholders, hard-coded secrets, unused npm and pip packages.
- AI step through the Anthropic API or the Claude Code CLI, with structured output, server-side refusal fallback and one bounded retry; works without AI too.
- Verify step drops any AI claim about lines that didn't change or problems the code checks didn't find.
- Secrets are masked before sending and in the report; reports stay out of git.
