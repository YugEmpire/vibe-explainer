"""Node 6 (code): write the report as a self-contained HTML page and a Markdown file."""

from __future__ import annotations

import html
import time

from . import __version__
from .pipeline import SAFETY_LABEL, Report
from .slop.common import mask_secrets

E = html.escape

CSS = """
:root{--bg:#fbfaf7;--fg:#1d1d1f;--muted:#5f6368;--card:#fff;--line:#e5e2da;--add:#e6f4ea;--addfg:#137333;
--del:#fce8e6;--delfg:#a50e0e;--ctx:transparent;--accent:#3b5bdb;--hi:#c92a2a;--med:#e8590c;--lo:#5f6368;
--safe:#2b8a3e;--check:#e67700;--keep:#3b5bdb;--note:#f1f3f5}
@media (prefers-color-scheme:dark){:root{--bg:#141517;--fg:#e9ecef;--muted:#a6a7ab;--card:#1e1f22;--line:#2f3136;
--add:#12321c;--addfg:#8ce99a;--del:#3b1517;--delfg:#ffa8a8;--accent:#91a7ff;--note:#25262b}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);
font:16px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif}
main{max-width:1100px;margin:0 auto;padding:32px 20px 80px}
h1{font-size:28px;margin:0 0 4px}h2{font-size:20px;margin:40px 0 12px}h3{font-size:16px;margin:0}
.meta{color:var(--muted);font-size:14px}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px 18px;margin:12px 0}
.summary{font-size:18px}
.cols{display:grid;grid-template-columns:repeat(3,1fr);gap:12px}
@media (max-width:800px){.cols{grid-template-columns:1fr}}
.col h3{font-size:13px;text-transform:uppercase;letter-spacing:.06em;color:var(--muted);margin-bottom:6px}
.badge{display:inline-block;font-size:12px;font-weight:600;padding:2px 8px;border-radius:999px;color:#fff;white-space:nowrap}
.high{background:var(--hi)}.medium{background:var(--med)}.low{background:var(--lo)}
.safe_to_remove{background:var(--safe)}.check_first{background:var(--check)}.keep{background:var(--keep)}
.item{display:flex;gap:10px;align-items:flex-start;padding:10px 0;border-top:1px solid var(--line)}
.item:first-child{border-top:0}
.why{color:var(--muted);font-size:14px}
a{color:var(--accent)}code{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:13px}
.file{margin-top:24px}.file>.head{display:flex;justify-content:space-between;gap:8px;align-items:baseline;flex-wrap:wrap}
.stat{font-size:13px}.stat .a{color:var(--addfg)}.stat .d{color:var(--delfg)}
.code{border:1px solid var(--line);border-radius:10px;overflow:hidden;margin-top:8px;background:var(--card)}
.ln{display:grid;grid-template-columns:56px 18px 1fr;font:13px/1.6 ui-monospace,SFMono-Regular,Menlo,Consolas,monospace}
.ln .no{color:var(--muted);text-align:right;padding-right:8px;user-select:none}
.ln .sig{color:var(--muted);user-select:none}
.ln pre{margin:0;white-space:pre-wrap;word-break:break-word}
.ln.add{background:var(--add)}.ln.add .sig{color:var(--addfg)}.ln.del{background:var(--del)}.ln.del .sig{color:var(--delfg)}
.ln.flag{box-shadow:inset 4px 0 0 var(--check)}
.explain{background:var(--note);border-left:4px solid var(--accent);padding:10px 14px;font-size:15px}
.explain .tag{font-size:12px;color:var(--muted);text-transform:uppercase;letter-spacing:.05em}
.gap{color:var(--muted);text-align:center;font-size:12px;padding:2px;border-top:1px dashed var(--line);border-bottom:1px dashed var(--line)}
dl{margin:0}dt{font-weight:600;display:flex;gap:10px;align-items:center;flex-wrap:wrap}dd{margin:0 0 12px}
button.know{font:inherit;font-size:12px;padding:2px 10px;border-radius:999px;border:1px solid var(--line);
background:var(--card);color:var(--fg);cursor:pointer;min-height:28px}
button.know:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
.level{display:inline-block;font-size:12px;font-weight:600;padding:2px 8px;border-radius:999px;background:var(--note)}
.notes li{color:var(--muted)}
"""


