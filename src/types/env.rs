use std::collections::{HashMap, HashSet};

use super::error::TypeError;
use super::ty::{
    BUILTIN_BOOL_TYPE_ID, BUILTIN_BYTE_TYPE_ID, BUILTIN_DICT_TYPE_ID, BUILTIN_FLOAT_TYPE_ID,
    BUILTIN_INT_TYPE_ID, BUILTIN_STRING_TYPE_ID, BUILTIN_VECTOR_TYPE_ID, CELL_TYPE_ID,
    CHANNEL_TYPE_ID, FunctionSignature, ITER_ITEM_TYPE_ID, ITERATOR_TYPE_ID, MonoType,
    OPTION_TYPE_ID, ORDER_TYPE_ID, RANGE_TYPE_ID, RESULT_TYPE_ID, RecordField, SEND_ERROR_TYPE_ID,
    SET_TYPE_ID, TASK_TYPE_ID, TUPLE2_TYPE_ID, TUPLE3_TYPE_ID, TUPLE4_TYPE_ID, TypeDef, TypeId,
    UNFOLD_STEP_TYPE_ID, VIEW_TYPE_ID, Variant,
};
use crate::intrinsics::signatures;
use crate::syntax::ast::Type as AstType;

fn build_type_subst(type_params: &[String], args: &[MonoType]) -> HashMap<String, MonoType> {
    type_params
        .iter()
        .zip(args.iter())
        .map(|(k, v)| (k.clone(), v.clone()))
        .collect()
}

fn apply_type_subst(ty: &MonoType, subst: &HashMap<String, MonoType>) -> MonoType {
    match ty {
        MonoType::Var(name) => subst.get(name).cloned().unwrap_or_else(|| ty.clone()),
        MonoType::Vector(elem) => MonoType::Vector(Box::new(apply_type_subst(elem, subst))),
        MonoType::Dict(k, v) => MonoType::Dict(
            Box::new(apply_type_subst(k, subst)),
            Box::new(apply_type_subst(v, subst)),
        ),
        MonoType::Function { params, ret } => MonoType::Function {
            params: params.iter().map(|p| apply_type_subst(p, subst)).collect(),
            ret: Box::new(apply_type_subst(ret, subst)),
        },
        MonoType::Named { type_id, args } => MonoType::Named {
            type_id: *type_id,
            args: args.iter().map(|a| apply_type_subst(a, subst)).collect(),
        },
        other => other.clone(),
    }
}

/// Stored information for an inherent method, allowing method resolution
/// without requiring the defining module to be in the value environment.
#[derive(Debug, Clone)]
pub struct MethodInfo {
    /// Qualified function name used by the lowerer to resolve FuncId
    pub func_name: String,
    /// Full function signature for type checking. None for builtin methods
    /// registered early (before intrinsic signatures are available) — these
    /// fall back to ValueEnv lookup.
    pub signature: Option<FunctionSignature>,
}

/// Type environment - tracks user-defined type declarations
#[derive(Debug, Clone)]
pub struct TypeEnv {
    types: Vec<TypeDef>,
    type_names: HashMap<String, TypeId>,
    // For records: map (TypeId, field_name) -> field index
    record_fields: HashMap<(TypeId, String), usize>,
    // For sum types: map (TypeId, variant_name) -> variant index
    sum_variants: HashMap<(TypeId, String), usize>,
    // For inherent methods: map (TypeId, method_name) -> MethodInfo
    // Methods are functions whose first parameter is the receiver type
    methods: HashMap<(TypeId, String), MethodInfo>,
    // Opaque extern types backed by externref. Their TypeDef is an empty
    // record placeholder so existing name/export machinery can carry them.
    extern_type_ids: HashSet<TypeId>,
}

#[derive(Debug, Clone)]
pub struct TypeEnvBindingSnapshot {
    type_names: HashMap<String, TypeId>,
    methods: HashMap<(TypeId, String), MethodInfo>,
}

