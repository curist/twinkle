//! `test "name" { … }`: stage0 makes no program with tests, so it only reads over them. What a
//! file with tests may not have, the compiler in boot/ checks.

use std::collections::HashSet;
use std::ops::Range;

use super::ast::{ImportDecl, ImportItem, Item};
use super::tokens::{Token, TokenKind};

/// Whether a test starts at the first token: the word with a string behind it on its line.
pub fn starts_test(tokens: &[Token]) -> bool {
    matches!(tokens, [word, name, ..]
        if word.kind == TokenKind::Ident
            && word.text == "test"
            && matches!(name.kind, TokenKind::StringLit | TokenKind::StringStart)
            && !name.preceded_by_newline)
}

/// Drop the imports that only tests use. `tests` and `imports` are where these stand among the
/// tokens of the file.
pub fn drop_imports_for_tests(
    items: Vec<Item>,
    tokens: &[Token],
    tests: &[Range<usize>],
    imports: &[Range<usize>],
) -> Vec<Item> {
    if tests.is_empty() {
        return items;
    }

    let mut in_tests = HashSet::new();
    let mut in_rest = HashSet::new();
    for (i, token) in tokens.iter().enumerate() {
        // Behind a dot it is a field, a method or a member of a module.
        let is_member = i > 0 && tokens[i - 1].kind == TokenKind::Dot;
        let is_import = imports.iter().any(|range| range.contains(&i));
        if token.kind != TokenKind::Ident || is_member || is_import {
            continue;
        }
        if tests.iter().any(|range| range.contains(&i)) {
            in_tests.insert(token.text.as_str());
        } else {
            in_rest.insert(token.text.as_str());
        }
    }
    let only_in_tests = |name: &str| in_tests.contains(name) && !in_rest.contains(name);

    items
        .into_iter()
        .filter_map(|item| match item {
            Item::Import(decl) => without(decl, only_in_tests).map(Item::Import),
            item => Some(item),
        })
        .collect()
}

fn without(mut decl: ImportDecl, is_out: impl Fn(&str) -> bool) -> Option<ImportDecl> {
    let Some(items) = &mut decl.items else {
        return (!is_out(decl.module_name())).then_some(decl);
    };
    items.retain(|item| match item {
        ImportItem::Value { name, alias, .. } | ImportItem::Type { name, alias, .. } => {
            !is_out(alias.as_ref().unwrap_or(name))
        }
    });
    (!items.is_empty()).then_some(decl)
}

#[cfg(test)]
mod tests {
    use crate::syntax::parse_source;

    fn items_of(source: &str) -> Result<String, String> {
        parse_source(source, "test.tw")
            .map(|(file, _)| {
                file.items
                    .iter()
                    .map(|item| match item {
                        super::Item::Import(decl) => match &decl.items {
                            None => decl.module_name().to_string(),
                            Some(items) => format!("{} of {}", items.len(), decl.module_name()),
                        },
                        super::Item::Stmt(_) => "statement".to_string(),
                        _ => "declaration".to_string(),
                    })
                    .collect::<Vec<_>>()
                    .join(", ")
            })
            .map_err(|e| e.to_string())
    }

    #[test]
    fn tests_and_their_imports_are_left_out() {
        let source = r#"
use a.both
use a.tests
use a.unused
use a.rest as r
use a.list.{x, y, Z as W}
use a.gone.{v}

fn f() { both.g(r.tests, y) }
test "one ${W}" { tests.t(both.g(), x, "${v}") }
test r"two \d"
{ return }
"#;
        assert_eq!(
            items_of(source).as_deref(),
            Ok("both, unused, r, 1 of list, declaration")
        );
    }

    #[test]
    fn test_is_a_name_everywhere_else() {
        for (source, items) in [
            ("test := 1\ntest", "statement, statement"),
            (
                "fn test(test: Int) { test }\ntest(\"a\")",
                "declaration, statement",
            ),
            ("test\n\"a\"", "statement, statement"),
            ("fn f() String { test \"a\" }", "declaration"),
            ("pub test := 1", "statement"),
        ] {
            assert_eq!(items_of(source).as_deref(), Ok(items), "{source}");
        }
    }

    #[test]
    fn a_test_without_a_block_is_an_error() {
        assert!(items_of("test \"a\"\nx := 1").is_err());
        assert!(items_of("test \"a\" {").is_err());
    }
}
