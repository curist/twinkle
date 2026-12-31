#!/usr/bin/env python3
"""Checks that the test suite notices mistakes in how `;` is reported and taken out (docs/spec.md, "Lines and statements").

    python3 tools/semicolon_mistakes.py [NAME ...]
"""
import sys

import compiler_mistakes

SUITES = ['tests/programs/lines_and_statements.tw']
SEMICOLONS = 'compiler/parser/semicolons.tw'

MISTAKES = [
    ('a `;` is not reported', SEMICOLONS,
     'diagnostics = .append(not_used(token.span))', '{}'),
    ('a `;` is not read as a line break', SEMICOLONS,
     'breaks_line = true', 'breaks_line = false'),
    ('every token after a `;` begins a line', SEMICOLONS,
     '      token.preceded_by_newline = true\n      breaks_line = false\n', '      token.preceded_by_newline = true\n'),
    ('a `;` in a list is not read as a comma', SEMICOLONS,
     'if in_list and previous', 'if false and previous'),
    ('a `;` after a comma is one more comma', SEMICOLONS,
     'previous != .Comma and next', 'next'),
    ('a `;` before a comma is one more comma', SEMICOLONS,
     'next != .Comma and next', 'next'),
    ('one of several `;` in a list is not dropped', SEMICOLONS,
     'next != .Semi and !is_closer(next)', '!is_closer(next)'),
    ('a `;` at the end of a list is a comma', SEMICOLONS,
     ' and !is_closer(next) {', ' {'),
    ('the arms of a case are read as statements', SEMICOLONS,
     '.FatArrow => if open.len() > 0 {', '.FatArrow => if false {'),
    ('the fields of a record are read as statements', SEMICOLONS,
     'previous == .Dot or declares_type and previous == .Eq', 'declares_type and previous == .Eq'),
    ('the variants of a type are read as statements', SEMICOLONS,
     'previous == .Dot or declares_type and previous == .Eq', 'previous == .Dot'),
    ('a block after a type is read as its variants', SEMICOLONS,
     'if previous == .Eq or kind == .RBrace {', 'if kind == .RBrace {'),
    ('a block after an extern type is read as its variants', SEMICOLONS,
     'if previous == .Eq or kind == .RBrace {', 'if previous == .Eq {'),
    ('a closed bracket stays open', SEMICOLONS,
     'open = .drop_last()', '{}'),
]

if __name__ == '__main__':
    sys.exit(compiler_mistakes.main(__doc__, SUITES, MISTAKES))
