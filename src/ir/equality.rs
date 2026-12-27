//! `==` for values that have parts.
//!
//! Core IR has one operator for all types. While the module is monomorphized, each comparison
//! gets a concrete type here: primitives keep the operator, a type with its own `eq` calls it,
//! and for other types with parts a function that compares them is written, once per type.
//!
//! The operator that remains on a value with parts, or on one with an identity such as a
//! `Cell`, asks whether both sides are the same reference.

use std::collections::HashMap;

use crate::ir::core::{
    CoreExpr, CoreExprKind, CoreModule, CorePattern, FieldId, FuncId, FunctionDef, LocalId,
    MatchArm, VariantId,
};
use crate::ir::lower::prelude;
use crate::ir::monomorphize::{apply_mono_subst, match_type_against, type_key};
use crate::syntax::ast::{BinOp, UnOp};
use crate::syntax::span::{FileId, Span};
use crate::types::ty::{
    CELL_TYPE_ID, CHANNEL_TYPE_ID, ITERATOR_TYPE_ID, MonoType, OPTION_TYPE_ID, RESULT_TYPE_ID,
    TASK_TYPE_ID, TypeDef, TypeId,
};

/// How two values of a type are compared.
enum Equality {
    /// By the operator itself.
    Operator,
    /// By a function, either the type's own `eq` or a derived one.
    Function(FuncId),
}

/// The functions that compare values of the types seen so far.
#[derive(Default)]
pub struct EqualityFunctions {
    by_type: HashMap<String, FuncId>,
    /// Functions that are written, but not taken by [`Self::take_written`] yet.
    written: Vec<FunctionDef>,
}

impl EqualityFunctions {
    /// The functions written since the last call. Their bodies are resolved already.
    pub fn take_written(&mut self) -> Vec<FunctionDef> {
        std::mem::take(&mut self.written)
    }

    /// Resolve every `==` and `!=` in `expr`, whose types are concrete.
    pub fn resolve(
        &mut self,
        expr: &mut CoreExpr,
        module: &CoreModule,
        fresh_id: &mut dyn FnMut() -> FuncId,
    ) {
        expr.for_each_child_mut(&mut |child| self.resolve(child, module, fresh_id));

        let CoreExprKind::BinOp { op, left, right } = &expr.kind else {
            return;
        };
        let negate = match op {
            BinOp::Eq => false,
            BinOp::Ne => true,
            _ => return,
        };
        let span = expr.span;
        let equal = match self.equality_of(&left.ty, module, fresh_id) {
            Equality::Operator => return,
            Equality::Function(function) => call(
                function,
                vec![(**left).clone(), (**right).clone()],
                MonoType::Bool,
                span,
            ),
        };
        *expr = if negate { not(equal) } else { equal };
    }

    fn equality_of(
        &mut self,
        ty: &MonoType,
        module: &CoreModule,
        fresh_id: &mut dyn FnMut() -> FuncId,
    ) -> Equality {
        match ty {
            MonoType::Vector(_) | MonoType::Dict(..) => {}
            MonoType::Named { type_id, .. } => {
                let own = module
                    .functions
                    .iter()
                    .find(|func| func.eq_method_of == Some(*type_id) && compares(func, ty));
                if let Some(own) = own {
                    return Equality::Function(own.func_id);
                }
                if [
                    CELL_TYPE_ID,
                    CHANNEL_TYPE_ID,
                    TASK_TYPE_ID,
                    ITERATOR_TYPE_ID,
                ]
                .contains(type_id)
                {
                    return Equality::Operator;
                }
            }
            _ => return Equality::Operator,
        }

        let key = type_key(ty);
        if let Some(function) = self.by_type.get(&key) {
            return Equality::Function(*function);
        }
        // Known before the body is written, since the type can contain itself.
        let func_id = fresh_id();
        self.by_type.insert(key.clone(), func_id);

        let mut derived = Derived::new(ty);
        let mut parts = derived.compare_parts(module);
        self.resolve(&mut parts, module, fresh_id);
        let same_reference = equal(derived.left(), derived.right());
        self.written.push(FunctionDef {
            func_id,
            name: format!("__eq_{key}"),
            params: vec![LocalId(0), LocalId(1)],
            param_tys: vec![ty.clone(), ty.clone()],
            body: if_else(same_reference, literal(true), parts),
            return_ty: MonoType::Bool,
            eq_method_of: None,
        });
        Equality::Function(func_id)
    }
}

/// Whether `func`, a method `eq` of the type of `ty`, compares two values of `ty`. An `eq` with
/// another signature has nothing to do with `==`.
fn compares(func: &FunctionDef, ty: &MonoType) -> bool {
    let [a, b] = func.param_tys.as_slice() else {
        return false;
    };
    let mut subst = HashMap::new();
    match_type_against(a, ty, &mut subst);
    apply_mono_subst(a, &subst) == *ty
        && apply_mono_subst(b, &subst) == *ty
        && func.return_ty == MonoType::Bool
}