impl TypeEnv {
    pub fn new() -> Self {
        let mut env = Self {
            types: Vec::new(),
            type_names: HashMap::new(),
            record_fields: HashMap::new(),
            sum_variants: HashMap::new(),
            methods: HashMap::new(),
            extern_type_ids: HashSet::new(),
        };

        // Pre-register built-in parametric types with fixed TypeIds.
        // These MUST be registered first so they always receive their expected IDs.
        //
        // TypeId(0) = Option<T>  — sum type with None and Some(T)
        // TypeId(1) = Result<T,E> — sum type with Ok(T) and Err(E)
        // TypeId(2) = Cell<T>   — opaque mutable container
        //
        // The variant field types below are placeholders; the type checker uses
        // the args from MonoType::Named{type_id, args} to determine the actual
        // payload types at each use site.
        assert_eq!(
            env.add_type(TypeDef::Sum {
                name: "Option".to_string(),
                type_params: vec![],
                variants: vec![
                    Variant {
                        name: "None".to_string(),
                        fields: vec![],
                        tag: 0,
                    },
                    Variant {
                        name: "Some".to_string(),
                        fields: vec![MonoType::Void],
                        tag: 1,
                    },
                ],
                doc: Some("Optional value: None or Some(T).".to_string()),
            }),
            OPTION_TYPE_ID,
        );
        assert_eq!(
            env.add_type(TypeDef::Sum {
                name: "Result".to_string(),
                type_params: vec![],
                variants: vec![
                    Variant {
                        name: "Ok".to_string(),
                        fields: vec![MonoType::Void],
                        tag: 0,
                    },
                    Variant {
                        name: "Err".to_string(),
                        fields: vec![MonoType::Void],
                        tag: 1,
                    },
                ],
                doc: Some("Result value: Ok(T) or Err(E).".to_string()),
            }),
            RESULT_TYPE_ID,
        );
        assert_eq!(
            env.add_type(TypeDef::Record {
                name: "Cell".to_string(),
                type_params: vec![],
                fields: vec![],
                doc: Some("Mutable reference cell for imperative state.".to_string()),
            }),
            CELL_TYPE_ID,
        );
        assert_eq!(
            env.add_type(TypeDef::Record {
                name: "Range".to_string(),
                type_params: vec![],
                fields: vec![
                    RecordField {
                        name: "start".to_string(),
                        ty: MonoType::Int
                    },
                    RecordField {
                        name: "end".to_string(),
                        ty: MonoType::Int
                    },
                    RecordField {
                        name: "step".to_string(),
                        ty: MonoType::Int
                    },
                ],
                doc: Some("Range record { start, end, step } used by for loops.".to_string()),
            }),
            RANGE_TYPE_ID,
        );
        // TypeId(4) = Iterator<T> — opaque iterator, no fields (state is held at runtime)
        assert_eq!(
            env.add_type(TypeDef::Record {
                name: "Iterator".to_string(),
                type_params: vec!["T".to_string()],
                fields: vec![],
                doc: Some("Lazy iterator type.".to_string()),
            }),
            ITERATOR_TYPE_ID,
        );
        // TypeId(5) = IterItem<T> — record returned by Iterator.next: { value: T, rest: Iterator<T> }
        assert_eq!(
            env.add_type(TypeDef::Record {
                name: "IterItem".to_string(),
                type_params: vec!["T".to_string()],
                fields: vec![
                    RecordField {
                        name: "value".to_string(),
                        ty: MonoType::Var("T".to_string()),
                    },
                    RecordField {
                        name: "rest".to_string(),
                        ty: MonoType::Named {
                            type_id: ITERATOR_TYPE_ID,
                            args: vec![MonoType::Var("T".to_string())],
                        },
                    },
                ],
                doc: Some("Item returned by Iterator.next: value and rest iterator.".to_string()),
            }),
            ITER_ITEM_TYPE_ID,
        );
        // TypeId(6) = UnfoldStep<T,S> — sum type returned by step function
        //   Done | Yield(T, S)
        assert_eq!(
            env.add_type(TypeDef::Sum {
                name: "UnfoldStep".to_string(),
                type_params: vec!["T".to_string(), "S".to_string()],
                variants: vec![
                    Variant {
                        name: "Done".to_string(),
                        fields: vec![],
                        tag: 0,
                    },
                    Variant {
                        name: "Yield".to_string(),
                        fields: vec![
                            MonoType::Var("T".to_string()),
                            MonoType::Var("S".to_string())
                        ],
                        tag: 1,
                    },
                ],
                doc: Some(
                    "Step result for Iterator.unfold: Done or Yield(value, state).".to_string()
                ),
            }),
            UNFOLD_STEP_TYPE_ID,
        );

        // TypeId(7) = Order — comparison result: Lt, Eq, Gt
        assert_eq!(
            env.add_type(TypeDef::Sum {
                name: "Order".to_string(),
                type_params: vec![],
                variants: vec![
                    Variant {
                        name: "Lt".to_string(),
                        fields: vec![],
                        tag: 0,
                    },
                    Variant {
                        name: "Eq".to_string(),
                        fields: vec![],
                        tag: 1,
                    },
                    Variant {
                        name: "Gt".to_string(),
                        fields: vec![],
                        tag: 2,
                    },
                ],
                doc: Some("Comparison result: Lt, Eq, or Gt.".to_string()),
            }),
            ORDER_TYPE_ID,
        );

        // TypeId(8) = Task<T> — opaque concurrent task handle
        assert_eq!(
            env.add_type(TypeDef::Record {
                name: "Task".to_string(),
                type_params: vec!["T".to_string()],
                fields: vec![],
                doc: Some("Concurrent task handle.".to_string()),
            }),
            TASK_TYPE_ID,
        );

        // TypeId(9) = Set<K> — persistent set backed by Dict<K, Void>
        assert_eq!(
            env.add_type(TypeDef::Record {
                name: "Set".to_string(),
                type_params: vec!["K".to_string()],
                fields: vec![RecordField {
                    name: "entries".to_string(),
                    ty: MonoType::Dict(
                        Box::new(MonoType::Var("K".to_string())),
                        Box::new(MonoType::Void),
                    ),
                }],
                doc: Some("Persistent set of unique values.".to_string()),
            }),
            SET_TYPE_ID,
        );

        // TypeId(10) = Channel<T> — opaque scheduler-backed channel handle
        assert_eq!(
            env.add_type(TypeDef::Record {
                name: "Channel".to_string(),
                type_params: vec!["T".to_string()],
                fields: vec![],
                doc: Some("Scheduler-backed value channel.".to_string()),
            }),
            CHANNEL_TYPE_ID,
        );

        // TypeId(11) = SendError — reason a channel send did not deliver.
        assert_eq!(
            env.add_type(TypeDef::Sum {
                name: "SendError".to_string(),
                type_params: vec![],
                variants: vec![Variant {
                    name: "Closed".to_string(),
                    fields: vec![],
                    tag: 0,
                }],
                doc: Some("Reason a channel send did not deliver its value.".to_string()),
            }),
            SEND_ERROR_TYPE_ID,
        );

        // TypeId(12) = View<C> — reserved stdlib type filled by @std.view.
        assert_eq!(
            env.add_type(TypeDef::Record {
                name: "View".to_string(),
                type_params: vec!["C".to_string()],
                fields: vec![],
                doc: Some("Reserved stdlib view type.".to_string()),
            }),
            VIEW_TYPE_ID,
        );

        // TypeId(13) = Tuple2<A, B> — compiler-known arity-2 tuple record.
        // Desugaring target of `(a, b)` / `(A, B)` syntax; fields `_0`, `_1`.
        assert_eq!(
            env.add_type(TypeDef::Record {
                name: "Tuple2".to_string(),
                type_params: vec!["A".to_string(), "B".to_string()],
                fields: vec![
                    RecordField {
                        name: "_0".to_string(),
                        ty: MonoType::Var("A".to_string()),
                    },
                    RecordField {
                        name: "_1".to_string(),
                        ty: MonoType::Var("B".to_string()),
                    },
                ],
                doc: Some("Arity-2 tuple: positional pair.".to_string()),
            }),
            TUPLE2_TYPE_ID,
        );

        // TypeId(14) = Tuple3<A, B, C> — compiler-known arity-3 tuple record.
        assert_eq!(
            env.add_type(TypeDef::Record {
                name: "Tuple3".to_string(),
                type_params: vec!["A".to_string(), "B".to_string(), "C".to_string()],
                fields: vec![
                    RecordField {
                        name: "_0".to_string(),
                        ty: MonoType::Var("A".to_string()),
                    },
                    RecordField {
                        name: "_1".to_string(),
                        ty: MonoType::Var("B".to_string()),
                    },
                    RecordField {
                        name: "_2".to_string(),
                        ty: MonoType::Var("C".to_string()),
                    },
                ],
                doc: Some("Arity-3 tuple: positional triple.".to_string()),
            }),
            TUPLE3_TYPE_ID,
        );

        // TypeId(15) = Tuple4<A, B, C, D> — compiler-known arity-4 tuple record.
        assert_eq!(
            env.add_type(TypeDef::Record {
                name: "Tuple4".to_string(),
                type_params: vec![
                    "A".to_string(),
                    "B".to_string(),
                    "C".to_string(),
                    "D".to_string(),
                ],
                fields: vec![
                    RecordField {
                        name: "_0".to_string(),
                        ty: MonoType::Var("A".to_string()),
                    },
                    RecordField {
                        name: "_1".to_string(),
                        ty: MonoType::Var("B".to_string()),
                    },
                    RecordField {
                        name: "_2".to_string(),
                        ty: MonoType::Var("C".to_string()),
                    },
                    RecordField {
                        name: "_3".to_string(),
                        ty: MonoType::Var("D".to_string()),
                    },
                ],
                doc: Some("Arity-4 tuple: positional quad.".to_string()),
            }),
            TUPLE4_TYPE_ID,
        );

        // Register all builtin method mappings.
        // These map (synthetic_type_id, method_name) → qualified function name
        // so that the env-driven resolution path works for all builtin types.
        // Signature is None — builtins are resolved via ValueEnv fallback.
        let builtin_methods: &[(TypeId, &str, &str)] = &[
            // Vector
            (BUILTIN_VECTOR_TYPE_ID, "len", "Vector.len"),
            (BUILTIN_VECTOR_TYPE_ID, "append", "Vector.append"),
            (BUILTIN_VECTOR_TYPE_ID, "concat", "Vector.concat"),
            (BUILTIN_VECTOR_TYPE_ID, "slice", "Vector.slice"),
            (BUILTIN_VECTOR_TYPE_ID, "drop_last", "Vector.drop_last"),
            (BUILTIN_VECTOR_TYPE_ID, "gather", "Vector.gather"),
            (BUILTIN_VECTOR_TYPE_ID, "get", "Vector.get"),
            (BUILTIN_VECTOR_TYPE_ID, "set", "Vector.set"),
            (BUILTIN_VECTOR_TYPE_ID, "is_empty", "Vector.is_empty"),
            (BUILTIN_VECTOR_TYPE_ID, "sort_by", "Vector.sort_by"),
            (BUILTIN_VECTOR_TYPE_ID, "sort", "Vector.sort"),
            (BUILTIN_VECTOR_TYPE_ID, "compare", "Vector.compare"),
            // String
            (BUILTIN_STRING_TYPE_ID, "len", "String.len"),
            (BUILTIN_STRING_TYPE_ID, "concat", "String.concat"),
            (BUILTIN_STRING_TYPE_ID, "slice", "String.slice"),
            (BUILTIN_STRING_TYPE_ID, "get", "String.get"),
            (BUILTIN_STRING_TYPE_ID, "to_string", "String.to_string"),
            (BUILTIN_STRING_TYPE_ID, "is_empty", "String.is_empty"),
            (BUILTIN_STRING_TYPE_ID, "utf8_bytes", "String.utf8_bytes"),
            // Dict
            (BUILTIN_DICT_TYPE_ID, "len", "Dict.len"),
            (BUILTIN_DICT_TYPE_ID, "has", "Dict.has"),
            (BUILTIN_DICT_TYPE_ID, "get", "Dict.get"),
            (BUILTIN_DICT_TYPE_ID, "keys", "Dict.keys"),
            (BUILTIN_DICT_TYPE_ID, "remove", "Dict.remove"),
            (BUILTIN_DICT_TYPE_ID, "set", "Dict.set"),
            (BUILTIN_DICT_TYPE_ID, "is_empty", "Dict.is_empty"),
            // Cell
            (CELL_TYPE_ID, "get", "Cell.get"),
            (CELL_TYPE_ID, "set", "Cell.set"),
            (CELL_TYPE_ID, "update", "Cell.update"),
            // Iterator
            (ITERATOR_TYPE_ID, "next", "Iterator.next"),
            // Task
            (TASK_TYPE_ID, "await", "Task.await"),
            // Channel
            (CHANNEL_TYPE_ID, "send", "Channel.send"),
            (CHANNEL_TYPE_ID, "recv", "Channel.recv"),
            (CHANNEL_TYPE_ID, "close", "Channel.close"),
            (CHANNEL_TYPE_ID, "iter", "Channel.iter"),
            // Option and Result methods are registered dynamically from
            // prelude/option.tw and prelude/result.tw via
            // ensure_prelude_method_signatures_registered.
            // Primitives
            (BUILTIN_INT_TYPE_ID, "to_string", "Int.to_string"),
            (BUILTIN_INT_TYPE_ID, "compare", "Int.compare"),
            (BUILTIN_INT_TYPE_ID, "to_float", "Int.to_float"),
            (BUILTIN_INT_TYPE_ID, "wrapping_add", "Int.wrapping_add"),
            (BUILTIN_INT_TYPE_ID, "wrapping_sub", "Int.wrapping_sub"),
            (BUILTIN_INT_TYPE_ID, "wrapping_mul", "Int.wrapping_mul"),
            (BUILTIN_FLOAT_TYPE_ID, "to_string", "Float.to_string"),
            (BUILTIN_FLOAT_TYPE_ID, "compare", "Float.compare"),
            (BUILTIN_FLOAT_TYPE_ID, "bits", "Float.bits"),
            (BUILTIN_FLOAT_TYPE_ID, "to_int", "Float.to_int"),
            (BUILTIN_FLOAT_TYPE_ID, "max", "Float.max"),
            (BUILTIN_BOOL_TYPE_ID, "to_string", "Bool.to_string"),
            (BUILTIN_STRING_TYPE_ID, "compare", "String.compare"),
            // Byte
            (BUILTIN_BYTE_TYPE_ID, "to_int", "Byte.to_int"),
            (BUILTIN_BYTE_TYPE_ID, "to_string", "Byte.to_string"),
            (BUILTIN_BYTE_TYPE_ID, "compare", "Byte.compare"),
            (BUILTIN_BYTE_TYPE_ID, "in_range", "Byte.in_range"),
            (BUILTIN_BYTE_TYPE_ID, "is_upper", "Byte.is_upper"),
            (BUILTIN_BYTE_TYPE_ID, "is_lower", "Byte.is_lower"),
            (BUILTIN_BYTE_TYPE_ID, "is_digit", "Byte.is_digit"),
            (BUILTIN_BYTE_TYPE_ID, "is_hex_digit", "Byte.is_hex_digit"),
            (BUILTIN_BYTE_TYPE_ID, "is_alpha", "Byte.is_alpha"),
            (BUILTIN_BYTE_TYPE_ID, "is_alnum", "Byte.is_alnum"),
            (BUILTIN_BYTE_TYPE_ID, "is_newline", "Byte.is_newline"),
            (BUILTIN_BYTE_TYPE_ID, "is_space", "Byte.is_space"),
        ];
        for &(type_id, method, func) in builtin_methods {
            env.add_method(type_id, method.to_string(), func.to_string(), None);
        }

        env
    }

