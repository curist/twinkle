use std::collections::HashSet;
use std::fs;
use std::path::PathBuf;

use twinkle::types::TypeError;
use twinkle::types::env::{TypeEnv, ValueEnv};

/// Built-in module aliases recognised by the type checker.
fn builtin_aliases() -> HashSet<String> {
    twinkle::intrinsics::registry::builtin_module_aliases()
        .iter()
        .map(|s| s.to_string())
        .collect()
}

#[test]
fn test_typecheck_pass_cases() {
    let test_dir = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("tests/typecheck/pass");

    // Check if directory exists
    if !test_dir.exists() {
        panic!("Test directory does not exist: {}", test_dir.display());
    }

    let mut test_count = 0;
    let mut passed = 0;
    let mut failed = Vec::new();

    for entry in fs::read_dir(&test_dir).unwrap() {
        let path = entry.unwrap().path();
        if path.extension().and_then(|s| s.to_str()) != Some("tw") {
            continue;
        }

        let file_name = path.file_name().unwrap().to_str().unwrap();
        let content = fs::read_to_string(&path).unwrap();

        test_count += 1;

        // Parse
        let (ast, registry) = match twinkle::syntax::parse_source(&content, file_name) {
            Ok(result) => result,
            Err(e) => {
                failed.push(format!("{}: Parse failed: {}", file_name, e));
                continue;
            }
        };

        // Resolve names
        let resolved =
            match twinkle::types::Resolver::resolve(&ast, TypeEnv::new(), ValueEnv::new()) {
                Ok(r) => r,
                Err(errors) => {
                    let error_msg = errors
                        .iter()
                        .map(|e| e.format(&registry, None))
                        .collect::<Vec<_>>()
                        .join("\n");
                    failed.push(format!(
                        "{}: Name resolution failed:\n{}",
                        file_name, error_msg
                    ));
                    continue;
                }
            };

        // Type check
        match twinkle::types::TypeChecker::check_module(
            &ast,
            resolved.type_env.clone(),
            resolved.value_env,
            builtin_aliases(),
        ) {
            Ok(_typed) => {
                passed += 1;
            }
            Err(errors) => {
                let error_msg = errors
                    .iter()
                    .map(|e| e.format(&registry, Some(&resolved.type_env)))
                    .collect::<Vec<_>>()
                    .join("\n");
                failed.push(format!(
                    "{}: Type checking failed:\n{}",
                    file_name, error_msg
                ));
            }
        }
    }

    if !failed.is_empty() {
        eprintln!(
            "\n❌ Failed {} out of {} tests:\n",
            failed.len(),
            test_count
        );
        for failure in &failed {
            eprintln!("{}\n", failure);
        }
        panic!(
            "Type checker failed on {} passing test case(s)",
            failed.len()
        );
    }

    println!("✓ All {} passing test cases succeeded", passed);
}

#[test]
fn test_typecheck_fail_cases() {
    let test_dir = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("tests/typecheck/fail");

    // Check if directory exists
    if !test_dir.exists() {
        panic!("Test directory does not exist: {}", test_dir.display());
    }

    let mut test_count = 0;
    let mut passed = 0;
    let mut failed = Vec::new();

    for entry in fs::read_dir(&test_dir).unwrap() {
        let path = entry.unwrap().path();
        if path.extension().and_then(|s| s.to_str()) != Some("tw") {
            continue;
        }

        let file_name = path.file_name().unwrap().to_str().unwrap();
        let content = fs::read_to_string(&path).unwrap();

        test_count += 1;

        // Parse
        let (ast, _registry) = match twinkle::syntax::parse_source(&content, file_name) {
            Ok(result) => result,
            Err(_) => {
                // Parse errors are also valid failures
                passed += 1;
                continue;
            }
        };

        // Resolve names and type check
        let result = twinkle::types::Resolver::resolve(&ast, TypeEnv::new(), ValueEnv::new())
            .and_then(|r| {
                twinkle::types::TypeChecker::check_module(
                    &ast,
                    r.type_env,
                    r.value_env,
                    builtin_aliases(),
                )
            });

        match result {
            Err(_) => {
                // Expected to fail
                passed += 1;
            }
            Ok(_typed) => {
                failed.push(format!(
                    "{}: Expected type checking to fail, but it succeeded",
                    file_name
                ));
            }
        }
    }

    if !failed.is_empty() {
        eprintln!(
            "\n❌ Failed {} out of {} tests:\n",
            failed.len(),
            test_count
        );
        for failure in &failed {
            eprintln!("{}\n", failure);
        }
        panic!(
            "Type checker incorrectly accepted {} failing test case(s)",
            failed.len()
        );
    }

    println!("✓ All {} failing test cases failed as expected", passed);
}

