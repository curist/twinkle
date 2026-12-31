#!/usr/bin/env python3
"""Checks that the tests notice mistakes in how an index and a number of 32 bits are checked, see `is_below` in `emit/arrays.tw`
and `emit_checked_i32_narrow` in `emit.tw`.

    python3 tools/index_checks_mistakes.py [--compiler TWK] [--jobs N] [NAME ...]

Each mistake is one change in a copy of the compiler, and one of the tests below has to fail with it. NAME chooses the mistakes
whose name contains it. See `compiler_mistakes.py`.
"""
import sys

sys.dont_write_bytecode = True
import compiler_mistakes

ARRAYS = 'compiler/codegen/emit/arrays.tw'
EMIT = 'compiler/codegen/emit.tw'

SUITES = ['native_ssa', 'tests/programs/number_rules.tw']

BELOW = 'index.concat(length).concat([.I64ExtendI32U, .I64LtU])'
FITS = '[.I64Const(2147483648), .I64LtU, .If(.None, [], [.Unreachable])]'

# Name, file, the text to change, and what it becomes.
MISTAKES = [
    ('an index is compared with a sign', ARRAYS, BELOW, BELOW.replace('LtU', 'LtS')),
    ('the length counts as an index', ARRAYS, BELOW, 'index.concat(length).concat([.I64ExtendI32U, .I64GtS, .I32Eqz])'),
    ('an index is cut to 32 bits before it is compared', ARRAYS, BELOW, 'index.append(.I32WrapI64).concat(length).append(.I32LtU)'),
    ('a number for the runtime is compared with a sign', EMIT, FITS, FITS.replace('LtU', 'LtS')),
    ('2^31 counts as a number for the runtime', EMIT, FITS, FITS.replace('2147483648', '2147483649')),
    ('the largest number for the runtime is missing', EMIT, FITS, FITS.replace('2147483648', '2147483647')),
    ('a number for the runtime is cut before it is compared', EMIT, FITS,
     '[.I32WrapI64, .I64ExtendI32U, .I64Const(2147483648), .I64LtU, .If(.None, [], [.Unreachable])]'),
]

if __name__ == '__main__':
    sys.exit(compiler_mistakes.main(__doc__, SUITES, MISTAKES))