    /// Add a type definition and return its TypeId
    pub fn add_type(&mut self, def: TypeDef) -> TypeId {
        self.add_type_with_binding(def, true)
    }

    /// Add an internal support type without binding its name in the user namespace.
    pub fn add_hidden_type(&mut self, def: TypeDef) -> TypeId {
        self.add_type_with_binding(def, false)
    }

    /// Add an opaque extern type and return its nominal TypeId.
    pub fn add_extern_type(&mut self, name: String) -> TypeId {
        let type_id = self.add_type(TypeDef::Record {
            name,
            type_params: vec![],
            fields: vec![],
            doc: Some("Opaque externref-backed host type.".to_string()),
        });
        self.extern_type_ids.insert(type_id);
        type_id
    }

    /// True when a TypeId names an externref-backed opaque host type.
    pub fn is_extern_type(&self, type_id: TypeId) -> bool {
        self.extern_type_ids.contains(&type_id)
    }

    fn add_type_with_binding(&mut self, def: TypeDef, bind_name: bool) -> TypeId {
        let type_id = TypeId(self.types.len() as u32);
        let name = def.name().to_string();

        self.index_type_def(type_id, &def);
        self.types.push(def);
        if bind_name {
            self.type_names.insert(name, type_id);
        }
        type_id
    }

