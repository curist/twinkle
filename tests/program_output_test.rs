//! Programs that stage0 compiled wrongly once, with what they print.
//!
//! The programs run in the JavaScript runtime of the project (`run_wasm_file.mjs` under `deno`),
//! since the faults only showed there: the module was valid, and trapped or gave a wrong value.

use std::path::PathBuf;
use std::process::Command;

/// Compile `source` and return what it prints. `name` has to be unique among the tests.
fn output_of(name: &str, source: &str) -> String {
    output_of_modules(name, &[("program", source)])
}

/// The same for a program of several modules, of which the first is the entry.
fn output_of_modules(name: &str, modules: &[(&str, &str)]) -> String {
    let dir = std::env::temp_dir().join(format!("twinkle-output-{name}-{}", std::process::id()));
    std::fs::create_dir_all(&dir).unwrap();
    for (module, source) in modules {
        std::fs::write(dir.join(module).with_extension("tw"), source).unwrap();
    }
    let program = dir.join(modules[0].0).with_extension("tw");
    let wasm = dir.join("program.wasm");
    twinkle::cli::build::build_file(
        program.to_str().unwrap(),
        Some(wasm.to_str().unwrap()),
        false,
    )
    .unwrap_or_else(|e| panic!("{name} does not compile:\n{e}"));

    let runner =
        PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("tools/js_runtime/run_wasm_file.mjs");
    let output = Command::new("deno")
        .args(["run", "--allow-read", "--allow-env", "--allow-write"])
        .arg(runner)
        .arg(&wasm)
        .output()
        .expect("deno has to be on PATH to run this test");
    std::fs::remove_dir_all(&dir).unwrap();
    assert!(
        output.status.success(),
        "{name} stopped:\n{}",
        String::from_utf8_lossy(&output.stderr)
    );
    String::from_utf8(output.stdout).unwrap().trim_end().into()
}

/// A module variable is boxed, and a function that reads it has to know as what.
#[test]
fn functions_know_the_types_of_module_variables() {
    let source = r#"
type Field = .{ name: String, size: Int }

at := 1
limit := 7
some: Int? = .Some(4)
double := fn(n: Int) { n * 2 }
count := Cell.new(0)

fn resize(fields: Vector<Field>) Vector<Field> {
  fields[at].size = limit
  fields
}

fn next_limit() Int {
  c := Cell.new(limit)
  c.update(fn(n) { n + 1 })
  c.get()
}

fn show_some() String {
  case some {
    .Some(n) => "some ${n}",
    .None => "none",
  }
}

fn doubled() Int {
  f := Cell.new(double)
  g := f.get()
  g(limit)
}

fn bump() Void {
  add := fn() { count.set(count.get() + limit) }
  add()
  add()
}

fields := resize([.{ name: "a", size: 0 }, .{ name: "b", size: 0 }])
bump()
count.update(fn(n) { n + 1 })
println("${fields[0].size} ${fields[1].size}")
println("${next_limit()} ${show_some()} ${doubled()} ${count.get()}")
"#;
    assert_eq!(output_of("module-variables", source), "0 7\n8 some 4 14 15");
}

/// The index of an element is an `i32` in Wasm, but boxed as an `Int`.
#[test]
fn a_captured_int_can_be_an_index() {
    let source = r#"
fn set_both(i: Int) Vector<Vector<Int>> {
  set := fn() {
    rows := [[1, 2], [3, 4]]
    rows[i][i] = 9
    rows
  }
  set()
}

println("${set_both(1)}")
"#;
    assert_eq!(output_of("captured-index", source), "[[1, 2], [3, 9]]");
}

/// A `Byte` is boxed as a small integer and an `Int` as a struct, also when it is a literal.
#[test]
fn a_byte_literal_is_a_byte_wherever_it_is_stored() {
    let source = r#"
type Box<T> = .{ value: T }

letter: Byte = 65

fn same<T>(x: T) T { x }

fn show(b: Byte) String { "${b.to_int()}" }

fn stored() String {
  b: Byte = 66
  c := Cell.new(b)
  c.update(fn(x) { same(x) })
  box: Box<Byte> = .{ value: 67 }
  bytes: Vector<Byte> = []
  bytes = bytes.append(68)
  d: Dict<Int, Byte> = Dict.new()
  d[1] = 69
  last := case d[1] {
    .Some(x) => x,
    .None => letter,
  }
  "${show(c.get())} ${show(box.value)} ${show(bytes[0])} ${show(last)} ${show(letter)}"
}

println(stored())
"#;
    assert_eq!(output_of("byte-literals", source), "66 67 68 69 65");
}

