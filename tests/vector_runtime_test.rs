//! Runs stage0-compiled programs that exercise the persistent-vector runtime.
//!
//! Concatenation leaves small leaves inside the trie. Reads are correct only if
//! every operation keeps the layout rules that `get` relies on, which static
//! checks of the emitted module cannot show.

use std::collections::{HashMap, HashSet};
use std::fs;
use std::path::{Path, PathBuf};
use std::process::Command;

/// Repeats a short vector, then cuts it across the split in its root. Each round used
/// to add a trie level, although the length stays the same.
const JOIN_AND_CUT: &str = r#"
fn repeated(v: Vector<Int>, times: Int) Vector<Int> {
  out := v
  for _ in range_from(1, times) { out = out.concat(v) }
  out
}

base: Vector<Int> = collect i in range(1100) { i }
v := repeated(base, 17).slice(9339, 9384)
for _ in range(8) {
  joined := repeated(v, 32)
  for x, i in joined {
    want := 539 + i % 45
    if x != want or joined[i] != want {
      error("wrong element")
    }
  }
  v = joined.slice(720, 765)
}
"#;

/// Return how many children (or elements, for a leaf) `$node` has. Trap if two
/// neighbours inside it fit into one node, unless one of them is the first or last node
/// of its whole level. `$first` and `$last` say whether `$node` itself is.
const CHECK_NEIGHBOURS: &str = r#"
(func $check_neighbours
  (param $node (ref null eq)) (param $shift i32) (param $first i32) (param $last i32)
  (result i32)
  (local $count i32) (local $i i32) (local $previous i32) (local $current i32)
  local.get $shift
  i32.eqz
  if
    local.get $node
    ref.cast (ref $rt_types__Array)
    array.len
    return
  end
  local.get $node
  ref.cast (ref $rt_types__VecInternal)
  call $rt_arr__child_count
  local.set $count
  loop $next
    local.get $node
    ref.cast (ref $rt_types__VecInternal)
    struct.get $rt_types__VecInternal 0
    local.get $i
    array.get $rt_types__VecChildren
    local.get $shift
    i32.const 5
    i32.sub
    (i32.and (local.get $first) (i32.eqz (local.get $i)))
    (i32.and (local.get $last)
      (i32.eq (local.get $i) (i32.sub (local.get $count) (i32.const 1))))
    call $check_neighbours
    local.set $current
    (i32.gt_s (local.get $i) (i32.const 0))
    (i32.le_s (i32.add (local.get $previous) (local.get $current)) (i32.const 32))
    i32.and
    (i32.eqz (i32.and (local.get $first) (i32.eq (local.get $i) (i32.const 1))))
    i32.and
    (i32.eqz (i32.and (local.get $last)
      (i32.eq (local.get $i) (i32.sub (local.get $count) (i32.const 1)))))
    i32.and
    if
      unreachable
    end
    local.get $current
    local.set $previous
    (local.tee $i (i32.add (local.get $i) (i32.const 1)))
    local.get $count
    i32.lt_s
    br_if $next
  end
  local.get $count)
"#;

/// Trap if a root of nodes has one child, or too few grandchildren to need its level.
const CHECK_ROOT: &str = r#"
(func $check_root (param $root (ref $rt_types__VecInternal)) (param $shift i32)
  (local $count i32) (local $i i32) (local $grandchildren i32)
  (i32.le_s (local.get $shift) (i32.const 5))
  if
    return
  end
  (local.set $count (call $rt_arr__child_count (local.get $root)))
  loop $next
    (struct.get $rt_types__VecInternal 0 (local.get $root))
    local.get $i
    array.get $rt_types__VecChildren
    ref.cast (ref $rt_types__VecInternal)
    call $rt_arr__child_count
    local.get $grandchildren
    i32.add
    local.set $grandchildren
    (local.tee $i (i32.add (local.get $i) (i32.const 1)))
    local.get $count
    i32.lt_s
    br_if $next
  end
  (i32.lt_s (local.get $count) (i32.const 2))
  (i32.le_s (local.get $grandchildren) (i32.const 16))
  i32.or
  if
    unreachable
  end)