    fn index_type_def(&mut self, type_id: TypeId, def: &TypeDef) {
        match def {
            TypeDef::Record { fields, .. } => {
                for (i, field) in fields.iter().enumerate() {
                    self.record_fields.insert((type_id, field.name.clone()), i);
                }
            }
            TypeDef::Sum { variants, .. } => {
                for (i, variant) in variants.iter().enumerate() {
                    self.sum_variants.insert((type_id, variant.name.clone()), i);
                }
            }
            TypeDef::Alias { .. } => {}
        }
    }

    /// Update an existing type definition (preserves TypeId)
    pub fn update_type(&mut self, type_id: TypeId, def: TypeDef) {
        let idx = type_id.0 as usize;
        if idx >= self.types.len() {
            panic!("Invalid TypeId: {:?}", type_id);
        }

        // Clear old indices for this type_id
        self.record_fields.retain(|(id, _), _| *id != type_id);
        self.sum_variants.retain(|(id, _), _| *id != type_id);

        // Build new indices
        self.index_type_def(type_id, &def);

        self.types[idx] = def;
    }

    /// Look up a type by name
    pub fn lookup_type(&self, name: &str) -> Option<TypeId> {
        self.type_names.get(name).copied()
    }

    /// Register an additional name alias for an existing type (e.g. "module.TypeName" -> TypeId)
    /// Used to register qualified type names for imported modules.
    pub fn register_type_alias(&mut self, qualified_name: String, type_id: TypeId) {
        self.type_names.insert(qualified_name, type_id);
    }

    /// Remove a bare (unqualified) type name from the lookup table.
    ///
    /// Used after a dependency module finishes compiling so that its bare type
    /// names do not leak into subsequent modules' resolution.  The TypeId and
    /// TypeDef remain intact; only the bare-name lookup entry is removed.
    /// Cross-module access must always go through qualified aliases
    /// ("module.TypeName") registered via `register_type_alias`.
    pub fn remove_bare_type_name(&mut self, name: &str) {
        self.type_names.remove(name);
    }

    /// Snapshot type-name and method bindings for scoped compilation.
    ///
    /// This intentionally does not snapshot `types`, `record_fields`, or
    /// `sum_variants` so newly-defined type metadata remains available.
    pub fn snapshot_bindings(&self) -> TypeEnvBindingSnapshot {
        TypeEnvBindingSnapshot {
            type_names: self.type_names.clone(),
            methods: self.methods.clone(),
        }
    }

    /// Restore type-name and method bindings from a prior snapshot,
    /// but preserve any NEW method entries for user-defined types that
    /// were added during dependency compilation (for transitive method
    /// resolution). Builtin type methods (Vector, String, etc.) are
    /// fully restored to maintain prelude isolation for stdlib modules.
    pub fn restore_bindings(&mut self, snapshot: TypeEnvBindingSnapshot) {
        use super::ty::builtin_method_alias;

        // Collect new methods for user-defined types only.
        let new_user_methods: Vec<_> = self
            .methods
            .iter()
            .filter(|(key, _)| {
                // Keep if: (1) not in snapshot, and (2) not a builtin type
                builtin_method_alias(key.0).is_none() && !snapshot.methods.contains_key(key)
            })
            .map(|(k, v)| (k.clone(), v.clone()))
            .collect();

        self.type_names = snapshot.type_names;
        self.methods = snapshot.methods;

        // Re-insert new user-defined type method entries
        for (key, info) in new_user_methods {
            self.methods.entry(key).or_insert(info);
        }
    }

    /// Get a type definition by ID
    pub fn get_def(&self, type_id: TypeId) -> Option<&TypeDef> {
        self.types.get(type_id.0 as usize)
    }

    /// Get a record field index by name
    pub fn get_field_index(&self, type_id: TypeId, field_name: &str) -> Option<usize> {
        self.record_fields
            .get(&(type_id, field_name.to_string()))
            .copied()
    }

    /// Get a sum type variant index by name
    pub fn get_variant_index(&self, type_id: TypeId, variant_name: &str) -> Option<usize> {
        self.sum_variants
            .get(&(type_id, variant_name.to_string()))
            .copied()
    }

    /// Get record fields for a type
    pub fn get_record_fields(&self, type_id: TypeId) -> Option<&[RecordField]> {
        match self.get_def(type_id)? {
            TypeDef::Record { fields, .. } => Some(fields),
            _ => None,
        }
    }

    /// Get sum type variants for a type
    pub fn get_variants(&self, type_id: TypeId) -> Option<&[Variant]> {
        match self.get_def(type_id)? {
            TypeDef::Sum { variants, .. } => Some(variants),
            _ => None,
        }
    }

