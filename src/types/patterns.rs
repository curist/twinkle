use super::check::{apply_subst, build_type_subst, collect_pattern_names};
use super::env::{LocalEnv, TypeEnv};
use super::error::TypeError;
use super::ty::{
    MonoType, OPTION_TYPE_ID, RESULT_TYPE_ID, TUPLE2_TYPE_ID, TUPLE3_TYPE_ID, TUPLE4_TYPE_ID,
    TypeId, Variant,
};
use crate::syntax::ast::{CaseArm, Literal, Pattern};
use crate::syntax::span::{FileId, Span};
use std::collections::{BTreeMap, HashSet};

/// Resolve the compiler-known TupleN TypeId for a given arity (2..=4).
///
/// `pub(crate)` so `bind_tuple_pattern` in `check.rs` (binding-position tuple
/// patterns in `let`/`for`/`collect`) can reuse the same arity-to-TypeId
/// resolution as `PatternChecker::check_pattern`'s case-arm tuple arm, rather
/// than re-deriving it.
pub(crate) fn tuple_type_id_for_arity(arity: usize) -> Option<super::ty::TypeId> {
    match arity {
        2 => Some(TUPLE2_TYPE_ID),
        3 => Some(TUPLE3_TYPE_ID),
        4 => Some(TUPLE4_TYPE_ID),
        _ => None,
    }
}

/// Is this TypeId one of the compiler-known TupleN records?
///
/// Shared by both `check_expr`'s inline Case gate and `synth_case`'s gate in
/// `check.rs` so a scrutinee-kind check never needs to be duplicated
/// (duplication is exactly how the `synth_case` gate went unpatched once
/// before — see the tuple-destructuring Task 5 review).
pub(crate) fn is_tuple_named(type_id: super::ty::TypeId) -> bool {
    matches!(type_id, TUPLE2_TYPE_ID | TUPLE3_TYPE_ID | TUPLE4_TYPE_ID)
}

/// Is this MonoType a compiler-known TupleN record? Convenience wrapper
/// around `is_tuple_named` for the common `&MonoType` call sites (the case-
/// scrutinee gates in `check.rs`).
pub(crate) fn is_tuple_scrutinee(ty: &MonoType) -> bool {
    matches!(ty, MonoType::Named { type_id, .. } if is_tuple_named(*type_id))
}

/// A pattern is irrefutable if it always matches, regardless of scrutinee value.
/// Tuple patterns are irrefutable iff every element pattern is irrefutable.
pub fn pattern_is_irrefutable(pattern: &Pattern) -> bool {
    match pattern {
        Pattern::Wildcard(_) | Pattern::Ident(_, _) => true,
        Pattern::Tuple(subs, _) => subs.iter().all(pattern_is_irrefutable),
        Pattern::AnyOf(alternatives, _) => alternatives.iter().any(pattern_is_irrefutable),
        Pattern::Literal(_, _) | Pattern::Variant { .. } => false,
    }
}

/// Pattern checking utilities for case expressions
pub struct PatternChecker<'a> {
    type_env: &'a TypeEnv,
    local_env: &'a mut LocalEnv,
    errors: &'a mut Vec<TypeError>,
    /// The payloads that patterns such as `.Ok` leave out where their type is not known yet, with
    /// the variant and the place. The caller has to unify them with `Void`.
    pub open_payloads: Vec<(String, MonoType, Span)>,
    /// The two types of a name in alternatives, and the place of the second one. The caller has to unify them.
    pub shared_names: Vec<(MonoType, MonoType, Span)>,
}

impl<'a> PatternChecker<'a> {
    pub fn new(
        type_env: &'a TypeEnv,
        local_env: &'a mut LocalEnv,
        errors: &'a mut Vec<TypeError>,
    ) -> Self {
        Self {
            type_env,
            local_env,
            errors,
            open_payloads: vec![],
            shared_names: vec![],
        }
    }

