---
description: Tell the explainer which words you already understand, so reports stop defining them
argument-hint: word [word ...]
allowed-tools: Bash(python3:*), Bash(python:*)
---

Run this command and wait for it to finish:

!`python3 "${CLAUDE_PLUGIN_ROOT}/bin/aice" learn $ARGUMENTS 2>&1 || python "${CLAUDE_PLUGIN_ROOT}/bin/aice" learn $ARGUMENTS 2>&1`

Repeat its output to the user in one or two short sentences. With no words given, it lists what they know and their level.