    /// Resolve an AST type annotation to a MonoType
    /// Shared by both Resolver and TypeChecker to avoid duplication
    #[allow(clippy::result_unit_err)]
    pub fn resolve_type(&self, ty: &AstType, errors: &mut Vec<TypeError>) -> Result<MonoType, ()> {
        match ty {
            AstType::Named { name, args, span } => {
                // Check for built-in types first
                match name.as_str() {
                    "Int" => {
                        if !args.is_empty() {
                            errors.push(TypeError::GenericNotSupported {
                                name: "Int".to_string(),
                                span: *span,
                                note: "Int is a primitive type and takes no type arguments"
                                    .to_string(),
                            });
                            return Err(());
                        }
                        Ok(MonoType::Int)
                    }
                    "Float" => {
                        if !args.is_empty() {
                            errors.push(TypeError::GenericNotSupported {
                                name: "Float".to_string(),
                                span: *span,
                                note: "Float is a primitive type and takes no type arguments"
                                    .to_string(),
                            });
                            return Err(());
                        }
                        Ok(MonoType::Float)
                    }
                    "Bool" => {
                        if !args.is_empty() {
                            errors.push(TypeError::GenericNotSupported {
                                name: "Bool".to_string(),
                                span: *span,
                                note: "Bool is a primitive type and takes no type arguments"
                                    .to_string(),
                            });
                            return Err(());
                        }
                        Ok(MonoType::Bool)
                    }
                    "Byte" => {
                        if !args.is_empty() {
                            errors.push(TypeError::GenericNotSupported {
                                name: "Byte".to_string(),
                                span: *span,
                                note: "Byte is a primitive type and takes no type arguments"
                                    .to_string(),
                            });
                            return Err(());
                        }
                        Ok(MonoType::Byte)
                    }
                    "String" => {
                        if !args.is_empty() {
                            errors.push(TypeError::GenericNotSupported {
                                name: "String".to_string(),
                                span: *span,
                                note: "String is a primitive type and takes no type arguments"
                                    .to_string(),
                            });
                            return Err(());
                        }
                        Ok(MonoType::String)
                    }
                    "Void" => {
                        if !args.is_empty() {
                            errors.push(TypeError::GenericNotSupported {
                                name: "Void".to_string(),
                                span: *span,
                                note: "Void is a primitive type and takes no type arguments"
                                    .to_string(),
                            });
                            return Err(());
                        }
                        Ok(MonoType::Void)
                    }
                    "Never" => {
                        if !args.is_empty() {
                            errors.push(TypeError::GenericNotSupported {
                                name: "Never".to_string(),
                                span: *span,
                                note: "Never is a primitive type and takes no type arguments"
                                    .to_string(),
                            });
                            return Err(());
                        }
                        Ok(MonoType::Never)
                    }
                    "Vector" => {
                        // Vector<T> requires exactly one type argument
                        if args.len() != 1 {
                            errors.push(TypeError::UndefinedType {
                                name: if args.is_empty() {
                                    "Vector (missing type argument)".to_string()
                                } else {
                                    format!(
                                        "Vector<...> (expected 1 type argument, found {})",
                                        args.len()
                                    )
                                },
                                span: *span,
                            });
                            return Err(());
                        }
                        let elem_ty = self.resolve_type(&args[0], errors)?;
                        Ok(MonoType::Vector(Box::new(elem_ty)))
                    }
                    "Dict" => {
                        // Dict<K, V> requires exactly two type arguments
                        if args.len() != 2 {
                            errors.push(TypeError::UndefinedType {
                                name: if args.is_empty() {
                                    "Dict (missing type arguments)".to_string()
                                } else {
                                    format!(
                                        "Dict<...> (expected 2 type arguments, found {})",
                                        args.len()
                                    )
                                },
                                span: *span,
                            });
                            return Err(());
                        }
                        let k_ty = self.resolve_type(&args[0], errors)?;
                        match &k_ty {
                            MonoType::Int | MonoType::String | MonoType::Byte => {}
                            _ => {
                                errors.push(TypeError::InvalidDictKey {
                                    key_type: k_ty.clone(),
                                    span: *span,
                                });
                                return Err(());
                            }
                        }
                        let v_ty = self.resolve_type(&args[1], errors)?;
                        Ok(MonoType::Dict(Box::new(k_ty), Box::new(v_ty)))
                    }
                    "Option" => {
                        if args.len() != 1 {
                            errors.push(TypeError::UndefinedType {
                                name: format!(
                                    "Option (expected 1 type argument, found {})",
                                    args.len()
                                ),
                                span: *span,
                            });
                            return Err(());
                        }
                        let inner = self.resolve_type(&args[0], errors)?;
                        Ok(MonoType::Named {
                            type_id: OPTION_TYPE_ID,
                            args: vec![inner],
                        })
                    }
                    "Result" => {
                        if args.len() != 2 {
                            errors.push(TypeError::UndefinedType {
                                name: format!(
                                    "Result (expected 2 type arguments, found {})",
                                    args.len()
                                ),
                                span: *span,
                            });
                            return Err(());
                        }
                        let t = self.resolve_type(&args[0], errors)?;
                        let e = self.resolve_type(&args[1], errors)?;
                        Ok(MonoType::Named {
                            type_id: RESULT_TYPE_ID,
                            args: vec![t, e],
                        })
                    }
                    "Cell" => {
                        if args.len() != 1 {
                            errors.push(TypeError::UndefinedType {
                                name: format!(
                                    "Cell (expected 1 type argument, found {})",
                                    args.len()
                                ),
                                span: *span,
                            });
                            return Err(());
                        }
                        let inner = self.resolve_type(&args[0], errors)?;
                        Ok(MonoType::Named {
                            type_id: CELL_TYPE_ID,
                            args: vec![inner],
                        })
                    }
                    "Iterator" => {
                        if args.len() != 1 {
                            errors.push(TypeError::UndefinedType {
                                name: format!(
                                    "Iterator (expected 1 type argument, found {})",
                                    args.len()
                                ),
                                span: *span,
                            });
                            return Err(());
                        }
                        let elem = self.resolve_type(&args[0], errors)?;
                        Ok(MonoType::Named {
                            type_id: ITERATOR_TYPE_ID,
                            args: vec![elem],
                        })
                    }
                    "Task" => {
                        if args.len() != 1 {
                            errors.push(TypeError::UndefinedType {
                                name: format!(
                                    "Task (expected 1 type argument, found {})",
                                    args.len()
                                ),
                                span: *span,
                            });
                            return Err(());
                        }
                        let inner = self.resolve_type(&args[0], errors)?;
                        Ok(MonoType::Named {
                            type_id: TASK_TYPE_ID,
                            args: vec![inner],
                        })
                    }
                    "Channel" => {
                        if args.len() != 1 {
                            errors.push(TypeError::UndefinedType {
                                name: format!(
                                    "Channel (expected 1 type argument, found {})",
                                    args.len()
                                ),
                                span: *span,
                            });
                            return Err(());
                        }
                        let inner = self.resolve_type(&args[0], errors)?;
                        Ok(MonoType::Named {
                            type_id: CHANNEL_TYPE_ID,
                            args: vec![inner],
                        })
                    }
                    "IterItem" => {
                        if args.len() != 1 {
                            errors.push(TypeError::UndefinedType {
                                name: format!(
                                    "IterItem (expected 1 type argument, found {})",
                                    args.len()
                                ),
                                span: *span,
                            });
                            return Err(());
                        }
                        let elem = self.resolve_type(&args[0], errors)?;
                        Ok(MonoType::Named {
                            type_id: ITER_ITEM_TYPE_ID,
                            args: vec![elem],
                        })
                    }
                    "UnfoldStep" => {
                        if args.len() != 2 {
                            errors.push(TypeError::UndefinedType {
                                name: format!(
                                    "UnfoldStep (expected 2 type arguments, found {})",
                                    args.len()
                                ),
                                span: *span,
                            });
                            return Err(());
                        }
                        let t = self.resolve_type(&args[0], errors)?;
                        let s = self.resolve_type(&args[1], errors)?;
                        Ok(MonoType::Named {
                            type_id: UNFOLD_STEP_TYPE_ID,
                            args: vec![t, s],
                        })
                    }
                    _ => {
                        // User-defined type — look up in type environment
                        let type_id = match self.lookup_type(name) {
                            Some(id) => id,
                            None => {
                                errors.push(TypeError::UndefinedType {
                                    name: name.clone(),
                                    span: *span,
                                });
                                return Err(());
                            }
                        };

                        // Extern types are opaque nominal handles and take no type args.
                        if self.is_extern_type(type_id) {
                            if !args.is_empty() {
                                errors.push(TypeError::GenericNotSupported {
                                    name: name.clone(),
                                    span: *span,
                                    note: "Extern types cannot take type arguments".to_string(),
                                });
                                return Err(());
                            }
                            return Ok(MonoType::ExternRef(type_id));
                        }

                        // Aliases: expand transparently, applying type arguments to
                        // the alias target just like nominal generic types.
                        if let Some(TypeDef::Alias {
                            type_params,
                            target,
                            ..
                        }) = self.get_def(type_id)
                        {
                            if args.len() != type_params.len() {
                                errors.push(TypeError::UndefinedType {
                                    name: format!(
                                        "{} (expected {} type arg(s), found {})",
                                        name,
                                        type_params.len(),
                                        args.len()
                                    ),
                                    span: *span,
                                });
                                return Err(());
                            }

                            let resolved_args: Vec<MonoType> = args
                                .iter()
                                .map(|a| self.resolve_type(a, errors))
                                .collect::<Result<_, _>>()?;
                            let subst = build_type_subst(type_params, &resolved_args);
                            return Ok(apply_type_subst(target, &subst));
                        }

                        // Check arity against declared type_params
                        let expected_arity = self
                            .get_def(type_id)
                            .map(|d| d.type_params().len())
                            .unwrap_or(0);
                        if args.len() != expected_arity {
                            errors.push(TypeError::UndefinedType {
                                name: format!(
                                    "{} (expected {} type arg(s), found {})",
                                    name,
                                    expected_arity,
                                    args.len()
                                ),
                                span: *span,
                            });
                            return Err(());
                        }

                        let resolved_args: Vec<MonoType> = args
                            .iter()
                            .map(|a| self.resolve_type(a, errors))
                            .collect::<Result<_, _>>()?;
                        Ok(MonoType::Named {
                            type_id,
                            args: resolved_args,
                        })
                    }
                }
            }
            AstType::Record { span, .. } => {
                errors.push(TypeError::UnsupportedFeature {
                    feature: "anonymous record types in this type position",
                    span: *span,
                    note:
                        "Anonymous record types are only supported as a single enum variant payload"
                            .to_string(),
                });
                Err(())
            }
            AstType::Function { params, ret, .. } => {
                let mut resolved_params = Vec::new();
                for param in params {
                    let ty = self.resolve_type(param, errors)?;
                    resolved_params.push(ty);
                }
                let resolved_ret = Box::new(self.resolve_type(ret, errors)?);
                Ok(MonoType::Function {
                    params: resolved_params,
                    ret: resolved_ret,
                })
            }
        }
    }