    /// Check a pattern against an expected type and bind variables
    #[allow(clippy::result_unit_err)]
    pub fn check_pattern(&mut self, pattern: &Pattern, expected: &MonoType) -> Result<(), ()> {
        match pattern {
            Pattern::Wildcard(_) => {
                // Wildcard matches anything, no bindings
                Ok(())
            }

            Pattern::Ident(name, _) => {
                // Identifier pattern binds the entire value
                self.local_env.bind(name.clone(), expected.clone());
                Ok(())
            }

            Pattern::Literal(lit, span) => {
                // Literal pattern must match the expected type
                let lit_ty = match lit {
                    Literal::Int(_) => MonoType::Int,
                    Literal::Float(_) => MonoType::Float,
                    Literal::Bool(_) => MonoType::Bool,
                    Literal::String(_) => MonoType::String,
                };

                // Int literals are accepted for Byte scrutinees, with range check
                if let (Literal::Int(n), MonoType::Byte) = (lit, expected) {
                    if !(0..=255).contains(n) {
                        self.errors.push(TypeError::TypeMismatch {
                            expected: MonoType::Byte,
                            actual: MonoType::Int,
                            span: *span,
                            note: Some(format!(
                                "integer literal {} is out of range for Byte (0..255)",
                                n
                            )),
                        });
                        return Err(());
                    }
                    return Ok(());
                }

                if &lit_ty == expected {
                    Ok(())
                } else {
                    self.errors.push(TypeError::TypeMismatch {
                        expected: expected.clone(),
                        actual: lit_ty,
                        span: *span,
                        note: None,
                    });
                    Err(())
                }
            }

            Pattern::Variant {
                type_name: _,
                name,
                fields,
                span,
            } => {
                // Variant pattern must match a sum type
                match expected {
                    MonoType::Named { type_id, args } => {
                        // Get the variant definition
                        let variants = match self.type_env.get_variants(*type_id) {
                            Some(v) => v,
                            None => {
                                // Not a sum type
                                self.errors.push(TypeError::TypeMismatch {
                                    expected: expected.clone(),
                                    actual: MonoType::Void, // Dummy
                                    span: *span,
                                    note: None,
                                });
                                return Err(());
                            }
                        };

                        // Find the matching variant
                        let variant = variants.iter().find(|v| &v.name == name);

                        match variant {
                            Some(v) => {
                                let actual_field_tys =
                                    variant_field_types(self.type_env, *type_id, args, v);

                                // `.Ok` leaves out a payload that is `Void`
                                if fields.is_empty()
                                    && let [payload] = &actual_field_tys[..]
                                {
                                    return match payload {
                                        MonoType::Void => Ok(()),
                                        MonoType::MetaVar(_) => {
                                            let open = (name.clone(), payload.clone(), *span);
                                            self.open_payloads.push(open);
                                            Ok(())
                                        }
                                        _ => {
                                            self.errors.push(TypeError::MissingPayload {
                                                variant: name.clone(),
                                                ty: payload.clone(),
                                                span: *span,
                                            });
                                            Err(())
                                        }
                                    };
                                }

                                // Check arity
                                if actual_field_tys.len() != fields.len() {
                                    self.errors.push(TypeError::WrongArity {
                                        expected: actual_field_tys.len(),
                                        actual: fields.len(),
                                        span: *span,
                                    });
                                    return Err(());
                                }

                                // Check each field pattern
                                for (field_pattern, field_ty) in
                                    fields.iter().zip(actual_field_tys.iter())
                                {
                                    self.check_pattern(field_pattern, field_ty)?;
                                }

                                Ok(())
                            }
                            None => {
                                // Variant not found
                                let sum_type_name = self
                                    .type_env
                                    .get_def(*type_id)
                                    .map(|d| d.name().to_string())
                                    .unwrap_or_else(|| format!("Type#{}", type_id.0));

                                self.errors.push(TypeError::NoSuchVariant {
                                    sum_type: sum_type_name,
                                    variant: name.clone(),
                                    span: *span,
                                });
                                Err(())
                            }
                        }
                    }
                    _ => {
                        // Expected type is not a sum type
                        self.errors.push(TypeError::CaseScrutineeNotSumType {
                            actual_type: expected.clone(),
                            span: *span,
                        });
                        Err(())
                    }
                }
            }

            Pattern::AnyOf(alternatives, _) => self.check_alternatives(alternatives, expected),

            Pattern::Tuple(subs, span) => {
                // Resolve the TupleN TypeId by arity. The parser only ever
                // produces arity 2..=4 (same limit as tuple literals), but
                // guard defensively in case that invariant ever slips.
                let Some(pattern_type_id) = tuple_type_id_for_arity(subs.len()) else {
                    self.errors.push(TypeError::UnsupportedFeature {
                        feature: "tuple patterns",
                        span: *span,
                        note: format!("tuple patterns support 2 to 4 elements, got {}", subs.len()),
                    });
                    return Err(());
                };

                match expected {
                    // Same arity as the scrutinee's tuple type: recurse per element.
                    MonoType::Named { type_id, args }
                        if *type_id == pattern_type_id && args.len() == subs.len() =>
                    {
                        for (sub, arg_ty) in subs.iter().zip(args.iter()) {
                            self.check_pattern(sub, arg_ty)?;
                        }
                        Ok(())
                    }
                    // Scrutinee is a tuple, but of a different arity.
                    MonoType::Named { type_id, args } if is_tuple_named(*type_id) => {
                        self.errors.push(TypeError::WrongArity {
                            expected: args.len(),
                            actual: subs.len(),
                            span: *span,
                        });
                        Err(())
                    }
                    // Scrutinee isn't a tuple type at all.
                    _ => {
                        self.errors.push(TypeError::TypeMismatch {
                            expected: expected.clone(),
                            actual: MonoType::Void, // Dummy — no concrete type inferred yet
                            span: *span,
                            note: Some(
                                "tuple pattern requires a tuple-typed scrutinee".to_string(),
                            ),
                        });
                        Err(())
                    }
                }
            }
        }
    }

