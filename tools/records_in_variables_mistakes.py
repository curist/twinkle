#!/usr/bin/env python3
"""Checks that the tests notice mistakes in the compiler pass that keeps records in variables.

    python3 tools/records_in_variables_mistakes.py [--compiler TWK] [--jobs N] [NAME ...]

Each mistake is one change in a copy of the compiler: in the pass itself, in what it asks about a
function, in the simplifier that runs after it, or in the two places of the backend that had to
change with it. One of the suites below has to fail with it. NAME chooses the mistakes whose name contains it.
See `compiler_mistakes.py`.

Some change a program's output, others only make it create too many records or copy vectors. No
mistake here needs random programs to be noticed. `tools/program_fuzz/record_mistakes.py` checks
that random programs notice such mistakes too.

`record_parameters_mistakes.py` does the same for the second versions of functions, and
`record_results_mistakes.py` for functions that return the fields of a record.

One change is not here, because it changes no result: versions of different records can become one
where ways meet. That only reads more fields.
"""
import sys

sys.dont_write_bytecode = True
import compiler_mistakes

PASS = 'compiler/opt/records_in_variables.tw'
FACTS = 'compiler/opt/record_facts.tw'
BRANCHES = 'compiler/opt/branch_simp.tw'
OWNERSHIP = 'compiler/backend/runtime_ownership.tw'
REGION = 'compiler/codegen/mutvec_region.tw'

SUITES = ['tests/programs/records_in_variables.tw', 'mutvec_region', 'tests/programs/dict_ownership.tw', 'fixture_output']

# Name, file, the text to change, and what it becomes. These three may follow again, for a mistake
# in several places.
MISTAKES = [
    # One record stays one record
    ('a record like its base is the base', PASS,
     '  if r.made == no {\n    for s in steps',
     '  if r.fields.all(fn(f) { f.in_base }) {\n    r.whole = r.base\n  } else if r.made == no {\n    for s in steps'),
    ('forget that only some ways made the record', PASS,
     '(m1, made) := m.one_of(recs.map(fn(x) { Option.Some(x.made) }), .Bool)', '(m1, made) := (m, no)'),
    ('make a record again without asking', PASS,
     'ask := AnfOp.AIf(r.made, ', 'ask := AnfOp.AIf(no, '),
    # Where ways meet
    ('versions of one record are not joined', PASS,
     'if r.base.is_none() or i > 0 and r.base != base {', 'if true {'),
    ('the value of one way counts for all', PASS,
     'if atoms.all(fn(a) { a == .Some(first) })', 'if true'),
    ('a variable that may be empty is that of another way', PASS,
     'if atoms.all(fn(a) { a == .Some(first) })', 'if atoms.all(fn(a) { a == .None or a == .Some(first) })'),
    ('a way that made no record leaves the variable as it was', PASS,
     '.None => way.moved(local, .ALitVoid)', '.None => way'),
    ('the moves of a way happen one after the other', PASS,
     'has_atom(targets, m.value)', 'false and has_atom(targets, m.value)'),
    # Loops
    ('the end of a round makes a record from before each time', PASS,
     'if before.recs.has(id) and !first.contains(id) {\n          first', 'if false {\n          first'),
    ('the old record stays while a round changes it', PASS,
     'moves = .concat(move_to(old.whole.unwrap(), new.whole.unwrap_or(.ALitVoid)))',
     'moves = case new.whole {\n            .Some(x) => moves.concat(move_to(old.whole.unwrap(), x)),\n'
     '            .None => moves,\n          }'),
    # Variables
    ('a field changes with the variable it came from', PASS,
     '.Plain(a) => if w.is_constant(a) {', '.Plain(a) => if true {'),
    ('an updated record is still read under its old name', PASS,
     'if w.facts.updated.has(l.id) and w.facts.assigned.has(l.id) {', 'if false {'),
    ('variables of a pattern live for ever', PASS,
     'w.depths[bound] = w.depth + 1', 'w.depths[bound] = 0'),
    # Branches that a literal in a field decides
    ('code that is never reached stays', BRANCHES,
     'if !r.goes_on {', 'if false {'),
    ('a loop that nothing leaves ends', BRANCHES,
     'goes_on: r.breaks, breaks: false', 'goes_on: true, breaks: false'),
    ('a loop with a break in a branch never ends', BRANCHES,
     'breaks: then_r.breaks or else_r.breaks,', 'breaks: false,'),
    ('one decided branch in each round', BRANCHES,
     '            changed = true\n            continue\n',
     '            return .{ expr: bind_all(bindings, rest), changed: true, goes_on: true, breaks: true, never }\n'),
    # What is worth a walk, and until where a record is used
    ('pass over records that are results of branches', PASS,
     'last := is_result(local, rest, is_last)\n            ctx', 'last := true\n            ctx'),
    ('uses in other arms count', FACTS,
     'if has_use(uses, place, a.end) {', 'if has_use(uses, place, 1000000000) {'),
    ('uses in the next round do not count', FACTS,
     'if facts.loops.has(a.op) and is_from_outside and', 'if false and is_from_outside and'),
    # The backend
    ('a value that is replaced unread counts as used', OWNERSHIP,
     'dsts.any(fn(d) { fc.is_live(live, d) })', 'true'),
    ('a copy never counts as a use', OWNERSHIP,
     'dsts.any(fn(d) { fc.is_live(live, d) })', 'false'),
    ('a second name that was handed on is not followed', OWNERSHIP,
     'if settled and unexplained.len() > 0 {', 'if false {'),
    ('change a vector in place that is read under its first name', REGION,
     'uses[src.id] == .Some(1)', 'true'),
]


if __name__ == '__main__':
    sys.exit(compiler_mistakes.main(__doc__, SUITES, MISTAKES))
