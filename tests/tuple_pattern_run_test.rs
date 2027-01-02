//! End-to-end compile-and-run tests for stage0 tuple case-arm patterns
//! (Task 6: lower + codegen parity with boot).
//!
//! These tests actually compile a Twinkle program to Wasm via the stage0
//! pipeline and *execute* it, rather than just inspecting WAT text — the two
//! bugs analogous to boot's Task 3 (a slot-type-inference fallback to generic
//! anyref, and a record-vs-sum dispatch guard), plus the Byte tuple-field
//! representation bug, only surface at real Wasm runtime, not in static
//! WAT-shape assertions.
//!
//! Execution goes through the project's own JS<->Wasm-GC runtime
//! (`tools/js_runtime/run_wasm_file.mjs`, with Node), the same
//! `runWasmBytesAsync` path the boot CLI and boot test suite use. It provides
//! the full host-import surface a stage0-emitted module links
//! (`twinkle_runtime` console I/O + `f64_to_string`, and the `Math.*`
//! intrinsics pulled in by the auto-imported `@std.math` prelude), so no
//! stub modules are needed. No external Wasm engine is required.
//!
//! Each test program computes a value via a tuple pattern match and calls
//! `error("mismatch")` if it disagrees with the expected constant. A clean
//! exit (0) means the computed value matched; a Wasm trap (nonzero exit)
//! means it didn't — this lets the test assert on the actual *runtime
//! value*, not just that the program compiled.

use std::fs;
use std::path::PathBuf;
use std::process::Command;
use std::sync::atomic::{AtomicU64, Ordering};
use std::time::{SystemTime, UNIX_EPOCH};

static COUNTER: AtomicU64 = AtomicU64::new(0);

fn unique_path(prefix: &str, ext: &str) -> PathBuf {
    let stamp = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default()
        .as_nanos();
    let seq = COUNTER.fetch_add(1, Ordering::Relaxed);
    std::env::temp_dir().join(format!(
        "twinkle-tuple-pattern-{prefix}-{}-{stamp}-{seq}.{ext}",
        std::process::id()
    ))
}

/// Compile `src` through the stage0 pipeline to a binary Wasm module written
/// at `wasm_path`. Panics (with the compile error) if compilation fails —
/// callers that want to assert compile *failure* (the RED state) should call
/// `twinkle::cli::build::build_wat` directly and expect an `Err`.
fn compile_to_wasm(src: &str, wasm_path: &std::path::Path) {
    let tw_path = unique_path("src", "tw");
    fs::write(&tw_path, src).expect("failed to write source fixture");
    let result = twinkle::cli::build::build_file(
        tw_path.to_str().unwrap(),
        Some(wasm_path.to_str().unwrap()),
        false,
    );
    let _ = fs::remove_file(&tw_path);
    result.unwrap_or_else(|e| panic!("compile failed:\n{e}\n\nsource:\n{src}"));
}

/// Path to the Wasm runner shipped with the JS runtime.
fn wasm_runner_script() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("tools/js_runtime/run_wasm_file.mjs")
}

/// Compile `src` and run it through the project's own JS<->Wasm-GC runtime
/// (`run_wasm_file.mjs`, with Node), which invokes the module's
/// `__twinkle_start` export. Returns the process exit code: 0 means the
/// module ran to completion without trapping; a Wasm trap (e.g. our own
/// `error("mismatch")` calls) exits nonzero.
fn compile_and_run(src: &str) -> std::process::ExitStatus {
    let wasm_path = unique_path("mod", "wasm");
    compile_to_wasm(src, &wasm_path);

    let output = Command::new("node")
        .arg(wasm_runner_script())
        .arg(&wasm_path)
        .output()
        .expect("failed to spawn `node` — it must be on PATH to run this test");

    let _ = fs::remove_file(&wasm_path);

    if !output.status.success() {
        eprintln!(
            "runner stderr for source:\n{src}\n---\n{}",
            String::from_utf8_lossy(&output.stderr)
        );
    }
    output.status
}

