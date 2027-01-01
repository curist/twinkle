use crate::runtime::types::*;
use crate::wasm::ir::*;

/// Build the `twinkle_text` module, which `string.tw` and `vector.tw` in `boot/prelude` reach with `extern`. The same
/// functions as in `boot/compiler/codegen/runtime/text.tw`, in the simplest form.
pub fn make() -> ModuleIR {
    let mut m = ModuleIR::new("twinkle_text");

    m.imports.push(ImportDef {
        module: "rt.str".into(),
        name: "cmp".into(),
        as_sym: "rt_str__cmp".into(),
        params: vec![ref_string_null(), ref_string_null()],
        results: vec![ValType::I32],
    });

    m.funcs.push(find_fn());
    m.funcs.push(same_at_fn());
    m.funcs.push(order_fn());
    m.funcs.push(join_fn());

    for f in &m.funcs {
        m.exports.push(ExportDef {
            wasm_name: f.name.clone(),
            func_sym: f.name.clone(),
        });
    }

    m
}

/// Whether the position in local `at` is less than 0, or larger than the last one in string `s`
/// where string `part` fits.
fn outside(at: u32, s: u32, part: u32) -> Vec<Instr> {
    vec![
        Instr::LocalGet(at),
        Instr::I64Const(0),
        Instr::I64LtS,
        Instr::LocalGet(at),
        Instr::LocalGet(s),
        string_len(),
        Instr::LocalGet(part),
        string_len(),
        Instr::I32Sub,
        Instr::I64ExtendI32S,
        Instr::I64GtS,
        Instr::I32Or,
    ]
}

fn return_if(mut condition: Vec<Instr>, value: Instr) -> Vec<Instr> {
    condition.push(Instr::If {
        result: None,
        then_body: vec![value, Instr::Return],
        else_body: vec![],
    });
    condition
}

/// `find(s: String, part: String, from: i64) -> i64`  — the first position from `from` on where
/// `part` begins in `s`, or -1
fn find_fn() -> FuncDef {
    let mut next_place = return_if(outside(2, 0, 1), Instr::I64Const(-1));
    next_place.extend(return_if(
        vec![
            Instr::LocalGet(0),
            Instr::LocalGet(2),
            Instr::LocalGet(1),
            Instr::Call("same_at".into()),
        ],
        Instr::LocalGet(2),
    ));
    next_place.extend([
        Instr::LocalGet(2),
        Instr::I64Const(1),
        Instr::I64Add,
        Instr::LocalSet(2),
        Instr::Br("next_place".into()),
    ]);
    FuncDef {
        name: "find".into(),
        params: vec![ref_string_null(), ref_string_null(), ValType::I64],
        results: vec![ValType::I64],
        locals: vec![],
        body: vec![
            Instr::Loop {
                label: "next_place".into(),
                result: None,
                body: next_place,
            },
            Instr::Unreachable,
        ],
    }
}

/// `same_at(s: String, at: i64, part: String) -> i32`  — whether the bytes of `s` from `at` on
/// begin with `part`
fn same_at_fn() -> FuncDef {
    // Locals: p3=j
    let mut body = return_if(outside(1, 0, 2), Instr::I32Const(0));
    let mut next_byte = return_if(
        vec![
            Instr::LocalGet(3),
            Instr::LocalGet(2),
            string_len(),
            Instr::I32GeS,
        ],
        Instr::I32Const(1),
    );
    next_byte.extend(return_if(
        vec![
            Instr::LocalGet(0),
            string_bytes(),
            Instr::LocalGet(1),
            Instr::I32WrapI64,
            Instr::LocalGet(3),
            Instr::I32Add,
            Instr::ArrayGetU(T_BYTES.into()),
            Instr::LocalGet(2),
            string_bytes(),
            Instr::LocalGet(3),
            Instr::ArrayGetU(T_BYTES.into()),
            Instr::I32Ne,
        ],
        Instr::I32Const(0),
    ));
    next_byte.extend([
        Instr::LocalGet(3),
        Instr::I32Const(1),
        Instr::I32Add,
        Instr::LocalSet(3),
        Instr::Br("next_byte".into()),
    ]);
    body.extend([
        Instr::Loop {
            label: "next_byte".into(),
            result: None,
            body: next_byte,
        },
        Instr::Unreachable,
    ]);
    FuncDef {
        name: "same_at".into(),
        params: vec![ref_string_null(), ValType::I64, ref_string_null()],
        results: vec![ValType::I32],
        locals: vec![ValType::I32],
        body,
    }
}

