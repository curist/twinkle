#!/usr/bin/env python3
"""Checks that the tests notice mistakes in the functions that say what is inside of a type or an operation.

    python3 tools/shared_walks_mistakes.py [--compiler TWK] [--jobs N] [NAME ...]

Each mistake is one change in a copy of the compiler: a part that one of these functions leaves out, or gives in another order.
NAME chooses the mistakes whose name contains it. See `compiler_mistakes.py`.
"""
import sys

sys.dont_write_bytecode = True
import compiler_mistakes

TYPES = 'compiler/mono_type.tw'
TYPE_UTIL = 'compiler/type_util.tw'
OPERATIONS = 'compiler/opt/analysis.tw'

SUITES = ['tests/compiler/parts_of_types.tw']

# Name, file, the text to change, and what it becomes.
MISTAKES = [
    # Types
    ('`map_parts` keeps the arguments of a named type', TYPES, '.Named(tid, args.map(f))', 'ty'),
    ('`map_parts` keeps the keys of a dict', TYPES, '.Dict(f(k), f(v))', '.Dict(k, f(v))'),
    ('`map_parts` keeps the result of a function', TYPES, '.Function(params.map(f), f(ret))', '.Function(params.map(f), ret)'),
    ('`any_part` leaves out arguments', TYPES, 'args.any(f)', 'false'),
    ('`any_part` leaves out vectors', TYPES, '.Vector(inner) => f(inner),\n    .Dict(k, v) => f(k) or',
     '.Vector(_) => false,\n    .Dict(k, v) => f(k) or'),
    ('`any_part` leaves out the values of a dict', TYPES, 'f(k) or f(v)', 'f(k)'),
    ('`any_part` leaves out the result of a function', TYPES, 'params.any(f) or f(ret)', 'params.any(f)'),
    ('`any_part` leaves out the parameters of a function', TYPES, 'params.any(f) or f(ret)', 'f(ret)'),
    ('`any_part` leaves out options', TYPES,
     '.Optional(inner) => f(inner),\n    .Result(ok, err) => f(ok) or', '.Optional(_) => false,\n    .Result(ok, err) => f(ok) or'),
    ('`any_part` leaves out the value of a `Result`', TYPES, 'f(ok) or f(err)', 'f(err)'),
    ('`any_part` leaves out the error of a `Result`', TYPES, 'f(ok) or f(err)', 'f(ok)'),
    ('`type_parts` leaves out the error of a `Result`', TYPE_UTIL, '[ok, err]', '[ok]'),
    ('variables are only replaced at the top', TYPES,
     '    .Optional(inner) => .Optional(inner.subst_vars(known)),\n', '    .Optional(inner) => ty,\n'),
    ('type parameters are not replaced', TYPE_UTIL, 'if type_params.is_empty() {', 'if true {'),
    # Operations
    ('`bodies` leaves out `defer`', OPERATIONS, '.ADefer(body) => [body]', '.ADefer(_) => []'),
    ('`bodies` gives the branches in the wrong order', OPERATIONS, '[a, b]', '[b, a]'),
    ('`map_bodies` keeps the body of a loop', OPERATIONS, '.ALoop(f(body))', 'op'),
]

if __name__ == '__main__':
    sys.exit(compiler_mistakes.main(__doc__, SUITES, MISTAKES))
