#!/usr/bin/env python3
"""Checks that the tests notice mistakes in the error for `|`, `&` and `^` between conditions.

    python3 tools/bits_of_bools_mistakes.py [--compiler TWK] [--jobs N] [NAME ...]

Each mistake is one change in a copy of the compiler: in when there is an error and how many, or in what an editor writes
instead. NAME chooses the mistakes whose name contains it. See `compiler_mistakes.py`.
"""
import sys

sys.dont_write_bytecode = True
import compiler_mistakes

CHECKER = 'compiler/checker.tw'
WORDS = 'lib/source/bits_of_bools.tw'

SUITES = ['tests/programs/bits_of_bools.tw']

MISTAKES = [
    ('conditions have the error of other types', CHECKER,
     'if is_between_bits(op) and are_conditions', 'if false and are_conditions'),
    ('two wrong operands are not one error', CHECKER,
     'or ctx.is_from_failed(left) and ctx.is_from_failed(right))', ')'),
    ('the error of an operand stays', CHECKER,
     'operators = .concat(inner.operators)\n        diags = .drop_last()', 'operators = .concat(inner.operators)'),
    ('an operand with an error gets another one', CHECKER,
     'if has_error and operators.len() == 1 {', 'if false {'),
    ('the result of a wrong operator is an `Int`', CHECKER,
     'if out.diags.len() > rr.diags.len() or ', 'if '),
    ('variants are checked as values', CHECKER,
     'if op == .BitOr and is_like_pattern(lhs)', 'if false and is_like_pattern(lhs)'),
    ('only short names are variants', CHECKER, '.Field(_, name) => name[0].is_upper(),', '.Field(_, _) => false,'),
    ('nobody knows of the `and` around it', CHECKER,
     'd.is_in_and = has_no_parentheses(operand)', 'd.is_in_and = false'),
    ('the parentheses that are there do not count', CHECKER,
     'd.is_in_and = has_no_parentheses(operand)', 'd.is_in_and = true'),
    ('`&` becomes `or`', WORDS, '"&" => "and",', '"&" => "or",'),
    ('`^` is replaced too', WORDS, 'if d.operators.any(fn(o) { o.text == "^" }) {', 'if false {'),
    ('a comment is changed', WORDS, 'if between.contains("//") {', 'if false {'),
]

if __name__ == '__main__':
    sys.exit(compiler_mistakes.main(__doc__, SUITES, MISTAKES))