/// Run a program through parse → resolve → typecheck and return all formatted error messages.
fn check_errors(src: &str) -> Vec<String> {
    let (ast, registry) = twinkle::syntax::parse_source(src, "test.tw").expect("parse failed");
    let resolved = match twinkle::types::Resolver::resolve(&ast, TypeEnv::new(), ValueEnv::new()) {
        Ok(r) => r,
        Err(errors) => {
            return errors.iter().map(|e| e.format(&registry, None)).collect();
        }
    };
    match twinkle::types::TypeChecker::check_module(
        &ast,
        resolved.type_env.clone(),
        resolved.value_env,
        builtin_aliases(),
    ) {
        Ok(_) => vec![],
        Err(errors) => errors
            .iter()
            .map(|e| e.format(&registry, Some(&resolved.type_env)))
            .collect(),
    }
}

#[test]
fn test_error_note_regular_call() {
    // Non-generic call: wrong arg type should include argument position and function name
    let src = "fn add(x: Int, y: Int) Int { x + y }\nadd(1, \"hello\")";
    let errors = check_errors(src);
    assert!(!errors.is_empty(), "expected a type error");
    let joined = errors.join("\n");
    assert!(
        joined.contains("argument 2"),
        "expected 'argument 2' in error:\n{}",
        joined
    );
    assert!(
        joined.contains("add"),
        "expected function name 'add' in error:\n{}",
        joined
    );
}

#[test]
fn test_error_note_generic_call() {
    // Generic call: type variable conflicts across arguments
    let src = "fn first<A>(a: A, b: A) A { a }\nfirst(1, \"hello\")";
    let errors = check_errors(src);
    assert!(!errors.is_empty(), "expected a type error");
    let joined = errors.join("\n");
    assert!(
        joined.contains("argument 2"),
        "expected 'argument 2' in error:\n{}",
        joined
    );
    assert!(
        joined.contains("first"),
        "expected function name 'first' in error:\n{}",
        joined
    );
}

#[test]
fn test_failed_let_initializer_does_not_emit_undefined_variable_cascade() {
    let src = r#"
fn main() {
    s: Int = "oops"
    println("${s}")
}
main()
"#;
    let errors = check_errors(src);
    assert!(!errors.is_empty(), "expected a type error");
    let joined = errors.join("\n");
    assert!(
        joined.contains("Type mismatch"),
        "expected primary type mismatch error:\n{}",
        joined
    );
    assert!(
        !joined.contains("Undefined variable: s"),
        "unexpected cascade error for 's':\n{}",
        joined
    );
}

#[test]
fn test_failed_top_level_let_initializer_does_not_emit_undefined_variable_cascade() {
    let src = r#"
t: Int = "oops"
println("${t}")
"#;
    let errors = check_errors(src);
    assert!(!errors.is_empty(), "expected a type error");
    let joined = errors.join("\n");
    assert!(
        joined.contains("Type mismatch"),
        "expected primary type mismatch error:\n{}",
        joined
    );
    assert!(
        !joined.contains("Undefined variable: t"),
        "unexpected cascade error for 't':\n{}",
        joined
    );
}

#[test]
fn test_byte_literal_out_of_range_reports_note() {
    let src = "b: Byte = 256";
    let errors = check_errors(src);
    assert!(!errors.is_empty(), "expected a type error");
    let joined = errors.join("\n");
    assert!(
        joined.contains("out of range for Byte (0..255)"),
        "expected byte range note in error:\n{}",
        joined
    );
}

