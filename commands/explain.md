---
description: Explain your uncommitted changes in plain English (writes an HTML report)
allowed-tools: Bash(python3:*), Bash(python:*)
---

Run this command and wait for it to finish:

!`python3 "${CLAUDE_PLUGIN_ROOT}/bin/aice" explain --agent "Claude Code" 2>&1 || python "${CLAUDE_PLUGIN_ROOT}/bin/aice" explain --agent "Claude Code" 2>&1`

Tell the user, in one short sentence, where the report was written (the path after "Report:"), or repeat the error message if there was one. Don't summarise the report yourself.
