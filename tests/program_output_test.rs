//! Programs that stage0 compiled wrongly once, or that use what the compiler itself relies on, with
//! what they print.
//!
//! The programs run in the JavaScript runtime of the project (`run_wasm_file.mjs`, with Node),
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
        let file = dir.join(module).with_extension("tw");
        std::fs::create_dir_all(file.parent().unwrap()).unwrap();
        std::fs::write(file, source).unwrap();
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
    let output = Command::new("node")
        .arg(runner)
        .arg(&wasm)
        .output()
        .expect("node has to be on PATH to run this test");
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

/// Values with parts are compared part by part, however deep a record is in them.
#[test]
fn values_are_equal_if_their_parts_are() {
    let source = r#"
type Point = .{ x: Int, name: String }
type Shape = { Empty, Dot(Point), Line(Vector<Point>, Int) }
type Tree<T> = { Leaf, Node(Tree<T>, T, Tree<T>) }

fn at(x: Int) Point { .{ x, name: "p${x}" } }

fn same<T>(a: T, b: T) Bool { a == b }

fn tree(x: Int) Tree<Point> { .Node(.Leaf, at(x), .Node(.Leaf, at(0), .Leaf)) }

fn index(keys: Vector<Int>) Dict<Int, Point> {
  d: Dict<Int, Point> = Dict.new()
  for k in keys {
    d[k] = at(k)
  }
  d
}

fn point(x: Int) Result<Point, String> {
  if x > 0 { .Ok(at(x)) } else { .Err("none") }
}

println("${at(1) == at(1)} ${at(1) == at(2)} ${at(1) != at(1)}")
println("${Shape.Dot(at(1)) == .Dot(at(1))} ${Shape.Dot(at(1)) == .Empty}")
println("${Shape.Line([at(1)], 2) == .Line([at(1)], 2)} ${Shape.Empty != .Empty}")
println("${[at(1), at(2)] == [at(1), at(2)]} ${[at(1)] == [at(1), at(2)]}")
println("${tree(1) == tree(1)} ${tree(1) == tree(2)} ${same(tree(3), tree(3))}")
println("${index([1, 2]) == index([2, 1])} ${index([1]) == index([2])}")
println("${point(1) == point(1)} ${point(1) == point(0)} ${point(0) == point(0)}")
println("${(1, at(1)) == (1, at(1))} ${Option.Some(at(1)) == .Some(at(2))}")
"#;
    let expected = "true false false
true false
true false
true false
true false true
true false
true false true
true false";
    assert_eq!(output_of("structural-equality", source), expected);
}

/// The `eq` of a type also decides where a value of the type is part of another one. A `Cell`
/// is equal only to itself.
#[test]
fn the_eq_of_a_type_decides_what_is_equal() {
    let source = r#"
type User = .{ id: Int, note: String }
type Tagged<T> = .{ value: T, tag: Int }

fn eq(a: User, b: User) Bool { a.id == b.id }

fn user(id: Int, note: String) User { .{ id, note } }

fn tagged(id: Int, tag: Int) Tagged<User> { .{ value: user(id, "t${tag}"), tag } }

fn same<T>(a: T, b: T) Bool { a == b }

println("${user(1, "a") == user(1, "b")} ${user(1, "a") != user(2, "a")}")
println("${[user(1, "a")] == [user(1, "b")]} ${same(user(1, "a"), user(1, "b"))}")
println("${tagged(1, 2) == tagged(1, 2)} ${tagged(1, 2) == tagged(1, 3)}")
cell := Cell.new(1)
println("${cell == cell} ${cell == Cell.new(1)} ${[cell] == [cell]}")
"#;
    let expected = "true true\ntrue true\ntrue false\ntrue false true";
    assert_eq!(output_of("own-equality", source), expected);
}

/// A literal captured by a closure keeps its variable, however often it is used elsewhere.
#[test]
fn a_captured_constant_can_also_be_used_outside_the_closure() {
    let source = r#"
fn both() String {
  mark := "m"
  add := fn(s: String) { "${s}${mark}" }
  "${add("a")} ${mark}"
}

fn nested(on: Bool) String {
  mark := "n"
  if on {
    add := fn(s: String) { "${s}${mark}" }
    add("b")
  } else {
    "off"
  }
}

println("${both()} ${nested(true)} ${nested(false)}")
"#;
    assert_eq!(output_of("captured-constant", source), "am m bn off");
}

