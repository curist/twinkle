use super::ty::{MonoType, zonk_ty};
use crate::ir::FuncId;
use crate::syntax::ast::ExprId;
use std::collections::{HashMap, HashSet};

/// Maps expressions to their inferred types and method call resolutions
///
/// This is populated by the type checker during Stage 2 and consumed by
/// the lowering pass in Stage 3.
#[derive(Debug, Clone, Default)]
pub struct TypeMap {
    /// Type of each expression indexed by its ExprId
    expr_types: HashMap<ExprId, MonoType>,

    /// For method calls (receiver.method), maps the call expression's ExprId
    /// to the resolved FuncId of the method being called
    method_calls: HashMap<ExprId, FuncId>,

    /// For generic call sites, maps the call expression's ExprId to the
    /// concrete type arguments used at that instantiation. Populated during
    /// type checking; consumed by the monomorphization pass (Stage 9.5).
    generic_instantiations: HashMap<ExprId, Vec<MonoType>>,

    /// Expressions that are evaluated for their effects only, although they are at the end of a
    /// branch, an arm, a block or a body. A statement needs no such note.
    dropped: HashSet<ExprId>,

    /// For calls that name arguments, by the callee: the place among the explicit parameters that
    /// each argument is for.
    argument_places: HashMap<ExprId, Vec<usize>>,
}

impl TypeMap {
    /// Create a new empty TypeMap
    pub fn new() -> Self {
        Self {
            expr_types: HashMap::new(),
            method_calls: HashMap::new(),
            generic_instantiations: HashMap::new(),
            dropped: HashSet::new(),
            argument_places: HashMap::new(),
        }
    }

    /// Record the type of an expression
    pub fn set_expr_type(&mut self, expr_id: ExprId, ty: MonoType) {
        self.expr_types.insert(expr_id, ty);
    }

    /// Get the type of an expression
    /// Returns None if the expression has not been type-checked yet
    pub fn get_expr_type(&self, expr_id: ExprId) -> Option<&MonoType> {
        self.expr_types.get(&expr_id)
    }

    /// Record that the value of an expression is dropped
    pub fn set_dropped(&mut self, expr_id: ExprId) {
        self.dropped.insert(expr_id);
    }

    /// Whether the expression has a value and it is dropped
    pub fn drops_value(&self, expr_id: ExprId) -> bool {
        self.dropped.contains(&expr_id)
            && !matches!(
                self.expr_types.get(&expr_id),
                None | Some(MonoType::Void | MonoType::Never)
            )
    }

    /// Record which parameter each argument of a call is for
    pub fn set_argument_places(&mut self, callee: ExprId, places: Vec<usize>) {
        self.argument_places.insert(callee, places);
    }

    /// The places of the arguments of a call that names some
    pub fn get_argument_places(&self, callee: ExprId) -> Option<&Vec<usize>> {
        self.argument_places.get(&callee)
    }

    /// Record a method call resolution
    /// The expr_id should be the ID of the Call or FieldAccess expression
    pub fn set_method_call(&mut self, expr_id: ExprId, func_id: FuncId) {
        self.method_calls.insert(expr_id, func_id);
    }

    /// Get the FuncId for a method call expression
    /// Returns None if this is not a method call or hasn't been resolved
    pub fn get_method_call(&self, expr_id: ExprId) -> Option<FuncId> {
        self.method_calls.get(&expr_id).copied()
    }

    /// Record a generic instantiation at a call site.
    pub fn set_generic_instantiation(&mut self, expr_id: ExprId, type_args: Vec<MonoType>) {
        self.generic_instantiations.insert(expr_id, type_args);
    }

    /// Get the concrete type args for a generic call site.
    pub fn get_generic_instantiation(&self, expr_id: ExprId) -> Option<&Vec<MonoType>> {
        self.generic_instantiations.get(&expr_id)
    }

    /// Apply meta-variable substitution to all stored expression types.
    /// Called after each function is checked and at the end of module checking.
    pub fn zonk(&mut self, meta_subst: &HashMap<u32, MonoType>) {
        for ty in self.expr_types.values_mut() {
            *ty = zonk_ty(ty, meta_subst);
        }
        for args in self.generic_instantiations.values_mut() {
            for ty in args.iter_mut() {
                *ty = zonk_ty(ty, meta_subst);
            }
        }
    }
}
