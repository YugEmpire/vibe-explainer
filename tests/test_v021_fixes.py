"""Fixes from Yug's v0.2.0 test pass."""
import json

from vibex import cli, slop
from vibex.pipeline import run
from vibex.providers import NoProvider
from vibex.render import to_html, to_index, to_markdown
from helpers import changes_between, snap


def by_kind(findings):
    return {(f.kind, f.symbol): f for f in findings}


def test_python_print_and_breakpoint_are_flagged(repo):
    before = snap(repo)
    repo.write("risk.py", """\
import pdb


def score(url):
    print("DEBUG scoring", url)
    print(f"Result for {url}")
    value = len(url)
    breakpoint()
    pdb.set_trace()
    return value


score("x")
""")
    found = [f for f in slop.scan(changes_between(repo, before)) if f.kind == "debug_leftover"]
    lines = {f.line: f for f in found}
    assert lines[5].safety == "safe_to_remove"       # print("DEBUG ...") on its own line
    assert lines[6].safety == "check_first"          # ordinary output may be needed
    assert lines[8].symbol == "breakpoint" and lines[8].safety == "safe_to_remove"
    assert lines[9].symbol == "pdb.set_trace"


def test_print_in_tests_is_not_flagged(repo):
    before = snap(repo)
    repo.write("tests/test_a.py", "def test_a():\n    print('debug')\n")
    assert not [f for f in slop.scan(changes_between(repo, before)) if f.kind == "debug_leftover"]


def test_report_names_the_original_of_a_copy(repo):
    repo.write("utils.py", "def tidy(s):\n    s = s.strip()\n    return s.lower()\n")
    repo.commit()
    before = snap(repo)
    repo.write("new.py", "def clean_name(s):\n    s = s.strip()\n    return s.lower()\n")
    report = run(changes_between(repo, before), NoProvider())
    dup = [f for f in report.findings if f.kind == "duplicate"][0]
    assert (dup.related_symbol, dup.related_file, dup.related_line) == ("tidy", "utils.py", 1)
    assert "copy of `tidy` (utils.py line 1)" in dup.plain_english
    page = to_html(report)
    assert "Copy of: tidy in utils.py line 1" in page
    assert "Copy of `tidy` in `utils.py` line 1" in to_markdown(report)


def test_copy_link_points_into_the_report_when_both_are_new(repo):
    before = snap(repo)
    repo.write("a.py", "def one(s):\n    s = s.strip()\n    return s.lower()\n")
    repo.write("b.py", "def two(s):\n    s = s.strip()\n    return s.lower()\n")
    page = to_html(run(changes_between(repo, before), NoProvider()))
    assert "Copy of: <a href='#f-a-py-L1'>one in a.py line 1</a>" in page


def test_index_shows_keep_separately_and_titles_reports_without_a_prompt():
    items = [
        {"created": 2, "html": "b.html", "prompt": "", "files": 8, "adds": 1, "dels": 0, "findings": 25,
         "safe_to_remove": 8, "check_first": 15, "keep": 2, "paths": ["backend/risk.py", "a.ts", "b.ts"],
         "agent": "Cursor"},
        {"created": 1, "html": "a.html", "prompt": "Old report", "files": 1, "findings": 5,
         "safe_to_remove": 1, "agent": "x"},  # written by v0.2.0: no check_first or keep
    ]
    page = to_index(items)
    assert "15 to check first" in page and "2 to keep and fix" in page and "17 to check" not in page
    assert "No prompt given · backend/risk.py, a.ts, b.ts and 5 more" in page
    assert "4 to check first" in page  # older record: 5 - 1 safe - 0 keep


def test_public_empty_unused_function_gets_unfinished_reason(repo):
    before = snap(repo)
    repo.write("svc.py", "def enrich_with_threat_feed(url):\n    pass\n")
    found = by_kind(slop.scan(changes_between(repo, before)))
    nc = found[("never_called", "enrich_with_threat_feed")]
    assert nc.safety == "check_first" and "empty and unused" in nc.reason


def test_unread_values_from_pure_calls_are_safe(repo):
    before = snap(repo)
    repo.write("a.ts", """\
const preview = token.slice(0, 8)
const label = JSON.stringify(data).toLowerCase()
const fetched = loadThing()
const sliced = items.slice(getCount())
const later = await fetchIt()
""")
    found = by_kind(slop.scan(changes_between(repo, before)))
    assert found[("unused_variable", "preview")].safety == "safe_to_remove"
    assert found[("unused_variable", "label")].safety == "safe_to_remove"
    assert found[("unused_variable", "fetched")].safety == "check_first"
    assert found[("unused_variable", "sliced")].safety == "check_first"   # getCount() still runs
    assert found[("unused_variable", "later")].safety == "check_first"


def test_learn_without_args_doesnt_claim_a_file_exists(capsys):
    assert cli.main(["learn"]) == 0
    out = capsys.readouterr().out
    assert "Nothing saved yet" in out and "Stored in" not in out
    cli.main(["learn", "import"])
    capsys.readouterr()
    cli.main(["learn"])
    assert "Stored in" in capsys.readouterr().out


def test_explain_without_prompt_gives_a_tip(repo, capsys):
    repo.write("a.py", "a = 1\n")
    assert cli.main(["explain"]) == 0
    assert "--prompt" in capsys.readouterr().err
    record = json.loads(next((repo.root / ".explainer" / "reports").glob("*.json")).read_text())
    assert record["paths"] == ["a.py"] and record["keep"] == 0


def test_print_check_works_when_the_file_has_no_function_before_the_call(repo):
    # Regression: the print check crashed when a call came before any function in the walk.
    before = snap(repo)
    repo.write("script.py", 'print("DEBUG start")\nVALUE = 1\n')
    found = slop.scan(changes_between(repo, before))
    assert not [f for f in found if f.kind == "scanner_error"]
    assert [f.line for f in found if f.kind == "debug_leftover"] == [1]


def test_scanners_dont_crash_on_this_repos_own_source(repo):
    import shutil
    from pathlib import Path
    before = snap(repo)
    src = Path(__file__).resolve().parents[1] / "src" / "vibex"
    shutil.copytree(src, repo.root / "src" / "vibex")
    found = slop.scan(changes_between(repo, before))
    assert not [f for f in found if f.kind == "scanner_error"], [f.evidence for f in found if f.kind == "scanner_error"]
