#!/usr/bin/env python3
"""Checks that the tests notice mistakes in the compiler pass that keeps records in variables.

    python3 tools/records_in_variables_mistakes.py [--compiler TWK] [--jobs N] [NAME ...]

Each mistake is one change in a copy of the compiler: in the pass itself, in what it asks about a
function, in the simplifier that runs after it, or in the two places of the backend that had to
change with it. One of the suites below has to fail with it. The text to change has to be in its file exactly once, so that a mistake can not
stop being made without notice. NAME chooses the mistakes whose name contains it.

Some change a program's output, others only make it create too many records or copy vectors. No
mistake here needs random programs to be noticed. `tools/program_fuzz/record_mistakes.py` checks
that random programs notice such mistakes too.

`record_parameters_mistakes.py` does the same for the second versions of functions, and
`record_results_mistakes.py` for functions that return the fields of a record.

One change is not here, because it changes no result: versions of different records can become one
where ways meet. That only reads more fields.
"""
import argparse
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PASS = 'compiler/opt/records_in_variables.tw'
FACTS = 'compiler/opt/record_facts.tw'
BRANCHES = 'compiler/opt/branch_simp.tw'
OWNERSHIP = 'compiler/backend/runtime_ownership.tw'
REGION = 'compiler/codegen/mutvec_region.tw'

# Printed when the compiler has been compiled and the suites start.
STARTED = 'the suites start'
SUITES = ['records_in_variables_suite', 'mutvec_region_suite', 'dict_ownership_suite', 'fixture_output_suite']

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


def changes(mistake):
    return [mistake[i:i + 3] for i in range(1, len(mistake), 3)]


def run(compiler, suites, mistake=()):
    """Whether the suites pass in a copy of the compiler with the mistake, and what they say."""
    with tempfile.TemporaryDirectory() as folder:
        shutil.copy(ROOT / 'twinkle.toml', folder)
        boot = Path(folder) / 'boot'
        shutil.copytree(ROOT / 'boot', boot)
        lines = ['use @std.testing as testing', *(f'use .suites.{s}' for s in suites),
                 f'println("{STARTED}")', f'testing.run_all([{", ".join(f"{s}.suite()" for s in suites)}])']
        entry = boot / 'tests/mistakes_only.tw'
        entry.write_text('\n'.join(lines) + '\n')
        for file, old, new in changes(mistake):
            (boot / file).write_text((boot / file).read_text().replace(old, new))
        try:
            done = subprocess.run([compiler, 'run', entry], capture_output=True, text=True, errors='replace',
                                  cwd=folder, timeout=600)
        except subprocess.TimeoutExpired:
            # A test that only hangs has not noticed anything. Without the text there is no `STARTED`.
            return False, 'a test does not end'
    return done.returncode == 0, re.sub(r'\x1b\[[0-9;]*m', '', done.stdout + done.stderr)


def noticed(passes, said):
    """What noticed the mistake, or None."""
    # If the suites did not start, the compiler has rejected the mistake, which says nothing about the tests.
    if passes or STARTED not in said:
        return None
    by = re.findall(r'^ *x (.*::.*)', said, re.M)
    if by:
        return by[0] + (f' and {len(by) - 1} more' if by[1:] else '')
    # The changed compiler stops at a program of a test, or makes one that stops the run.
    return 'a test stops the run'


def main(doc, mistakes, suites, harmless=()):
    p = argparse.ArgumentParser(description=doc, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('names', nargs='*', metavar='NAME')
    p.add_argument('--compiler', default=ROOT / 'target/twk', type=Path)
    p.add_argument('--jobs', type=int, default=4, help='mistakes at a time (default: 4)')
    args = p.parse_args()
    compiler = args.compiler.resolve()

    wrong = []
    for mistake in (*mistakes, *harmless):
        for file, old, _ in changes(mistake):
            count = (ROOT / 'boot' / file).read_text().count(old)
            if count != 1:
                wrong.append(f'{count} times in {file}, not once: {mistake[0]}')
    if wrong:
        print('\n'.join(wrong))
        return 1
    chosen = [m for m in mistakes if not args.names or any(n in m[0] for n in args.names)]
    if not chosen:
        print('no mistake has such a name')
        return 1
    for control in (('without a mistake',), *harmless):
        passes, said = run(compiler, suites, control)
        if not passes:
            print(f'the suites fail: {control[0]}\n{said}')
            return 1
        print(f'ok      {control[0]}', flush=True)

    missed = 0
    with ThreadPoolExecutor(args.jobs) as pool:
        for (name, *_), (passes, said) in zip(chosen, pool.map(lambda m: run(compiler, suites, m), chosen)):
            by = noticed(passes, said)
            if by:
                print(f'ok      {name}: {by}', flush=True)
            else:
                missed += 1
                print(f'MISSED  {name}' + ('' if passes else f', the suites did not run:\n{said[-1500:]}'), flush=True)
    return 1 if missed else 0


if __name__ == '__main__':
    sys.exit(main(__doc__, MISTAKES, SUITES))
