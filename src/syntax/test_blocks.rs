//! `test "name" { … }`: stage0 makes no program with tests, so it only reads over them. What a
//! file with tests may not have, the compiler in boot/ checks.

use std::collections::{HashMap, HashSet};
use std::ops::Range;

use super::ast::{ImportDecl, ImportItem, Item, Pattern, Stmt};
use super::tokens::{Token, TokenKind};

/// Whether a test starts at the first token: the word with a string behind it on its line.
pub fn starts_test(tokens: &[Token]) -> bool {
    matches!(tokens, [word, name, ..]
        if word.kind == TokenKind::Ident
            && word.text == "test"
            && matches!(name.kind, TokenKind::StringLit | TokenKind::StringStart)
            && !name.preceded_by_newline)
}

/// The methods that syntax such as `==` or `"${x}"` calls, so that nothing names them. The
/// compiler in boot/ has them in `contracts.tw`.
const CALLED_BY_SYNTAX: [&str; 9] = [
    "to_string",
    "eq",
    "compare",
    "len",
    "at",
    "set_at",
    "append",
    "iter",
    "slice",
];

/// Drop the imports and private declarations that only tests use. `tests` and `places` are where
/// the tests and the items stand among the tokens of the file. In doubt something stays: a use is any
/// place with the same word.
pub fn drop_what_tests_need(
    items: Vec<Item>,
    tokens: &[Token],
    tests: &[Range<usize>],
    places: &[Range<usize>],
) -> Vec<Item> {
    if tests.is_empty() || items.len() != places.len() {
        return items;
    }

    let names: Vec<Option<String>> = items.iter().map(private_name).collect();
    let types: HashSet<&str> = items
        .iter()
        .filter_map(|item| match item {
            Item::TypeDecl(decl) => Some(decl.name.as_str()),
            _ => None,
        })
        .collect();
    // Behind a dot it is a field, a method or a member of a module, and so no import.
    let words = |range: &Range<usize>| -> Vec<Word> {
        range
            .clone()
            .filter(|&i| tokens[i].kind == TokenKind::Ident)
            .map(|i| Word {
                text: tokens[i].text.as_str(),
                is_member: i > 0 && tokens[i - 1].kind == TokenKind::Dot,
            })
            .collect()
    };
    let used: Vec<Vec<Word>> = places.iter().map(&words).collect();

    // A method that syntax calls is used by the types of the module that it is about. If there is
    // none, nothing tells whether it is used.
    let mut always = vec![false; items.len()];
    let mut methods_of: HashMap<&str, Vec<usize>> = HashMap::new();
    for (i, item) in items.iter().enumerate() {
        let Item::Function(decl) = item else {
            continue;
        };
        if CALLED_BY_SYNTAX.contains(&decl.name.as_str()) {
            let own: Vec<&Word> = used[i]
                .iter()
                .filter(|word| types.contains(word.text))
                .collect();
            always[i] = own.is_empty();
            for word in own {
                methods_of.entry(word.text).or_default().push(i);
            }
        }
    }

    let is_named = |i: usize, word: Word| {
        names[i].as_deref() == Some(word.text)
            && (!word.is_member || matches!(items[i], Item::Function(_)))
    };
    let leads_to = |word: Word| -> Vec<usize> {
        let methods = methods_of.get(word.text).into_iter().flatten().copied();
        let named = (0..items.len()).filter(|&i| is_named(i, word));
        named.chain(methods).collect()
    };
    let (in_tests, from_tests) = reached(tests.iter().flat_map(&words).collect(), &used, &leads_to);
    let roots: Vec<usize> = (0..items.len())
        .filter(|&i| !matches!(items[i], Item::Import(_)))
        .filter(|&i| names[i].is_none() || always[i] || !from_tests.contains(&i))
        .collect();
    let (in_rest, mut needed) = reached(
        roots
            .iter()
            .flat_map(|&i| used[i].iter().copied())
            .collect(),
        &used,
        &leads_to,
    );
    needed.extend(roots);
    let is_out: Vec<bool> = (0..items.len()).map(|i| !needed.contains(&i)).collect();
    let only_in_tests = |text: &str| {
        let word = Word {
            text,
            is_member: false,
        };
        in_tests.contains(&word) && !in_rest.contains(&word)
    };

    let mut left = Vec::new();
    for (item, is_out) in items.iter().zip(is_out) {
        match item {
            Item::Import(decl) => {
                left.extend(without(decl.clone(), only_in_tests).map(Item::Import))
            }
            item if !is_out => left.push(item.clone()),
            _ => {}
        }
    }
    left
}

/// All words and items that one gets to from some words. `used` has the words of each item.
fn reached<'a>(
    from: Vec<Word<'a>>,
    used: &[Vec<Word<'a>>],
    leads_to: impl Fn(Word<'a>) -> Vec<usize>,
) -> (HashSet<Word<'a>>, HashSet<usize>) {
    let mut seen = HashSet::new();
    let mut found = HashSet::new();
    let mut next = from;
    while let Some(word) = next.pop() {
        if seen.insert(word) {
            for i in leads_to(word) {
                if found.insert(i) {
                    next.extend(&used[i]);
                }
            }
        }
    }
    (seen, found)
}

#[derive(Clone, Copy, PartialEq, Eq, Hash)]
struct Word<'a> {
    text: &'a str,
    is_member: bool,
}

/// The name of an item that only its own module can use.
fn private_name(item: &Item) -> Option<String> {
    match item {
        Item::TypeDecl(decl) if !decl.is_pub => Some(decl.name.clone()),
        Item::Function(decl) if !decl.is_pub => Some(decl.name.clone()),
        Item::Stmt(Stmt::Let {
            pattern: Pattern::Ident(name, _),
            is_pub: false,
            ..
        }) => Some(name.clone()),
        _ => None,
    }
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
    fn private_declarations_for_tests_are_left_out() {
        let source = r#"
use a.heavy
use a.light
type Case = .{ n: Int }
type Shown = .{ n: Int }
fn eq(a: Case, b: Case) Bool { heavy.same(a, b) }
fn to_string(s: Shown) String { light.text(s) }
limit := heavy.limit
fn help() { again(limit) }
fn again(n: Int) { help() }
fn both() { }
fn by_dot(s: Shown) { }
fn unused() { }
pub fn f(s: Shown) { both() s.by_dot() }
test "a" { x: Case = .{ n: 1 } help() both() to_string(x) by_dot(x) }
"#;
        let names = parse_source(source, "test.tw")
            .map(|(file, _)| {
                let kept = file.items.iter().filter_map(|item| match item {
                    super::Item::Import(decl) => Some(decl.module_name().to_string()),
                    super::Item::Function(decl) => Some(decl.name.clone()),
                    item => super::private_name(item),
                });
                kept.collect::<Vec<_>>().join(" ")
            })
            .map_err(|e| e.to_string());
        assert_eq!(
            names.as_deref(),
            Ok("light Shown to_string both by_dot unused f")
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