"#;

/// Compile `src` with stage0 and run it under the project's JS runtime. A Wasm
/// trap or an `error(...)` call in the program fails the test.
fn assert_runs(name: &str, src: &str) {
    let base = std::env::temp_dir().join(format!("twinkle-vector-{name}-{}", std::process::id()));
    let source = base.with_extension("tw");
    let wasm = base.with_extension("wasm");
    fs::write(&source, src).expect("failed to write source");
    let built = twinkle::cli::build::build_file(
        source.to_str().unwrap(),
        Some(wasm.to_str().unwrap()),
        false,
    );
    let _ = fs::remove_file(&source);
    built.unwrap_or_else(|e| panic!("compile failed:\n{e}"));
    run(&wasm);
}

/// Compile `src` with stage0 to WAT text.
fn compile_to_wat(name: &str, src: &str) -> String {
    let base = std::env::temp_dir().join(format!("twinkle-vector-{name}-{}", std::process::id()));
    let source = base.with_extension("tw");
    fs::write(&source, src).expect("failed to write source");
    let wat = twinkle::cli::build::build_wat(source.to_str().unwrap());
    let _ = fs::remove_file(&source);
    wat.unwrap_or_else(|e| panic!("compile failed:\n{e}"))
}

/// Run a Wasm file, delete it, and fail the test if the program fails.
fn run(wasm: &Path) {
    if let Err(stderr) = try_run(wasm) {
        panic!("program failed:\n{stderr}");
    }
}

/// Run a Wasm file and delete it. A trap or an `error(...)` call returns what the
/// program wrote to stderr.
fn try_run(wasm: &Path) -> Result<(), String> {
    let runner =
        PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("tools/js_runtime/run_wasm_file.mjs");
    let output = Command::new("deno")
        .args(["run", "--allow-read", "--allow-env", "--allow-write"])
        .arg(runner)
        .arg(wasm)
        .output()
        .expect("failed to spawn `deno`; it must be on PATH to run this test");
    let _ = fs::remove_file(wasm);
    if output.status.success() {
        Ok(())
    } else {
        Err(String::from_utf8_lossy(&output.stderr).into_owned())
    }
}

/// Every function that `name` can call, directly or through others.
fn reachable_functions(wat: &str, name: &str) -> HashSet<String> {
    let mut callees: HashMap<&str, Vec<&str>> = HashMap::new();
    let mut current = "";
    for line in wat.lines() {
        let mut words = line.split_whitespace();
        match (words.next(), words.next()) {
            (Some("(func"), Some(func)) => current = func,
            (Some("call"), Some(callee)) => callees.entry(current).or_default().push(callee),
            _ => {}
        }
    }
    let mut seen = HashSet::new();
    let mut pending = vec![name];
    while let Some(next) = pending.pop() {
        for callee in callees.get(next).into_iter().flatten() {
            if seen.insert(callee.to_string()) {
                pending.push(callee);
            }
        }
    }
    seen
}

#[test]
fn drop_last_keeps_a_concatenated_vector_readable() {
    assert_runs(
        "drop-last",
        r#"
fn numbers(n: Int) Vector<Int> {
  collect i in range(n) { i }
}

fn drain(a: Int, b: Int) Void {
  v := numbers(a).concat(numbers(b))
  for v.len() > 0 {
    for x, i in v {
      want := if i < a { i } else { i - a }
      if x != want {
        error("wrong element")
      }
    }
    v = v.drop_last()
  }
}

drain(3, 40)
drain(1, 33)
drain(31, 33)
drain(40, 70)
"#,
    );
}

#[test]
fn repeated_joins_and_cuts_keep_every_element_readable() {
    assert_runs("join-and-cut", JOIN_AND_CUT);
}