def _sev_badge(sev: str) -> str:
    return f'<span class="badge {E(sev)}">{E(sev.capitalize())}</span>'


def _safety_badge(safety: str) -> str:
    return f'<span class="badge {E(safety)}">{E(SAFETY_LABEL.get(safety, safety))}</span>'


def _anchor(path: str, line: int | None = None) -> str:
    slug = "".join(c if c.isalnum() else "-" for c in path)
    return f"f-{slug}" + (f"-L{line}" if line else "")


def to_html(r: Report) -> str:
    ex = r.explanation or {}
    intent = ex.get("intent") or {}
    prompts = "\n\n".join(p for p in r.changes.prompts if p.strip()) or "(no prompt was captured)"
    when = time.strftime("%d %b %Y, %H:%M", time.localtime(r.created))
    adds = sum(f.counts()[0] for f in r.changes.files)
    dels = sum(f.counts()[1] for f in r.changes.files)
    out: list[str] = []
    w = out.append
    w("<!doctype html><html lang='en'><head><meta charset='utf-8'>")
    w("<meta name='viewport' content='width=device-width,initial-scale=1'>")
    w(f"<title>What changed · {E(when)}</title><style>{CSS}</style></head><body><main>")
    w("<h1>What the AI changed</h1>")
    level = f" · <span class='level'>Explained for: {E(r.level)}</span>" if r.level else ""
    w(f"<div class='meta'>{E(when)} · {len(r.changes.files)} file(s), "
      f"<span style='color:var(--addfg)'>+{adds}</span> / <span style='color:var(--delfg)'>−{dels}</span> lines"
      f" · agent: {E(r.changes.agent)}{level} · <a href='../index.html'>all reports</a></div>")

    if r.notes:
        w("<div class='card'><ul class='notes'>" + "".join(f"<li>{E(n)}</li>" for n in r.notes) + "</ul></div>")
    if ex.get("summary"):
        w(f"<div class='card summary'>{E(ex['summary'])}</div>")

    # Three columns
    w("<h2>Did it do what you asked?</h2><div class='cols'>")
    w(f"<div class='card col'><h3>What you asked</h3><div>{E(prompts).replace(chr(10), '<br>')}</div></div>")
    w(f"<div class='card col'><h3>What the AI understood</h3><div>{E(intent.get('ai_understood') or '—')}</div></div>")
    w(f"<div class='card col'><h3>What it actually wrote</h3><div>{E(intent.get('ai_wrote') or '—')}</div></div>")
    w("</div>")
    if r.explanation is not None:
        mms = intent.get("mismatches") or []
        w("<div class='card'>")
        if not mms:
            w("<div>No mismatches: the code matches what you asked for.</div>")
        for mm in mms:
            where = ""
            if mm.get("file"):
                where = (f" <a href='#{_anchor(mm['file'], mm.get('line') or None)}'>"
                         f"{E(mm['file'])}{(' line ' + str(mm['line'])) if mm.get('line') else ''}</a>")
            w(f"<div class='item'>{_sev_badge(mm['severity'])}<div>{E(mm['what'])}{where}</div></div>")
        w("</div>")

    # Slop
    w(f"<h2>Things to clean up ({len(r.findings)})</h2><div class='card'>")
    if not r.findings:
        w("<div>The code checker found nothing to clean up in this change.</div>")
    for f in r.findings:
        loc = f"<a href='#{_anchor(f.file, f.line)}'>{E(f.file)} line {f.line}</a>" if f.file else ""
        copy_of = ""
        if f.related_file:
            target = f"{E(f.related_symbol)} in {E(f.related_file)} line {f.related_line}"
            rel = r.changes.file(f.related_file)
            if rel is not None and f.related_line in rel.new_side_line_numbers():
                target = f"<a href='#{_anchor(f.related_file, f.related_line)}'>{target}</a>"
            copy_of = f"<div class='why'>Copy of: {target}</div>"
        w(f"<div class='item'>{_safety_badge(f.safety)}<div><div>{E(f.plain_english)}</div>{copy_of}"
          f"<div class='why'>{loc} · {E(f.reason)}</div></div></div>")
    w("</div>")

    # Files with line-by-line explanations
    w("<h2>Line by line</h2>")
    files_ex = {fd["path"]: fd for fd in ex.get("files", [])}
    flagged = {(f.file, f.line) for f in r.findings}
    for fc in r.changes.files:
        path = fc.display_path
        fd = files_ex.get(path, {})
        a, d = fc.counts()
        label = {"added": "new file", "deleted": "deleted", "renamed": f"renamed from {fc.old_path}",
                 "modified": "changed"}[fc.status]
        w(f"<section class='file' id='{_anchor(path)}'><div class='head'><h3><code>{E(path)}</code></h3>"
          f"<span class='stat'>{E(label)} · <span class='a'>+{a}</span> <span class='d'>−{d}</span></span></div>")
        if fd.get("what_changed"):
            w(f"<div>{E(fd['what_changed'])}</div>")
        if path in r.skipped_files:
            w("<div class='why'>Too big to explain in one go; the code is shown without explanations.</div>")
        if fc.binary:
            w("<div class='why'>This is a binary file (like an image), so there's no code to show.</div></section>")
            continue
        blocks = {b["start_line"]: b for b in fd.get("blocks", [])}
        shown_blocks: set[int] = set()
        w("<div class='code'>")
        for i, h in enumerate(fc.hunks):
            if i:
                w("<div class='gap'>⋯ unchanged lines hidden ⋯</div>")
            for ln in h.lines:
                if ln.new_no is not None:
                    for start, b in blocks.items():
                        if start not in shown_blocks and start <= ln.new_no <= b["end_line"]:
                            shown_blocks.add(start)
                            tag = f"{b['kind']}{(' · ' + b['name']) if b['name'] else ''}"
                            rng = (f"line {b['start_line']}" if b["start_line"] == b["end_line"]
                                   else f"lines {b['start_line']}–{b['end_line']}")
                            w(f"<div class='explain'><div class='tag'>{E(tag)} · {rng}</div>"
                              f"{E(b['plain_english'])}</div>")
                no = ln.new_no if ln.new_no is not None else ""
                sig = {"add": "+", "del": "−", "ctx": " "}[ln.kind]
                cls = ln.kind + (" flag" if (path, ln.new_no) in flagged and ln.kind == "add" else "")
                anchor = f" id='{_anchor(path, ln.new_no)}'" if ln.new_no is not None else ""
                w(f"<div class='ln {cls}'{anchor}><span class='no'>{no}</span><span class='sig'>{sig}</span>"
                  f"<pre>{E(mask_secrets(ln.text))}</pre></div>")
        w("</div>")
        if path in r.uncovered:
            w(f"<div class='why'>Not explained by the AI: added line(s) {E(_ranges(r.uncovered[path]))}.</div>")
        w("</section>")

    if ex.get("glossary"):
        w("<h2>Words used above</h2><div class='card'>")
        w("<p class='why'>Already know a word? Press its button and paste what it copies into Claude Code. "
          "If you use the command line tool instead, run <code>aice learn</code> followed by the word. "
          "Future reports won't explain that word again.</p><dl>")
        for g in ex["glossary"]:
            cmd = f'/ai-code-explainer:learned "{g["term"]}"'
            w(f"<dt>{E(g['term'])}<button class='know' type='button' data-cmd='{E(cmd, quote=True)}'>"
              f"I know this</button></dt><dd>{E(g['meaning'])}</dd>")
        w("</dl></div>")

    w("<h2>About this report</h2><div class='card why'>")
    w(f"Made by AI Code Explainer {E(__version__)} using {E(_who(r))}. ")
    w("The clean-up list comes from code checks, not from the AI. The AI only explains it in plain English, "
      "and every line it mentions was checked against the real change.")
    if r.problems:
        w("<ul>" + "".join(f"<li>{E(p)}</li>" for p in r.problems) + "</ul>")
    w("</div></main>")
    w(_COPY_SCRIPT)
    w("</body></html>")
    return "\n".join(out)


