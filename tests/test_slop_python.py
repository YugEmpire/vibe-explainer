from vibex import slop
from helpers import changes_between, snap


def kinds(findings):
    return {(f.kind, f.symbol): f for f in findings}


def test_python_slop(repo):
    repo.write("app.py", "def add(a, b):\n    return a + b\n\n\ndef existing(x):\n    y = x * 2\n    return y + 1\n")
    repo.write("main.py", "from app import add\nprint(add(1, 2))\n")
    repo.commit()
    before = snap(repo)
    repo.write("app.py", """\
import os
import json
from typing import List


def add(a, b):
    return a + b


def existing(x):
    y = x * 2
    return y + 1


def copy_of_existing(x):
    y = x * 2
    return y + 1


def greet(name: "List"):
    try:
        return f"Hello {name} {json.dumps(1)}"
    except ValueError:
        pass


def _helper():
    \"\"\"Do something.\"\"\"
    ...


def _leftover(x):
    return x * 3


@app_route
def page():
    return 1


class Thing:
    def unused_method(self):
        return 1

    def __repr__(self):
        return "Thing"
""")
    found = kinds(slop.scan(changes_between(repo, before)))

    assert found[("unused_import", "os")].safety == "safe_to_remove"
    assert ("unused_import", "json") not in found  # used inside greet
    assert ("unused_import", "List") not in found  # used in a string type hint
    assert ("never_called", "add") not in found  # main.py calls it, and its def line is unchanged
    assert found[("never_called", "greet")].safety == "check_first"  # public: may be the thing asked for
    assert found[("never_called", "_helper")].safety == "check_first"  # empty + unused = unfinished
    assert found[("never_called", "_leftover")].safety == "safe_to_remove"
    assert found[("never_called", "page")].safety == "check_first"  # decorated
    assert found[("never_called", "unused_method")].safety == "check_first"  # method
    assert ("never_called", "__repr__") not in found
    assert ("stub", "_helper") not in found  # empty + unused is one finding (never_called), not two
    assert ("swallowed_error", "ValueError") in found
    assert found[("duplicate", "copy_of_existing")].evidence.count("existing") >= 1


def test_only_added_lines_are_judged(repo):
    repo.write("a.py", "import os\n\n\ndef _old():\n    pass\n")
    repo.commit()
    before = snap(repo)
    repo.write("a.py", "import os\n\n\ndef _old():\n    pass\n\nX = 1\n")
    found = slop.scan(changes_between(repo, before))
    assert found == []  # old slop is not this change's fault


def test_broken_syntax(repo):
    before = snap(repo)
    repo.write("bad.py", "def broken(:\n    pass\n")
    found = slop.scan(changes_between(repo, before))
    assert [f.kind for f in found] == ["broken_syntax"]
    assert found[0].safety == "keep"


def test_init_reexports_are_check_first(repo):
    before = snap(repo)
    repo.write("pkg/__init__.py", "from os import path\n")
    found = kinds(slop.scan(changes_between(repo, before)))
    assert found[("unused_import", "path")].safety == "check_first"


def test_abstract_and_tests_are_not_flagged(repo):
    before = snap(repo)
    repo.write("base.py", "from abc import abstractmethod\n\n\nclass Base:\n    @abstractmethod\n    def run(self):\n        ...\n")
    repo.write("tests/test_x.py", "def test_something():\n    assert True\n")
    found = kinds(slop.scan(changes_between(repo, before)))
    assert ("stub", "run") not in found
    assert ("never_called", "test_something") not in found


def test_copy_of_function_in_another_unchanged_file(repo):
    repo.write("utils.py", "def tidy(s):\n    s = s.strip()\n    return s.lower()\n")
    repo.commit()
    before = snap(repo)
    repo.write("new.py", "def clean_name(s):\n    s = s.strip()\n    return s.lower()\n")
    found = kinds(slop.scan(changes_between(repo, before)))
    assert "utils.py" in found[("duplicate", "clean_name")].evidence