/// Run `src` with `check` at the start of every read by index, and with the functions
/// in `helpers` added to the module. Reads stay correct whatever shape the trie has, so
/// a program cannot observe a broken layout rule without this. `check` may use local 0,
/// the vector, which can be null.
fn run_with_read_check(name: &str, src: &str, helpers: &str, check: &str) -> Result<(), String> {
    let wasm =
        std::env::temp_dir().join(format!("twinkle-vector-{name}-{}.wasm", std::process::id()));
    let wat = compile_to_wat(name, src);
    let get = wat
        .find("(func $rt_arr__get\n")
        .or_else(|| wat.find("(func $rt_arr__get "));
    let start = get.expect("`get` is not in the emitted module");
    let body = start + wat[start..].find("local.get").expect("`get` has no body");
    let end = wat.rfind(')').expect("the module is not closed");
    let checked = format!("{}{check}\n{}{helpers})", &wat[..body], &wat[body..end]);
    fs::write(&wasm, wat::parse_str(&checked).expect("invalid WAT")).expect("failed to write Wasm");
    try_run(&wasm)
}

/// Only the joined vectors are read by index. Their 1440 elements must fit two levels of
/// nodes, which is a shift of 10.
#[test]
fn repeated_joins_and_cuts_keep_the_trie_short() {
    let check = "(i32.gt_s (struct.get $rt_types__PVec 1 (local.get 0)) (i32.const 10))\n\
                 if\nunreachable\nend";
    run_with_read_check("height", JOIN_AND_CUT, "", check).unwrap();
}

/// Joining merges small neighbours at its seam. The root rule alone keeps these tries
/// short enough, so the height does not show when merging stops.
#[test]
fn joins_leave_no_small_neighbours() {
    let check = "(struct.get $rt_types__PVec 2 (local.get 0))\nref.is_null\ni32.eqz\nif\n\
                 (call $check_neighbours (struct.get $rt_types__PVec 2 (local.get 0))\n\
                 (struct.get $rt_types__PVec 1 (local.get 0)) (i32.const 1) (i32.const 1))\n\
                 drop\nend";
    run_with_read_check("neighbours", JOIN_AND_CUT, CHECK_NEIGHBOURS, check).unwrap();
}

/// A root with few grandchildren gives way to one node. Merging alone keeps joined
/// vectors short enough, so the height does not show when this stops. Here an evenly
/// filled vector is cut around the split in its root, then shortened from either end.
#[test]
fn cuts_drop_a_root_with_few_grandchildren() {
    let src = r#"
fn check(v: Vector<Int>, first: Int) Void {
  if v[0] != first { error("wrong element") }
}

source: Vector<Int> = collect i in range(2200) { i }
for width in [33, 60, 300, 700] {
  check(source.slice(1000, 1000 + width), 1000)
  check(source.slice(1000, 2200).slice(0, width), 1000)
  check(source.slice(0, 1000 + width).slice(1000, 1000 + width), 1000)
}
v := source.slice(1000, 1700)
for v.len() > 33 {
  v = v.drop_last()
  check(v, 1000)
}
v = source.slice(400, 1060)
for i in range_from(401, 1020) {
  v = v.drop_first()
  check(v, i)
}
"#;
    let check = "(struct.get $rt_types__PVec 2 (local.get 0))\nref.is_null\ni32.eqz\nif\n\
                 (call $check_root (ref.as_non_null (struct.get $rt_types__PVec 2 (local.get 0)))\n\
                 (struct.get $rt_types__PVec 1 (local.get 0)))\nend";
    run_with_read_check("root", src, CHECK_ROOT, check).unwrap();
}

