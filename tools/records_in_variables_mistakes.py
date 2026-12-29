#!/usr/bin/env python3
"""Checks that the tests notice mistakes in the compiler pass that keeps records in variables.

    python3 tools/records_in_variables_mistakes.py [--compiler TWK] [NAME ...]

Each mistake is one change in a copy of the compiler: in the pass itself, in what it asks about a
function, in the simplifier that runs after it, or in the two places of the backend that had to
change with it. One of the suites below has to fail with it. The text to change has to be in its file exactly once, so that a mistake can not
stop being made without notice. NAME chooses the mistakes whose name contains it.

Some change a program's output, others only make it create too many records or copy vectors. No
mistake here needs random programs to be noticed. `tools/program_fuzz/record_mistakes.py` checks
that random programs notice such mistakes too.

One change is not here, because it changes no result: versions of different records can become one
where ways meet. That only reads more fields.
"""
import argparse
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PASS = 'compiler/opt/records_in_variables.tw'
FACTS = 'compiler/opt/record_facts.tw'
BRANCHES = 'compiler/opt/branch_simp.tw'
OWNERSHIP = 'compiler/backend/runtime_ownership.tw'
REGION = 'compiler/codegen/mutvec_region.tw'

# Printed when the compiler has been compiled and the suites start.
STARTED = 'the suites start'
ENTRY = f'''use @std.testing as testing

use .suites.dict_ownership_suite
use .suites.fixture_output_suite
use .suites.mutvec_region_suite
use .suites.records_in_variables_suite

println("{STARTED}")
testing.run_all([
  records_in_variables_suite.suite(),
  mutvec_region_suite.suite(),
  dict_ownership_suite.suite(),
  fixture_output_suite.suite(),
])
'''

# Name, file, the text to change, and what it becomes.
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


def run(compiler, boot):
    """Whether the suites pass, and what they say."""
    done = subprocess.run([compiler, 'run', boot / 'tests/records_in_variables_only.tw'],
                          capture_output=True, text=True, cwd=boot.parent, timeout=600)
    return done.returncode == 0, re.sub(r'\x1b\[[0-9;]*m', '', done.stdout + done.stderr)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('names', nargs='*', metavar='NAME')
    p.add_argument('--compiler', default=ROOT / 'target/twk', type=Path)
    args = p.parse_args()
    compiler = args.compiler.resolve()
    sources = {file: (ROOT / 'boot' / file).read_text() for file in (PASS, FACTS, BRANCHES, OWNERSHIP, REGION)}

    wrong = [f'{sources[file].count(old)} times in {file}, not once: {name}'
             for name, file, old, _ in MISTAKES if sources[file].count(old) != 1]
    if wrong:
        print('\n'.join(wrong))
        return 1
    chosen = [m for m in MISTAKES if not args.names or any(n in m[0] for n in args.names)]
    if not chosen:
        print('no mistake has such a name')
        return 1

    missed = 0
    with tempfile.TemporaryDirectory() as folder:
        shutil.copy(ROOT / 'twinkle.toml', folder)
        boot = Path(folder) / 'boot'
        shutil.copytree(ROOT / 'boot', boot)
        (boot / 'tests/records_in_variables_only.tw').write_text(ENTRY)
        passes, said = run(compiler, boot)
        if not passes:
            print(f'the suites fail without a mistake:\n{said}')
            return 1
        for name, file, old, new in chosen:
            (boot / file).write_text(sources[file].replace(old, new))
            passes, said = run(compiler, boot)
            (boot / file).write_text(sources[file])
            by = re.findall(r'^ *x (.*::.*)', said, re.M)
            if passes:
                noticed = None
            elif by:
                noticed = by[0] + (f' and {len(by) - 1} more' if by[1:] else '')
            elif STARTED in said:
                # The changed compiler stops at a program of a test, or makes one that stops the run.
                noticed = 'a test stops the run'
            else:
                noticed = None
            # If the suites did not start, the compiler has rejected the mistake, which says nothing about the tests.
            if noticed:
                print(f'ok      {name}: {noticed}', flush=True)
            else:
                missed += 1
                print(f'MISSED  {name}' + ('' if passes else f', the suites did not run:\n{said[-1500:]}'), flush=True)
    return 1 if missed else 0


if __name__ == '__main__':
    sys.exit(main())
