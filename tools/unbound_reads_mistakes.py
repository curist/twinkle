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
    ('null of the host is no value', READS, '.Ref(_, .Extern) => false', '.Ref(_, .Extern) => true'),
    ('reads in loops and branches stay without a check', READS, '.Loop(label, ty, inner) => out = .append(.Loop(label, ty, checked(inner, early)))',
     '.Loop(label, ty, inner) => out = .append(.Loop(label, ty, inner))'),
]

if __name__ == '__main__':
    sys.exit(compiler_mistakes.main(__doc__, SUITES, MISTAKES))