/// No length allows a shift above 35. The step that descends a node with a size table
/// traps there, so losing the bound on the height cannot only cost speed.
#[test]
fn a_trie_taller_than_any_length_allows_traps() {
    let src = r#"
v := (collect i in range(3) { i }).concat(collect i in range(40) { i })
if v[0] != 0 { error("wrong element") }
"#;
    let descend = |shift: i32| {
        let check = format!(
            "(call $rt_arr__vi_nav (ref.as_non_null (struct.get $rt_types__PVec 2 (local.get 0)))\n\
             (i32.const 0) (i32.const {shift}))\ndrop\ndrop"
        );
        run_with_read_check(&format!("shift-{shift}"), src, "", &check)
    };
    descend(35).unwrap();
    let trap = descend(40).expect_err("a shift of 40 was accepted");
    assert!(trap.contains("unreachable"), "unexpected failure:\n{trap}");
}

/// Every window of up to 33 elements near a leaf or node boundary, of evenly filled
/// vectors and of joined ones, whose leaves are uneven. The windows are read again
/// after the source and a copy of each window have changed.
#[test]
fn short_slices_hold_their_own_elements() {
    assert_runs(
        "short-slices",
        r#"
fn numbers(n: Int, key: Int) Vector<Int> {
  collect i in range(n) { key + i }
}

fn expected(split: Int, i: Int) Int {
  if i < split { i } else { 5000 + i - split }
}

fn check_window(w: Vector<Int>, split: Int, from: Int, width: Int) Void {
  if w.len() != width { error("wrong length") }
  for x, i in w {
    want := expected(split, from + i)
    if x != want or w[i] != want { error("wrong element") }
  }
}

fn check(a: Int, b: Int) Void {
  source := numbers(a, 0).concat(numbers(b, 5000))
  size := a + b
  starts: Vector<Int> = []
  windows: Vector<Vector<Int>> = []
  for edge in [0, 32, 1024, size] {
    for from in range_from(edge - 34, edge + 4) {
      for width in [0, 1, 2, 31, 32, 33] {
        if from >= 0 and from + width <= size {
          w := source.slice(from, from + width)
          check_window(w, a, from, width)
          starts = starts.append(from)
          windows = windows.append(w)
          for _ in range(2) { w = w.append(-1) }
          w[0] = -2
        }
      }
    }
  }
  changed := source
  for i in range(size) { changed[i] = -3 }
  for w, i in windows { check_window(w, a, starts[i], w.len()) }
}

check(1100, 0)
check(70, 0)
check(20, 0)
check(3, 40)
check(1, 33)
check(3, 1090)
check(1030, 70)
"#,
    );
}

/// `slice` relies on its copies to notice a range outside the vector.
#[test]
fn short_slices_outside_the_vector_trap() {
    for (i, range) in ["95, 105", "100, 105", "200, 205", "5, 3", "-1, 5", "-5, -2"]
        .iter()
        .enumerate()
    {
        let wasm = std::env::temp_dir().join(format!(
            "twinkle-vector-range-{i}-{}.wasm",
            std::process::id()
        ));
        let src = format!(
            "v := collect i in range(100) {{ i }}\nprintln(\"${{v.slice({range}).len()}}\")\n"
        );
        let wat = compile_to_wat("range", &src);
        fs::write(&wasm, wat::parse_str(&wat).expect("invalid WAT")).expect("failed to write Wasm");
        assert!(try_run(&wasm).is_err(), "slice({range}) did not trap");
    }
}

/// A slice must cost what its window costs. These helpers copy every element of the
/// vector they are given.
#[test]
fn slice_never_copies_the_whole_source() {
    let wat = compile_to_wat(
        "slice-calls",
        "v := [1, 2, 3].slice(1, 2)\nprintln(\"${v.len()}\")\n",
    );
    let reached = reachable_functions(&wat, "$rt_arr__slice");
    assert!(reached.contains("$rt_arr__slice_trim_left"));
    for whole in ["$rt_arr__to_array", "$rt_arr__copy_leaves"] {
        assert!(!reached.contains(whole), "slice reaches {whole}");
    }
}