    /// Register a method for a type.
    /// Methods are functions whose first parameter is the receiver type.
    /// Pass `signature` for user-defined methods; builtins registered early
    /// can pass `None` and rely on ValueEnv fallback.
    pub fn add_method(
        &mut self,
        type_id: TypeId,
        method_name: String,
        func_name: String,
        signature: Option<FunctionSignature>,
    ) {
        self.methods.insert(
            (type_id, method_name),
            MethodInfo {
                func_name,
                signature,
            },
        );
    }

    pub fn remove_method(&mut self, type_id: TypeId, method_name: &str) {
        self.methods.remove(&(type_id, method_name.to_string()));
    }

    /// Check if a type has a method with the given name
    pub fn has_method(&self, type_id: TypeId, method_name: &str) -> bool {
        self.methods
            .contains_key(&(type_id, method_name.to_string()))
    }

    /// Get the full method info (signature + func name) for a method.
    pub fn get_method(&self, type_id: TypeId, method_name: &str) -> Option<&MethodInfo> {
        self.methods.get(&(type_id, method_name.to_string()))
    }

    /// Get the function name for a method (convenience wrapper).
    pub fn get_method_function(&self, type_id: TypeId, method_name: &str) -> Option<&String> {
        self.methods
            .get(&(type_id, method_name.to_string()))
            .map(|info| &info.func_name)
    }

    /// Check if a type has a field with the given name (for collision detection)
    pub fn has_field(&self, type_id: TypeId, field_name: &str) -> bool {
        self.record_fields
            .contains_key(&(type_id, field_name.to_string()))
    }

    /// Number of registered types (for iterating all TypeIds)
    pub fn type_count(&self) -> usize {
        self.types.len()
    }

    /// Iterate all methods registered for a given type.
    /// Returns (method_name, qualified_function_name) pairs.
    pub fn methods_for_type(&self, type_id: TypeId) -> Vec<(&str, &str)> {
        self.methods
            .iter()
            .filter_map(move |((tid, method_name), info)| {
                if *tid == type_id {
                    Some((method_name.as_str(), info.func_name.as_str()))
                } else {
                    None
                }
            })
            .collect()
    }

    /// Iterate all type names and their TypeIds.
    pub fn all_type_names(&self) -> impl Iterator<Item = (&str, TypeId)> {
        self.type_names
            .iter()
            .map(|(name, id)| (name.as_str(), *id))
    }
}

impl Default for TypeEnv {
    fn default() -> Self {
        Self::new()
    }
}