    /// Check exhaustiveness of case patterns
    /// Returns Ok if patterns are exhaustive, Err with an example of what is missing otherwise
    #[allow(clippy::result_unit_err)]
    fn check_alternatives(
        &mut self,
        alternatives: &[Pattern],
        expected: &MonoType,
    ) -> Result<(), ()> {
        let mut first: Option<BTreeMap<String, MonoType>> = None;
        for alternative in alternatives {
            self.check_pattern(alternative, expected)?;
            let mut names = HashSet::new();
            collect_pattern_names(alternative, &mut names);
            let bound: BTreeMap<String, MonoType> = names
                .into_iter()
                .filter_map(|name| {
                    let ty = self.local_env.lookup(&name)?.clone();
                    Some((name, ty))
                })
                .collect();
            let Some(names) = &first else {
                first = Some(bound);
                continue;
            };
            if !names.keys().eq(bound.keys()) {
                self.errors.push(TypeError::UnsupportedFeature {
                    feature: "alternatives that bind different names",
                    span: alternative.span(),
                    note: "all patterns of an arm have to bind the same names".to_string(),
                });
                return Err(());
            }
            for (a, b) in names.values().zip(bound.values()) {
                self.shared_names
                    .push((a.clone(), b.clone(), alternative.span()));
            }
        }
        Ok(())
    }

    pub fn check_exhaustiveness(
        type_env: &TypeEnv,
        errors: &mut Vec<TypeError>,
        scrut_ty: &MonoType,
        arms: &[CaseArm],
        span: Span,
    ) -> Result<(), ()> {
        let rows: Vec<Vec<&Pattern>> = arms.iter().map(|arm| vec![&arm.pattern]).collect();
        let mut rows_left = MAX_ROWS;
        let missing = match missing_row(
            type_env,
            &rows,
            std::slice::from_ref(scrut_ty),
            &mut rows_left,
        ) {
            Ok(None) => return Ok(()),
            Ok(Some(example)) => example,
            Err(TooManyRows) => vec!["too many combinations of patterns to check".to_string()],
        };
        errors.push(TypeError::NonExhaustiveMatch { missing, span });
        Err(())
    }
}

/// The number of combinations of patterns can grow exponentially, so the check gives up, with an
/// error, after it has looked at this many rows.
const MAX_ROWS: usize = 100_000;

struct TooManyRows;

/// Stands for the payload that a pattern such as `.Ok` leaves out.
static LEFT_OUT: Pattern = Pattern::Wildcard(Span {
    file_id: FileId(0),
    start: 0,
    end: 0,
});

