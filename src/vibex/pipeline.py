"""Runs the graph: diff -> slop scan -> explain (AI) -> verify -> report data."""

from __future__ import annotations

import os
import time
from dataclasses import dataclass, field

from . import slop
from .diff import numbered_diff
from .errors import ProviderError
from .learning import Learner
from .models import ChangeSet, Finding
from .prompt import OUTPUT_SCHEMA, build_user_message
from .providers import NoProvider, Provider
from .slop.common import mask_secrets
from .verify import retry_feedback, schema_errors, verify

MAX_DIFF_CHARS = 400_000  # about 100k tokens of diff; bigger files are named, not cut

TEMPLATES = {
    "unused_import": "This line brings in `{symbol}`, but nothing in the file uses it. It's clutter.",
    "never_called": "`{symbol}` was written but nothing ever runs it, so it has no effect on your app.",
    "stub": "`{symbol}` looks like a finished piece of code but is empty inside, so it does nothing yet.",
    "duplicate": "`{symbol}` is a copy of `{related_symbol}` ({related_file} line {related_line}). "
                 "If one copy gets fixed, the other won't.",
    "swallowed_error": "When something goes wrong here, the error is hidden instead of reported, so you'd never know.",
    "debug_leftover": "This prints a debugging message. It was useful while building, but the app may not need it.",
    "unused_variable": "`{symbol}` is given a value that nothing ever reads.",
    "placeholder": "The AI left a note or stand-in here, which usually means something is unfinished or fake.",
    "hardcoded_secret": "A password or secret key is written straight into the code, where anyone who sees the code can read it.",
    "unused_dependency": "The package `{symbol}` was added to your project, but no code uses it.",
    "broken_syntax": "This file has a mistake that stops it from running at all.",
    "scanner_error": "One of the checks broke while reading this change, so some problems may not be listed.",
}

SAFETY_LABEL = {
    "safe_to_remove": "Safe to remove",
    "check_first": "Check first",
    "keep": "Keep (needs fixing, not deleting)",
}


@dataclass
class Report:
    changes: ChangeSet
    findings: list[Finding]
    explanation: dict | None
    provider: str
    model: str
    created: float = field(default_factory=time.time)
    notes: list[str] = field(default_factory=list)  # plain-English notes for the reader
    problems: list[str] = field(default_factory=list)  # what the verify step dropped
    uncovered: dict[str, list[int]] = field(default_factory=dict)
    skipped_files: list[str] = field(default_factory=list)
    level: str = ""  # the learner's level when this report was made


def _fill_templates(findings: list[Finding], ai: dict[str, str]) -> None:
    for f in findings:
        template = TEMPLATES.get(f.kind, f.evidence)
        if f.kind == "duplicate" and not f.related_file:
            template = "`{symbol}` is a copy of code that already exists. If one copy gets fixed, the other won't."
        f.plain_english = ai.get(f.id) or template.format(
            symbol=f.symbol, related_symbol=f.related_symbol, related_file=f.related_file,
            related_line=f.related_line)


def run(changes: ChangeSet, provider: Provider, max_attempts: int = 2,
        learner: Learner | None = None) -> Report:
    findings = slop.scan(changes)
    report = Report(changes=changes, findings=findings, explanation=None,
                    provider=provider.name, model=getattr(provider, "model", "") or "")

    if not changes.files:
        report.notes.append("Nothing changed in your files, so there's nothing to explain.")
        _fill_templates(findings, {})
        return report

    diff_text, skipped = numbered_diff(changes.files, MAX_DIFF_CHARS)
    report.skipped_files = skipped
    if skipped:
        report.notes.append(
            f"{len(skipped)} file(s) were too big to explain in one go and are listed without explanations."
        )
    explained_paths = {f.display_path for f in changes.files if f.display_path not in skipped}
    diff_text = mask_secrets(diff_text)

    if isinstance(provider, NoProvider):
        how = ("add an ANTHROPIC_API_KEY secret to this repository" if os.environ.get("GITHUB_ACTIONS")
               else "sign in to Claude Code (the `claude` command) or set ANTHROPIC_API_KEY")
        report.notes.append(
            "AI explanations are off, so this report shows only what the code checker found. "
            f"To turn them on, {how}."
        )
        _fill_templates(findings, {})
        return report

    feedback = None
    for attempt in range(1, max_attempts + 1):
        try:
            result = provider.complete(build_user_message(
                changes, diff_text, findings, feedback,
                learner.prompt_block() if learner is not None else None))
        except ProviderError as exc:
            report.notes.append(f"The AI explanation couldn't be made: {exc} The code checks below still ran.")
            break
        report.model = result.model or report.model
        errors = schema_errors(result.data, OUTPUT_SCHEMA)
        v = verify(result.data if isinstance(result.data, dict) else {}, changes, findings, explained_paths)
        total_added = sum(len(f.added_line_numbers()) for f in changes.files if f.display_path in explained_paths)
        uncovered = sum(len(x) for x in v.uncovered.values())
        too_thin = total_added > 0 and uncovered / total_added > 0.5
        if (errors or v.needs_retry or too_thin) and attempt < max_attempts:
            feedback = "\n".join(f"- {e}" for e in errors[:20]) + "\n" + retry_feedback(v)
            continue
        if learner is not None:
            # Encode the rule twice: the AI is told, and code removes known words anyway.
            v.data["glossary"] = [g for g in v.data["glossary"] if not learner.is_known(g["term"])]
            report.level = learner.level()
        report.explanation = v.data
        report.problems = v.problems
        report.uncovered = v.uncovered
        break

    for f in findings:  # the AI may only make a label more careful, never less
        if f.id in (report.explanation or {}).get("raise_caution", []) and f.safety == "safe_to_remove":
            f.safety = "check_first"
            f.reason += " The AI thinks this may be part of what you asked for."
    _fill_templates(findings, (report.explanation or {}).get("slop_explanations", {}))
    return report