/// Value environment - tracks functions and values
#[derive(Debug, Clone)]
pub struct ValueEnv {
    functions: HashMap<String, FunctionSignature>,
    values: HashMap<String, MonoType>,
    builtins: HashMap<String, MonoType>,
    /// Extern module namespace names (e.g., "console", "Math") derived from
    /// `extern "module" fn ...` declarations.  Used by the checker and lowerer
    /// to recognise `module.func(...)` as a qualified extern call.
    extern_namespaces: HashSet<String>,
}

#[derive(Debug, Clone)]
pub struct ValueEnvBindingSnapshot {
    functions: HashMap<String, FunctionSignature>,
    values: HashMap<String, MonoType>,
    extern_namespaces: HashSet<String>,
}

impl ValueEnv {
    pub fn new() -> Self {
        let mut env = Self::new_without_intrinsic_signatures();
        for sig in signatures::function_signatures() {
            env.add_function(sig);
        }
        env
    }

    pub(crate) fn new_without_intrinsic_signatures() -> Self {
        let mut env = Self {
            functions: HashMap::new(),
            values: HashMap::new(),
            builtins: HashMap::new(),
            extern_namespaces: HashSet::new(),
        };

        // Register built-in functions.
        //
        // NOTE (stage0 bootstrap limitation): the boot compiler makes the public
        // print/error family generic over `T: Stringify` via prelude wrappers in
        // `boot/prelude/io.tw`. Stage0 does NOT: these entries stay strictly
        // `fn(String)`, and stage0 never wires io.tw's generic wrappers into call
        // resolution (register_prelude_exports skips functions whose first param is
        // a generic type variable). Every `print`/`println`/`error`/... call inside
        // `boot/**` must therefore pass a `String` (interpolation is fine); a
        // non-string call such as `println(some_int)` will typecheck under the
        // self-hosted boot compiler but break `make stage2`'s stage0 step here until
        // stage0 gains real generic print dispatch. This is why the redundant-print-
        // stringify auto-fix must not be applied blanket over boot source.
        env.builtins.insert(
            "println".to_string(),
            MonoType::Function {
                params: vec![MonoType::String],
                ret: Box::new(MonoType::Void),
            },
        );
        env.builtins.insert(
            "print".to_string(),
            MonoType::Function {
                params: vec![MonoType::String],
                ret: Box::new(MonoType::Void),
            },
        );
        env.builtins.insert(
            "error".to_string(),
            MonoType::Function {
                params: vec![MonoType::String],
                ret: Box::new(MonoType::Never),
            },
        );
        env.builtins.insert(
            "eprint".to_string(),
            MonoType::Function {
                params: vec![MonoType::String],
                ret: Box::new(MonoType::Void),
            },
        );
        env.builtins.insert(
            "eprintln".to_string(),
            MonoType::Function {
                params: vec![MonoType::String],
                ret: Box::new(MonoType::Void),
            },
        );

        // Hidden string-only runtime sinks. The public print/error family are
        // generic `T: Stringify` wrappers in prelude/io.tw that render a value
        // and delegate to these string-only sinks. Only needed so stage0 can
        // compile io.tw during bootstrap.
        env.builtins.insert(
            "__print_string".to_string(),
            MonoType::Function {
                params: vec![MonoType::String],
                ret: Box::new(MonoType::Void),
            },
        );
        env.builtins.insert(
            "__println_string".to_string(),
            MonoType::Function {
                params: vec![MonoType::String],
                ret: Box::new(MonoType::Void),
            },
        );
        env.builtins.insert(
            "__error_string".to_string(),
            MonoType::Function {
                params: vec![MonoType::String],
                ret: Box::new(MonoType::Never),
            },
        );
        env.builtins.insert(
            "__eprint_string".to_string(),
            MonoType::Function {
                params: vec![MonoType::String],
                ret: Box::new(MonoType::Void),
            },
        );
        env.builtins.insert(
            "__eprintln_string".to_string(),
            MonoType::Function {
                params: vec![MonoType::String],
                ret: Box::new(MonoType::Void),
            },
        );

        env.builtins.insert(
            "string_len".to_string(),
            MonoType::Function {
                params: vec![MonoType::String],
                ret: Box::new(MonoType::Int),
            },
        );
        env.builtins.insert(
            "string_concat".to_string(),
            MonoType::Function {
                params: vec![MonoType::String, MonoType::String],
                ret: Box::new(MonoType::String),
            },
        );

        env.builtins.insert(
            "range_from".to_string(),
            MonoType::Function {
                params: vec![MonoType::Int, MonoType::Int],
                ret: Box::new(MonoType::named(RANGE_TYPE_ID)),
            },
        );
        env.builtins.insert(
            "range".to_string(),
            MonoType::Function {
                params: vec![MonoType::Int],
                ret: Box::new(MonoType::named(RANGE_TYPE_ID)),
            },
        );
        env.builtins.insert(
            "range_step".to_string(),
            MonoType::Function {
                params: vec![MonoType::Int, MonoType::Int, MonoType::Int],
                ret: Box::new(MonoType::named(RANGE_TYPE_ID)),
            },
        );

        env.builtins.insert(
            "__buf_alloc".to_string(),
            MonoType::Function {
                params: vec![MonoType::Int],
                ret: Box::new(MonoType::Int),
            },
        );
        env.builtins.insert(
            "__buf_free".to_string(),
            MonoType::Function {
                params: vec![MonoType::Int],
                ret: Box::new(MonoType::Void),
            },
        );
        for name in ["__buf_load_u8", "__buf_load_u32", "__buf_load_i64"] {
            env.builtins.insert(
                name.to_string(),
                MonoType::Function {
                    params: vec![MonoType::Int, MonoType::Int],
                    ret: Box::new(MonoType::Int),
                },
            );
        }
        for name in ["__buf_store_u8", "__buf_store_u32", "__buf_store_i64"] {
            env.builtins.insert(
                name.to_string(),
                MonoType::Function {
                    params: vec![MonoType::Int, MonoType::Int, MonoType::Int],
                    ret: Box::new(MonoType::Void),
                },
            );
        }
        env.builtins.insert(
            "__buf_load_f64".to_string(),
            MonoType::Function {
                params: vec![MonoType::Int, MonoType::Int],
                ret: Box::new(MonoType::Float),
            },
        );
        env.builtins.insert(
            "__buf_store_f64".to_string(),
            MonoType::Function {
                params: vec![MonoType::Int, MonoType::Int, MonoType::Float],
                ret: Box::new(MonoType::Void),
            },
        );
        env.builtins.insert(
            "__buf_load_bytes".to_string(),
            MonoType::Function {
                params: vec![MonoType::Int, MonoType::Int],
                ret: Box::new(MonoType::Vector(Box::new(MonoType::Byte))),
            },
        );
        env.builtins.insert(
            "__buf_store_bytes".to_string(),
            MonoType::Function {
                params: vec![MonoType::Vector(Box::new(MonoType::Byte)), MonoType::Int],
                ret: Box::new(MonoType::Void),
            },
        );

        // Note: len() is intentionally NOT pre-registered as a builtin here.
        // It will be handled specially in check.rs::synth_call() to support both
        // String and Array<T> monomorphically (without requiring generics).
        // See the plan's "Built-in Special Cases" section.
        //
        // If len() is called before we implement the type checker, it will error
        // as "undefined variable" - this is expected and will be fixed when
        // check.rs is implemented.

        env
    }

