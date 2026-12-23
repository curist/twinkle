//! Runs stage0-compiled programs that exercise the persistent-vector runtime.
//!
//! Concatenation leaves small leaves inside the trie. Reads are correct only if
//! every operation keeps the layout rules that `get` relies on, which static
//! checks of the emitted module cannot show.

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

/// Run a Wasm file and delete it.
fn run(wasm: &Path) {
    let runner =
        PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("tools/js_runtime/run_wasm_file.mjs");
    let output = Command::new("deno")
        .args(["run", "--allow-read", "--allow-env", "--allow-write"])
        .arg(runner)
        .arg(wasm)
        .output()
        .expect("failed to spawn `deno`; it must be on PATH to run this test");
    let _ = fs::remove_file(wasm);
    assert!(
        output.status.success(),
        "program failed:\n{}",
        String::from_utf8_lossy(&output.stderr)
    );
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

/// Reads stay correct at any height, so a program cannot observe that a vector is too
/// tall. This makes `get` trap instead, once the trie exceeds the height its length
/// allows. Only the joined vectors are read by index, and their 1440 elements must
/// fit two levels of nodes, which is a shift of 10.
#[test]
fn repeated_joins_and_cuts_keep_the_trie_short() {
    let base = std::env::temp_dir().join(format!("twinkle-vector-height-{}", std::process::id()));
    let source = base.with_extension("tw");
    let wasm = base.with_extension("wasm");
    fs::write(&source, JOIN_AND_CUT).expect("failed to write source");
    let wat = twinkle::cli::build::build_wat(source.to_str().unwrap());
    let _ = fs::remove_file(&source);
    let wat = wat.unwrap_or_else(|e| panic!("compile failed:\n{e}"));

    let get = wat
        .find("(func $rt_arr__get\n")
        .or_else(|| wat.find("(func $rt_arr__get "));
    let start = get.expect("`get` is not in the emitted module");
    let body = start + wat[start..].find("local.get").expect("`get` has no body");
    let checked = format!(
        "{}local.get 0\nstruct.get $rt_types__PVec 1\ni32.const 10\ni32.gt_s\n\
         if\nunreachable\nend\n{}",
        &wat[..body],
        &wat[body..]
    );
    fs::write(&wasm, wat::parse_str(&checked).expect("invalid WAT")).expect("failed to write Wasm");
    run(&wasm);
}
