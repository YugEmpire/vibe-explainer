from vibex.diff import numbered_diff, parse_unified_diff

SAMPLE = """\
diff --git a/app.py b/app.py
index 111..222 100644
--- a/app.py
+++ b/app.py
@@ -1,3 +1,4 @@
 def add(a, b):
-    return a+b
+    return a + b
+
 x = 1
diff --git a/new.txt b/new.txt
new file mode 100644
index 0000000..333
--- /dev/null
+++ b/new.txt
@@ -0,0 +1,2 @@
+hello
+world
\\ No newline at end of file
diff --git a/gone.txt b/gone.txt
deleted file mode 100644
index 444..0000000
--- a/gone.txt
+++ /dev/null
@@ -1 +0,0 @@
-bye
diff --git a/old name.py b/new name.py
similarity index 90%
rename from old name.py
rename to new name.py
diff --git a/logo.png b/logo.png
index 555..666 100644
Binary files a/logo.png and b/logo.png differ
"""


def test_parses_statuses_and_line_numbers():
    files = {f.display_path: f for f in parse_unified_diff(SAMPLE)}
    app = files["app.py"]
    assert app.status == "modified"
    assert app.added_line_numbers() == {2, 3}
    assert app.counts() == (2, 1)
    assert [ln.new_no for ln in app.hunks[0].lines if ln.kind == "ctx"] == [1, 4]

    assert files["new.txt"].status == "added"
    assert files["new.txt"].added_line_numbers() == {1, 2}
    assert files["gone.txt"].status == "deleted"
    assert files["gone.txt"].path == ""
    renamed = files["new name.py"]
    assert renamed.status == "renamed" and renamed.old_path == "old name.py"
    assert files["logo.png"].binary


def test_quoted_unicode_path():
    diff = (
        'diff --git "a/caf\\303\\251.py" "b/caf\\303\\251.py"\n'
        "new file mode 100644\n"
        "--- /dev/null\n"
        '+++ "b/caf\\303\\251.py"\n'
        "@@ -0,0 +1 @@\n"
        "+x = 1\n"
    )
    (f,) = parse_unified_diff(diff)
    assert f.path == "café.py"


def test_numbered_diff_skips_whole_files_never_halves():
    files = parse_unified_diff(SAMPLE)
    text, skipped = numbered_diff(files)
    assert "+    2 |     return a + b" in text
    assert skipped == []
    text, skipped = numbered_diff(files, max_chars=120)
    assert skipped  # something was left out, by name
    for path in skipped:
        assert f"### FILE {path}" not in text


def test_empty_diff():
    assert parse_unified_diff("") == []
