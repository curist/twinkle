use std::collections::HashMap;

use crate::syntax::ast::{BinOp, UnOp};
use crate::syntax::span::Span;
use crate::types::env::TypeEnv;
use crate::types::ty::{MonoType, TypeId};

/// Metadata for an extern function declaration (maps to a WASM import).
#[derive(Debug, Clone)]
pub struct ExternImport {
    /// WASM import module name (e.g., "twinkle_runtime", "console", "env")
    pub wasm_module: String,
    /// WASM import field name (the function name)
    pub wasm_name: String,
    /// Parameter types (resolved MonoTypes)
    pub param_tys: Vec<MonoType>,
    /// Return type (None = void)
    pub return_ty: Option<MonoType>,
}

/// Unique identifier for a local variable within a function, or for a module variable
/// within the program
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub struct LocalId(pub u32);

impl LocalId {
    /// Module variables have the ids from here on, so that no local of a function, and no
    /// temporary that the compiler adds, is taken for one.
    pub const FIRST_GLOBAL: u32 = 1 << 30;

    pub fn is_global(self) -> bool {
        self.0 >= Self::FIRST_GLOBAL
    }
}

/// Unique identifier for a function in the module
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub struct FuncId(pub u32);

/// Unique identifier for a field in a record type
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, PartialOrd, Ord)]
pub struct FieldId(pub usize);

/// Unique identifier for a variant in a sum type
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub struct VariantId(pub usize);

/// Core IR expression - all expressions produce a value
#[derive(Debug, Clone, PartialEq)]
pub struct CoreExpr {
    pub kind: CoreExprKind,
    pub ty: MonoType,
    pub span: Span,
}

/// Core IR expression variants
#[derive(Debug, Clone, PartialEq)]
pub enum CoreExprKind {
    // Literals
    LitInt(i64),
    LitFloat(f64),
    LitBool(bool),
    LitStr(String),
    LitVoid,

    // Variables
    Local(LocalId),
    /// Reference to a module-level global.
    GlobalLocal(LocalId),
    GlobalFunc(FuncId),

    // Binding (introduces a new variable; purely functional)
    Let {
        local: LocalId,
        value: Box<CoreExpr>,
        body: Box<CoreExpr>,
    },

    // Mutation (updates an existing variable; maps to Wasm local.set)
    // Used for rebinding inside loops and explicit `x = expr` rebinding.
    Assign {
        local: LocalId,
        value: Box<CoreExpr>,
    },

    // Binary operation
    BinOp {
        op: BinOp,
        left: Box<CoreExpr>,
        right: Box<CoreExpr>,
    },

    // Unary operation
    UnOp {
        op: UnOp,
        expr: Box<CoreExpr>,
    },

    // Function call
    Call {
        callee: Box<CoreExpr>,
        args: Vec<CoreExpr>,
    },

    // Deferred contract-backed call resolved during monomorphization.
    ContractCall {
        contract: String,
        method: String,
        receiver: Box<CoreExpr>,
        args: Vec<CoreExpr>,
    },

    // Lambda/closure — hoisted to a FunctionDef at the top level; this node
    // captures the free variables by value at the point of creation.
    MakeClosure {
        func_id: FuncId,
        free_vars: Vec<LocalId>,
    },

    // Control flow
    // Note: Inherent method calls are NOT represented as a special node.
    // They lower to ordinary Call { callee: GlobalFunc(method_func_id), args: [receiver, ...] }
    // See Stage 3 plan for details.
    If {
        cond: Box<CoreExpr>,
        then_branch: Box<CoreExpr>,
        else_branch: Box<CoreExpr>,
    },

    Match {
        scrutinee: Box<CoreExpr>,
        arms: Vec<MatchArm>,
    },

    Loop {
        body: Box<CoreExpr>,
    },

    Break {
        value: Option<Box<CoreExpr>>,
    },

    Continue,

    Return {
        value: Option<Box<CoreExpr>>,
    },

    /// Defer: schedules the inner expression to run when the enclosing scope exits.
    /// The ANF elimination pass rewrites this away before codegen.
    /// The WAT backend never sees this node.
    Defer(Box<CoreExpr>),

    // Data structures
    Record {
        type_id: TypeId,
        fields: Vec<(FieldId, CoreExpr)>,
    },

    RecordGet {
        target: Box<CoreExpr>,
        field: FieldId,
    },

    Variant {
        type_id: TypeId,
        variant: VariantId,
        args: Vec<CoreExpr>,
    },

    ArrayLit {
        elements: Vec<CoreExpr>,
    },

    Index {
        base: Box<CoreExpr>,
        index: Box<CoreExpr>,
    },

    /// Functional record update: produces a new record with one field replaced.
    /// Semantics: new_record = { ...base, field: value }
    /// A future optimization pass may lower this to struct.set when provably safe.
    RecordUpdate {
        base: Box<CoreExpr>,
        field: FieldId,
        value: Box<CoreExpr>,
    },
}