/// `order(a: String, b: String) -> i64`  — -1, 0 or 1
fn order_fn() -> FuncDef {
    FuncDef {
        name: "order".into(),
        params: vec![ref_string_null(), ref_string_null()],
        results: vec![ValType::I64],
        locals: vec![],
        body: vec![
            Instr::LocalGet(0),
            Instr::LocalGet(1),
            Instr::Call("rt_str__cmp".into()),
            Instr::I64ExtendI32S,
        ],
    }
}

/// Runs `body` with the number of each string of the array p0 in p2. There is at least one.
fn each_string(mut body: Vec<Instr>) -> Vec<Instr> {
    body.extend([
        Instr::LocalGet(2),
        Instr::I32Const(1),
        Instr::I32Add,
        Instr::LocalTee(2),
        Instr::LocalGet(0),
        Instr::ArrayLen,
        Instr::I32LtU,
        Instr::BrIf("next_string".into()),
    ]);
    vec![
        Instr::I32Const(0),
        Instr::LocalSet(2),
        Instr::Loop {
            label: "next_string".into(),
            result: None,
            body,
        },
    ]
}

/// Copies the bytes of the string p5 to the place p4 of the array p3, and moves p4 behind them.
fn copy_p5() -> Vec<Instr> {
    vec![
        Instr::LocalGet(3),
        Instr::RefAsNonNull,
        Instr::LocalGet(4),
        Instr::LocalGet(5),
        string_bytes(),
        Instr::I32Const(0),
        Instr::LocalGet(5),
        string_len(),
        Instr::ArrayCopy(T_BYTES.into(), T_BYTES.into()),
        Instr::LocalGet(4),
        Instr::LocalGet(5),
        string_len(),
        Instr::I32Add,
        Instr::LocalSet(4),
    ]
}

/// `join(xs: array of strings, sep: String) -> String`  — `xs` has at least one
fn join_fn() -> FuncDef {
    // Locals: p2=i, p3=bytes, p4=length, and then the place to write to, p5=the string to copy
    let one = [
        Instr::LocalGet(0),
        Instr::LocalGet(2),
        Instr::ArrayGet(T_ARRAY.into()),
        Instr::RefCast {
            nullable: true,
            heap: HeapType::Named(T_STRING.into()),
        },
    ];
    let mut add_length = vec![Instr::LocalGet(4)];
    add_length.extend(one.clone());
    add_length.extend([string_len(), Instr::I32Add, Instr::LocalSet(4)]);

    let mut separator = vec![Instr::LocalGet(1), Instr::LocalSet(5)];
    separator.extend(copy_p5());
    let mut copy = vec![
        Instr::LocalGet(2),
        Instr::If {
            result: None,
            then_body: separator,
            else_body: vec![],
        },
    ];
    copy.extend(one);
    copy.push(Instr::LocalSet(5));
    copy.extend(copy_p5());

    let mut body = vec![
        Instr::LocalGet(0),
        Instr::ArrayLen,
        Instr::I32Const(1),
        Instr::I32Sub,
        Instr::LocalGet(1),
        string_len(),
        Instr::I32Mul,
        Instr::LocalSet(4),
    ];
    body.extend(each_string(add_length));
    body.extend([
        Instr::I32Const(0),
        Instr::LocalGet(4),
        Instr::ArrayNew(T_BYTES.into()),
        Instr::LocalSet(3),
        Instr::I32Const(0),
        Instr::LocalSet(4),
    ]);
    body.extend(each_string(copy));
    body.extend([
        Instr::LocalGet(3),
        Instr::RefAsNonNull,
        Instr::LocalGet(4),
        Instr::StructNew(T_STRING.into()),
    ]);
    FuncDef {
        name: "join".into(),
        params: vec![ref_array_null(), ref_string_null()],
        results: vec![ref_string()],
        locals: vec![
            ValType::I32,
            ref_bytes_null(),
            ValType::I32,
            ref_string_null(),
        ],
        body,
    }
}