#[test]
fn test_missing_method_signature_reports_type_error_not_panic() {
    let src = r#"
fn main() Int {
    xs := [1]
    f := xs.append
    f(2).len()
}
main()
"#;

    let (ast, _registry) = twinkle::syntax::parse_source(src, "test.tw").expect("parse failed");
    let resolved = twinkle::types::Resolver::resolve(&ast, TypeEnv::new(), ValueEnv::new())
        .expect("resolve failed");

    let mut broken_value_env = resolved.value_env;
    broken_value_env.remove_function("Vector.append");

    let result = twinkle::types::TypeChecker::check_module(
        &ast,
        resolved.type_env,
        broken_value_env,
        builtin_aliases(),
    );

    let errors = result.expect_err("expected a type error, not success");
    assert!(
        errors.iter().any(|err| {
            matches!(
                err,
                TypeError::UndefinedVariable { name, .. } if name == "Vector.append"
            )
        }),
        "expected UndefinedVariable for Vector.append, got: {:?}",
        errors
    );
}

#[test]
fn test_eq_ne_variant_propagation_no_duplicate_errors() {
    // `kind == .Use` should type-check cleanly when kind has a known sum type.
    let src = r#"
type TokenKind = { Use, Fn, Ident }
fn check(kind: TokenKind) Bool { kind == .Use }
"#;
    let errors = check_errors(src);
    assert!(
        errors.is_empty(),
        "expected no errors for `kind == .Use`, got:\n{}",
        errors.join("\n")
    );
}

#[test]
fn test_eq_both_shorthand_variants_still_fails() {
    // Both sides context-free should still produce an error, not silently pass.
    let src = r#"
type TokenKind = { Use, Fn, Ident }
fn check() Bool { .Use == .Fn }
"#;
    let errors = check_errors(src);
    assert!(
        !errors.is_empty(),
        "expected errors for `.Use == .Fn` without context"
    );
    // Should get exactly the right errors, not duplicated cascades
    assert!(
        errors.len() <= 2,
        "expected at most 2 errors (one per side), got {}:\n{}",
        errors.len(),
        errors.join("\n")
    );
}

#[test]
fn test_eq_wrong_variant_payload_fails() {
    let src = r#"
fn check(x: Int?) Bool { x == .Some("hello") }
"#;
    let errors = check_errors(src);
    assert!(
        !errors.is_empty(),
        "expected type error for wrong payload type in .Some(\"hello\")"
    );
}

#[test]
fn test_qualified_builtin_variant_constructors_typecheck() {
    let src = r#"
fn some_value() Int? { Option.Some(1) }
fn none_value() Int? { Option.None }
fn ok_value() Result<Int, String> { Result.Ok(1) }
fn err_value() Result<Int, String> { Result.Err("nope") }
"#;
    let errors = check_errors(src);
    assert!(
        errors.is_empty(),
        "expected qualified builtin variants to typecheck, got:\n{}",
        errors.join("\n")
    );
}

#[test]
fn test_qualified_builtin_variants_synthesize_branch_type() {
    let src = r#"
fn choose(flag: Bool) Int? {
    x := if flag { Option.Some(1) } else { Option.None }
    x
}
"#;
    let errors = check_errors(src);
    assert!(
        errors.is_empty(),
        "expected qualified builtin variants to synthesize branch type, got:\n{}",
        errors.join("\n")
    );
}

// Regression coverage for the Case-dispatch path (check_expr's inline
// ExprKind::Case handler vs. synth_case), not just PatternChecker directly.
// A tuple scrutinee must be accepted through BOTH gates — see tuple-
// destructuring Task 5 review, which found synth_case's gate (reached by
// non-tail-position `case`s and case statements inside unannotated
// functions) still rejecting tuples after only the tail-position gate
// (check_expr) had been patched.

#[test]
fn test_tail_position_tuple_case_typechecks() {
    // Tail position: check_expr's ExprKind::Case handler.
    let src = r#"
fn f() Int {
    case (1, 2) {
        (a, b) => a + b
    }
}
"#;
    let errors = check_errors(src);
    assert!(
        errors.is_empty(),
        "expected tail-position tuple case to typecheck, got:\n{}",
        errors.join("\n")
    );
}

