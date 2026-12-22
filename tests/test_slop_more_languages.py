from vibex import slop
from vibex.slop.textcode import blank_strings_and_comments, matching_brace
from helpers import changes_between, snap


def found_in(repo, path, text, base=None):
    before = base or snap(repo)
    repo.write(path, text)
    return [f for f in slop.scan(changes_between(repo, before)) if f.file == path]


def kinds(findings):
    return {(f.kind, f.symbol) for f in findings}


def test_blanking_keeps_lines_and_hides_strings():
    src = 'a = "catch (e) {}" // catch {}\n/* {\n */ b = 1\n'
    clean = blank_strings_and_comments(src, "ts")
    assert clean.count("\n") == src.count("\n")
    assert "catch" not in clean
    assert matching_brace("x { y { } }", 2) == 10


def test_js_stub_duplicate_unused_variable(repo):
    repo.write("src/old.js", "function total(items) {\n  let sum = 0;\n  for (const i of items) sum += i.price;\n  return sum;\n}\ntotal([])\n")
    repo.commit()
    out = found_in(repo, "src/new.ts", """\
export function sumPrices(items) {
  let sum = 0;
  for (const i of items) sum += i.price;
  return sum;
}

function later() {
  throw new Error("Not implemented yet");
}

export function empty() {}

const unusedValue = 42;
const fetched = loadThing();
const usedValue = 1;
console.info(usedValue, sumPrices, later, empty);
""")
    by = {(f.kind, f.symbol): f for f in out}
    assert ("duplicate", "sumPrices") in by
    assert ("stub", "later") in by
    assert ("stub", "empty") in by
    assert by[("unused_variable", "unusedValue")].safety == "safe_to_remove"
    assert by[("unused_variable", "fetched")].safety == "check_first"
    assert ("unused_variable", "usedValue") not in by


def test_go(repo):
    out = found_in(repo, "main.go", """\
package main

import "fmt"

func main() {
	if err := run(); err != nil {
	}
	fmt.Println("hi")
}

func run() error {
	panic("not implemented")
}

func helperNobodyCalls() int { return 1 }

func ExportedNobodyCalls() int { return 2 }
""")
    by = {(f.kind, f.symbol if f.kind == "never_called" else ""): f for f in out}
    assert ("swallowed_error", "") in by
    assert ("stub", "") in by
    assert ("debug_leftover", "") in by
    assert by[("never_called", "helperNobodyCalls")].safety == "safe_to_remove"
    assert by[("never_called", "ExportedNobodyCalls")].safety == "check_first"
    assert ("never_called", "main") not in by


def test_rust(repo):
    out = found_in(repo, "src/lib.rs", """\
fn parse(s: &str) -> Result<i32, String> {
    match s.parse::<i32>() {
        Ok(n) => Ok(n),
        Err(_) => {}
    }
    todo!()
}

pub fn api() { dbg!(1); }

fn lonely() {}
// println!("not real")
""")
    k = kinds(out)
    assert ("swallowed_error", "Rust") in k
    assert ("stub", "Rust") in k
    assert ("debug_leftover", "Rust") in k
    by = {f.symbol: f for f in out if f.kind == "never_called"}
    assert by["lonely"].safety == "safe_to_remove"
    assert by["api"].safety == "check_first"
    assert sum(1 for f in out if f.kind == "debug_leftover") == 1  # the commented println doesn't count


def test_java_kotlin_csharp_php_ruby_swift(repo):
    java = found_in(repo, "A.java", 'class A {\n  void go() {\n    try { x(); } catch (Exception e) {}\n    System.out.println("x");\n    throw new UnsupportedOperationException("Not implemented");\n  }\n}\n')
    assert {"swallowed_error", "debug_leftover", "stub"} <= {f.kind for f in java}
    kt = found_in(repo, "B.kt", 'fun go() {\n  try { x() } catch (e: Exception) {}\n  TODO("later")\n}\n')
    assert {"swallowed_error", "stub"} <= {f.kind for f in kt}
    cs = found_in(repo, "C.cs", 'class C {\n  void Go() {\n    try { X(); } catch {}\n    throw new NotImplementedException();\n  }\n}\n')
    assert {"swallowed_error", "stub"} <= {f.kind for f in cs}
    php = found_in(repo, "d.php", '<?php\nfunction go() {\n  var_dump($x);\n  try { x(); } catch (Exception $e) {}\n}\n')
    assert {"swallowed_error", "debug_leftover"} <= {f.kind for f in php}
    rb = found_in(repo, "e.rb", 'def go\n  x rescue nil\n  binding.pry\n  raise NotImplementedError\nend\n')
    assert {"swallowed_error", "debug_leftover", "stub"} <= {f.kind for f in rb}
    sw = found_in(repo, "F.swift", 'func go() {\n  do { try x() } catch {}\n  fatalError("not implemented")\n}\n')
    assert {"swallowed_error", "stub"} <= {f.kind for f in sw}


def test_only_new_lines_count(repo):
    repo.write("a.go", 'package a\n\nfunc a() {\n\tif err != nil {\n\t}\n}\n')
    repo.commit()
    before = snap(repo)
    repo.write("a.go", 'package a\n\nfunc a() {\n\tif err != nil {\n\t}\n}\n\nvar X = a\n')
    out = [f for f in slop.scan(changes_between(repo, before)) if f.file == "a.go"]
    assert out == []