_COPY_SCRIPT = """<script>
{
  for (const b of document.querySelectorAll('button.know')) {
    b.addEventListener('click', async () => {
      const cmd = b.dataset.cmd;
      try { await navigator.clipboard.writeText(cmd); b.textContent = 'Copied: ' + cmd; }
      catch (e) { b.textContent = cmd; }
    });
  }
}
</script>"""


def summary(r: Report, html_name: str) -> dict:
    """A small record of one report, used to build the index page."""
    ex = r.explanation or {}
    mms = (ex.get("intent") or {}).get("mismatches") or []
    return {
        "created": r.created,
        "html": html_name,
        "prompt": " / ".join(p.strip() for p in r.changes.prompts if p.strip())[:300],
        "summary": ex.get("summary", ""),
        "files": len(r.changes.files),
        "adds": sum(f.counts()[0] for f in r.changes.files),
        "dels": sum(f.counts()[1] for f in r.changes.files),
        "findings": len(r.findings),
        "safe_to_remove": sum(1 for f in r.findings if f.safety == "safe_to_remove"),
        "check_first": sum(1 for f in r.findings if f.safety == "check_first"),
        "keep": sum(1 for f in r.findings if f.safety == "keep"),
        "paths": [f.display_path for f in r.changes.files[:200]],
        "high_mismatches": sum(1 for m in mms if m.get("severity") == "high"),
        "agent": r.changes.agent,
        "explained": r.explanation is not None,
    }


