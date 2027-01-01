#!/usr/bin/env python3
"""Checks that the tests notice mistakes in which patterns take a variant without its name.

    python3 tools/variants_without_name_mistakes.py [--compiler TWK] [--jobs N] [NAME ...]

Each mistake is one change in a copy of the compiler: in what such a pattern is (`catch_alls.tw`), in which
modules are checked again to find them, or in who asks for them. NAME chooses the mistakes whose name contains it. See `compiler_mistakes.py`.
"""
import sys

sys.dont_write_bytecode = True
import compiler_mistakes

FIND = 'compiler/catch_alls.tw'
SEARCH = 'compiler/query/references.tw'

SUITES = ['tests/programs/variants_without_name.tw']

# Name, file, the text to change, and what it becomes.
MISTAKES = [
    # Which patterns these are
    ('a variable does not count', FIND, '.Ident(_) => true', '.Ident(_) => false'),
    ('no `_` counts', FIND, '.Wildcard => true', '.Wildcard => false'),
    ('only whole patterns count', FIND,
     'is_catch_all(pattern) or pattern.sub_patterns().any(has_catch_all)', 'is_catch_all(pattern)'),
    ('a `_` in a tuple does not count', 'compiler/ast.tw', '.Tuple(subs) => subs,\n    .Variant', '.Tuple(_) => [],\n    .Variant'),
    ('only the first of several patterns counts', FIND, 'for alternative, i in alternatives {', 'for alternative, i in alternatives.slice(0, 1) {'),
    ('the patterns before it with `|` do not matter', FIND, 'alternative, alternatives.slice(0, i)', 'alternative, []'),
    ('the arms before it do not matter', FIND, 'patterns.slice(0, i)', '[]'),
    ('its own arm counts as one before it', FIND, 'patterns.slice(0, i)', 'patterns.slice(0, i + 1)'),
    ('what another pattern takes counts too', FIND, 'ctx.in_pattern(pattern, left.filter(fn(p) { fits(pattern, p) }), ty)', 'ctx.in_pattern(pattern, left, ty)'),
    ('variants without an arm of their own are left out', FIND, 'if names.contains(name) {', 'if !names.contains(name) {'),
    ('only as many combinations as an error lists', FIND, 'max_missing := 10000', 'max_missing := 200'),
    ('the statements at the top of a module are left out', FIND,
     '.Stmt(stmt) => stmt.fold_stmt(found, in_expr, in_block)', '.Stmt(_) => found'),
    # Which modules can have one
    ('no module is looked at', SEARCH, 'if !may_have(parsed.module, named) {', 'if true {'),
    ('a `_` before all names is forgotten', FIND, '.Some(first) => is_catch_all(first.alternatives()[0])', '.Some(_) => false'),
    ('only a `_` before all names is thought of', FIND, 'p.span.contains(place.start())', 'false'),
    ('a `_` within a pattern is not thought of', FIND, 'and patterns.any(has_catch_all)', 'and patterns.any(is_catch_all)'),
    # Which of them take the variant
    ('the name does not matter', SEARCH, '!c.without.contains(variant) and ', ''),
    ('the enum does not matter', SEARCH, 'c.of_type == of_type\n          and ', ''),
    ('one pattern can be listed twice', SEARCH, ' and found.last().map(fn(l) { l.span }) != .Some(c.span)', ''),
    # Who asks
    ('a search never lists them', SEARCH, 'if target.role == .Declaration {', 'if false {'),
    ('a search always lists them', SEARCH, 'if target.role == .Declaration {', 'if true {'),
    ('a rename asks for them too', SEARCH,
     'for loc in sorted(places_of(snap, target.symbol_key)) {',
     'for loc in sorted(places_of(snap, target.symbol_key).concat(places_without_name(snap, target.symbol_key)).map(fn(l) { ReferenceLocation.{ uri: l.uri, span: l.span, name: target.name, role: l.role } })) {'),
]

if __name__ == '__main__':
    sys.exit(compiler_mistakes.main(__doc__, SUITES, MISTAKES))
