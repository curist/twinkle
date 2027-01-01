//! The arithmetic operators at the ends of their range. The boot compiler's test suite runs the
//! same program, so both compilers follow the rules in section 14 of docs/spec.md.

use std::path::{Path, PathBuf};
use std::process::{Command, Output};

/// Compile the program at `source` with stage0 and run it with the project's own runtime.
fn compile_and_run(source: &Path, name: &str) -> Output {
    let wasm = std::env::temp_dir().join(format!(
        "twinkle-number-rules-{name}-{}.wasm",
        std::process::id()
    ));
    twinkle::cli::build::build_file(
        source.to_str().unwrap(),
        Some(wasm.to_str().unwrap()),
        false,
    )
    .unwrap_or_else(|e| panic!("compile failed: {e}"));
    let runner =
        PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("tools/js_runtime/run_wasm_file.mjs");
    let output = Command::new("node")
        .arg(runner)
        .arg(&wasm)
        .output()
        .expect("`node` must be on PATH to run this test");
    let _ = std::fs::remove_file(&wasm);
    output
}

#[test]
fn values_at_the_ends_of_the_range() {
    runs_to_the_end("number_rules");
}

#[test]
fn methods_for_results_that_do_not_fit() {
    runs_to_the_end("wrapping_ints");
}

fn runs_to_the_end(name: &str) {
    let source = Path::new(env!("CARGO_MANIFEST_DIR")).join(format!("tests/run/{name}.tw"));
    let output = compile_and_run(&source, name);
    assert!(
        output.status.success() && output.stdout == b"ok\n",
        "{}{}",
        String::from_utf8_lossy(&output.stdout),
        String::from_utf8_lossy(&output.stderr)
    );
}

/// The divisions have constant operands, and must trap in the program, not in the compiler.
#[test]
fn divisions_that_trap() {
    for (name, expr) in [
        ("overflow", "n / (0 - 1)"),
        ("zero", "n / 0"),
        ("rem", "n % 0"),
    ] {
        let source = std::env::temp_dir().join(format!(
            "twinkle-number-rules-{name}-{}.tw",
            std::process::id()
        ));
        let program = format!(
            "fn f() Int {{\n  n := -9223372036854775807 - 1\n  {expr}\n}}\nprintln(\"before\")\nprintln(\"${{f()}}\")\n"
        );
        std::fs::write(&source, program).unwrap();
        let output = compile_and_run(&source, name);
        let _ = std::fs::remove_file(&source);
        assert!(!output.status.success(), "{expr} does not trap");
        assert_eq!(output.stdout, b"before\n", "{expr}");
    }
}