/// The types of the payloads of a variant.
fn variant_field_types(
    type_env: &TypeEnv,
    type_id: TypeId,
    args: &[MonoType],
    variant: &Variant,
) -> Vec<MonoType> {
    // For Option<T> and Result<T,E>, the TypeDef holds placeholder Void fields.
    let arg = |i: usize| vec![args.get(i).cloned().unwrap_or(MonoType::Void)];
    match (type_id, variant.name.as_str()) {
        (OPTION_TYPE_ID, "None") => vec![],
        (OPTION_TYPE_ID, "Some") | (RESULT_TYPE_ID, "Ok") => arg(0),
        (RESULT_TYPE_ID, "Err") => arg(1),
        _ => {
            let type_params = type_env
                .get_def(type_id)
                .map(|d| d.type_params().to_vec())
                .unwrap_or_default();
            let subst = build_type_subst(&type_params, args);
            let fields = variant.fields.iter();
            fields.map(|f| apply_subst(f, &subst)).collect()
        }
    }
}

/// One way to make a value of a type: its name in patterns, and the types of its payloads. A
/// tuple has no name.
type Constructor = (String, Vec<MonoType>);

/// None for a type that has too many values to name them, or whose values cannot be taken apart.
fn constructors(type_env: &TypeEnv, ty: &MonoType) -> Vec<Constructor> {
    match ty {
        MonoType::Bool => vec![("true".to_string(), vec![]), ("false".to_string(), vec![])],
        MonoType::Named { type_id, args } if is_tuple_named(*type_id) => {
            vec![(String::new(), args.clone())]
        }
        MonoType::Named { type_id, args } => {
            let variants = type_env.get_variants(*type_id).unwrap_or_default();
            let fields = |v| variant_field_types(type_env, *type_id, args, v);
            variants
                .iter()
                .map(|v| (v.name.clone(), fields(v)))
                .collect()
        }
        _ => vec![],
    }
}

/// The name of the constructor that a pattern asks for, and the patterns of its payloads.
fn pattern_parts(pattern: &Pattern) -> Option<(&str, &[Pattern])> {
    match pattern {
        Pattern::Literal(Literal::Bool(true), _) => Some(("true", &[])),
        Pattern::Literal(Literal::Bool(false), _) => Some(("false", &[])),
        Pattern::Variant { name, fields, .. } => Some((name, fields)),
        Pattern::Tuple(subs, _) => Some(("", subs)),
        _ => None,
    }
}

/// Each alternative in the first column gets a row of its own.
fn split_alternatives<'a>(rows: &[Vec<&'a Pattern>]) -> Vec<Vec<&'a Pattern>> {
    let mut split = vec![];
    for row in rows {
        match row.split_first() {
            Some((Pattern::AnyOf(alternatives, _), rest)) => {
                split.extend(alternatives.iter().map(|p| [&[p], rest].concat()));
            }
            _ => split.push(row.clone()),
        }
    }
    split
}