/// Later uses tell the type of a parameter without an annotation.
#[test]
fn a_function_bound_to_a_name_needs_no_parameter_types() {
    let source = r#"
type Rec = .{ n: Int }

fn is(r: Rec, n: Int) Bool { r.n == n }

fn count(rows: Vector<Rec>, n: Int) Int {
  matches := fn(r) { is(r, n) }
  rows.filter(matches).len()
}

twice := fn(x) { [x, x] }
println("${count([.{ n: 1 }, .{ n: 2 }, .{ n: 1 }], 1)} ${twice("a").len()}")
"#;
    assert_eq!(output_of("open-parameters", source), "2 2");
}

/// Braces inside `${...}` are counted also after a space.
#[test]
fn an_interpolation_can_have_braces_and_spaces() {
    let source = r#"
type Named = .{ name: String, n: Int }

fn show(x: Named) String { "${x.name}${x.n}" }

println("${ show(.{ name: "", n: 1 }) }|${show(Named.{ name: "}", n: 2 })}|${ { 3 } }!")
"#;
    assert_eq!(output_of("braces", source), "1|}2|3!");
}

/// The place of a tuple or record literal tells the types of its parts.
#[test]
fn a_record_literal_takes_its_type_arguments_from_its_place() {
    let source = r#"
type Box<T> = .{ value: T }

pair: (Byte, Vector<Byte>) = (65, [66])
box: Box<Byte?> = Box.{ value: .Some(67) }
(first, rest) := pair
println("${first.to_string()} ${rest[0].to_string()} ${box.value == .Some(67)}")
"#;
    assert_eq!(output_of("literal-types", source), "65 66 true");
}