/// Assert `src` runs to completion without trapping. Test programs compute
/// a value via a tuple pattern match and call `error("mismatch")` on the
/// non-matching branch, so a trap here means the computed value diverged
/// from what the test expected.
fn assert_program_matches_expected(src: &str) {
    let status = compile_and_run(src);
    assert!(
        status.success(),
        "program trapped (expected computed value did not match) for source:\n{src}"
    );
}

#[test]
fn tuple_pattern_flat_irrefutable_bind() {
    // (a, b) => a * 10 + b — every element position is a plain identifier
    // (irrefutable), so this is a single unconditional binding, no
    // tag/eq checks at all. Expected: 3*10+4 = 34.
    assert_program_matches_expected(
        r#"
fn f() Int {
  case (3, 4) {
    (a, b) => a * 10 + b,
  }
}
r := f()
if r != 34 {
  error("mismatch")
}
"#,
    );
}

#[test]
fn tuple_pattern_nested_variant_holding_tuple() {
    // .Some((key, val)) — a tuple pattern nested inside a sum pattern. The
    // scrutinee is a function *parameter* (not a module-level literal or
    // global) so the test exercises the pattern match itself, not any
    // unrelated literal-typing or global-erasure gap.
    assert_program_matches_expected(
        r#"
fn f(opt: (Int, Int)?) Int {
  case opt {
    .Some((key, val)) => key + val,
    .None => -1,
  }
}
r := f(.Some((1, 2)))
if r != 3 {
  error("mismatch")
}
"#,
    );
}

#[test]
fn tuple_pattern_refutable_fallthrough() {
    // (0, y) / (x, _) — a literal in the first position makes the first arm
    // refutable; a non-matching first element falls through to the second
    // arm's wildcard-tail.
    assert_program_matches_expected(
        r#"
fn f(t: (Int, Int)) Int {
  case t {
    (0, y) => y,
    (x, _) => x,
  }
}
r := f((0, 7))
if r != 7 {
  error("mismatch")
}
"#,
    );
    assert_program_matches_expected(
        r#"
fn f(t: (Int, Int)) Int {
  case t {
    (0, y) => y,
    (x, _) => x,
  }
}
r := f((5, 7))
if r != 5 {
  error("mismatch")
}
"#,
    );
}

#[test]
fn tuple_pattern_nested_sub_tuple() {
    // ((a, b), c) — a tuple pattern nested inside another tuple pattern.
    // Built via annotated bindings (not a bare nested tuple literal
    // scrutinee) so this exercises the nested *pattern*, independent of any
    // literal-synthesis behavior for nested tuple expressions.
    assert_program_matches_expected(
        r#"
fn g(pair: ((Int, Int), Int)) Int {
  case pair {
    ((a, b), c) => a + b + c,
  }
}
inner: (Int, Int) = (1, 2)
outer: ((Int, Int), Int) = (inner, 3)
r := g(outer)
if r != 6 {
  error("mismatch")
}
"#,
    );
}

#[test]
fn tuple_pattern_byte_field_rebound_rematch() {
    // A Byte-typed tuple field, bound then rebound and re-matched against a
    // Byte literal pattern. Guards a stage0 typed-representation precision bug
    // where the rebound Byte field's mono lost precision, so codegen emitted a
    // cast/coercion that did not match the stored representation and trapped at
    // runtime. Expected: the re-match hits the `65 =>` arm, yielding 100.
    assert_program_matches_expected(
        r#"
fn f(t: (Byte, Int)) Int {
  case t {
    (b, n) => {
      b2 := b
      case b2 {
        65 => 100,
        _ => n,
      }
    }
  }
}
first: Byte = 65
t: (Byte, Int) = (first, 7)
r := f(t)
if r != 100 {
  error("mismatch")
}
"#,
    );
}