#[test]
fn test_non_tail_position_tuple_case_typechecks() {
    // Non-tail position: check_block's `let _ = self.synth_expr(e)` routes
    // through synth_case, not check_expr — a separate scrutinee-kind gate.
    let src = r#"
fn f() Int {
    case (1, 2) {
        (a, b) => a + b
    }
    0
}
"#;
    let errors = check_errors(src);
    assert!(
        errors.is_empty(),
        "expected non-tail-position tuple case to typecheck, got:\n{}",
        errors.join("\n")
    );
}

#[test]
fn test_record_scrutinee_still_rejected() {
    // A non-tuple, non-sum record scrutinee must still be rejected — the
    // TupleN allowance in the Case gates must not broaden to all records.
    let src = r#"
type Point = .{ x: Int, y: Int }

fn f() Int {
    p := Point.{ x: 1, y: 2 }
    case p {
        _ => 0
    }
}
"#;
    let errors = check_errors(src);
    assert!(
        !errors.is_empty(),
        "expected a record scrutinee to be rejected as not a sum type"
    );
    assert!(
        errors.iter().any(|e| e.contains("sum type")),
        "expected a 'sum type' error, got:\n{}",
        errors.join("\n")
    );
}

const NESTED: &str =
    "type Shape = { Circle(Float), Unit }\ntype Tree = { Leaf, Node(Tree, Bool) }\n";

#[test]
fn test_nested_patterns_that_leave_something_out() {
    for (ty, arms, missing) in [
        (
            "Option<Shape>",
            ".None => 1, .Some(.Unit) => 2",
            ".Some(.Circle(_))",
        ),
        (
            "Option<Bool>",
            ".None => 1, .Some(true) => 2",
            ".Some(false)",
        ),
        ("Option<Int>", ".None => 1, .Some(3) => 2", ".Some(_)"),
        (
            "(Bool, Shape)",
            "(true, _) => 1, (_, .Unit) => 2",
            "(false, .Circle(_))",
        ),
        (
            "Tree",
            ".Leaf => 1, .Node(.Leaf, _) => 2, .Node(_, true) => 3",
            ".Node(.Node(_, _), false)",
        ),
        ("Int", "1 => 1", "_"),
    ] {
        let src = format!("{NESTED}fn f(x: {ty}) Int {{ case x {{ {arms} }} }}");
        let joined = check_errors(&src).join("\n");
        assert!(joined.contains(missing), "{arms}: {joined}");
    }
}

#[test]
fn test_nested_patterns_that_are_complete() {
    for (ty, arms) in [
        (
            "Option<Shape>",
            ".None => 1, .Some(.Unit) => 2, .Some(.Circle(_)) => 3",
        ),
        (
            "(Bool, Bool)",
            "(true, _) => 1, (_, false) => 2, (_, true) => 3",
        ),
        ("(Bool, Int)", "(true, n) => n, (false, n) => n"),
        (
            "Tree",
            ".Leaf => 1, .Node(_, true) => 2, .Node(_, false) => 3",
        ),
    ] {
        let src = format!("{NESTED}fn f(x: {ty}) Int {{ case x {{ {arms} }} }}");
        assert_eq!(check_errors(&src), Vec::<String>::new(), "{arms}");
    }
}

