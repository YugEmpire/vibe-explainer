"""Node 5 (code): check the AI's answer before it reaches the report.

- the JSON has the right shape (a small validator for our own schema);
- every file it names was really changed;
- every line range it explains overlaps lines that exist after the change;
- every slop explanation points to a finding the code checker made.

Bad pieces are dropped and counted, never passed on. If too much is wrong, the
pipeline asks the AI once more with the list of problems (bounded: one retry).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .models import ChangeSet, Finding


@dataclass
class Verified:
    data: dict
    problems: list[str] = field(default_factory=list)  # what was dropped, in plain English
    uncovered: dict[str, list[int]] = field(default_factory=dict)  # added lines left unexplained
    dropped: int = 0
    kept: int = 0

    @property
    def needs_retry(self) -> bool:
        total = self.dropped + self.kept
        return total == 0 or self.dropped / total > 0.3


def _check(value, schema: dict, path: str, errors: list[str]) -> None:
    t = schema.get("type")
    if t == "object":
        if not isinstance(value, dict):
            errors.append(f"{path} should be an object")
            return
        for key in schema.get("required", []):
            if key not in value:
                errors.append(f"{path}.{key} is missing")
        for key, sub in schema.get("properties", {}).items():
            if key in value:
                _check(value[key], sub, f"{path}.{key}", errors)
    elif t == "array":
        if not isinstance(value, list):
            errors.append(f"{path} should be a list")
            return
        for i, item in enumerate(value):
            _check(item, schema.get("items", {}), f"{path}[{i}]", errors)
    elif t == "string":
        if not isinstance(value, str):
            errors.append(f"{path} should be text")
        elif "enum" in schema and value not in schema["enum"]:
            errors.append(f"{path} should be one of {schema['enum']}")
    elif t == "boolean":
        if not isinstance(value, bool):
            errors.append(f"{path} should be true or false")
    elif t == "integer":
        if not isinstance(value, int) or isinstance(value, bool):
            errors.append(f"{path} should be a whole number")


def schema_errors(data, schema: dict) -> list[str]:
    errors: list[str] = []
    _check(data, schema, "answer", errors)
    return errors


def verify(data: dict, changes: ChangeSet, findings: list[Finding], explained_paths: set[str]) -> Verified:
    out = Verified(data={
        "summary": str(data.get("summary", "")).strip(),
        "intent": {"you_asked": "", "ai_understood": "", "ai_wrote": "", "mismatches": []},
        "files": [],
        "slop_explanations": {},
        "raise_caution": [],
        "glossary": [],
    })

    intent = data.get("intent") or {}
    for key in ("you_asked", "ai_understood", "ai_wrote"):
        out.data["intent"][key] = str(intent.get(key, "")).strip()
    for mm in intent.get("mismatches") or []:
        if not isinstance(mm, dict) or not str(mm.get("what", "")).strip():
            out.dropped += 1
            continue
        file = str(mm.get("file", "")).strip()
        line = mm.get("line") if isinstance(mm.get("line"), int) else 0
        fc = changes.file(file) if file else None
        if file and fc is None:
            file, line = "", 0  # keep the point, drop the bad pointer
            out.problems.append("A mismatch pointed at a file that didn't change; I kept the point but removed the pointer.")
        elif fc is not None and line and line not in fc.new_side_line_numbers():
            line = 0
        sev = mm.get("severity") if mm.get("severity") in ("high", "medium", "low") else "medium"
        out.data["intent"]["mismatches"].append({"what": str(mm["what"]).strip(), "severity": sev,
                                                 "file": file, "line": line})
        out.kept += 1

    seen_files: set[str] = set()
    for fd in data.get("files") or []:
        path = str((fd or {}).get("path", "")).strip()
        fc = changes.file(path)
        if fc is None or path in seen_files:
            out.dropped += 1
            out.problems.append(f"Dropped an explanation for '{path}', which isn't one of the changed files.")
            continue
        seen_files.add(path)
        valid_lines = fc.new_side_line_numbers()
        blocks = []
        for b in fd.get("blocks") or []:
            try:
                start, end = int(b["start_line"]), int(b["end_line"])
                text = str(b["plain_english"]).strip()
            except (KeyError, TypeError, ValueError):
                out.dropped += 1
                continue
            if end < start:
                start, end = end, start
            if not text or not any(n in valid_lines for n in range(start, end + 1)):
                out.dropped += 1
                out.problems.append(
                    f"Dropped an explanation of {path} lines {start}-{end}: those lines weren't part of the change."
                )
                continue
            blocks.append({"start_line": start, "end_line": end, "kind": str(b.get("kind", "other")),
                           "name": str(b.get("name", "")).strip(), "plain_english": text})
            out.kept += 1
        blocks.sort(key=lambda b: b["start_line"])
        out.data["files"].append({"path": path, "what_changed": str(fd.get("what_changed", "")).strip(),
                                  "blocks": blocks})

    for fc in changes.files:
        if fc.display_path not in explained_paths:
            continue
        added = fc.added_code_line_numbers()
        explained = next((f for f in out.data["files"] if f["path"] == fc.display_path), None)
        covered: set[int] = set()
        for b in (explained or {}).get("blocks", []):
            covered.update(range(b["start_line"], b["end_line"] + 1))
        missing = sorted(added - covered)
        if missing:
            out.uncovered[fc.display_path] = missing

    known = {f.id for f in findings}
    for se in data.get("slop_explanations") or []:
        fid = str((se or {}).get("finding_id", "")).strip()
        text = str((se or {}).get("plain_english", "")).strip()
        if fid in known and text:
            out.data["slop_explanations"][fid] = text
            if (se or {}).get("may_be_wanted") is True:
                out.data.setdefault("raise_caution", []).append(fid)
            out.kept += 1
        else:
            out.dropped += 1
            out.problems.append("Dropped a problem the AI made up; only problems the code checker found are shown.")

    for g in data.get("glossary") or []:
        if isinstance(g, dict) and str(g.get("term", "")).strip() and str(g.get("meaning", "")).strip():
            out.data["glossary"].append({"term": str(g["term"]).strip(), "meaning": str(g["meaning"]).strip()})

    # Dedupe repeated problem lines while keeping order.
    out.problems = list(dict.fromkeys(out.problems))
    return out


def retry_feedback(v: Verified) -> str:
    lines = list(v.problems[:20])
    for path, missing in list(v.uncovered.items())[:10]:
        lines.append(f"{path}: added lines {missing[:30]} are not in any block.")
    return "\n".join(f"- {line}" for line in lines) or "- The answer was empty."