    /// Add a function signature
    pub fn add_function(&mut self, sig: FunctionSignature) {
        self.functions.insert(sig.name.clone(), sig);
    }

    /// Add a top-level value binding
    pub fn add_value(&mut self, name: String, ty: MonoType) {
        self.values.insert(name, ty);
    }

    pub fn remove_function(&mut self, name: &str) {
        self.functions.remove(name);
    }

    pub fn remove_value(&mut self, name: &str) {
        self.values.remove(name);
    }

    /// Look up a value (checks functions, then values, then builtins)
    /// Returns a cloned MonoType to avoid lifetime issues
    pub fn lookup(&self, name: &str) -> Option<MonoType> {
        // Check functions first
        if let Some(sig) = self.functions.get(name) {
            // Unannotated functions receive a shared MetaVar return in checker
            // Pass 0, so call sites agree with the eventual inferred body type.
            let ret = sig.ret.clone().unwrap_or(MonoType::Void);
            return Some(MonoType::Function {
                params: sig.params.clone(),
                ret: Box::new(ret),
            });
        }

        // Then values
        if let Some(ty) = self.values.get(name) {
            return Some(ty.clone());
        }

        // Then builtins
        self.builtins.get(name).cloned()
    }

    /// Apply meta-variable substitution to all top-level value bindings.
    /// Called when check_function clears meta_subst so that cross-item metas
    /// (e.g. from `x := Dict.new()`) are propagated before the substitution
    /// map is dropped.
    pub fn zonk_values(&mut self, meta_subst: &std::collections::HashMap<u32, MonoType>) {
        use crate::types::ty::zonk_ty;
        for ty in self.values.values_mut() {
            *ty = zonk_ty(ty, meta_subst);
        }
    }

    /// Apply meta-variable substitution to function signatures.
    pub fn zonk_functions(&mut self, meta_subst: &std::collections::HashMap<u32, MonoType>) {
        use crate::types::ty::zonk_ty;
        for sig in self.functions.values_mut() {
            sig.params = sig
                .params
                .iter()
                .map(|ty| zonk_ty(ty, meta_subst))
                .collect();
            sig.ret = sig.ret.as_ref().map(|ty| zonk_ty(ty, meta_subst));
        }
    }

    /// Update a function signature (used after inferring return type)
    pub fn update_function(&mut self, sig: FunctionSignature) {
        self.functions.insert(sig.name.clone(), sig);
    }

    /// Get a function signature if it exists
    pub fn get_function(&self, name: &str) -> Option<&FunctionSignature> {
        self.functions.get(name)
    }

    /// True when the name is bound by a top-level value (not a function/builtin).
    pub fn has_value_binding(&self, name: &str) -> bool {
        self.values.contains_key(name)
    }

    /// Iterate all registered function signatures.
    pub fn all_functions(&self) -> impl Iterator<Item = (&str, &FunctionSignature)> {
        self.functions.iter().map(|(k, v)| (k.as_str(), v))
    }

    /// Iterate all top-level value bindings.
    pub fn all_values(&self) -> impl Iterator<Item = (&str, &MonoType)> {
        self.values.iter().map(|(k, v)| (k.as_str(), v))
    }

    /// Iterate all builtin functions.
    pub fn all_builtins(&self) -> impl Iterator<Item = (&str, &MonoType)> {
        self.builtins.iter().map(|(k, v)| (k.as_str(), v))
    }

    /// Snapshot function/value bindings for scoped compilation.
    ///
    /// Builtins are immutable and intentionally excluded.
    pub fn snapshot_bindings(&self) -> ValueEnvBindingSnapshot {
        ValueEnvBindingSnapshot {
            functions: self.functions.clone(),
            values: self.values.clone(),
            extern_namespaces: self.extern_namespaces.clone(),
        }
    }

    /// Restore function/value bindings from a prior snapshot.
    pub fn restore_bindings(&mut self, snapshot: ValueEnvBindingSnapshot) {
        self.functions = snapshot.functions;
        self.values = snapshot.values;
        self.extern_namespaces = snapshot.extern_namespaces;
    }

    /// Register an extern module namespace name (e.g., "console" from `extern "console" fn ...`).
    pub fn add_extern_namespace(&mut self, name: String) {
        self.extern_namespaces.insert(name);
    }

    /// Check whether a name is a registered extern namespace.
    pub fn is_extern_namespace(&self, name: &str) -> bool {
        self.extern_namespaces.contains(name)
    }

    /// Get all extern namespace names.
    pub fn extern_namespaces(&self) -> &HashSet<String> {
        &self.extern_namespaces
    }
}

impl Default for ValueEnv {
    fn default() -> Self {
        Self::new()
    }
}

/// Local environment for function bodies - supports scoping and shadowing
#[derive(Debug, Clone)]
pub struct LocalEnv {
    scopes: Vec<HashMap<String, MonoType>>,
}

impl LocalEnv {
    pub fn new() -> Self {
        Self {
            scopes: vec![HashMap::new()],
        }
    }

    /// Push a new scope (for blocks, case arms, etc.)
    pub fn push_scope(&mut self) {
        self.scopes.push(HashMap::new());
    }

    /// Pop the innermost scope
    /// If only the root scope remains, this is a no-op to avoid crashing the compiler
    pub fn pop_scope(&mut self) {
        // Guard against popping the root scope - noop instead of panic
        // to prevent type checker bugs from crashing the compiler
        if self.scopes.len() > 1 {
            self.scopes.pop();
        }
        // else: silently ignore - root scope cannot be popped
    }

    /// Bind a variable in the current scope
    pub fn bind(&mut self, name: String, ty: MonoType) {
        self.scopes.last_mut().unwrap().insert(name, ty);
    }

    /// Look up a variable (searches from innermost to outermost scope)
    pub fn lookup(&self, name: &str) -> Option<&MonoType> {
        for scope in self.scopes.iter().rev() {
            if let Some(ty) = scope.get(name) {
                return Some(ty);
            }
        }
        None
    }
}

impl Default for LocalEnv {
    fn default() -> Self {
        Self::new()
    }
}