/// `.Ok` stands for `.Ok({})`, so its payload has to be `Void`, whether that is known by then or not.
#[test]
fn a_payload_that_is_not_void_cannot_be_left_out() {
    for src in [
        "x: Option<Void> = .Some",
        "x: Option<Void> = .Some()",
        "fn f(r: Result<Void, Int>) Int { case r { .Ok => 1, .Err(n) => n } }",
        "fn f(r: Option<Option<Void>>) Int { case r { .Some(.Some) => 1, .Some(.None) => 2, .None => 3 } }",
        "fn same<T>(a: T, b: T) T { a }\nx: Option<Void> = same(.Some, .None)",
        "fn f() Result<Void, String> { Result.Ok }",
        "fn f() Result<Void, String> { Result.Ok() }",
        "x := Option.Some\ny: Option<Void> = x",
    ] {
        assert_eq!(check_errors(src), Vec::<String>::new(), "{src}");
    }

    for (src, missing) in [
        (
            "x: Option<Int> = .Some",
            "`.Some` needs a value of type `Int`",
        ),
        (
            "fn f<T>() Result<T, String> { .Ok }",
            "`.Ok` needs a value of type `T`",
        ),
        (
            "fn f(x: Option<Int>) Int { case x { .Some => 1, .None => 2 } }",
            "`.Some` needs a value of type `Int`",
        ),
        (
            "fn f(x: Option<Void>) Int { case x { .Some => 1 } }",
            "Missing patterns: .None",
        ),
        (
            "fn f(x: Option<Option<Void>>) Int { case x { .Some(.Some) => 1, .None => 2 } }",
            "Missing patterns: .Some(.None)",
        ),
        (
            "type P = { Both(Void, Void) }\nx: P = .Both",
            "Expected 2 argument(s), found 0",
        ),
        (
            "type P = { Both(Void, Void) }\nx := P.Both",
            "Expected 2 argument(s), found 0",
        ),
        (
            "x: Option<Int> = Option.Some",
            "`.Some` needs a value of type `Int`",
        ),
        (
            "f: fn(Int) Option<Int> = Option.Some",
            "`Option.Some` is not a function: write `fn(x) { Option.Some(x) }`",
        ),
        ("x := Option.Some\nx = Option.Some(1)", "Expected: Void"),
    ] {
        let errors = check_errors(src).join("\n");
        assert!(errors.contains(missing), "{src}\n{errors}");
    }
}

// ── Value discarding (docs/spec.md, §7.10) ───────────────────────────────────

#[test]
fn test_values_are_dropped_where_void_is_written() {
    for src in [
        "fn f() Void { 5 }",
        "type Nothing = Void\nfn f() Nothing { 5 }\ng := fn() Nothing { 5 }",
        "f: fn() Void = fn() { 5 }",
        "f := fn() Void { 5 }\nf = fn() { \"a\" }",
        "fn call(f: fn(Int) Void) Void { f(1) }\ncall(fn(n) { n })",
        "type R = .{ f: fn() Void }\nr := R.{ f: fn() { 5 } }\nr.f = fn() { \"a\" }",
        "f: Option<fn() Void> = .Some(fn() { 5 })",
        "if true { 5 } else { \"a\" }",
        "case 1 { 1 => 5, _ => { \"a\" } }",
        "cond { true => 5, false => \"a\" }",
        "fn f(b: Bool) Void { if b { if !b { 5 } else { \"a\" } } else { 1.5 } }",
        "for i in 0..2 { if i == 0 { 5 } else { \"a\" } }",
        "defer if true { 5 } else { \"a\" }",
    ] {
        assert_eq!(check_errors(src), Vec::<String>::new(), "{src}");
    }
}

#[test]
fn test_values_are_not_dropped_elsewhere() {
    for src in [
        "x: Void = 5",
        "fn f() Void { return 5 }",
        "fn f(x: Void) Void {}\nf(5)",
        "type R = .{ v: Void }\nr := R.{ v: 5 }",
        "fn f() Result<Void, String> { .Ok(5) }",
        "fn call(f: fn(Int) Void) Void { f(1) }\nfn same(n: Int) Int { n }\ncall(same)",
        "f: fn() Void = fn() Int { 5 }",
        "fn f(b: Bool) { if b { 1 } else { \"a\" } }",
        "x := if true { 1 } else { \"a\" }",
        // `Void` is not written, but found for a type parameter, before or after the closure.
        "fn both<T>(a: T, b: fn() T) Void {}\nboth({}, fn() { 5 })",
        "fn both<T>(a: fn() T, b: T) Void {}\nboth(fn() { 5 }, {})",
    ] {
        let joined = check_errors(src).join("\n");
        assert!(joined.contains("Type mismatch"), "{src}: {joined}");
    }
}

