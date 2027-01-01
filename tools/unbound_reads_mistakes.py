#!/usr/bin/env python3
"""Checks that the tests notice mistakes in which reads of top-level variables are checked, as the variable may have no value yet.

    python3 tools/unbound_reads_mistakes.py [--compiler TWK] [--jobs N] [NAME ...]

Each mistake is one change in a copy of the compiler. NAME chooses the mistakes whose name contains it. See `compiler_mistakes.py`.
"""
import sys

sys.dont_write_bytecode = True
import compiler_mistakes

READS = 'compiler/codegen/unbound_reads.tw'

SUITES = ['tests/programs/unbound_reads.tw']

# Name, file, the text to change, and what it becomes.
MISTAKES = [
    ('nothing is checked', READS, '{ w.bound[sym].unwrap_or(first) >= first }', '{ false }'),
    ('everything is checked', READS, '{ w.bound[sym].unwrap_or(first) >= first }', '{ true }'),
    ('the variable that is bound next counts as bound', READS, '{ w.bound[sym].unwrap_or(first) >= first }', '{ w.bound[sym].unwrap_or(first) > first }'),
    ('nobody else calls a function that is a value', READS, '.TakesFunction(sym) => m.functions = .append(sym)', '.TakesFunction(_) => {}'),
    ('a function leads to no others', READS, 'waiting = .concat(m.functions)', 'waiting = .concat([])'),
    ('what is in a branch does not run', READS, 'w = .reach(m.functions)', 'w = .reach([])'),
    ('the files are not followed', READS, 'w.binds(f)\n    or', 'false and w.binds(f)\n    or'),
    ('the one that calls the files is not followed', READS, 'w.functions[sym].map(fn(callee) { w.binds(callee) }).unwrap_or(false)', 'false'),
    ('reads in loops stay without a check', READS, 'out = .append(.Loop(label, ty, checked))', 'out = .append(.Loop(label, ty, inner))'),
    ('a variable never counts as bound', READS, 'out = .append(.I32Const(1))', 'out = .append(.I32Const(0))'),
    ('a variable is bound from the start', READS, 'ty: .I32, init: [.I32Const(0)]', 'ty: .I32, init: [.I32Const(1)]'),
    ('the next statement is where a variable gets its value', READS, 'w.places[sym] = place', 'w.places[sym] = w.places.values().get(0).unwrap_or(place)'),
    ('all readers have one message', READS, 'key := "${sym} ${message}"', 'key := sym'),
    ('what records another type counts as a variable', READS, '!is_stale_flag(g.name)', 'true'),
]

if __name__ == '__main__':
    sys.exit(compiler_mistakes.main(__doc__, SUITES, MISTAKES))