impl CoreExpr {
    /// Call `f` with each direct part, in the order in which they are evaluated.
    pub fn for_each_child<'a>(&'a self, f: &mut dyn FnMut(&'a CoreExpr)) {
        use CoreExprKind::*;
        match &self.kind {
            LitInt(_)
            | LitFloat(_)
            | LitBool(_)
            | LitStr(_)
            | LitVoid
            | Local(_)
            | GlobalLocal(_)
            | GlobalFunc(_)
            | MakeClosure { .. }
            | Continue => {}
            Let { value, body, .. } => {
                f(value);
                f(body);
            }
            BinOp { left, right, .. } => {
                f(left);
                f(right);
            }
            Call {
                callee: first,
                args,
            }
            | ContractCall {
                receiver: first,
                args,
                ..
            } => {
                f(first);
                args.iter().for_each(f);
            }
            If {
                cond,
                then_branch,
                else_branch,
            } => {
                f(cond);
                f(then_branch);
                f(else_branch);
            }
            Match { scrutinee, arms } => {
                f(scrutinee);
                arms.iter().for_each(|arm| f(&arm.body));
            }
            Break { value } | Return { value } => value.iter().for_each(|v| f(v)),
            Record { fields, .. } => fields.iter().for_each(|(_, v)| f(v)),
            Variant { args, .. } | ArrayLit { elements: args } => args.iter().for_each(f),
            Index { base, index: other }
            | RecordUpdate {
                base, value: other, ..
            } => {
                f(base);
                f(other);
            }
            Assign { value: part, .. }
            | UnOp { expr: part, .. }
            | Loop { body: part }
            | RecordGet { target: part, .. }
            | Defer(part) => f(part),
        }
    }

    /// Call `f` with each direct part, as [`Self::for_each_child`] does, to change it.
    pub fn for_each_child_mut(&mut self, f: &mut dyn FnMut(&mut CoreExpr)) {
        use CoreExprKind::*;
        match &mut self.kind {
            LitInt(_)
            | LitFloat(_)
            | LitBool(_)
            | LitStr(_)
            | LitVoid
            | Local(_)
            | GlobalLocal(_)
            | GlobalFunc(_)
            | MakeClosure { .. }
            | Continue => {}
            Let { value, body, .. } => {
                f(value);
                f(body);
            }
            BinOp { left, right, .. } => {
                f(left);
                f(right);
            }
            Call {
                callee: first,
                args,
            }
            | ContractCall {
                receiver: first,
                args,
                ..
            } => {
                f(first);
                args.iter_mut().for_each(f);
            }
            If {
                cond,
                then_branch,
                else_branch,
            } => {
                f(cond);
                f(then_branch);
                f(else_branch);
            }
            Match { scrutinee, arms } => {
                f(scrutinee);
                arms.iter_mut().for_each(|arm| f(&mut arm.body));
            }
            Break { value } | Return { value } => value.iter_mut().for_each(|v| f(v)),
            Record { fields, .. } => fields.iter_mut().for_each(|(_, v)| f(v)),
            Variant { args, .. } | ArrayLit { elements: args } => args.iter_mut().for_each(f),
            Index { base, index: other }
            | RecordUpdate {
                base, value: other, ..
            } => {
                f(base);
                f(other);
            }
            Assign { value: part, .. }
            | UnOp { expr: part, .. }
            | Loop { body: part }
            | RecordGet { target: part, .. }
            | Defer(part) => f(part),
        }
    }

    /// Whether the variable `id` can be assigned while this runs. During any call another task
    /// can go on with the top level and assign a module variable.
    pub fn may_assign(&self, id: LocalId) -> bool {
        match self.kind {
            CoreExprKind::Assign { local, .. } if local == id => return true,
            CoreExprKind::Call { .. } | CoreExprKind::ContractCall { .. } if id.is_global() => {
                return true;
            }
            _ => {}
        }
        let mut found = false;
        self.for_each_child(&mut |child| found = found || child.may_assign(id));
        found
    }

    /// Build an unchecked positional read (`base[index]`) — the single Core IR
    /// shape for `IndexRead`. Used both when lowering source `xs[i]` / `xs.at(i)`
    /// and when the monomorphizer resolves an `IndexRead.at` contract call on a
    /// builtin container. Indexing a `String` yields a `Byte`; every other
    /// container yields `elem_ty` (the element type recovered by the type checker).
    pub fn index_read(base: CoreExpr, index: CoreExpr, elem_ty: MonoType, span: Span) -> CoreExpr {
        let ty = if matches!(base.ty, MonoType::String) {
            MonoType::Byte
        } else {
            elem_ty
        };
        CoreExpr {
            kind: CoreExprKind::Index {
                base: Box::new(base),
                index: Box::new(index),
            },
            ty,
            span,
        }
    }
}

/// Match arm in Core IR
#[derive(Debug, Clone, PartialEq)]
pub struct MatchArm {
    pub pattern: CorePattern,
    pub body: CoreExpr,
}

/// Pattern in Core IR - fully resolved, no name ambiguity
#[derive(Debug, Clone, PartialEq)]
pub enum CorePattern {
    Wildcard,
    Var(LocalId),
    LitInt(i64),
    LitBool(bool),
    LitStr(String),
    Variant {
        type_id: TypeId,
        variant: VariantId,
        fields: Vec<CorePattern>,
    },
    /// Two or more patterns of which one has to fit. All of them give the same locals a value.
    AnyOf(Vec<CorePattern>),
}

/// Function definition in Core IR
#[derive(Debug, Clone, PartialEq)]
pub struct FunctionDef {
    pub func_id: FuncId,
    pub name: String,
    pub params: Vec<LocalId>,
    pub param_tys: Vec<MonoType>,
    pub body: CoreExpr,
    pub return_ty: MonoType,
    /// The type of this module that has this function as its method `eq`.
    pub eq_method_of: Option<TypeId>,
}

/// Module in Core IR
#[derive(Debug, Clone)]
pub struct CoreModule {
    pub functions: Vec<FunctionDef>,
    pub type_env: TypeEnv,
    /// Entry module's __init__ FuncId (for display / CLI tools)
    pub init_func_id: Option<FuncId>,
    /// All module __init__ FuncIds in dependency order
    pub all_init_func_ids: Vec<FuncId>,
    /// Extern function declarations keyed by FuncId.
    pub extern_imports: HashMap<FuncId, ExternImport>,
}