/// `(a, b) := expr` — tuple-pattern let binding, at module level. Exercises
/// the module-global pre-pass: `q` and `r` must be pre-registered with
/// stable LocalIds (via `collect_module_globals`'s tuple-leaf walk) so the
/// tuple-let lowering binds them to the same GlobalLocal ids that later
/// reads resolve against.
#[test]
fn tuple_let_binding_runs() {
    assert_program_matches_expected(
        r#"
fn dm(a: Int, b: Int) (Int, Int) { (a / b, a % b) }
(q, r) := dm(17, 5)
if q * 100 + r != 302 {
  error("mismatch")
}
"#,
    );
}

/// `for (a, b) in xs { ... }` — tuple-pattern element binding in a `for`
/// loop over `Vector<(Int, Int)>`. Expected: 1*10+2 + 3*10+4 = 46.
#[test]
fn tuple_for_destructure_runs() {
    assert_program_matches_expected(
        r#"
fn main() Int {
  xs := [(1, 2), (3, 4)]
  sum := 0
  for (a, b) in xs { sum = sum + a * 10 + b }
  sum
}
r := main()
if r != 46 { error("mismatch") }
"#,
    );
}

/// `collect (a, b) in xs { ... }` — tuple-pattern element binding in a
/// `collect` comprehension over `Vector<(Int, Int)>`.
#[test]
fn tuple_collect_destructure_runs() {
    assert_program_matches_expected(
        r#"
fn main() Int {
  xs := [(1, 2), (3, 4)]
  ys := collect (a, b) in xs { a + b }
  ys[0] * 10 + ys[1]
}
r := main()
if r != 37 { error("mismatch") }
"#,
    );
}

/// `collect (a, b) in <Iterator<T>> { ... }` — tuple-pattern element binding
/// in a `collect` comprehension over `Iterator<(Int, Int)>` (as opposed to
/// the Vector/String path exercised by `tuple_collect_destructure_runs`
/// above). The checker accepts this (`bind_tuple_pattern` in the
/// `MonoType::Named { type_id: ITERATOR_TYPE_ID, .. }` arm of
/// `collect_impl`, `src/types/check.rs`) and boot supports it, but
/// `lower_iterator_collect` had no `Pattern::Tuple` wiring, so a
/// well-typed program hit `LowerError::InternalError` ("unresolved name
/// 'a' ... compiler bug") instead of compiling. Body is `a * 10 + b` (not
/// `a + b`) specifically so a field swap (binding `a`/`b` to the wrong
/// positional `RecordGet`) changes the result — this asserts field order,
/// not just that both fields round-trip.
#[test]
fn tuple_collect_iterator_destructure_runs() {
    assert_program_matches_expected(
        r#"
fn main() Int {
  it := Iterator.unfold(0, fn(n: Int) {
    if n < 2 { UnfoldStep.Yield((n, n * 10), n + 1) } else { UnfoldStep.Done }
  })
  ys := collect (a, b) in it { a * 10 + b }
  ys[0] * 100 + ys[1]
}
r := main()
if r != 20 { error("mismatch") }
"#,
    );
}

/// `((a, b), _) := ((1, 2), 3)` — nested tuple-pattern let, block-level
/// (inside a function, not module-level). Exercises the intermediate-temp
/// recursion in `lower_tuple_pattern_bindings` plus the wildcard leaf (`_`
/// contributes no binding).
#[test]
fn tuple_let_nested_destructure_runs() {
    assert_program_matches_expected(
        r#"
fn f() Int {
  ((a, b), _) := ((1, 2), 3)
  a * 10 + b
}
r := f()
if r != 12 { error("mismatch") }
"#,
    );
}

/// `(_, _) := expr` — an all-wildcard binder. Legal: it evaluates the RHS
/// (for its side effect) but binds no names. A regression that treats an
/// all-wildcard pattern as a dead no-op and skips evaluating the RHS
/// entirely would leave the side-effecting counter at 0 instead of 1.
#[test]
fn tuple_let_all_wildcard_binds_nothing() {
    assert_program_matches_expected(
        r#"
fn bump(cnt: Cell<Int>) (Int, Int) {
  cnt.update(fn(n) { n + 1 })
  (cnt.get(), cnt.get())
}
fn main() Int {
  cnt := Cell.new(0)
  (_, _) := bump(cnt)
  cnt.get()
}
r := main()
if r != 1 {
  error("mismatch")
}
"#,
    );
}

