from vibex.errors import ProviderError
from vibex.pipeline import run
from vibex.prompt import OUTPUT_SCHEMA
from vibex.providers import AiResult, NoProvider, Provider
from vibex.verify import schema_errors, verify
from helpers import changes_between, snap


def good_answer(finding_ids=()):
    return {
        "summary": "Adds a greeting.",
        "intent": {"you_asked": "a greeting", "ai_understood": "a greeting function",
                   "ai_wrote": "a greet function", "mismatches": [
                       {"what": "Also added an unused import", "severity": "low", "file": "app.py", "line": 1}]},
        "files": [{"path": "app.py", "what_changed": "New greet function.", "blocks": [
            {"start_line": 1, "end_line": 1, "kind": "import", "name": "os", "plain_english": "Brings in os."},
            {"start_line": 2, "end_line": 4, "kind": "function", "name": "greet", "plain_english": "Says hello."},
        ]}],
        "slop_explanations": [{"finding_id": i, "plain_english": "Not used.", "may_be_wanted": False}
                              for i in finding_ids],
        "glossary": [{"term": "import", "meaning": "bringing in code from elsewhere"}],
    }


def make_change(repo):
    before = snap(repo)
    repo.write("app.py", "import os\n\ndef greet(name):\n    return 'hi ' + name\n")
    return changes_between(repo, before, prompt="add a greeting")


class FakeProvider(Provider):
    name = "fake"
    model = "fake-model"

    def __init__(self, answers):
        self.answers = list(answers)
        self.calls = []

    def available(self):
        return True

    def complete(self, user_message):
        self.calls.append(user_message)
        a = self.answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return AiResult(data=a, provider="fake", model="fake-model")


def test_schema_validator_catches_shape_errors():
    assert schema_errors(good_answer(), OUTPUT_SCHEMA) == []
    bad = good_answer()
    bad["files"][0]["blocks"][0]["start_line"] = "one"
    del bad["summary"]
    errs = schema_errors(bad, OUTPUT_SCHEMA)
    assert any("summary is missing" in e for e in errs)
    assert any("whole number" in e for e in errs)


def test_verify_drops_invented_pieces(repo):
    changes = make_change(repo)
    data = good_answer(["S1", "S999"])
    data["files"].append({"path": "not_changed.py", "what_changed": "x", "blocks": []})
    data["files"][0]["blocks"].append(
        {"start_line": 50, "end_line": 60, "kind": "other", "name": "", "plain_english": "made up"})
    data["intent"]["mismatches"].append({"what": "pointer to nowhere", "severity": "high",
                                         "file": "ghost.py", "line": 3})
    from vibex import slop
    findings = slop.scan(changes)
    v = verify(data, changes, findings, {"app.py"})
    lines = [(b["start_line"], b["end_line"]) for b in v.data["files"][0]["blocks"]]
    assert (50, 60) not in lines
    assert [f["path"] for f in v.data["files"]] == ["app.py"]
    assert "S999" not in v.data["slop_explanations"]
    ghost = [m for m in v.data["intent"]["mismatches"] if m["what"] == "pointer to nowhere"][0]
    assert ghost["file"] == "" and ghost["line"] == 0
    assert v.problems


def test_uncovered_lines_are_reported(repo):
    changes = make_change(repo)
    data = good_answer()
    data["files"][0]["blocks"] = data["files"][0]["blocks"][:1]  # only line 1 explained
    v = verify(data, changes, [], {"app.py"})
    assert v.uncovered["app.py"] == [3, 4]  # line 2 is blank: nothing to explain


def test_pipeline_happy_path(repo):
    changes = make_change(repo)
    provider = FakeProvider([good_answer(["S1"])])
    report = run(changes, provider)
    assert len(provider.calls) == 1
    assert report.explanation["summary"] == "Adds a greeting."
    assert "<user_prompt>\nadd a greeting\n</user_prompt>" in provider.calls[0]
    assert all(f.plain_english for f in report.findings)


def test_pipeline_retries_once_then_accepts(repo):
    changes = make_change(repo)
    bad = good_answer()
    bad["files"] = [{"path": "nope.py", "what_changed": "", "blocks": []}]
    provider = FakeProvider([bad, good_answer()])
    report = run(changes, provider)
    assert len(provider.calls) == 2
    assert "previous answer had these problems" in provider.calls[1]
    assert report.explanation["files"][0]["path"] == "app.py"


def test_pipeline_retry_is_bounded(repo):
    changes = make_change(repo)
    bad = good_answer()
    bad["files"] = []
    provider = FakeProvider([bad, bad, bad])
    run(changes, provider)
    assert len(provider.calls) == 2


def test_provider_failure_still_gives_code_facts(repo):
    changes = make_change(repo)
    report = run(changes, FakeProvider([ProviderError("no network.")]))
    assert report.explanation is None
    assert any("no network" in n for n in report.notes)
    assert report.findings and all(f.plain_english for f in report.findings)


def test_no_provider_note(repo):
    report = run(make_change(repo), NoProvider())
    assert any("AI explanations are off" in n for n in report.notes)


def test_secrets_are_masked_before_sending(repo):
    before = snap(repo)
    fake = "sk-ant-" + "api03-abcdefghijklmnopqrstuvwxyz0123"
    repo.write("k.py", f"KEY = '{fake}'\n")
    provider = FakeProvider([good_answer(), good_answer()])
    run(changes_between(repo, before), provider)
    assert all("abcdefghijklmnopqrstuvwxyz0123" not in c for c in provider.calls)


def test_ai_can_only_raise_caution(repo):
    before = snap(repo)
    repo.write("app.py", "import os\n\ndef greet(name):\n    return 'hi ' + name\n")
    changes = changes_between(repo, before)
    from vibex import slop
    fid = [f.id for f in slop.scan(changes) if f.kind == "unused_import"][0]
    ans = good_answer()
    ans["slop_explanations"] = [{"finding_id": fid, "plain_english": "x", "may_be_wanted": True}]
    report = run(changes, FakeProvider([ans, ans]))
    f = [f for f in report.findings if f.kind == "unused_import"][0]
    assert f.safety == "check_first"


def test_no_provider_note_on_github(repo, monkeypatch):
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    report = run(make_change(repo), NoProvider())
    assert any("ANTHROPIC_API_KEY secret" in n for n in report.notes)
