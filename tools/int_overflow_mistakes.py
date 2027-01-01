#!/usr/bin/env python3
"""Checks that the tests notice mistakes in which additions, subtractions and multiplications stop the program, and in what it says then.
How Wasm files check them is for `checked_arithmetic_mistakes.py`, and how C does for `native/int_overflow_check.py`.

    python3 tools/int_overflow_mistakes.py [--compiler TWK] [--jobs N] [NAME ...]

See `compiler_mistakes.py`.
"""
import sys

sys.dont_write_bytecode = True
import compiler_mistakes

EMIT = 'compiler/codegen/emit.tw'
FOLD = 'compiler/opt/const_fold.tw'
USES = 'compiler/opt/use_count.tw'
LOOPS = 'compiler/lower_core/iteration.tw'
RUNS = 'compiler/codegen/access_runs.tw'
WORDS = 'compiler/codegen/runtime/int_overflow.tw'

TESTS = ['task_checks', 'tests/programs/int_overflow.tw', 'tests/programs/number_rules.tw', 'tests/compiler/access_runs.tw']

# Name, file, the text to change, and what it becomes.
MISTAKES = [
    *((f'{op} wraps', EMIT, f'    .{op} => .I64{op}Checked,', f'    .{op} => .I64{op},') for op in ('Add', 'Sub', 'Mul')),
    ('a negation wraps', EMIT, 'append(.I64SubChecked)', 'append(.I64Sub)'),
    *((f'the compiler computes a constant {op} that wraps', FOLD, f'a.checked_{op}(b).map(int_atom)', f'.Some(.ALitInt(a.wrapping_{op}(b)))')
      for op in ('add', 'sub', 'mul')),
    ('the compiler negates a constant that wraps', FOLD, '0.checked_sub(n).map(int_atom)', '.Some(.ALitInt(0.wrapping_sub(n)))'),
    *((f'{op} is left out if nobody reads its result', USES, f'        .{op} => false,', f'        .{op} => true,') for op in ('Add', 'Sub', 'Mul')),
    ('a negation is left out if nobody reads its result', USES, '    .AUnOp(.Neg, _, .Int) => false,', '    .AUnOp(.Neg, _, .Int) => true,'),
    ('a loop over a range stops the program at the end of the numbers', LOOPS,
     '      .WrappingAdd,\n      record_get_expr(range_local, start_fid', '      .Add,\n      record_get_expr(range_local, start_fid'),
    ('the look for a wrap stops the program', LOOPS, '.WrappingSub, current_value, step_value', '.Sub, current_value, step_value'),
    ('an index stops the program ahead of its turn', RUNS, '.ABinOp(b.wrapping(), list[0], list[1], .Int)', '.ABinOp(b, list[0], list[1], .Int)'),
    ('a negated index stops the program ahead of its turn', RUNS, '.AUnOp(.Neg, _, .Int) => .ABinOp(.WrappingSub,', '.AUnOp(.Neg, _, .Int) => .ABinOp(.Sub,'),
    ('the message about a sum has the sum', WORDS, '[result, b, .I64Sub], "+"', '[result], "+"'),
    ('the message about a difference has the difference', WORDS, '[result, b, .I64Add], "-"', '[result], "-"'),
    ('the message about a product has the wrong sign', WORDS, 'stop(mul_NAME, [a], "*")', 'stop(mul_NAME, [a], "+")'),
]

if __name__ == '__main__':
    sys.exit(compiler_mistakes.main(__doc__, TESTS, MISTAKES))