/// Derived functions have no source.
const SPAN: Span = Span {
    file_id: FileId(0),
    start: 0,
    end: 0,
};

/// The body of a derived function, which has the two values as parameters.
struct Derived {
    ty: MonoType,
    next_local: u32,
}

impl Derived {
    fn new(ty: &MonoType) -> Self {
        Self {
            ty: ty.clone(),
            next_local: 2,
        }
    }

    fn left(&self) -> CoreExpr {
        local(LocalId(0), &self.ty)
    }

    fn right(&self) -> CoreExpr {
        local(LocalId(1), &self.ty)
    }

    fn fresh(&mut self) -> LocalId {
        self.next_local += 1;
        LocalId(self.next_local - 1)
    }

    fn compare_parts(&mut self, module: &CoreModule) -> CoreExpr {
        match self.ty.clone() {
            MonoType::Vector(elem) => {
                let length = |values| call(prelude::VECTOR_LEN, vec![values], MonoType::Int, SPAN);
                self.compare_elements(length, |side, at| {
                    CoreExpr::index_read(side, at, (*elem).clone(), SPAN)
                })
            }
            MonoType::Dict(key, value) => {
                // Two dicts of the same size are equal if each key of one has the same value
                // in both. A missing key gives `.None`.
                let keys_ty = MonoType::Vector(key.clone());
                let keys = self.fresh();
                let found = MonoType::Named {
                    type_id: OPTION_TYPE_ID,
                    args: vec![*value],
                };
                let length = |values| call(prelude::DICT_LEN, vec![values], MonoType::Int, SPAN);
                let body = self.compare_elements(length, |side, at| {
                    let key = CoreExpr::index_read(local(keys, &keys_ty), at, (*key).clone(), SPAN);
                    CoreExpr::index_read(side, key, found.clone(), SPAN)
                });
                let all_keys = call(prelude::DICT_KEYS, vec![self.left()], keys_ty.clone(), SPAN);
                bind(keys, all_keys, body)
            }
            MonoType::Named { type_id, args } => self.compare_named(type_id, &args, module),
            other => unreachable!("{other:?} has no parts"),
        }
    }

    /// Compare what `part` reads at each position below the length of both values.
    fn compare_elements(
        &mut self,
        length: impl Fn(CoreExpr) -> CoreExpr,
        part: impl Fn(CoreExpr, CoreExpr) -> CoreExpr,
    ) -> CoreExpr {
        let (len, i) = (self.fresh(), self.fresh());
        let position = || local(i, &MonoType::Int);
        let next = expr(
            CoreExprKind::Assign {
                local: i,
                value: Box::new(binary(BinOp::Add, position(), int(1), MonoType::Int)),
            },
            MonoType::Void,
        );
        let differ = expr(
            CoreExprKind::Return {
                value: Some(Box::new(literal(false))),
            },
            MonoType::Void,
        );
        let step = if_else(
            equal(
                part(self.left(), position()),
                part(self.right(), position()),
            ),
            next,
            differ,
        );
        let len_value = || local(len, &MonoType::Int);
        let walk = expr(
            CoreExprKind::Loop {
                body: Box::new(if_else(
                    binary(BinOp::Lt, position(), len_value(), MonoType::Bool),
                    step,
                    expr(CoreExprKind::Break { value: None }, MonoType::Void),
                )),
            },
            MonoType::Void,
        );
        let elements = bind(i, int(0), bind(self.fresh(), walk, literal(true)));
        bind(
            len,
            length(self.left()),
            if_else(
                equal(len_value(), length(self.right())),
                elements,
                literal(false),
            ),
        )
    }

    fn compare_named(
        &mut self,
        type_id: TypeId,
        args: &[MonoType],
        module: &CoreModule,
    ) -> CoreExpr {
        // The definitions of these two only stand for what the compiler knows about them.
        if type_id == OPTION_TYPE_ID {
            return self.compare_variants(type_id, &[vec![], args.to_vec()]);
        }
        if type_id == RESULT_TYPE_ID {
            let payloads: Vec<_> = args.iter().map(|arg| vec![arg.clone()]).collect();
            return self.compare_variants(type_id, &payloads);
        }

        let def = module
            .type_env
            .get_def(type_id)
            .expect("a type that is compared is defined");
        let params = def.type_params().iter().cloned();
        let subst: HashMap<_, _> = params.zip(args.iter().cloned()).collect();
        match def {
            TypeDef::Record { fields, .. } => {
                let pairs = fields.iter().enumerate().map(|(i, field)| {
                    let read = |target| {
                        expr(
                            CoreExprKind::RecordGet {
                                target: Box::new(target),
                                field: FieldId(i),
                            },
                            apply_mono_subst(&field.ty, &subst),
                        )
                    };
                    (read(self.left()), read(self.right()))
                });
                all_equal(pairs.collect())
            }
            TypeDef::Sum { variants, .. } => {
                let payloads: Vec<Vec<_>> = variants
                    .iter()
                    .map(|variant| {
                        let fields = variant.fields.iter();
                        fields.map(|ty| apply_mono_subst(ty, &subst)).collect()
                    })
                    .collect();
                self.compare_variants(type_id, &payloads)
            }
            TypeDef::Alias { .. } => unreachable!("an alias is resolved before"),
        }
    }