def _index_title(d: dict) -> str:
    if d.get("prompt"):
        return d["prompt"]
    paths = (d.get("paths") or [])[:3]
    more = d.get("files", 0) - len(paths)
    files = ", ".join(paths) + (f" and {more} more" if more > 0 else "")
    return "No prompt given" + (f" · {files}" if files else "")


def to_index(items: list[dict]) -> str:
    items = sorted(items, key=lambda d: d.get("created", 0), reverse=True)
    out = ["<!doctype html><html lang='en'><head><meta charset='utf-8'>",
           "<meta name='viewport' content='width=device-width,initial-scale=1'>",
           f"<title>All reports</title><style>{CSS}</style></head><body><main>",
           "<h1>All reports</h1>",
           f"<div class='meta'>{len(items)} report(s), newest first</div>"]
    if not items:
        out.append("<div class='card'>No reports yet.</div>")
    for d in items:
        when = time.strftime("%d %b %Y, %H:%M", time.localtime(d.get("created", 0)))
        flags = []
        if d.get("high_mismatches"):
            flags.append(f"<span class='badge high'>{d['high_mismatches']} serious mismatch(es)</span>")
        safe, keep = d.get("safe_to_remove", 0), d.get("keep", 0)
        check = d.get("check_first", d.get("findings", 0) - safe - keep)  # older records lack check_first
        if safe:
            flags.append(f"<span class='badge safe_to_remove'>{safe} safe to remove</span>")
        if check:
            flags.append(f"<span class='badge check_first'>{check} to check first</span>")
        if keep:
            flags.append(f"<span class='badge keep'>{keep} to keep and fix</span>")
        out.append(
            f"<div class='card'><div class='meta'>{E(when)} · {E(str(d.get('agent', '')))} · "
            f"{d.get('files', 0)} file(s), +{d.get('adds', 0)} −{d.get('dels', 0)}</div>"
            f"<h3 style='margin:6px 0'><a href='reports/{E(str(d.get('html', '')), quote=True)}'>"
            f"{E(_index_title(d))}</a></h3>"
            f"<div>{E(d.get('summary', ''))}</div><div style='margin-top:8px;display:flex;gap:6px;flex-wrap:wrap'>"
            f"{''.join(flags)}</div></div>")
    out.append("</main></body></html>")
    return "\n".join(out)


