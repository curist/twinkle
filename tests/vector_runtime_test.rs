//! Runs stage0-compiled programs that exercise the persistent-vector runtime.
//!
//! Concatenation leaves small leaves inside the trie. Reads are correct only if
//! every operation keeps the layout rules that `get` relies on, which static
//! checks of the emitted module cannot show.

use std::fs;
use std::path::PathBuf;
use std::process::Command;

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

    let runner =
        PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("tools/js_runtime/run_wasm_file.mjs");
    let output = Command::new("deno")
        .args(["run", "--allow-read", "--allow-env", "--allow-write"])
        .arg(runner)
        .arg(&wasm)
        .output()
        .expect("failed to spawn `deno`; it must be on PATH to run this test");
    let _ = fs::remove_file(&wasm);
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