    fn compare_variants(&mut self, type_id: TypeId, payloads: &[Vec<MonoType>]) -> CoreExpr {
        let arms = payloads.iter().enumerate().map(|(i, payload)| {
            let mut side = || {
                let locals: Vec<_> = payload.iter().map(|_| self.fresh()).collect();
                let pattern = CorePattern::Variant {
                    type_id,
                    variant: VariantId(i),
                    fields: locals.iter().map(|id| CorePattern::Var(*id)).collect(),
                };
                let reads: Vec<_> = std::iter::zip(locals, payload)
                    .map(|(id, ty)| local(id, ty))
                    .collect();
                (pattern, reads)
            };
            let (left_pattern, left) = side();
            let (right_pattern, right) = side();
            let same_variant = MatchArm {
                pattern: right_pattern,
                body: all_equal(left.into_iter().zip(right).collect()),
            };
            let other_variant = MatchArm {
                pattern: CorePattern::Wildcard,
                body: literal(false),
            };
            MatchArm {
                pattern: left_pattern,
                body: choose(self.right(), vec![same_variant, other_variant]),
            }
        });
        let arms = arms.collect();
        choose(self.left(), arms)
    }
}

/// Whether both parts of every pair are equal.
fn all_equal(pairs: Vec<(CoreExpr, CoreExpr)>) -> CoreExpr {
    pairs
        .into_iter()
        .rev()
        .map(|(left, right)| equal(left, right))
        .reduce(|rest, first| if_else(first, rest, literal(false)))
        .unwrap_or_else(|| literal(true))
}

fn expr(kind: CoreExprKind, ty: MonoType) -> CoreExpr {
    CoreExpr {
        kind,
        ty,
        span: SPAN,
    }
}

fn local(id: LocalId, ty: &MonoType) -> CoreExpr {
    expr(CoreExprKind::Local(id), ty.clone())
}

fn int(n: i64) -> CoreExpr {
    expr(CoreExprKind::LitInt(n), MonoType::Int)
}

fn literal(value: bool) -> CoreExpr {
    expr(CoreExprKind::LitBool(value), MonoType::Bool)
}

fn binary(op: BinOp, left: CoreExpr, right: CoreExpr, ty: MonoType) -> CoreExpr {
    expr(
        CoreExprKind::BinOp {
            op,
            left: Box::new(left),
            right: Box::new(right),
        },
        ty,
    )
}

fn equal(left: CoreExpr, right: CoreExpr) -> CoreExpr {
    binary(BinOp::Eq, left, right, MonoType::Bool)
}

fn not(value: CoreExpr) -> CoreExpr {
    CoreExpr {
        span: value.span,
        ty: MonoType::Bool,
        kind: CoreExprKind::UnOp {
            op: UnOp::Not,
            expr: Box::new(value),
        },
    }
}

fn bind(id: LocalId, value: CoreExpr, body: CoreExpr) -> CoreExpr {
    let ty = body.ty.clone();
    expr(
        CoreExprKind::Let {
            local: id,
            value: Box::new(value),
            body: Box::new(body),
        },
        ty,
    )
}

fn if_else(cond: CoreExpr, then_branch: CoreExpr, else_branch: CoreExpr) -> CoreExpr {
    let ty = then_branch.ty.clone();
    expr(
        CoreExprKind::If {
            cond: Box::new(cond),
            then_branch: Box::new(then_branch),
            else_branch: Box::new(else_branch),
        },
        ty,
    )
}

fn choose(scrutinee: CoreExpr, arms: Vec<MatchArm>) -> CoreExpr {
    expr(
        CoreExprKind::Match {
            scrutinee: Box::new(scrutinee),
            arms,
        },
        MonoType::Bool,
    )
}

fn call(function: FuncId, args: Vec<CoreExpr>, ret: MonoType, span: Span) -> CoreExpr {
    let callee = CoreExpr {
        kind: CoreExprKind::GlobalFunc(function),
        ty: MonoType::Function {
            params: args.iter().map(|arg| arg.ty.clone()).collect(),
            ret: Box::new(ret.clone()),
        },
        span,
    };
    CoreExpr {
        kind: CoreExprKind::Call {
            callee: Box::new(callee),
            args,
        },
        ty: ret,
        span,
    }
}
