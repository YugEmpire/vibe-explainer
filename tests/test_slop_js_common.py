import json

from vibex import slop
from vibex.slop.common import mask_secrets

# Fake keys, split so secret scanners don't mistake the test file for a leak.
FAKE_ANT = "sk-ant-" + "api03-abcdefghijklmnopqrstuvwxyz"
FAKE_STRIPE = "sk_" + "live_abcdefghijklmnopqrstuvwxyz123456"
from helpers import changes_between, snap


def kinds(findings):
    return {(f.kind, f.symbol): f for f in findings}


def test_js_slop(repo):
    repo.write("src/util.ts", "export function used() { return 1 }\n")
    repo.write("src/main.ts", "import { used } from './util'\nused()\n")
    repo.commit()
    before = snap(repo)
    repo.write("src/App.tsx", """\
import React from 'react'
import axios, { get, post as send } from 'axios'
import * as fs from 'fs'
import {
  alpha,
  beta,
} from './letters'
import './styles.css'

function unusedLocal() {
  return 1
}

export const exportedNobodyUses = async (x) => x

const handler = () => {}

export default function App() {
  console.log("debug")
  fetch('/x').catch(() => {})
  try { send() } catch (e) {}
  return alpha + get()
}
""")
    all_found = slop.scan(changes_between(repo, before))
    found = kinds(all_found)
    assert found[("unused_import", "React")].safety == "check_first"
    assert found[("unused_import", "axios")].safety == "safe_to_remove"
    assert ("unused_import", "get") not in found
    assert ("unused_import", "send") not in found
    assert ("unused_import", "fs") in found
    assert ("unused_import", "beta") in found and ("unused_import", "alpha") not in found
    assert found[("never_called", "unusedLocal")].safety == "safe_to_remove"
    assert found[("never_called", "exportedNobodyUses")].safety == "check_first"
    assert ("never_called", "handler") not in found  # framework name
    assert ("never_called", "App") not in found  # export default
    assert found[("debug_leftover", "console.log")].safety == "safe_to_remove"
    swallowed = [f for f in all_found if f.kind == "swallowed_error"]
    assert len(swallowed) == 2


def test_secrets_placeholders_and_masking(repo):
    before = snap(repo)
    repo.write("config.js", f"const key = '{FAKE_ANT}'\n// TODO: real data\nconst ok = 1\n")
    found = slop.scan(changes_between(repo, before))
    by_kind = {f.kind: f for f in found}
    assert by_kind["hardcoded_secret"].safety == "keep"
    assert by_kind["placeholder"].line == 2
    before2 = snap(repo)
    repo.write("pay.py", f'STRIPE_KEY = "{FAKE_STRIPE}"\nSORT_KEY = "name"\n')
    found2 = [f for f in slop.scan(changes_between(repo, before2)) if f.file == "pay.py"]
    assert [f.line for f in found2 if f.kind == "hardcoded_secret"] == [1]
    masked = mask_secrets(f"key = '{FAKE_ANT}'")
    assert "abcdefghijklmnop" not in masked and "[hidden]" in masked


def test_unused_npm_dependency(repo):
    repo.write("package.json", json.dumps({"name": "x", "scripts": {"lint": "eslint ."},
                                           "dependencies": {"react": "^18"}}, indent=2) + "\n")
    repo.write("src/a.js", "import React from 'react'\nReact.x()\n")
    repo.commit()
    before = snap(repo)
    repo.write("package.json", json.dumps({"name": "x", "scripts": {"lint": "eslint ."},
                                           "dependencies": {"react": "^18", "lodash": "^4.17.21"},
                                           "devDependencies": {"eslint": "^9"}}, indent=2) + "\n")
    found = kinds(slop.scan(changes_between(repo, before)))
    assert ("unused_dependency", "lodash") in found
    assert ("unused_dependency", "eslint") not in found  # used by a script
    assert ("unused_dependency", "react") not in found  # not added in this change


def test_scanner_crash_is_contained(repo, monkeypatch):
    before = snap(repo)
    repo.write("a.py", "import os\n")
    from vibex.slop import python

    def boom(*_a, **_k):
        raise RuntimeError("bad")

    monkeypatch.setattr(python, "scan", boom)
    found = slop.scan(changes_between(repo, before))
    assert any(f.kind == "scanner_error" for f in found)


def test_placeholder_only_in_comments_and_not_in_docs(repo):
    from vibex.slop.common import placeholder_at
    assert placeholder_at("a.js", "x = 1 // TODO: finish")
    assert placeholder_at("a.py", "x = 1  # FIXME later")
    assert placeholder_at("a.tsx", "<p>Lorem ipsum dolor</p>")
    assert not placeholder_at("a.tsx", '<input placeholder="Email" />')
    assert not placeholder_at("a.py", 'rx = re.compile("not implemented")')
    assert not placeholder_at("a.py", "url = 'http://x/#TODO'")
    assert not placeholder_at("README.md", "TODO: write docs")
    assert placeholder_at("a.ts", " * TODO inside a block comment")
