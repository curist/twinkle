use crate::runtime::types::*;
use crate::wasm::ir::*;

/// Build the `rt.core` module: equality, trap, and host I/O bindings.
pub fn make() -> ModuleIR {
    let mut m = ModuleIR::new("rt.core");

    m.imports.push(ImportDef {
        module: "twinkle_runtime".into(),
        name: "print".into(),
        as_sym: "host_print".into(),
        params: vec![ref_string_null()],
        results: vec![],
    });
    m.imports.push(ImportDef {
        module: "twinkle_runtime".into(),
        name: "println".into(),
        as_sym: "host_println".into(),
        params: vec![ref_string_null()],
        results: vec![],
    });
    m.imports.push(ImportDef {
        module: "twinkle_runtime".into(),
        name: "error".into(),
        as_sym: "host_error".into(),
        params: vec![ref_string_null()],
        results: vec![],
    });
    m.imports.push(ImportDef {
        module: "twinkle_runtime".into(),
        name: "eprint".into(),
        as_sym: "host_eprint".into(),
        params: vec![ref_string_null()],
        results: vec![],
    });
    m.imports.push(ImportDef {
        module: "twinkle_runtime".into(),
        name: "eprintln".into(),
        as_sym: "host_eprintln".into(),
        params: vec![ref_string_null()],
        results: vec![],
    });
    // Never called. It tells the JS runtime in which form this module exchanges values with it;
    // see `host_ABI` in boot/compiler/codegen/codegen.tw.
    m.imports.push(ImportDef {
        module: "twinkle_runtime".into(),
        name: "abi_2".into(),
        as_sym: "host_abi_2".into(),
        params: vec![],
        results: vec![],
    });
    m.imports.push(ImportDef {
        module: "rt.str".into(),
        name: "eq".into(),
        as_sym: "rt_str__eq".into(),
        params: vec![ref_string(), ref_string()],
        results: vec![ValType::I32],
    });

    m.funcs.push(print_fn());
    m.funcs.push(println_fn());
    m.funcs.push(eprint_fn());
    m.funcs.push(eprintln_fn());
    m.funcs.push(trap_fn());
    m.funcs.push(f64_rem_fn());
    m.funcs.push(eq_fn());

    for f in &m.funcs {
        m.exports.push(ExportDef {
            wasm_name: f.name.clone(),
            func_sym: f.name.clone(),
        });
    }

    m
}

fn print_fn() -> FuncDef {
    FuncDef {
        name: "print".into(),
        params: vec![ref_string_null()],
        results: vec![],
        locals: vec![],
        body: vec![Instr::LocalGet(0), Instr::Call("host_print".into())],
    }
}

fn println_fn() -> FuncDef {
    FuncDef {
        name: "println".into(),
        params: vec![ref_string_null()],
        results: vec![],
        locals: vec![],
        body: vec![Instr::LocalGet(0), Instr::Call("host_println".into())],
    }
}

fn eprint_fn() -> FuncDef {
    FuncDef {
        name: "eprint".into(),
        params: vec![ref_string_null()],
        results: vec![],
        locals: vec![],
        body: vec![Instr::LocalGet(0), Instr::Call("host_eprint".into())],
    }
}

fn eprintln_fn() -> FuncDef {
    FuncDef {
        name: "eprintln".into(),
        params: vec![ref_string_null()],
        results: vec![],
        locals: vec![],
        body: vec![Instr::LocalGet(0), Instr::Call("host_eprintln".into())],
    }
}

fn trap_fn() -> FuncDef {
    FuncDef {
        name: "trap".into(),
        params: vec![ref_string_null()],
        results: vec![],
        locals: vec![],
        body: vec![
            Instr::LocalGet(0),
            Instr::Call("host_error".into()),
            Instr::Unreachable,
        ],
    }
}

