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

const LARGEST: i64 = i64::MAX;
const SMALLEST: i64 = i64::MIN;

/// Once with constants and once with values that come from a vector.
#[test]
fn operators_give_the_number_or_stop() {
    let half = 1 << 62;
    for (op, a, b) in [
        ("+", LARGEST, 1),
        ("+", LARGEST - 1, 1),
        ("+", SMALLEST, -1),
        ("+", SMALLEST + 1, -1),
        ("+", half, half),
        ("+", -half, -half),
        ("+", LARGEST, SMALLEST),
        ("-", SMALLEST, 1),
        ("-", SMALLEST + 1, 1),
        ("-", LARGEST, -1),
        ("-", 0, SMALLEST),
        ("-", -1, SMALLEST),
        ("*", SMALLEST, -1),
        ("*", -1, SMALLEST),
        ("*", -1, LARGEST),
        ("*", SMALLEST, 0),
        ("*", 0, SMALLEST),
        ("*", 1 << 31, 1 << 32),
        ("*", -(1 << 31), 1 << 32),
        ("*", -(1 << 32), 1 << 31),
        ("*", 3037000499, 3037000499),
        ("*", 3037000500, 3037000500),
    ] {
        let exact = match op {
            "+" => a.checked_add(b),
            "-" => a.checked_sub(b),
            _ => a.checked_mul(b),
        };
        for expr in [format!("({a}) {op} ({b})"), format!("xs[0] {op} xs[1]")] {
            let output = run_expression(&expr, a, b);
            let (out, err) = (
                String::from_utf8_lossy(&output.stdout),
                String::from_utf8_lossy(&output.stderr),
            );
            match exact {
                Some(n) => assert_eq!(out, format!("before\n{n}\n"), "{a} {op} {b}\n{err}"),
                None => {
                    assert_eq!(out, "before\n", "{a} {op} {b}");
                    assert!(!output.status.success(), "{a} {op} {b}");
                    let said = format!("{a} {op} {b} does not fit an `Int`");
                    assert!(err.contains(&said), "{said}\n{err}");
                }
            }
        }
    }
}

#[test]
fn what_nobody_uses_stops_the_program_too() {
    let (a, b) = (LARGEST, SMALLEST);
    for (expr, said) in [
        ("{ _ := xs[0] + 1\n 7 }", "9223372036854775807 + 1"),
        ("{ _ := -xs[1]\n 7 }", "0 - -9223372036854775808"),
        ("-xs[1]", "0 - -9223372036854775808"),
    ] {
        let output = run_expression(expr, a, b);
        let err = String::from_utf8_lossy(&output.stderr);
        assert!(!output.status.success(), "{expr}");
        assert!(
            err.contains(&format!("{said} does not fit an `Int`")),
            "{err}"
        );
    }
}

/// A loop does not stop the program where the number after its last one does not fit.
#[test]
fn ranges_up_to_the_ends() {
    for (range, count, last) in [
        ("(xs[1] - 1)..xs[1]", 1, LARGEST - 1),
        ("range_step(xs[1] - 5, xs[1], 4)", 2, LARGEST - 1),
        ("range_step(xs[0] + 5, xs[0], -4)", 2, SMALLEST + 1),
        ("range_step(0, 10, xs[1])", 1, 0),
        ("range_step(0, -10, xs[0])", 1, 0),
        ("range_step(0, 10, 5)", 2, 5),
        ("range_step(0, 11, 5)", 3, 10),
        ("range_step(0, -10, -5)", 2, -5),
        ("range_step(0, -11, -5)", 3, -10),
        ("range_step(0, 0, 1)", 0, 0),
        ("range_step(0, 9, 0)", 0, 0),
    ] {
        let expr = format!(
            "n := 0
  last := 0
  for i in {range} {{
    n = n + 1
    last = i
  }}
  all := collect i in {range} {{ i }}
  println(\"${{n}} ${{last}} ${{all.len()}}\")
  0"
        );
        let output = run_expression(&expr, SMALLEST, LARGEST);
        let expected = format!("before\n{count} {last} {count}\n0\n");
        let out = String::from_utf8_lossy(&output.stdout);
        assert_eq!(out, expected, "{range}");
    }
}

fn run_expression(expr: &str, a: i64, b: i64) -> Output {
    use std::sync::atomic::{AtomicUsize, Ordering};
    static COUNT: AtomicUsize = AtomicUsize::new(0);
    let name = format!("expression-{}", COUNT.fetch_add(1, Ordering::Relaxed));
    let source = std::env::temp_dir().join(format!(
        "twinkle-number-rules-{name}-{}.tw",
        std::process::id()
    ));
    let program = format!(
        "fn f(xs: Vector<Int>) Int {{\n  {expr}\n}}\nprintln(\"before\")\nprintln(\"${{f([{a}, {b}])}}\")\n"
    );
    std::fs::write(&source, program).unwrap();
    let output = compile_and_run(&source, &name);
    let _ = std::fs::remove_file(&source);
    output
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