/// Only the compiler written in Twinkle can end a program at a `try`.
#[test]
fn test_try_and_return_outside_functions() {
    let get = "fn get() Int!String { .Ok(1) }\n";
    for (source, feature) in [
        ("x := try get()", "try outside function"),
        (
            "if true { println(\"${try get()}\") }",
            "try outside function",
        ),
        ("return", "return outside function"),
        ("for x in [1] { return }", "return outside function"),
    ] {
        let errors = check_errors(&format!("{get}{source}\n"));
        assert_eq!(errors.len(), 1, "{source}: {errors:?}");
        assert!(errors[0].contains(feature), "{source}: {errors:?}");
    }
    for source in [
        "f := fn() Int!String { .Ok(try get()) }",
        "f := fn(n: Int) { if n > 1 { return } }",
        "f := fn(x: Int) { y := try get() r: Int!String = .Ok(x + y) r }",
    ] {
        let errors = check_errors(&format!("{get}{source}\n"));
        assert!(errors.is_empty(), "{source}: {errors:?}");
    }
}

#[test]
fn earlier_branches_say_what_a_shorthand_is() {
    let src = r#"
type Form = { Zero(Int), Same(Int, Int) }

fn by_cond(a: Int) Form {
  form := cond {
    a < 0 => Form.Same(a, a),
    a == 0 => .Zero(a),
    _ => .Same(a, 1),
  }
  form
}

fn half_known(a: Int) Int? {
  found := if a == 0 { Option.None } else { .Some(a) }
  found
}

fn by_the_second(a: Int, b: Int?) Int {
  found := if a == 0 { .None } else { b }
  case found { .Some(n) => n, .None => 0 }
}

fn in_a_tuple(a: Int?) (Int, Form) {
  (n, form) := case a {
    .None => (0, Form.Zero(0)),
    .Some(b) => case b {
      1 => (1, .Zero(b)),
      _ => (2, .Same(b, b)),
    },
  }
  (n, form)
}
"#;
    assert!(check_errors(src).is_empty(), "{:?}", check_errors(src));
}

#[test]
fn a_shorthand_that_does_not_fit_earlier_branches_is_an_error() {
    for src in [
        "x := 1\ny := cond { x < 0 => Option.Some(1), _ => .Some(\"a\") }",
        "x := 1\ny := if x < 0 { Option.Some(1) } else { .Ok(1) }",
        "x := 1\ny := cond { x < 0 => .Some(1), _ => .None }",
    ] {
        assert!(!check_errors(src).is_empty(), "{src}");
    }
}

/// stage0 only compiles what the compiler of the language accepts, so a name that it would ignore
/// gives a wrong program without a word.
#[test]
fn test_names_of_arguments_and_defaults_that_fit_nothing() {
    let two = "fn f(a: Int, b: Int) Int { a }\n";
    for (source, expected) in [
        (
            format!("{two}f(c: 1, b: 2)"),
            "no parameter is left with the name `c`",
        ),
        (format!("{two}f(a: 1, 2)"), "it follows one with a name"),
        (
            format!("{two}f(a: 1, a: 2)"),
            "no parameter is left with the name `a`",
        ),
        (
            format!("{two}f(1, a: 2)"),
            "no parameter is left with the name `a`",
        ),
        (format!("{two}f(a: 1)"), "Expected 2"),
        (
            "g := fn(a: Int) { a }\ng(a: 2)".into(),
            "only a declared function",
        ),
        ("Option.Some(a: 1)".into(), "only a declared function"),
        (
            "type A = .{ x: Int, y: Int = 1 }\nz := A.{ y: 2 }".into(),
            "'x'",
        ),
        (
            "type A<T> = .{ x: Int, y: T }\nz := A.{ y: 2 }".into(),
            "'x'",
        ),
        ("type A = .{ x: Int = \"a\" }".into(), "Type mismatch"),
    ] {
        let errors = check_errors(&source);
        assert!(
            errors.len() == 1 && errors[0].contains(expected),
            "{source}\n{errors:?}"
        );
    }
}