/// An example of values, one for each column, that no row matches. The first column is split by
/// the constructors of its type, see L. Maranget, "Warnings for pattern matching" (2007).
fn missing_row(
    type_env: &TypeEnv,
    rows: &[Vec<&Pattern>],
    columns: &[MonoType],
    rows_left: &mut usize,
) -> Result<Option<Vec<String>>, TooManyRows> {
    let rows = &split_alternatives(rows);
    *rows_left = rows_left.checked_sub(rows.len() + 1).ok_or(TooManyRows)?;
    let covers_all = |row: &Vec<&Pattern>| row.iter().all(|p| pattern_is_irrefutable(p));
    if rows.iter().any(covers_all) {
        return Ok(None);
    }
    let Some((ty, others)) = columns.split_first() else {
        return Ok(Some(vec![]));
    };

    let is_named =
        |row: &Vec<&Pattern>| !pattern_is_irrefutable(row[0]) && pattern_parts(row[0]).is_some();
    if !rows.iter().any(is_named) {
        // Literals never cover a type, so what they leave out is what other values leave out.
        let open = rows.iter().filter(|row| pattern_is_irrefutable(row[0]));
        let rest: Vec<Vec<&Pattern>> = open.map(|row| row[1..].to_vec()).collect();
        let found = missing_row(type_env, &rest, others, rows_left)?;
        return Ok(found.map(|mut example| {
            example.insert(0, "_".to_string());
            example
        }));
    }

    for (name, payloads) in constructors(type_env, ty) {
        let mut fitting = vec![];
        for row in rows {
            let mut specialized: Vec<&Pattern> = if pattern_is_irrefutable(row[0]) {
                vec![row[0]; payloads.len()]
            } else {
                match pattern_parts(row[0]) {
                    Some((n, subs)) if n == name && subs.len() == payloads.len() => {
                        subs.iter().collect()
                    }
                    // `.Ok` leaves out its only payload.
                    Some((n, [])) if n == name && payloads.len() == 1 => vec![&LEFT_OUT],
                    _ => continue,
                }
            };
            specialized.extend(&row[1..]);
            fitting.push(specialized);
        }
        let columns = [&payloads[..], others].concat();
        if let Some(mut example) = missing_row(type_env, &fitting, &columns, rows_left)? {
            let rest = example.split_off(payloads.len());
            let head = match (name.as_str(), example.is_empty()) {
                ("", _) => format!("({})", example.join(", ")),
                ("true" | "false", _) => name,
                (_, true) => format!(".{name}"),
                _ => format!(".{name}({})", example.join(", ")),
            };
            return Ok(Some([vec![head], rest].concat()));
        }
    }
    Ok(None)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::syntax::span::FileId;
    use crate::types::ty::{TypeDef, Variant};

    #[test]
    fn test_pattern_wildcard() {
        let type_env = TypeEnv::new();
        let mut local_env = LocalEnv::new();
        let mut errors = Vec::new();

        let mut checker = PatternChecker::new(&type_env, &mut local_env, &mut errors);

        let pattern = Pattern::Wildcard(Span::new(FileId(0), 0, 1));
        let result = checker.check_pattern(&pattern, &MonoType::Int);

        assert!(result.is_ok());
        assert!(errors.is_empty());
    }

    #[test]
    fn test_pattern_ident_binds() {
        let type_env = TypeEnv::new();
        let mut local_env = LocalEnv::new();
        let mut errors = Vec::new();

        let mut checker = PatternChecker::new(&type_env, &mut local_env, &mut errors);

        let pattern = Pattern::Ident("x".to_string(), Span::new(FileId(0), 0, 1));
        let result = checker.check_pattern(&pattern, &MonoType::Int);

        assert!(result.is_ok());
        assert!(errors.is_empty());
        assert_eq!(local_env.lookup("x"), Some(&MonoType::Int));
    }

    #[test]
    fn test_pattern_literal_match() {
        let type_env = TypeEnv::new();
        let mut local_env = LocalEnv::new();
        let mut errors = Vec::new();

        let mut checker = PatternChecker::new(&type_env, &mut local_env, &mut errors);

        let pattern = Pattern::Literal(Literal::Int(42), Span::new(FileId(0), 0, 2));
        let result = checker.check_pattern(&pattern, &MonoType::Int);

        assert!(result.is_ok());
        assert!(errors.is_empty());
    }

    #[test]
    fn test_pattern_literal_mismatch() {
        let type_env = TypeEnv::new();
        let mut local_env = LocalEnv::new();
        let mut errors = Vec::new();

        let mut checker = PatternChecker::new(&type_env, &mut local_env, &mut errors);

        let pattern = Pattern::Literal(Literal::Int(42), Span::new(FileId(0), 0, 2));
        let result = checker.check_pattern(&pattern, &MonoType::String);

        assert!(result.is_err());
        assert_eq!(errors.len(), 1);
        assert!(matches!(errors[0], TypeError::TypeMismatch { .. }));
    }

    #[test]
    fn test_exhaustiveness_with_wildcard() {
        let mut type_env = TypeEnv::new();
        let type_id = type_env.add_type(TypeDef::Sum {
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
                    fields: vec![MonoType::Int],
                    tag: 1,
                },
            ],
            doc: None,
        });

        let scrut_ty = MonoType::named(type_id);
        let arms = vec![CaseArm {
            pattern: Pattern::Wildcard(Span::new(FileId(0), 0, 1)),
            body: crate::syntax::ast::Expr::new(
                crate::syntax::ast::ExprId(0),
                crate::syntax::ast::ExprKind::Literal(Literal::Int(0)),
                Span::new(FileId(0), 0, 1),
            ),
            span: Span::new(FileId(0), 0, 1),
        }];

        let mut errors = Vec::new();
        let result = PatternChecker::check_exhaustiveness(
            &type_env,
            &mut errors,
            &scrut_ty,
            &arms,
            Span::new(FileId(0), 0, 1),
        );

        assert!(result.is_ok());
        assert!(errors.is_empty());
    }

    #[test]
    fn test_exhaustiveness_missing_variant() {
        let mut type_env = TypeEnv::new();
        let type_id = type_env.add_type(TypeDef::Sum {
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
                    fields: vec![MonoType::Int],
                    tag: 1,
                },
            ],
            doc: None,
        });

        let scrut_ty = MonoType::named(type_id);
        let arms = vec![CaseArm {
            pattern: Pattern::Variant {
                type_name: None,
                name: "None".to_string(),
                fields: vec![],
                span: Span::new(FileId(0), 0, 4),
            },
            body: crate::syntax::ast::Expr::new(
                crate::syntax::ast::ExprId(0),
                crate::syntax::ast::ExprKind::Literal(Literal::Int(0)),
                Span::new(FileId(0), 0, 1),
            ),
            span: Span::new(FileId(0), 0, 1),
        }];

        let mut errors = Vec::new();
        let result = PatternChecker::check_exhaustiveness(
            &type_env,
            &mut errors,
            &scrut_ty,
            &arms,
            Span::new(FileId(0), 0, 1),
        );

        assert!(result.is_err());
        assert_eq!(errors.len(), 1);
        assert!(matches!(errors[0], TypeError::NonExhaustiveMatch { .. }));
    }

    #[test]
    fn test_pattern_tuple_binds_elements() {
        let type_env = TypeEnv::new();
        let mut local_env = LocalEnv::new();
        let mut errors = Vec::new();

        let mut checker = PatternChecker::new(&type_env, &mut local_env, &mut errors);

        let pattern = Pattern::Tuple(
            vec![
                Pattern::Ident("a".to_string(), Span::new(FileId(0), 0, 1)),
                Pattern::Ident("b".to_string(), Span::new(FileId(0), 1, 2)),
            ],
            Span::new(FileId(0), 0, 2),
        );
        let expected = MonoType::Named {
            type_id: TUPLE2_TYPE_ID,
            args: vec![MonoType::Int, MonoType::Int],
        };
        let result = checker.check_pattern(&pattern, &expected);

        assert!(result.is_ok());
        assert!(errors.is_empty());
        assert_eq!(local_env.lookup("a"), Some(&MonoType::Int));
        assert_eq!(local_env.lookup("b"), Some(&MonoType::Int));
    }

    #[test]
    fn test_pattern_tuple_element_type_flows_to_binding() {
        let type_env = TypeEnv::new();
        let mut local_env = LocalEnv::new();
        let mut errors = Vec::new();

        let mut checker = PatternChecker::new(&type_env, &mut local_env, &mut errors);

        let pattern = Pattern::Tuple(
            vec![
                Pattern::Ident("a".to_string(), Span::new(FileId(0), 0, 1)),
                Pattern::Ident("b".to_string(), Span::new(FileId(0), 1, 2)),
            ],
            Span::new(FileId(0), 0, 2),
        );
        let expected = MonoType::Named {
            type_id: TUPLE2_TYPE_ID,
            args: vec![MonoType::Int, MonoType::String],
        };
        let result = checker.check_pattern(&pattern, &expected);

        assert!(result.is_ok());
        assert!(errors.is_empty());
        // Each element must get its own distinct type, not a shared one.
        assert_eq!(local_env.lookup("a"), Some(&MonoType::Int));
        assert_eq!(local_env.lookup("b"), Some(&MonoType::String));
    }

    #[test]
    fn test_pattern_tuple_arity_mismatch() {
        let type_env = TypeEnv::new();
        let mut local_env = LocalEnv::new();
        let mut errors = Vec::new();

        let mut checker = PatternChecker::new(&type_env, &mut local_env, &mut errors);

        // Pattern has 3 elements, but the scrutinee is a Tuple2.
        let pattern = Pattern::Tuple(
            vec![
                Pattern::Ident("a".to_string(), Span::new(FileId(0), 0, 1)),
                Pattern::Ident("b".to_string(), Span::new(FileId(0), 1, 2)),
                Pattern::Ident("c".to_string(), Span::new(FileId(0), 2, 3)),
            ],
            Span::new(FileId(0), 0, 3),
        );
        let expected = MonoType::Named {
            type_id: TUPLE2_TYPE_ID,
            args: vec![MonoType::Int, MonoType::Int],
        };
        let result = checker.check_pattern(&pattern, &expected);

        assert!(result.is_err());
        assert_eq!(errors.len(), 1);
        assert!(matches!(
            errors[0],
            TypeError::WrongArity {
                expected: 2,
                actual: 3,
                ..
            }
        ));
    }

    #[test]
    fn test_pattern_tuple_against_non_tuple_type_mismatches() {
        let type_env = TypeEnv::new();
        let mut local_env = LocalEnv::new();
        let mut errors = Vec::new();

        let mut checker = PatternChecker::new(&type_env, &mut local_env, &mut errors);

        let pattern = Pattern::Tuple(
            vec![
                Pattern::Ident("a".to_string(), Span::new(FileId(0), 0, 1)),
                Pattern::Ident("b".to_string(), Span::new(FileId(0), 1, 2)),
            ],
            Span::new(FileId(0), 0, 2),
        );
        let result = checker.check_pattern(&pattern, &MonoType::Int);

        assert!(result.is_err());
        assert_eq!(errors.len(), 1);
        assert!(matches!(errors[0], TypeError::TypeMismatch { .. }));
    }

    #[test]
    fn test_exhaustiveness_tuple_irrefutable_arm_is_exhaustive() {
        let type_env = TypeEnv::new();
        let scrut_ty = MonoType::Named {
            type_id: TUPLE2_TYPE_ID,
            args: vec![MonoType::Int, MonoType::Int],
        };

        // (a, b) — fully irrefutable tuple arm covers every case.
        let arms = vec![CaseArm {
            pattern: Pattern::Tuple(
                vec![
                    Pattern::Ident("a".to_string(), Span::new(FileId(0), 0, 1)),
                    Pattern::Ident("b".to_string(), Span::new(FileId(0), 1, 2)),
                ],
                Span::new(FileId(0), 0, 2),
            ),
            body: crate::syntax::ast::Expr::new(
                crate::syntax::ast::ExprId(0),
                crate::syntax::ast::ExprKind::Literal(Literal::Int(0)),
                Span::new(FileId(0), 0, 1),
            ),
            span: Span::new(FileId(0), 0, 1),
        }];

        let mut errors = Vec::new();
        let result = PatternChecker::check_exhaustiveness(
            &type_env,
            &mut errors,
            &scrut_ty,
            &arms,
            Span::new(FileId(0), 0, 1),
        );

        assert!(result.is_ok());
        assert!(errors.is_empty());
    }

    #[test]
    fn test_exhaustiveness_tuple_refutable_only_is_non_exhaustive() {
        let type_env = TypeEnv::new();
        let scrut_ty = MonoType::Named {
            type_id: TUPLE2_TYPE_ID,
            args: vec![MonoType::Int, MonoType::Int],
        };

        // (1, b) — the literal element makes this arm refutable, and there's
        // no wildcard/irrefutable arm to cover the rest.
        let arms = vec![CaseArm {
            pattern: Pattern::Tuple(
                vec![
                    Pattern::Literal(Literal::Int(1), Span::new(FileId(0), 0, 1)),
                    Pattern::Ident("b".to_string(), Span::new(FileId(0), 1, 2)),
                ],
                Span::new(FileId(0), 0, 2),
            ),
            body: crate::syntax::ast::Expr::new(
                crate::syntax::ast::ExprId(0),
                crate::syntax::ast::ExprKind::Literal(Literal::Int(0)),
                Span::new(FileId(0), 0, 1),
            ),
            span: Span::new(FileId(0), 0, 1),
        }];

        let mut errors = Vec::new();
        let result = PatternChecker::check_exhaustiveness(
            &type_env,
            &mut errors,
            &scrut_ty,
            &arms,
            Span::new(FileId(0), 0, 1),
        );

        assert!(result.is_err());
        assert_eq!(errors.len(), 1);
        assert!(matches!(errors[0], TypeError::NonExhaustiveMatch { .. }));
    }
}