/// f64_rem(x: f64, y: f64) -> f64
///
/// The exact remainder of the truncated quotient, with the sign of `x`, like C's `fmod`. With
/// a = |x| and b = |y|, it subtracts b * 2^k from `a` for each k that fits, from the largest
/// one down. Then a < 2 * (b * 2^k) at each step, so no subtraction rounds.
fn f64_rem_fn() -> FuncDef {
    let (x, y, a, b, t) = (0, 1, 2, 3, 4);
    // |v|, also for `-0.0`: 0.0 - v where v <= 0.0
    let abs = |v: u32| {
        [
            Instr::F64Const(0.0),
            Instr::LocalGet(v),
            Instr::F64Sub,
            Instr::LocalGet(v),
            Instr::LocalGet(v),
            Instr::F64Const(0.0),
            Instr::F64Le,
            Instr::Select,
        ]
    };
    let mut body = Vec::new();
    body.extend(abs(x));
    body.push(Instr::LocalSet(a));
    body.extend(abs(y));
    body.push(Instr::LocalTee(b));
    body.push(Instr::LocalSet(t));
    // NaN unless `x` is finite and `y` is not zero.
    body.extend([
        Instr::LocalGet(a),
        Instr::LocalGet(a),
        Instr::F64Sub,
        Instr::F64Const(0.0),
        Instr::F64Eq,
        Instr::LocalGet(b),
        Instr::F64Const(0.0),
        Instr::F64Gt,
        Instr::I32And,
        Instr::I32Eqz,
        Instr::If {
            result: None,
            then_body: vec![
                Instr::LocalGet(x),
                Instr::LocalGet(y),
                Instr::F64Mul,
                Instr::LocalTee(t),
                Instr::LocalGet(t),
                Instr::F64Div,
                Instr::Return,
            ],
            else_body: vec![],
        },
        Instr::Block {
            label: "largest".into(),
            result: None,
            body: vec![Instr::Loop {
                label: "double".into(),
                result: None,
                body: vec![
                    Instr::LocalGet(t),
                    Instr::LocalGet(a),
                    Instr::F64Const(0.5),
                    Instr::F64Mul,
                    Instr::F64Le,
                    Instr::I32Eqz,
                    Instr::BrIf("largest".into()),
                    Instr::LocalGet(t),
                    Instr::LocalGet(t),
                    Instr::F64Add,
                    Instr::LocalSet(t),
                    Instr::Br("double".into()),
                ],
            }],
        },
        Instr::Block {
            label: "done".into(),
            result: None,
            body: vec![Instr::Loop {
                label: "subtract".into(),
                result: None,
                body: vec![
                    Instr::LocalGet(a),
                    Instr::LocalGet(t),
                    Instr::F64Ge,
                    Instr::If {
                        result: None,
                        then_body: vec![
                            Instr::LocalGet(a),
                            Instr::LocalGet(t),
                            Instr::F64Sub,
                            Instr::LocalSet(a),
                        ],
                        else_body: vec![],
                    },
                    Instr::LocalGet(t),
                    Instr::LocalGet(b),
                    Instr::F64Gt,
                    Instr::I32Eqz,
                    Instr::BrIf("done".into()),
                    Instr::LocalGet(t),
                    Instr::F64Const(0.5),
                    Instr::F64Mul,
                    Instr::LocalSet(t),
                    Instr::Br("subtract".into()),
                ],
            }],
        },
        Instr::LocalGet(a),
        Instr::F64Neg,
        Instr::LocalGet(a),
        // The sign bit, which `-0.0` has too.
        Instr::LocalGet(x),
        Instr::I64ReinterpretF64,
        Instr::I64Const(0),
        Instr::I64LtS,
        Instr::Select,
    ]);
    FuncDef {
        name: "f64_rem".into(),
        params: vec![ValType::F64, ValType::F64],
        results: vec![ValType::F64],
        locals: vec![ValType::F64, ValType::F64, ValType::F64],
        body,
    }
}

