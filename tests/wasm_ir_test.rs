use twinkle::wasm::emit::emit_wat;
use twinkle::wasm::ir::*;
use twinkle::wasm::linker::{LinkError, LinkedModuleIR, link};

// ── helpers ────────────────────────────────────────────────────────────────

fn link_one(module: ModuleIR) -> LinkedModuleIR {
    link(vec![module], None).expect("link failed")
}

// ── test 1: simple struct type + constructor function ──────────────────────

#[test]
fn test_emit_simple_struct() {
    let mut m = ModuleIR::new("user");

    // type Point = .{ x: i64, y: i64 }
    m.types.push(TypeDef::Struct {
        name: "Point".into(),
        supertype: None,
        non_final: false,
        fields: vec![
            FieldDef::named("x", ValType::I64),
            FieldDef::named("y", ValType::I64),
        ],
    });

    // fn make_point(x: i64, y: i64) -> (ref $Point)
    m.funcs.push(FuncDef {
        name: "make_point".into(),
        params: vec![ValType::I64, ValType::I64],
        results: vec![ValType::Ref {
            nullable: false,
            heap: HeapType::Named("Point".into()),
        }],
        locals: vec![],
        body: vec![
            Instr::LocalGet(0),
            Instr::LocalGet(1),
            Instr::StructNew("Point".into()),
        ],
    });

    let linked = link_one(m);
    let wat = emit_wat(&linked);
    insta::assert_snapshot!(wat);
}

// ── test 2: import + call ──────────────────────────────────────────────────

#[test]
fn test_emit_import_call() {
    let mut m = ModuleIR::new("user");

    // import twinkle_runtime.println(i64) -> void
    m.imports.push(ImportDef {
        module: "twinkle_runtime".into(),
        name: "println".into(),
        as_sym: "host_println".into(),
        params: vec![ValType::I64],
        results: vec![],
    });

    // fn greet(n: i64) { host_println(n) }
    m.funcs.push(FuncDef {
        name: "greet".into(),
        params: vec![ValType::I64],
        results: vec![],
        locals: vec![],
        body: vec![Instr::LocalGet(0), Instr::Call("host_println".into())],
    });

    let linked = link_one(m);
    let wat = emit_wat(&linked);
    insta::assert_snapshot!(wat);
}

// ── test 3: cross-module linking resolves import to direct call ────────────

#[test]
fn test_link_two_modules() {
    // Module A: exports "add"
    let mut mod_a = ModuleIR::new("math");
    mod_a.funcs.push(FuncDef {
        name: "add".into(),
        params: vec![ValType::I64, ValType::I64],
        results: vec![ValType::I64],
        locals: vec![],
        body: vec![Instr::LocalGet(0), Instr::LocalGet(1), Instr::I64Add],
    });
    mod_a.exports.push(ExportDef {
        wasm_name: "add".into(),
        func_sym: "add".into(),
    });

    // Module B: imports math.add and wraps it
    let mut mod_b = ModuleIR::new("user");
    mod_b.imports.push(ImportDef {
        module: "math".into(),
        name: "add".into(),
        as_sym: "math_add".into(),
        params: vec![ValType::I64, ValType::I64],
        results: vec![ValType::I64],
    });
    mod_b.funcs.push(FuncDef {
        name: "double_add".into(),
        params: vec![ValType::I64, ValType::I64],
        results: vec![ValType::I64],
        locals: vec![],
        body: vec![
            Instr::LocalGet(0),
            Instr::LocalGet(1),
            Instr::Call("math_add".into()),
        ],
    });

    let linked = link(vec![mod_a, mod_b], None).expect("link failed");
    let wat = emit_wat(&linked);

    // After linking, the import should be gone and the call resolved
    assert!(
        !wat.contains("(import \"math\""),
        "inter-module import should be resolved"
    );
    insta::assert_snapshot!(wat);
}

// ── test 4: synthesize __linked_init from multiple start functions ─────────

#[test]
fn test_link_synthesizes_init() {
    let mut mod_a = ModuleIR::new("rt");
    mod_a.funcs.push(FuncDef {
        name: "rt_init".into(),
        params: vec![],
        results: vec![],
        locals: vec![],
        body: vec![Instr::Nop],
    });
    mod_a.start = Some("rt_init".into());

    let mut mod_b = ModuleIR::new("user");
    mod_b.funcs.push(FuncDef {
        name: "user_init".into(),
        params: vec![],
        results: vec![],
        locals: vec![],
        body: vec![Instr::Nop],
    });
    mod_b.start = Some("user_init".into());

    let linked = link(vec![mod_a, mod_b], None).expect("link failed");

    // __linked_init must exist and call both start funcs in order
    let init = linked
        .funcs
        .iter()
        .find(|f| f.name == "__linked_init")
        .expect("__linked_init not found");

    assert_eq!(init.body.len(), 2);
    assert_eq!(init.body[0], Instr::Call("rt__rt_init".into()));
    assert_eq!(init.body[1], Instr::Call("user__user_init".into()));
    assert_eq!(linked.start, None);
    assert!(
        linked
            .exports
            .iter()
            .any(|e| e.wasm_name == "__twinkle_start" && e.func_sym == "__linked_init"),
        "expected __twinkle_start export for __linked_init"
    );

    let wat = emit_wat(&linked);
    insta::assert_snapshot!(wat);
}