#[test]
fn tuple_rebind_runs() {
    let status = compile_and_run(
        r#"
fn swap() Int {
  a := 1
  b := 2
  (a, b) = (b, a)
  if a * 10 + b != 21 { error("swap") }
  ((a, _), b) = ((3, 99), 4)
  a * 10 + b
}
fn bump(counter: Cell<Int>) (Int, Int) {
  counter.update(fn(n) { n + 1 })
  (counter.get(), counter.get() + 1)
}
fn once() Int {
  counter := Cell.new(0)
  a := 0
  b := 0
  (a, b) = bump(counter)
  (_, _) = bump(counter)
  counter.get() * 100 + a * 10 + b
}
fn loop_and_arm() Int {
  xs: Vector<Int> = []
  n := 0
  for n < 5 { (xs, n) = (xs.append(n * n), n + 1) }
  case n {
    5 => (n, xs) = (xs.len(), []),
    _ => {},
  }
  n * 10 + xs.len()
}
a := 1
b := 2
(a, b) = (b, a)
fn shadow() Int {
  a := 7
  b := 8
  (a, b) = (b, a)
  a * 10 + b
}
if swap() != 34 { error("mismatch") }
if once() != 212 { error("mismatch") }
if loop_and_arm() != 50 { error("mismatch") }
if shadow() != 87 { error("mismatch") }
if a * 10 + b != 21 { error("mismatch") }
"#,
    );
    assert!(status.success());
}

/// Each pattern binds new variables, also when they have the names of others in the same block.
/// Code in between uses those before it, and a closure keeps the ones it was made with.
#[test]
fn a_name_that_two_patterns_bind() {
    let status = compile_and_run(
        r#"
fn next(state: Int) (Int, Int) { (state + 1, state * 10) }

fn twice(state: Int) Int {
  (state, a) := next(state)
  (state, b) := next(state)
  state * 1000 + a * 100 + b
}

fn with_closure(state: Int) Int {
  (state, a) := next(state)
  first := fn() { state + a }
  (state, a) := next(state)
  first() * 1000 + state * 100 + a
}

fn nested() Int {
  (a, (b, c)) := (1, (2, 3))
  ((c, a), b) := ((a, b), c)
  a * 100 + b * 10 + c
}

fn in_loops() Int {
  sum := 0
  for (a, b) in [(1, 2), (3, 4)] {
    (b, a) := (a, b)
    (b, a) := (a, b)
    sum = sum + a * 10 + b
  }
  more := collect (a, b) in [(1, 2)] {
    (b, a) := (a, b)
    a * 10 + b
  }
  sum * 100 + more[0]
}

(x, y) := next(1)
(x, y) := next(x)

if twice(1) != 4020 { error("twice ${twice(1)}") }
if with_closure(1) != 12320 { error("with_closure ${with_closure(1)}") }
if nested() != 231 { error("nested ${nested()}") }
if in_loops() != 4621 { error("in_loops ${in_loops()}") }
if x * 100 + y != 320 { error("x and y ${x} ${y}") }
"#,
    );
    assert!(status.success());
}

/// Sanity check on the harness itself: a program whose `if` branch condition
/// is deliberately wrong must actually trap (nonzero exit), proving the
/// convention distinguishes "computed value matched" from "computed value
/// didn't match" rather than trivially always succeeding.
#[test]
fn harness_sanity_mismatch_traps() {
    let status = compile_and_run(
        r#"
fn f() Int {
  case (3, 4) {
    (a, b) => a * 10 + b,
  }
}
r := f()
if r != 999 {
  error("mismatch")
}
"#,
    );
    assert!(
        !status.success(),
        "expected a deliberately-wrong expected value to trap, but the program exited cleanly"
    );
}