/// The operands of an operation run from left to right and keep the value they had then.
#[test]
fn an_operand_keeps_its_value_when_a_later_one_assigns_the_variable() {
    let source = r#"
type Pair = .{ a: Int, b: Int }

fn join(a: Int, b: Int) String { "${a}-${b}" }

fn next(n: Int) Int { n + 1 }

fn run() String {
  n := 1
  sum := n + {
    n = 5
    n
  }
  called := join(n, {
    n = 6
    n
  })
  listed := [n, {
    n = 7
    n
  }]
  pair := Pair.{ a: n, b: {
    n = next(n)
    n
  } }
  "${sum} ${called} ${listed} ${pair.a}-${pair.b}"
}

println(run())
"#;
    assert_eq!(output_of("operands", source), "6 5-6 [6, 7] 7-8");
}

/// The parts of a target are evaluated once, from left to right, and before the new value.
#[test]
fn an_index_in_a_target_is_evaluated_once() {
    let source = r#"
type Row = .{ cells: Vector<Int>, name: String }

trace := Cell.new("")

fn at(i: Int) Int {
  trace.set("${trace.get()}${i}")
  i
}

fn run() String {
  grid := [[1, 2], [3, 4]]
  grid[at(1)][at(0)] = at(9)
  rows := [Row.{ cells: [1, 2], name: "a" }]
  rows[at(0)].cells[at(1)] = at(8)
  lists := [[1]]
  lists[at(0)] = .append(at(7))
  "${grid} ${rows[0].cells} ${lists}"
}

fn rebound() String {
  grid := [[1, 2], [3, 4]]
  i := 0
  grid[i][{
    i = 1
    0
  }] = 7
  kept := [1, 2]
  kept[0] = {
    kept = [3, 4]
    5
  }
  "${grid} ${i} ${kept}"
}

println(run())
println(rebound())
println(trace.get())
"#;
    assert_eq!(
        output_of("targets", source),
        "[[1, 2], [9, 4]] [1, 8] [[1, 7]]\n[[7, 2], [3, 4]] 1 [5, 2]\n10901807"
    );
}

/// A variable that holds an `Option` or a `Result` can get its value on several paths.
#[test]
fn an_assigned_option_can_be_matched_after_a_loop_or_a_branch() {
    let source = r#"
type Rec = .{ name: String, n: Int }

fn pick<T>(items: Vector<T>, i: Int) T? { items.get(i) }

fn last(items: Vector<Rec>, change: Bool) String {
  found: Rec? = .None
  for i in 0..items.len() {
    found = pick(items, i)
  }
  if change {
    found = .Some(.{ name: "changed", n: 0 })
  }
  case found {
    .Some(r) => "${r.name}${r.n}",
    .None => "none",
  }
}

fn total(n: Int) String {
  sum: Result<Int, String> = .Ok(0)
  for i in 0..n {
    sum = case sum {
      .Ok(s) => if s > 5 { .Err("over ${s}") } else { .Ok(s + i) },
      .Err(e) => .Err(e),
    }
  }
  case sum {
    .Ok(s) => "${s}",
    .Err(e) => e,
  }
}

rows := [Rec.{ name: "a", n: 1 }, Rec.{ name: "b", n: 2 }]
println("${last(rows, false)} ${last(rows, true)} ${last([], false)}")
println("${total(3)} ${total(9)}")
"#;
    assert_eq!(
        output_of("assigned-option", source),
        "b2 changed0 none\n3 over 6"
    );
}

/// Modules run in another order than they are compiled in. A variable inside a top-level
/// statement of one must not be taken for a module variable of the other.
#[test]
fn a_module_variable_keeps_its_value_when_another_module_runs() {
    let entry = r#"
use zeta
use alpha

println("${alpha.all()} ${zeta.limit}")
"#;
    let zeta = r#"
pub limit := 7

for i in 0..3 {
  half := i / 2
  if half == 1 {
    println("half ${half}")
  }
}
"#;
    let alpha = r#"
one := 1
two := 2
three := 3
four := 4

pub fn all() Vector<Int> { [one, two, three, four] }
"#;
    let modules = [("entry", entry), ("zeta", zeta), ("alpha", alpha)];
    assert_eq!(
        output_of_modules("modules", &modules),
        "half 1\n[1, 2, 3, 4] 7"
    );
}