fn eq_fn() -> FuncDef {
    FuncDef {
        name: "eq".into(),
        params: vec![ValType::Anyref, ValType::Anyref],
        results: vec![ValType::I32],
        locals: vec![],
        body: vec![
            Instr::LocalGet(0),
            Instr::RefCast {
                nullable: true,
                heap: HeapType::Eq,
            },
            Instr::LocalGet(1),
            Instr::RefCast {
                nullable: true,
                heap: HeapType::Eq,
            },
            Instr::RefEq,
            Instr::If {
                result: None,
                then_body: vec![Instr::I32Const(1), Instr::Return],
                else_body: vec![],
            },
            Instr::LocalGet(0),
            Instr::RefTest {
                nullable: false,
                heap: HeapType::I31,
            },
            Instr::LocalGet(1),
            Instr::RefTest {
                nullable: false,
                heap: HeapType::I31,
            },
            Instr::I32And,
            Instr::If {
                result: None,
                then_body: vec![
                    Instr::LocalGet(0),
                    Instr::RefCast {
                        nullable: false,
                        heap: HeapType::I31,
                    },
                    Instr::I31GetU,
                    Instr::LocalGet(1),
                    Instr::RefCast {
                        nullable: false,
                        heap: HeapType::I31,
                    },
                    Instr::I31GetU,
                    Instr::I32Eq,
                    Instr::Return,
                ],
                else_body: vec![],
            },
            Instr::LocalGet(0),
            Instr::RefTest {
                nullable: false,
                heap: HeapType::Named(T_BOXED_INT.into()),
            },
            Instr::LocalGet(1),
            Instr::RefTest {
                nullable: false,
                heap: HeapType::Named(T_BOXED_INT.into()),
            },
            Instr::I32And,
            Instr::If {
                result: None,
                then_body: vec![
                    Instr::LocalGet(0),
                    Instr::RefCast {
                        nullable: false,
                        heap: HeapType::Named(T_BOXED_INT.into()),
                    },
                    Instr::StructGet(T_BOXED_INT.into(), 0),
                    Instr::LocalGet(1),
                    Instr::RefCast {
                        nullable: false,
                        heap: HeapType::Named(T_BOXED_INT.into()),
                    },
                    Instr::StructGet(T_BOXED_INT.into(), 0),
                    Instr::I64Eq,
                    Instr::Return,
                ],
                else_body: vec![],
            },
            Instr::LocalGet(0),
            Instr::RefTest {
                nullable: false,
                heap: HeapType::Named(T_BOXED_FLOAT.into()),
            },
            Instr::LocalGet(1),
            Instr::RefTest {
                nullable: false,
                heap: HeapType::Named(T_BOXED_FLOAT.into()),
            },
            Instr::I32And,
            Instr::If {
                result: None,
                then_body: vec![
                    Instr::LocalGet(0),
                    Instr::RefCast {
                        nullable: false,
                        heap: HeapType::Named(T_BOXED_FLOAT.into()),
                    },
                    Instr::StructGet(T_BOXED_FLOAT.into(), 0),
                    Instr::LocalGet(1),
                    Instr::RefCast {
                        nullable: false,
                        heap: HeapType::Named(T_BOXED_FLOAT.into()),
                    },
                    Instr::StructGet(T_BOXED_FLOAT.into(), 0),
                    Instr::F64Eq,
                    Instr::Return,
                ],
                else_body: vec![],
            },
            Instr::LocalGet(0),
            Instr::RefTest {
                nullable: false,
                heap: HeapType::Named(T_STRING.into()),
            },
            Instr::LocalGet(1),
            Instr::RefTest {
                nullable: false,
                heap: HeapType::Named(T_STRING.into()),
            },
            Instr::I32And,
            Instr::If {
                result: None,
                then_body: vec![
                    Instr::LocalGet(0),
                    Instr::RefCast {
                        nullable: false,
                        heap: HeapType::Named(T_STRING.into()),
                    },
                    Instr::LocalGet(1),
                    Instr::RefCast {
                        nullable: false,
                        heap: HeapType::Named(T_STRING.into()),
                    },
                    Instr::Call("rt_str__eq".into()),
                    Instr::Return,
                ],
                else_body: vec![],
            },
            Instr::LocalGet(0),
            Instr::RefCast {
                nullable: true,
                heap: HeapType::Eq,
            },
            Instr::LocalGet(1),
            Instr::RefCast {
                nullable: true,
                heap: HeapType::Eq,
            },
            Instr::RefEq,
        ],
    }
}