def _who(r: Report) -> str:
    if r.provider == "none" or r.explanation is None:
        return "code checks only (no AI explanation)"
    return f"{r.model or 'Claude'} via {'the Anthropic API' if r.provider == 'anthropic' else 'Claude Code'}"


def _ranges(nums: list[int]) -> str:
    if not nums:
        return ""
    parts, start, prev = [], nums[0], nums[0]
    for n in nums[1:]:
        if n == prev + 1:
            prev = n
            continue
        parts.append(f"{start}" if start == prev else f"{start}–{prev}")
        start = prev = n
    parts.append(f"{start}" if start == prev else f"{start}–{prev}")
    return ", ".join(parts)


def to_markdown(r: Report) -> str:
    ex = r.explanation or {}
    intent = ex.get("intent") or {}
    prompts = "\n\n".join(p for p in r.changes.prompts if p.strip()) or "(no prompt was captured)"
    lines = ["# What the AI changed", "",
             time.strftime("%d %b %Y, %H:%M", time.localtime(r.created)) + f" · agent: {r.changes.agent}", ""]
    for n in r.notes:
        lines.append(f"> {n}")
    if r.notes:
        lines.append("")
    if ex.get("summary"):
        lines += [ex["summary"], ""]
    lines += ["## Did it do what you asked?", "",
              "**What you asked:** " + prompts.replace("\n", " "), "",
              "**What the AI understood:** " + (intent.get("ai_understood") or "—"), "",
              "**What it actually wrote:** " + (intent.get("ai_wrote") or "—"), ""]
    if r.explanation is not None:
        mms = intent.get("mismatches") or []
        if not mms:
            lines.append("No mismatches: the code matches what you asked for.")
        for mm in mms:
            where = f" ({mm['file']}{' line ' + str(mm['line']) if mm.get('line') else ''})" if mm.get("file") else ""
            lines.append(f"- **{mm['severity'].capitalize()}:** {mm['what']}{where}")
        lines.append("")
    lines += [f"## Things to clean up ({len(r.findings)})", ""]
    if not r.findings:
        lines.append("Nothing found.")
    for f in r.findings:
        loc = f" — `{f.file}` line {f.line}" if f.file else ""
        copy_of = (f" Copy of `{f.related_symbol}` in `{f.related_file}` line {f.related_line}."
                   if f.related_file else "")
        lines.append(f"- **{SAFETY_LABEL.get(f.safety, f.safety)}**{loc}: {f.plain_english}{copy_of} _{f.reason}_")
    lines += ["", "## Line by line", ""]
    files_ex = {fd["path"]: fd for fd in ex.get("files", [])}
    for fc in r.changes.files:
        fd = files_ex.get(fc.display_path, {})
        a, d = fc.counts()
        lines.append(f"### `{fc.display_path}` (+{a} −{d})")
        if fd.get("what_changed"):
            lines.append(fd["what_changed"])
        for b in fd.get("blocks", []):
            rng = f"line {b['start_line']}" if b["start_line"] == b["end_line"] else f"lines {b['start_line']}–{b['end_line']}"
            name = f" `{b['name']}`" if b["name"] else ""
            lines.append(f"- **{rng}**{name}: {b['plain_english']}")
        if fc.display_path in r.uncovered:
            lines.append(f"- _Not explained: added line(s) {_ranges(r.uncovered[fc.display_path])}._")
        lines.append("")
    if ex.get("glossary"):
        lines += ["## Words used above", ""] + [f"- **{g['term']}:** {g['meaning']}" for g in ex["glossary"]] + [""]
    lines.append(f"_Made by AI Code Explainer {__version__} using {_who(r)}._")
    return "\n".join(lines) + "\n"