/// `b[i]` reads from any type parameter with an `IndexRead` bound.
#[test]
fn a_type_parameter_with_a_bound_can_be_indexed() {
    let source = r#"
fn sum<C: IndexRead<Int>>(c: C) Int {
  total := 0
  for i in 0..c.len() {
    total = total + c[i]
  }
  total
}

fn first<C: IndexRead<Byte>>(c: C) Int { c[0].to_int() }

println("${sum([1, 2, 3])} ${first("ab")}")
"#;
    assert_eq!(output_of("indexed-parameter", source), "6 97");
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

#[test]
fn a_name_in_a_block_at_the_top_level_is_not_the_module_variable() {
    let source = r#"
v := [1, 2]

for i in 0..2 {
  v := i * 10
  println("${v}")
}

r := {
  v := 4
  v + 1
}

fn first() Int { v[0] }

println("${v} ${r} ${first()}")
"#;
    assert_eq!(output_of("top_level_blocks", source), "0\n10\n[1, 2] 5 1");
}

#[test]
fn a_module_variable_can_be_bound_by_a_tuple_and_bound_again() {
    let source = r#"
fn with_length(v: Vector<Int>) (Vector<Int>, Int) { (v, v.len()) }

v := [1, 2]
(same, length) := with_length(v)
println("${same} ${length}")
v := v.append(3)
w := v.len()
v := v.map(fn(x) { x * w })
println("${v} ${w}")
"#;
    let expected = "[1, 2] 2\n[3, 6, 9] 3";
    assert_eq!(output_of("bound_again", source), expected);
}

#[test]
fn a_closure_that_nothing_uses_can_hold_another_one() {
    let source = r#"
fn f(n: Int) Int {
  unused := fn(p: Int) Int {
    inner := fn(q: Int) Int { n + q }
    println("${inner(2)}")
    p
  }
  n + 1
}

fn g(n: Int) fn(Int) Int {
  none: Option<Int> = {
    return fn(x) { x * n }
  }
  case none {
    .Some(x) => fn(y) { x },
    .None => fn(y) { n },
  }
}

println("${f(3)} ${g(4)(2)}")
"#;
    assert_eq!(output_of("unused_closure", source), "4 8");
}

/// Records, vectors and dicts are updated in place when nothing else holds them.
#[test]
fn a_value_stored_elsewhere_does_not_change() {
    let source = r#"
type Part = .{ items: Vector<Int>, n: Int }
type Whole = .{ part: Part, n: Int }

fn part() Part {
  p := Part.{ items: [1, 2], n: 0 }
  p.items = [3, 4]
  p
}

fn by_update() String {
  p := part()
  p.items = [3, 4]
  whole := Whole.{ part: .{ items: [], n: 0 }, n: 1 }
  whole.part = p
  p.n = 5
  p.items[0] = 9
  "${whole.part.items} ${whole.part.n}"
}

fn by_literals() String {
  p := part()
  p.items = [5, 6]
  in_vector := [p]
  p.n = 1
  in_option := Option.Some(p)
  p.n = 2
  read := fn() Int { p.n }
  p.n = 3
  "${in_vector[0].n} ${in_option.unwrap_or(p).n} ${read()} ${p.n}"
}

fn by_branch(first: Bool) String {
  p := part()
  p.items = [7]
  chosen := if first { p } else { part() }
  p.n = 8
  "${chosen.n}"
}

fn by_loop() String {
  p := part()
  all: Vector<Part> = []
  for i in 0..3 {
    p.n = i
    p.items = .append(i)
    all = .append(p)
  }
  p.n = 9
  all.map(fn(e) { "${e.items.len()}:${e.n}" }).join(" ")
}

println(by_update())
println(by_literals())
println("${by_branch(true)} ${by_branch(false)}")
println(by_loop())
"#;
    let expected = "[3, 4] 0\n0 1 2 3\n0 0\n3:0 4:1 5:2";
    assert_eq!(output_of("stored_elsewhere", source), expected);
}

/// Several appends in a row share one builder, which the variable does not show.
#[test]
fn a_vector_can_be_read_between_two_appends() {
    let source = r#"
fn f(v: Vector<Int>) Vector<Int> {
  v[0] = 9
  v = .append(v.len())
  v = .append(v.len())
  v
}

println("${f([1, 2, 3])}")
"#;
    assert_eq!(output_of("read_between", source), "[9, 2, 3, 3, 4]");
}

#[test]
fn a_block_that_is_a_value_runs_its_defers_at_its_end() {
    let source = r#"
fn f(n: Int) Int {
  defer println("function")
  x := {
    defer println("block")
    if n > 3 { return 0 }
    n + 1
  }
  println("after")
  x
}

println("${f(1)}")
println("${f(5)}")
"#;
    let expected = "block\nafter\nfunction\n2\nblock\nfunction\n0";
    assert_eq!(output_of("block_defers", source), expected);
}

#[test]
fn a_block_that_returns_can_be_an_operand() {
    let source = r#"
fn f(n: Int) Vector<Int> { [n, { return [] }, 3] }

fn total(xs: Vector<Int>) Int {
  s := 0
  for x in xs {
    s = s + {
      if x == 3 { continue }
      if x == 5 { break }
      x
    }
  }
  s
}

println("${f(1)} ${total([1, 2, 3, 4, 5, 6])}")
"#;
    assert_eq!(output_of("returning_operand", source), "[] 7");
}

#[test]
fn an_operand_keeps_its_value_when_the_top_level_runs_during_a_call() {
    let source = r#"
count := 1

fn wait() Int {
  Task.yield()
  count
}

fn pair(a: Int, b: Int) String { "${a} ${b}" }

fn run() Void { println(pair(count, wait())) }

job := Task.spawn(fn() { run() })
Task.yield()
count = 2
job.await()
"#;
    assert_eq!(output_of("changed_during_call", source), "1 2");
}

#[test]
fn one_task_runs_at_once() {
    let source = "n := Task.parallelism()\nprintln(\"${n} ${Task.parallelism() + 1}\")";
    assert_eq!(output_of("parallelism", source), "1 2");
}

#[test]
fn a_function_without_a_result_type_can_call_only_itself() {
    let source = r#"
fn stop(n: Int) {
  if n == 0 { error("stopped") } else { stop(n - 1) }
}

fn text(s: String) String { if s == "" { stop(2) } else { s } }

fn number(n: Int) Int { if n == 0 { stop(2) } else { n } }

println("${text("a")} ${number(3)}")
"#;
    assert_eq!(output_of("calls_only_itself", source), "a 3");
}

#[test]
fn a_closure_in_a_defer_sees_the_values_at_the_defer() {
    let source = r#"
fn f(n: Int, k: Int) Int {
  defer {
    g := fn(a: Int) Int {
      defer println("inner ${[a].map(fn(x) { x + n + k })}")
      h := fn(b: Int) Int { b * n }
      h(a) + k
    }
    println("outer ${g(2)}")
  }
  n = 50
  k = 60
  n + k
}

println("${f(3, 4)}")
"#;
    assert_eq!(
        output_of("closure_in_defer", source),
        "inner [9]\nouter 10\n110"
    );
}

#[test]
fn a_cell_holds_what_a_pattern_binds() {
    let source = r#"
type Item = { Many(Vector<Int>, Int), Step(fn(Int) Int), Maybe(Int?, Cell<Int>) }
type Either<T> = { One(T), Two(T, Vector<T>) }

fn size(item: Item) Int {
  case item {
    .Many(values, _) => {
      cell := Cell.new(values)
      cell.get().len()
    },
    .Step(step) => {
      cell := Cell.new(step)
      held := cell.get()
      held(4)
    },
    .Maybe(value, count) => {
      cell := Cell.new(value)
      cell.get().unwrap_or(0) + count.get()
    },
  }
}

fn last<T>(either: Either<T>) T {
  case either {
    .One(value) => {
      cell := Cell.new(value)
      cell.get()
    },
    .Two(_, values) => {
      cell := Cell.new(values)
      cell.get()[values.len() - 1]
    },
  }
}

println("${size(.Many([1, 2], 1))} ${size(.Step(fn(n) { n + 1 }))}")
println("${size(.Maybe(.Some(3), Cell.new(4)))} ${last(Either.One(3))}")
println(last(Either.Two("a", ["b", "c"])))
"#;
    assert_eq!(
        output_of("cell_of_a_pattern_variable", source),
        "2 5\n7 3\nc"
    );
}

/// A value can be on the line after the `=`, also one that starts with its receiver left out.
#[test]
fn a_receiver_shorthand_can_be_on_the_next_line() {
    let source = r#"
type R = .{ xs: Vector<Int> }

xs := [1]
xs =
  .append(3)
r := R.{ xs }
r.xs =
  .append(4)
some: Int? = .None
some =
  .Some(5)
println("${xs} ${r.xs} ${some.unwrap_or(0)}")
"#;
    assert_eq!(
        output_of("receiver-next-line", source),
        "[1, 3] [1, 3, 4] 5"
    );
}

/// A `continue` in the body leaves the rest of it out, but not the step of the index.
#[test]
fn continue_keeps_the_index_of_an_iterator_loop() {
    let source = r#"
fn letters() Iterator<String> {
  letters := ["a", ".", "b", ".", "c"]
  Iterator.unfold(0, fn(i: Int) {
    if i < letters.len() { UnfoldStep.Yield(letters[i], i + 1) } else { UnfoldStep.Done }
  })
}

for ch, i in letters() {
  if ch == "." { continue }
  print("${ch}${i} ")
}

for s in collect ch, i in letters() {
  if ch == "." { continue }
  "${ch}${i} "
} {
  print(s)
}
"#;

    assert_eq!(output_of("continue-index", source), "a0 b2 c4 a0 b2 c4");
}

/// The index of a loop over a range counts the elements, whatever their values are.
#[test]
fn the_index_of_a_range_loop_is_the_position() {
    let source = r#"
for x, i in 5..8 { print("${x}:${i} ") }
for x, i in range_step(0, 20, 5) { print("${x}:${i} ") }
for x, i in 5..10 {
  if x == 6 { continue }
  if x == 9 { break }
  print("${x}:${i} ")
}
for x, i in 3..5 {
  for y, j in 7..9 { print("${x}${y}:${i}${j} ") }
}
"#;

    assert_eq!(
        output_of("range-index", source),
        "5:0 6:1 7:2 0:0 5:1 10:2 15:3 5:0 7:2 8:3 37:00 38:01 47:10 48:11"
    );
}

/// The sign of the step says on which side of its end a range is over, for `for` and `collect`.
#[test]
fn a_range_can_go_in_both_directions() {
    let source = r#"
fn show(r: Range) Void {
  plain := ""
  for x in r { plain = "${plain}${x} " }
  indexed := ""
  for x, i in r { indexed = "${indexed}${x}:${i} " }
  println("${plain}| ${indexed}| ${collect x, i in r { "${x}:${i}" }}")
}

show(range_step(6, 0, -2))
show(range_step(7, 0, -3))
show(range_step(0, 7, 3))
show(range_step(-1, -4, -1))
for x, i in range_step(9, 0, -1) {
  if x == 8 { continue }
  if x == 5 { break }
  print("${x}:${i} ")
}
"#;

    assert_eq!(
        output_of("range-directions", source),
        "\
6 4 2 | 6:0 4:1 2:2 | [\"6:0\", \"4:1\", \"2:2\"]
7 4 1 | 7:0 4:1 1:2 | [\"7:0\", \"4:1\", \"1:2\"]
0 3 6 | 0:0 3:1 6:2 | [\"0:0\", \"3:1\", \"6:2\"]
-1 -2 -3 | -1:0 -2:1 -3:2 | [\"-1:0\", \"-2:1\", \"-3:2\"]
9:0 7:2 6:3"
    );
}

/// A range is empty if its step leads away from the end or is 0, or if it starts at the end.
/// The loops here give up after a while, so that one that does not end is a failure too.
#[test]
fn a_range_that_cannot_get_to_its_end_is_empty() {
    let source = r#"
fn turns(r: Range) Int {
  n := 0
  for _ in r {
    n = n + 1
    if n == 5 { break }
  }
  for _, i in r {
    n = n + 1
    if i == 5 { break }
  }
  n
}

fn show(r: Range) Void { print("${turns(r)}${collect x in r { x }} ") }

show(range_step(0, 6, -1))
show(range_step(6, 0, 1))
show(range_step(4, 4, -1))
show(range_step(4, 4, 1))
show(range_step(0, 3, 0))
show(range_step(3, 0, 0))
"#;

    assert_eq!(output_of("range-empty", source), "0[] 0[] 0[] 0[] 0[] 0[]");
}

/// A `break` in a `collect` over an iterator ends it with the elements there are already.
#[test]
fn break_in_a_collect_over_an_iterator_keeps_the_elements() {
    let source = r#"
fn count(limit: Int) Iterator<Int> {
  Iterator.unfold(1, fn(n: Int) {
    if n < limit { UnfoldStep.Yield(n, n + 1) } else { UnfoldStep.Done }
  })
}

fn until(stop: Int) Vector<Int> {
  collect x in count(6) {
    if x == stop { break }
    x
  }
}

println("${until(3)} ${until(1)} ${until(9)}")
println("${collect x, i in count(9) {
  if x == 2 { continue }
  if x == 5 { break }
  "${x}@${i}"
}}")
println("${collect x in count(4) {
  collect y in count(9) {
    if y > x { break }
    y
  }
}}")
"#;

    assert_eq!(
        output_of("collect-iterator-break", source),
        "[1, 2] [] [1, 2, 3, 4, 5]\n[\"1@0\", \"3@2\", \"4@3\"]\n[[1], [1, 2], [1, 2, 3]]"
    );
}

/// The functions of the prelude on iterators use builtins of the boot compiler, for which stage0 has
/// functions of its own.
#[test]
fn chains_of_iterators() {
    let source = r#"
fn count_to(n: Int) Iterator<Int> {
  Iterator.unfold(0, fn(i: Int) {
    if i < n { UnfoldStep.Yield(i, i + 1) } else { UnfoldStep.Done }
  })
}

println("${count_to(4).map(fn(x: Int) { x * 2 }).to_vector()}")
println("${count_to(7).filter(fn(x: Int) { x % 2 == 1 }).to_vector()}")
println("${count_to(5).take(3).to_vector()} ${count_to(5).take(-2).to_vector()}")
println("${count_to(5).drop(3).to_vector()} ${count_to(2).drop(5).to_vector()}")
println("${count_to(9).take_while(fn(x: Int) { x < 4 }).to_vector()}")
println("${count_to(9).map(fn(x: Int) { x * 5 % 9 }).drop_while(fn(x: Int) { x < 6 }).to_vector()}")
names := count_to(6).drop(1).map(fn(x: Int) { "n${x}" }).filter(fn(s: String) { s != "n3" }).take(3)
println("${names.to_vector().join(",")} ${names.to_vector().join(",")}")
"#;

    assert_eq!(
        output_of("iterator-chains", source),
        "[0, 2, 4, 6]\n[1, 3, 5]\n[0, 1, 2] []\n[3, 4] []\n[0, 1, 2, 3]\n[6, 2, 7, 3, 8, 4]\nn1,n2,n4 n1,n2,n4"
    );
}

/// `count` functions, `f0` to the last one, of which each gives its number.
fn numbered_functions(count: usize) -> String {
    (0..count)
        .map(|n| format!("fn f{n}() Int {{ {n} }}\n"))
        .collect()
}

/// Calls builtin functions whose fixed ids are above 1000.
const BUILTIN_CALLS: &str = r#"
counts: Dict<String, Int> = Dict.new()
for word in ["a", "b", "a"] { counts[word] = counts.get(word).unwrap_or(0) + 1 }
squares := collect x in 0..4 { x * x }
println("${counts.get("a").unwrap_or(0)} ${squares} ${"abc".slice(1, 3)}")
"#;

/// Builtin functions have fixed ids, some of them above 1000. The functions of a module that is
/// large enough to get there are numbered around them.
#[test]
fn the_functions_of_a_large_module_are_not_taken_for_builtin_ones() {
    let source = format!(
        "{}{BUILTIN_CALLS}println(\"${{f1199()}}\")\n",
        numbered_functions(1200)
    );
    assert_eq!(
        output_of("many-functions", &source),
        "2 [0, 1, 4, 9] bc\n1199"
    );
}

/// The closures of a module are numbered after its functions, and get to the fixed ids here.
#[test]
fn the_closures_of_a_large_module_are_not_taken_for_builtin_functions() {
    let closures: String = (0..200)
        .map(|n| format!("total = add_to(total, fn(x: Int) {{ x + {n} }})\n"))
        .collect();
    let source = format!(
        "{}fn add_to(n: Int, f: fn(Int) Int) Int {{ n + f(1) }}\n{BUILTIN_CALLS}total := 0\n{closures}println(\"${{total}}\")\n",
        numbered_functions(900)
    );
    assert_eq!(
        output_of("many-closures", &source),
        "2 [0, 1, 4, 9] bc\n20100"
    );
}

/// A value has the methods of its type, also if the import only names the function that makes it.
/// Here both types come from a module with the same last name.
#[test]
fn a_value_has_its_methods_without_an_import_of_its_type() {
    let main = r#"
use .one.parts.{first}
use .two.parts.{Second, second}

s: Second = second(20)
println("${first(1).shown()} ${s.shown()} ${first(2).more().shown()}")
"#;
    let one = r#"
pub type First = .{ n: Int }

pub fn first(n: Int) First { .{ n } }

pub fn more(f: First) First { .{ n: f.n + 1 } }

pub fn shown(f: First) String { "first ${f.n}" }
"#;
    let two = r#"
pub type Second = .{ n: Int }

pub fn unused(n: Int) Int { n }

pub fn second(n: Int) Second { .{ n } }

pub fn shown(s: Second) String { "second ${s.n}" }
"#;
    assert_eq!(
        output_of_modules(
            "methods-of-unnamed-types",
            &[("main", main), ("one/parts", one), ("two/parts", two)]
        ),
        "first 1 second 20 first 3"
    );
}

/// The generic function is compiled for a closure with its own types, since one is passed to it.
#[test]
fn a_builtin_as_a_value_beside_a_closure() {
    let source = r#"
fn show_all(xs: Vector<Int>) Vector<String> { xs.map(Int.to_string) }
fn mark_all(xs: Vector<Int>, s: String) Vector<String> { xs.map(fn(x) { "${s}${x}" }) }
println(show_all([1, 2]).join(" "))
println(mark_all([1, 2], "a").join(" "))
"#;
    assert_eq!(output_of("builtin-value", source), "1 2\na1 a2");
}

/// The boot compiler runs the same program in its own tests.
#[test]
fn a_void_payload_can_be_left_out() {
    let source = include_str!("run/void_payload.tw");
    let expected = include_str!("run/void_payload.expected");
    assert_eq!(output_of("void-payload", source), expected.trim_end());
}

/// The boot compiler runs the same program in its own tests.
#[test]
fn a_payload_starts_on_the_line_of_its_variant() {
    let source = include_str!("run/payload_line.tw");
    let expected = include_str!("run/payload_line.expected");
    assert_eq!(output_of("payload-line", source), expected.trim_end());
}

/// Values that are dropped where `Void` is declared. The boot compiler's test suite runs it too.
#[test]
fn values_are_dropped_after_they_are_computed() {
    let source = include_str!("run/value_discarding.tw");
    assert_eq!(output_of("value-discarding", source), "ok");
}

/// The boot compiler runs the same program in its own tests.
#[test]
fn statements_end_where_they_cannot_go_on() {
    let source = include_str!("run/lines_and_statements.tw");
    let expected = include_str!("run/lines_and_statements.expected");
    assert_eq!(
        output_of("lines-and-statements", source),
        expected.trim_end()
    );
}

/// The bits of many literals. What the lexer makes of their text is tested there.
#[test]
fn numbers_with_an_exponent_are_the_nearest_float() {
    let source = include_str!("run/exponents.tw");
    let expected = include_str!("run/exponents.expected");
    assert_eq!(output_of("exponents", source), expected.trim_end());
}

/// The values are computed in the order of the call, whatever the order of the parameters.
#[test]
fn arguments_go_to_the_parameters_that_they_name() {
    let source = include_str!("run/named_arguments.tw");
    let expected = include_str!("run/named_arguments.expected");
    assert_eq!(output_of("named_arguments", source), expected.trim_end());
}

/// The defaults are computed for each record, after the values that are written.
#[test]
fn fields_that_are_left_out_get_their_defaults() {
    let source = include_str!("run/field_defaults.tw");
    let expected = include_str!("run/field_defaults.expected");
    assert_eq!(output_of("field_defaults", source), expected.trim_end());
}

/// They use what only the module of the type knows. The program checks that and prints nothing.
#[test]
fn defaults_are_computed_in_the_module_of_the_type() {
    let modules = [
        (
            "main",
            include_str!("../boot/tests/fixtures/field_defaults/main.tw"),
        ),
        (
            "options",
            include_str!("../boot/tests/fixtures/field_defaults/options.tw"),
        ),
        (
            "base",
            include_str!("../boot/tests/fixtures/field_defaults/base.tw"),
        ),
    ];
    assert_eq!(output_of_modules("field_default_modules", &modules), "");
}

/// The end of these functions is never reached. What they give back is only known from a `return` before it.
#[test]
fn a_function_can_return_before_an_end_that_is_never_reached() {
    let source = r#"
fn stop_if(bad: Bool) {
  if !bad {
    return
  }
  error("stops")
}

fn half_or_stop(n: Int) {
  if n % 2 == 0 {
    return n / 2
  }
  error("odd")
}

stop_if(false)
println("goes on")
println("${half_or_stop(8) + 1}")
"#;
    assert_eq!(output_of("early-return", source), "goes on\n5");
}

#[test]
fn an_arm_can_leave_the_function_or_give_a_variant() {
    // The type of the first `.None` comes from the arm after it, and of the last one from the arm before.
    let source = r#"
fn half(n: Int) Int? { if n % 2 == 0 { .Some(n / 2) } else { .None } }
fn f(xs: Vector<Int?>) Int? {
  for x, i in xs {
    found := case x {
      .Some(n) => if n > 10 {
        return .Some(n)
      } else {
        .None
      },
      _ => half(i),
    }
    if found.is_some() {
      return found
    }
  }
  .None
}
fn g(x: Int?, known: Bool) Int? {
  found := case x {
    .Some(n) => if known {
      half(n)
    } else {
      .None
    },
    _ => .None,
  }
  found
}
fn h(x: Int?, known: Bool) Int? {
  found := case x {
    .Some(n) => cond {
      known => .None,
      n > 3 => .Some(n),
      _ => .None,
    },
    _ => half(6),
  }
  found
}
println("${h(.Some(4), true)} ${h(.Some(4), false)} ${h(.None, true)}")
println("${g(.Some(4), true)} ${g(.Some(4), false)}")
println("${f([.Some(3), .Some(12)])} ${f([.Some(3), .Some(4)])} ${f([.Some(3), .None, .None])}")
"#;
    assert_eq!(
        output_of("arm-leaves-or-variant", source),
        "None Some(4) Some(3)\nSome(2) None\nSome(12) None Some(1)"
    );
}

/// Stage0 makes no program with tests. What only they import is not even read, so it may be
/// something that only the boot compiler knows.
#[test]
fn tests_are_left_out_with_their_imports() {
    let main = r#"
use shapes
println("${shapes.area(2)}")
"#;
    let shapes = r#"
use native
use sizes.{scale, unit}

pub fn area(test: Int) Int { test * scale }

test "the area" {
  defer println("never")
  n := try [area(1)].first()
  try native.check(n, unit)
}
"#;
    let native = "extern \"c\" m from \"math.h\" { fn floor(x: Float) Float }";
    let sizes = "pub scale := 3\npub unit := 1";
    let modules = [
        ("main", main),
        ("shapes", shapes),
        ("native", native),
        ("sizes", sizes),
    ];
    assert_eq!(output_of_modules("test-blocks", &modules), "6");
}

/// Each version of a generic function has its own closures, also if their types name no type parameter.
#[test]
fn closures_in_generic_functions() {
    let source = include_str!("run/closures_in_generic_functions.tw");
    assert_eq!(
        output_of("closures-in-generic-functions", source),
        "4 3 ab\n[1, 2] [true, false] [\"x\", \"y\"]\n[7] [\"z\"]\none 1 4 2.5\n[5, 5] [\"t\", \"t\"]"
    );
}

/// The compiler defers calls that give a `Result`, as `defer fs.remove_all(folder)`.
#[test]
fn a_defer_drops_a_result_or_option() {
    let source = r#"
fn res(name: String) Result<Void, String> {
  println("deferred ${name}")
  .Err("lost")
}

fn opt(name: String) Int? {
  println("deferred ${name}")
  .Some(1)
}

fn work(early: Bool) Result<Int, String> {
  defer res("a")
  defer opt("b")
  defer if early { res("early") } else { res("late") }
  if early {
    return .Err("early")
  }
  println("body")
  .Ok(1)
}

case work(false) {
  .Ok(n) => println("ok ${n}"),
  .Err(e) => println("err ${e}"),
}
case work(true) {
  .Ok(n) => println("ok ${n}"),
  .Err(e) => println("err ${e}"),
}
"#;
    assert_eq!(
        output_of("deferred-results", source),
        "body\ndeferred late\ndeferred b\ndeferred a\nok 1\n\
         deferred early\ndeferred b\ndeferred a\nerr early"
    );
}

/// The boot compiler runs the same program in its own tests.
#[test]
fn void_has_a_text() {
    let source = include_str!("run/void_text.tw");
    let expected = include_str!("run/void_text.expected");
    assert_eq!(output_of("void-text", source), expected.trim_end());
}

/// The library joins with a function of the runtime, which stage0 has in a form of its own.
#[test]
fn strings_are_joined() {
    let source = r#"
none: Vector<String> = []
many := collect i in 0..100 { "${i}" }
println("[${none.join(", ")}] [${["one"].join(", ")}] [${["", "é", ""].join(", ")}] [${["a", "b"].join("")}]")
println("${many.join("").len()}")
println(many.join("--").slice(0, 14))
"#;
    assert_eq!(
        output_of("joined-strings", source),
        "[] [one] [, é, ] [ab]\n190\n0--1--2--3--4-"
    );
}

/// The program of the boot compiler's tests for arms with several patterns, with what it prints there.
#[test]
fn several_patterns_in_an_arm() {
    let program = include_str!("../boot/tests/fixtures/syntax/pattern_alternatives.tw");
    let outputs = include_str!("../boot/tests/fixtures/expected_output.txt");
    let expected = outputs
        .split("== syntax/pattern_alternatives.tw\n")
        .nth(1)
        .and_then(|rest| rest.split("\n== ").next())
        .unwrap();
    assert_eq!(output_of("alternatives", program), expected);
}

/// What is wrong with an arm with several patterns, or with such a pattern in another place.
#[test]
fn mistakes_in_several_patterns_of_an_arm() {
    let wrong = |name: &str, body: &str| {
        let source = format!(
            "type S = {{ A(Int), B(Float), C, D(Int) }}\nfn f(s: S) Int {{\n  {body}\n}}\nprintln(\"${{f(.C)}}\")\n"
        );
        let dir = std::env::temp_dir();
        let file = dir.join(format!("twinkle-wrong-{name}-{}.tw", std::process::id()));
        std::fs::write(&file, source).unwrap();
        let built = twinkle::cli::build::build_file(
            file.to_str().unwrap(),
            Some(file.with_extension("wasm").to_str().unwrap()),
            false,
        );
        let _ = std::fs::remove_file(file.with_extension("wasm"));
        std::fs::remove_file(&file).unwrap();
        built.map(|_| ()).is_err()
    };
    assert!(!wrong(
        "none",
        "case s { .A(n) | .D(n) => n, .B(_) | .C => 0 }"
    ));
    assert!(wrong("names", "case s { .A(n) | .C => 1, _ => 0 }"));
    assert!(wrong("types", "case s { .A(n) | .B(n) => 1, _ => 0 }"));
    assert!(wrong(
        "incomplete",
        "case s { .A(_) | .B(_) => 1, .C => 0 }"
    ));
    assert!(wrong(
        "binder",
        "for (a | a, b) in [(1, 2)] { println(\"${a}\") }\n  1"
    ));
}

/// A string inside of another value is in quotes, as with the boot compiler. Anything else keeps its text.
#[test]
fn strings_in_containers_are_quoted() {
    let source = r##"
type Tag = .{ name: String }
fn to_string(t: Tag) String { "#${t.name}" }
fn show<T: Stringify>(x: T) String { x.to_string() }
d: Dict<String, Int> = Dict.new()
d["k"] = 1
some: Option<String> = .Some("a\"")
failed: Result<Int, String> = .Err("no")
println("${["a", "b c"]} ${[["a"]]} ${some} ${failed} ${d} ${[1, 2]}")
println("${"bare"} ${show("bare")} ${show(["a"])} ${[Tag.{ name: "t" }]} ${String.from_part("x")}")
"##;
    assert_eq!(
        output_of("quoted", source),
        "[\"a\", \"b c\"] [[\"a\"]] Some(\"a\\\"\") Err(\"no\") {\"k\": 1} [1, 2]\nbare bare [\"a\"] [#t] \"x\""
    );
}
