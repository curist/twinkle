//! Default values of fields: `port: Int = 8080` in the declaration of a record.
//!
//! Each one becomes a function without parameters in the module of the type, which a literal without
//! the field calls. Its name has the path of the module, so that it is the same everywhere.

use super::ast::{
    Block, FieldDefault, FunctionDecl, Item, RecordField, SourceFile, Stmt, Type, TypeDecl,
    TypeDef, TypeParam,
};

/// No identifier in a source can begin like this.
const PREFIX: &str = "default ";

impl FunctionDecl {
    /// Whether it computes the default of a field
    pub fn is_field_default(&self) -> bool {
        self.name.starts_with(PREFIX)
    }
}

/// Add the functions for the defaults to the module at `path`.
pub(super) fn declare(source_file: &mut SourceFile, path: &str) {
    let mut functions = Vec::new();
    for item in &mut source_file.items {
        if let Item::TypeDecl(decl) = item {
            declare_of_type(decl, path, &mut functions);
        }
    }
    source_file.items.extend(functions);
}

fn declare_of_type(decl: &mut TypeDecl, path: &str, functions: &mut Vec<Item>) {
    let params = &decl.type_params;
    match &mut decl.definition {
        TypeDef::Record { fields } => {
            declare_of_fields(&format!("{path} {}", decl.name), params, fields, functions);
        }
        TypeDef::Sum { variants } => {
            for variant in variants {
                if let [Type::Record { fields, .. }] = variant.fields.as_mut_slice() {
                    let record = format!("{path} {}.{}", decl.name, variant.name);
                    declare_of_fields(&record, params, fields, functions);
                }
            }
        }
        TypeDef::Alias { .. } => {}
    }
}

fn declare_of_fields(
    record: &str,
    type_params: &[TypeParam],
    fields: &mut [RecordField],
    functions: &mut Vec<Item>,
) {
    for field in fields {
        let Some(FieldDefault::Written(value)) = field.default.take() else {
            continue;
        };
        let name = format!("{PREFIX}{record}.{}", field.name);
        functions.push(Item::Function(FunctionDecl {
            is_pub: false,
            doc: None,
            name: name.clone(),
            type_params: type_params.to_vec(),
            params: vec![],
            return_type: Some(field.ty.clone()),
            body: Block {
                span: value.span,
                stmts: vec![Stmt::Expr(*value)],
            },
            span: field.span,
        }));
        field.default = Some(FieldDefault::Function(name));
    }
}