// ── test 5: missing export produces LinkError ──────────────────────────────

#[test]
fn test_link_missing_export_error() {
    let mut mod_b = ModuleIR::new("user");
    mod_b.imports.push(ImportDef {
        module: "rt.arr".into(),
        name: "array_new".into(),
        as_sym: "arr_new".into(),
        params: vec![ValType::I64],
        results: vec![ValType::Anyref],
    });
    mod_b.funcs.push(FuncDef {
        name: "main".into(),
        params: vec![],
        results: vec![],
        locals: vec![],
        body: vec![
            Instr::I64Const(10),
            Instr::Call("arr_new".into()),
            Instr::Drop,
        ],
    });

    let result = link(vec![mod_b], None);
    assert!(result.is_err());

    let errs = result.unwrap_err();
    assert_eq!(errs.len(), 1);
    assert!(matches!(
        &errs[0],
        LinkError::MissingExport { module, name }
            if module == "rt.arr" && name == "array_new"
    ));
}

/// The prelude declares functions of the runtime with `extern`. If the runtime is linked, they are
/// no imports, unlike those of a module that only the host has.
#[test]
fn test_extern_of_a_linked_module_is_resolved() {
    let import = |module: &str| ImportDef {
        module: module.into(),
        name: "f".into(),
        as_sym: format!("{module}_f"),
        params: vec![],
        results: vec![],
    };
    let func = |name: &str, body: Vec<Instr>| FuncDef {
        name: name.into(),
        params: vec![],
        results: vec![],
        locals: vec![],
        body,
    };
    let mut runtime = ModuleIR::new("twinkle_text");
    runtime.funcs.push(func("f", vec![]));
    runtime.exports.push(ExportDef {
        wasm_name: "f".into(),
        func_sym: "f".into(),
    });
    let mut user = ModuleIR::new("user");
    user.imports.push(import("twinkle_text"));
    user.imports.push(import("console"));
    user.funcs.push(func(
        "main",
        vec![
            Instr::Call("twinkle_text_f".into()),
            Instr::Call("console_f".into()),
        ],
    ));

    let externs = ["twinkle_text".to_string(), "console".to_string()].into();
    let linked =
        twinkle::wasm::linker::link_with_extern_modules(vec![runtime, user], None, &externs)
            .expect("link should succeed");
    let imported: Vec<&str> = linked.imports.iter().map(|i| i.module.as_str()).collect();
    assert_eq!(imported, ["console"]);
    let main = linked
        .funcs
        .iter()
        .find(|f| f.name.ends_with("main"))
        .unwrap();
    assert!(matches!(&main.body[0], Instr::Call(sym) if sym == "twinkle_text__f"));
}

#[test]
fn test_link_rewrites_if_block_loop_result_ref_types() {
    let mut m = ModuleIR::new("user");
    m.types.push(TypeDef::Struct {
        name: "Foo".into(),
        supertype: None,
        non_final: false,
        fields: vec![FieldDef::named("v", ValType::I64)],
    });

    let foo_ref = ValType::Ref {
        nullable: true,
        heap: HeapType::Named("Foo".into()),
    };

    m.funcs.push(FuncDef {
        name: "shape".into(),
        params: vec![],
        results: vec![],
        locals: vec![],
        body: vec![
            Instr::I32Const(1),
            Instr::If {
                result: Some(foo_ref.clone()),
                then_body: vec![Instr::I64Const(1), Instr::StructNew("Foo".into())],
                else_body: vec![Instr::I64Const(2), Instr::StructNew("Foo".into())],
            },
            Instr::Drop,
            Instr::Block {
                label: "b".into(),
                result: Some(foo_ref.clone()),
                body: vec![Instr::I64Const(3), Instr::StructNew("Foo".into())],
            },
            Instr::Drop,
            Instr::Loop {
                label: "l".into(),
                result: Some(foo_ref),
                body: vec![Instr::I64Const(4), Instr::StructNew("Foo".into())],
            },
            Instr::Drop,
        ],
    });

    let linked = link_one(m);
    let wat = emit_wat(&linked);
    assert!(
        wat.contains("result (ref null $user__Foo)"),
        "expected rewritten control-flow result refs in linked WAT:\n{wat}"
    );
    assert!(
        !wat.contains("result (ref null $Foo)"),
        "unqualified control-flow result ref should be rewritten:\n{wat}"
    );
}
