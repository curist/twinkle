#!/usr/bin/env python3
"""Checks that the tests notice mistakes in what Wasm files have in place of the checked instructions, see
`boot/compiler/codegen/checked_arithmetic.tw`.

    python3 tools/checked_arithmetic_mistakes.py [--compiler TWK] [--jobs N] [NAME ...]

Each mistake is one change in a copy of the compiler, and one of the tests below has to fail with it. NAME chooses the mistakes
whose name contains it. See `compiler_mistakes.py`.
"""
import sys

sys.dont_write_bytecode = True
import compiler_mistakes

CHECKS = 'compiler/codegen/checked_arithmetic.tw'

SUITES = ['checked_arithmetic']

SUM = '[read(a), .I64Xor, .LocalGet(r), read(b), .I64Xor, .I64And, .I64Const(0), .I64LtS]'
DIFFERENCE = '[read(a), .I64Xor, read(a), read(b), .I64Xor, .I64And, .I64Const(0), .I64LtS]'
RANGE = '[.I64Const(most - least), read(x), .I64Const(least), .I64Sub, .I64LtU]'
LARGE = '[read(x), .I32WrapI64, .I64ExtendI32S, read(x), .I64Ne]'
DIVIDES = '[.LocalGet(r), .LocalGet(a), .I64DivS, .LocalGet(b), .I64Ne]'

# Name, file, the text to change, and what it becomes.
MISTAKES = [
    ('a sum is never wrong', CHECKS, SUM, SUM.replace('I64LtS', 'I64GtS')),
    ('a sum is wrong if one operand has another sign', CHECKS, SUM, SUM.replace('I64And', 'I64Or')),
    ('a difference is checked like a sum', CHECKS, DIFFERENCE, DIFFERENCE.replace('read(a), read(b)', '.LocalGet(r), read(b)')),
    ('a difference is wrong if one sign is another', CHECKS, DIFFERENCE, DIFFERENCE.replace('I64And', 'I64Or')),
    ('a constant leads the other way', CHECKS, 'past(a, n > 0, n)', 'past(a, n < 0, n)'),
    ('a constant that is taken away leads the other way', CHECKS, 'past(a, n < 0, n)', 'past(a, n > 0, n)'),
    ('the constant on the left of a sum leads the other way', CHECKS, 'past(b, n > 0, n)', 'past(b, n < 0, n)'),
    ('from a constant that is not below zero', CHECKS, '[read(b), .I64And, .I64Const(0), .I64LtS]', '[read(b), .I64Or, .I64Const(0), .I64LtS]'),
    ('from a constant below zero', CHECKS, '[read(b), .I64Or, .I64Const(0), .I64GeS]', '[read(b), .I64And, .I64Const(0), .I64GeS]'),
    ('zero counts as below zero', CHECKS, '_) => if n >= 0 {', '_) => if n > 0 {'),
    ('the range for a factor is one too small', CHECKS, RANGE, RANGE.replace('most - least', 'most - least - 1')),
    ('the range for a factor is one too large', CHECKS, RANGE, RANGE.replace('most - least', 'most - least + 1')),
    ('the range for a factor is compared with a sign', CHECKS, RANGE, RANGE.replace('LtU', 'LtS')),
    ('the range for a factor below zero has its ends the wrong way', CHECKS, '(largest / n, smallest / n)', '(smallest / n, largest / n)'),
    ('a factor of -1 always fits', CHECKS, '.I64Const(smallest), .I64Eq]\n  }', '.I64Const(smallest), .I64LtS]\n  }'),
    ('numbers without a sign in 32 bits count as small', CHECKS, LARGE, LARGE.replace('ExtendI32S', 'ExtendI32U')),
    ('only one operand has to be small', CHECKS, 'append(.I32Or)', 'append(.I32And)'),
    ('the product of large numbers always fits', CHECKS, DIVIDES, '[.I32Const(0)]'),
    ('zero is divided by', CHECKS, '[.I64Const(0), .Return]', '[]'),
    ('-1 times the smallest fits', CHECKS, '[.LocalGet(b), .I64Const(smallest), .I64Eq]', '[.I32Const(0)]'),
    ('the wrong number is given on', CHECKS, 'stops([.LocalGet(r), read(b)', 'stops([.LocalGet(r), read(a)'),
    ('the operands of a product are swapped', CHECKS, '[read(a), read(b), stop]', '[read(b), read(a), stop]'),
    ('the function for large numbers swaps them', CHECKS, '[.LocalGet(a), .LocalGet(b), .Call(int', '[.LocalGet(b), .LocalGet(a), .Call(int'),
    ('the result goes at once to a variable that is read again', CHECKS, 'a == .Local(l) or b == .Local(l)', 'false'),
    ('a further variable is used twice', CHECKS, 'for taken.contains(.Local(w.first + i))', 'for false'),
    ('what is in a block is left as it is', CHECKS, '.Block(_, _, inner) => inner.any(has_checked)', '.Block(_, _, _) => false'),
]

if __name__ == '__main__':
    sys.exit(compiler_mistakes.main(__doc__, SUITES, MISTAKES))
