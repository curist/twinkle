#!/usr/bin/env python3
"""Checks that the tests notice mistakes in the second versions of functions, which take the fields of
a record in place of the record.

    python3 tools/record_parameters_mistakes.py [--compiler TWK] [--jobs N] [NAME ...]

It works like `records_in_variables_mistakes.py`: each mistake is one change in a copy of the
compiler, and one of the suites below has to fail with it. Some change what a program prints, others
make a record that was not made before, or let a recursion fill the stack.
"""
import sys

sys.dont_write_bytecode = True
from records_in_variables_mistakes import PASS as WALK, main

VERSIONS = 'compiler/opt/record_parameters.tw'
SUITES = ['record_parameters_suite', 'records_in_variables_suite', 'fixture_output_suite']

# Name, file, the text to change, and what it becomes.
MISTAKES = [
    # A given record that is needed whole is another one, and is made again
    ('a record that is needed whole is taken by fields', VERSIONS,
     '{ !v.needed.has(n) }', '{ true or v.needed.has(n) }'),
    ('where ways meet it is forgotten that a record may be given', WALK,
     'r.given = given_of(recs)', 'r.given = []'),
    ('a loop does not know that a later round may have a given record', WALK,
     'w = .need_given(w.state.rec(j).given.filter(fn(n) { !old.given.contains(n) }))', ''),
    ('an update of a given record counts as given', WALK,
     '  r.body = w.body\n  r.given = []\n', '  r.body = w.body\n'),
    ('a record from a loop counts as the given one', WALK,
     'if r.given.len() > 0 and plan.changes() {', 'if false {'),
    # Which calls use the version
    ('a call reads the fields of a record that exists', WALK,
     '    w.state.not_made(w.value_of(a))\n', '    w.value_of(a).is_parts()\n'),
    ('calls that make different records are not told apart', VERSIONS,
     'if together != shapes {', 'if false {'),
    ('the first field is passed for all', WALK,
     '(w1, x) := w.read(id, i)\n        (w2, more) := w1.in_shape', '(w1, x) := w.read(id, 0)\n        (w2, more) := w1.in_shape'),
    # Which functions have a version
    ('a parameter that gets another value is passed over', VERSIONS,
     'uses.others or uses.calls and uses.assigns', 'uses.others'),
    ('a record that is mostly handed on is taken by fields', VERSIONS,
     'gains[n].unwrap_or(-1) >= 0', 'true'),
    ('a record in the place of another one is no gain', VERSIONS,
     '.Given(n) => new.has(n),', '.Given(n) => new.has(-1),'),
    ('an option that is stored is no object', VERSIONS,
     'if stored.len() > 0 {', 'if false {'),
    ('a vector stores no option', VERSIONS,
     'args.contains(value) and !m.functions.has(f.id)', 'false'),
    ('a name for an option is forgotten', VERSIONS,
     'arms.any(fn(arm) { is_name(arm.pattern) })', 'false'),
    ('the parameters of the version are taken in another order', VERSIONS,
     'f.params[at].local', 'f.params[0].local'),
    ('any number of fields', VERSIONS, 'if total <= max_FIELDS {', 'if true {'),
    ('any size', VERSIONS, 'max_SIZE := 400', 'max_SIZE := 400000'),
    # Frames
    ('the versions keep their frames when they call each other', VERSIONS,
     'calls(op, other) =>', 'false and calls(op, other) =>'),
    ('only a call that is not in a branch gives up its frame', VERSIONS,
     'ends_in_bodies(op) =>', 'false and ends_in_bodies(op) =>'),
]

if __name__ == '__main__':
    sys.exit(main(__doc__, MISTAKES, SUITES))
