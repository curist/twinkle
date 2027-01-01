#!/usr/bin/env python3
"""Checks that the tests notice mistakes in how a declared type without variants is refused.

    python3 tools/no_variants_mistakes.py [--compiler TWK] [--jobs N] [NAME ...]

NAME chooses the mistakes whose name contains it. See `compiler_mistakes.py`.
"""
import sys

sys.dont_write_bytecode = True
import compiler_mistakes

RESOLVER = 'compiler/resolver.tw'
CHECKER = 'compiler/checker.tw'
COVERAGE = 'compiler/case_coverage.tw'

SUITES = ['tests/programs/no_variants.tw', 'tests/programs/case_coverage.tw']

# Name, file, the text to change, and what it becomes.
MISTAKES = [
    ('a type without variants is fine', RESOLVER, 'if variants.len() == 0 {', 'if false {'),
    ('its uses get errors too', RESOLVER, '.Alias(decl.name, type_params, .ErrorType)', '.Sum(decl.name, type_params, [])'),
    ('nothing is said about it', RESOLVER, 'diags.concat(no_variants(decl))', 'diags'),
    ('a reserved name gets a second error', RESOLVER,
     'if is_reserved_type_name(decl.name) {\n    return []', 'if false {\n    return []'),
    ('a `case` on a `Never` needs an arm', CHECKER,
     '// The value never exists.\n  case ty {\n    .MetaVar(_) => return diags,', '// The value never exists.\n  case ty {\n    .MetaVar(_) => {},'),
    ('a variant with a `Never` needs an arm', COVERAGE, 'c.payloads.contains(.Never)', 'false'),
]

if __name__ == '__main__':
    sys.exit(compiler_mistakes.main(__doc__, SUITES, MISTAKES))
