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
import compiler_mistakes
from records_in_variables_mistakes import PASS as WALK

VERSIONS = 'compiler/opt/record_parameters.tw'
SUITES = ['record_parameters', 'tests/programs/records_in_variables.tw', 'fixture_output']

# Name, file, the text to change, and what it becomes.
MISTAKES = [
    # A given record that is needed whole is another one, and is made again
    ('a record that is needed whole is taken by fields', VERSIONS,
     '{ !v.needed.has(n) }', '{ true or v.needed.has(n) }'),
    ('where ways meet it is forgotten that a record may be given', WALK,
     'm.w.second.given[id] = given', 'm.w.second.given = .remove(id)'),
    ('a loop does not know that a later round may have a given record', WALK,
     'w = .need_given(w.given_ids(j).filter(fn(n) { !known.contains(n) }))', '_ := known'),
    ('an update of a given record counts as given', WALK,
     '  (w3, id) := w2.note(r)\n', '  (w3, id) := w2.note(r)\n  w3.second.given[id] = w3.given_ids(old)\n'),
    ('a record from a loop counts as the given one', WALK,
     'w1.second.given[id] = if plan.changes() {', 'w1.second.given[id] = if false {'),
    # Which calls use the version
    ('a call reads the fields of a record that exists', WALK,
     '    w.state.not_made(w.value_of(a))\n', '    w.value_of(a).is_parts()\n'),
    ('calls that make different records are not told apart', VERSIONS,
     'if together != shapes {', 'if false {'),
    ('the first field is passed for all', WALK,
     '(w1, x) := w.read(id, i)\n        (w2, more) := w1.in_shape', '(w1, x) := w.read(id, 0)\n        (w2, more) := w1.in_shape'),
    # Which functions have a version
    ('a parameter that gets another value still has the old one', VERSIONS,
     '      k.given = .remove(to.id)\n', ''),
    ('a variable that gets another value was still needed whole', VERSIONS,
     '      k.whole = .remove(to.id)\n', ''),
    ('a record in another variable is not a new one', VERSIONS,
     'if k.made.has(source) and !k.made.has(to) {', 'if false {'),
    # Which functions are walked at all
    ('each function that calls itself is walked', VERSIONS,
     '!k.needed.has(i) and k.gains(i)', '!k.needed.has(i)'),
    ('a function that needs its record is walked', VERSIONS,
     '!k.needed.has(i) and k.gains(i)', 'k.gains(i)'),
    ('a second name for a given record is forgotten', VERSIONS,
     '.Some(place) => k.given[local.id] = place,', '.Some(_) => {},'),
    ('a record that is made before the call is a new one', VERSIONS,
     'k.whole.has(l.id) => .Other,', 'false => .Other,'),
    ('a function that mostly hands on its record is walked', VERSIONS,
     'made > 0 and made >= same', 'made > 0'),
    ('a record that is mostly handed on is taken by fields', VERSIONS,
     'gains[n].unwrap_or(-1) >= 0', 'true'),
    ('a record in the place of another one is no gain', VERSIONS,
     '.Given(n) => new.has(n),', '.Given(n) => new.has(-1),'),
    ('an option that is stored is no object', VERSIONS,
     'if stored.len() > 0 {', 'if false {'),
    ('a vector stores no option', VERSIONS,
     'args.contains(value) and !m.is_function(f)', 'false'),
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
    sys.exit(compiler_mistakes.main(__doc__, SUITES, MISTAKES))
