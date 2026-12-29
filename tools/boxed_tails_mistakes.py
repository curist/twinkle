#!/usr/bin/env python3
"""Checks that the tests notice mistakes in how boxed vectors grow and shrink in place.

    python3 tools/boxed_tails_mistakes.py [--compiler TWK] [--jobs N] [NAME ...]

Each mistake is one change in a copy of the compiler: in the operations of the runtime
(`owned_tail.tw`), or in the pass that decides who gives a vector up (`runtime_ownership.tw`). One of
the suites below has to fail with it. The text to change has to be in its file exactly once, so that a
mistake can not stop being made without notice. NAME chooses the mistakes whose name contains it.

The suites are compiled by the compiler as it is. What they compile themselves gets the mistake, so a
failure is always one of a program in a test.

A mistake can make a program endless. A run gets several times the processor time that the suites
need without a mistake, and running out of it counts as noticed. Waiting for other programs does
not use it up.
"""
import argparse
import re
import resource
import shutil
import signal
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TAILS = 'compiler/codegen/runtime/owned_tail.tw'
OWNERSHIP = 'compiler/backend/runtime_ownership.tw'

# Printed when the compiler has been compiled and the suites start.
STARTED = 'the suites start'
ENTRY = f'''use @std.testing as testing

use .suites.value_alias_suite
use .suites.vector_versions_suite

println("{STARTED}")
testing.run_all([vector_versions_suite.suite(), value_alias_suite.suite()])
'''

# Name, file, the text to change, and what it becomes.
MISTAKES = [
    # Who may change the tail
    ('drop_last does not ask for the owner', TAILS,
     '.concat(owns(own_TAIL))\n      .concat(only_tail_changes())\n      .concat([.I32And, ',
     '.concat(only_tail_changes())\n      .concat(['),
    ('append does not ask for the owner', TAILS,
     '.concat(owns(own_TAIL))\n      .append(.If(.None, in_place, []))',
     '.append(.I32Const(1))\n      .append(.If(.None, in_place, []))'),
    ('a shared tail is reused with a lower length', TAILS,
     '.concat(field(pv_TAIL))\n    .concat(before_last)\n    .concat(before_last)\n    .append(.Call("longer_leaf"))',
     '.concat(field(pv_TAIL))'),
    ('the empty vector that all share gets an owner', TAILS,
     '[.LocalTee(2), .I32Const(1), .I32LeU, .If(.None, to_none, [])]', '[.LocalSet(2)]'),
    # What stays behind
    ('a dropped element stays in its slot', TAILS,
     '.concat(before)\n    .concat([.RefNull(.None_), .ArraySet(t_LEAF)])', '.concat([.Drop])'),
    ('a leaf that became the tail stays in the tree', TAILS,
     '.put_down([.RefNull(.Eq)])\n    .concat(w.set_owns_child([.I32Const(0)]))',
     '.set_owns_child([.I32Const(0)])'),
    ('a node still owns the leaf that became the tail', TAILS,
     '.concat(w.set_owns_child([.I32Const(0)]))\n    .concat([.I32Const(0), .LocalSet(4)])',
     '.concat([.I32Const(0), .LocalSet(4)])'),
    # Leaves that change between the tail and the tree
    ('a shared tail becomes an owned leaf', TAILS,
     '.concat(w.set_owns_child(owns(own_TAIL)))', '.concat(w.set_owns_child([.I32Const(1)]))'),
    ('a shared leaf becomes the tail without a copy', TAILS,
     '.RefCast(false, .Named(t_LEAF)),\n    .LocalSet(10),\n    .LocalGet(3),',
     '.RefCast(false, .Named(t_LEAF)),\n    .LocalSet(10),\n    .I32Const(1),'),
    # Nodes that other versions have too
    ('append changes a shared root', TAILS,
     'own_root: Vector<Instr> = [.LocalGet(4), .RefAsNonNull, .Call("copy_node"), .LocalSet(4)]',
     'own_root: Vector<Instr> = []'),
    ('append changes a shared node below the root', TAILS,
     'new_child, w.owns_child().append(.If(.None, [], own_child))', 'new_child, []'),
    ('drop_last changes a shared root', TAILS,
     'own_root: Vector<Instr> = [\n    .LocalGet(2),\n    .RefAsNonNull,\n    .Call("copy_node"),\n    .LocalSet(2),\n',
     'own_root: Vector<Instr> = [\n'),
    ('drop_last changes a shared node below the root', TAILS,
     '[.LocalGet(3), .If(.None, [], own_child)], leaves', '[], leaves'),
    ('a new root owns a shared one below it', TAILS,
     'owns(own_ROOT).concat([.I32Const(1), .I32ShrU])', '[.I32Const(1)]'),
    ('a copy of the tail makes the tree owned too', TAILS,
     '.concat(owns(own_ROOT))\n    .concat([.I32Const(own_TAIL), .I32Or, .StructNew(t_VEC), .Return])',
     '.concat([.I32Const(own_ROOT + own_TAIL), .StructNew(t_VEC), .Return])'),
    # Trees where the digits of an index do not tell the way
    ('append takes every tree for an even one', TAILS,
     '.concat([.Call("is_even"), .I32Eqz, .I32Or])', '.concat([.Drop, .Drop, .I32Const(0)])'),
    ('drop_last takes every tree for an even one', TAILS,
     '.Call("is_even"),\n    .If(.None, [.LocalGet(0), .Call("pull_leaf"), .Return], []),',
     '.Call("pull_leaf"),\n    .Return,'),
    # The compiler
    ('a vector that is used later is given up', OWNERSHIP,
     'places.place_of(vec).is_some() and !targets.any(fn(t) { t.atom == vec })',
     'places.place_of(vec).is_some() or targets.is_empty()'),
    ('a vector that is stored elsewhere keeps its owner', OWNERSHIP,
     '.Escape => retires = add_retire(retires, e.key, u.target),', '.Escape => {},'),
]


def run(compiler, sources, seconds=None, change=None):
    """Runs the suites in a copy of the compiler with one change. Returns the exit code, negative for a
    signal, and what they say. They get `seconds` of processor time."""
    with tempfile.TemporaryDirectory() as folder:
        shutil.copy(ROOT / 'twinkle.toml', folder)
        boot = Path(folder) / 'boot'
        shutil.copytree(ROOT / 'boot', boot)
        entry = boot / 'tests/boxed_tails_only.tw'
        entry.write_text(ENTRY)
        if change:
            file, old, new = change
            (boot / file).write_text(sources[file].replace(old, new))
        # The shell becomes the compiler, so the limit is that of the one process that does it all.
        limited = ['sh', '-c', f'ulimit -t {seconds or "unlimited"} && exec "$@"', 'sh', compiler, 'run', entry]
        done = subprocess.run(limited, capture_output=True, text=True, errors='replace', cwd=folder)
    return done.returncode, re.sub(r'\x1b\[[0-9;]*m', '', done.stdout + done.stderr)


def judge(code, said):
    """What noticed the mistake, or None."""
    # If the suites did not start, the compiler has rejected the mistake, which says nothing about the tests.
    if code == 0 or STARTED not in said:
        return None
    by = re.findall(r'^ *x (.*::.*)', said, re.M)
    if by:
        return by[0] + (f' and {len(by) - 1} more' if by[1:] else '')
    if -code in (signal.SIGXCPU, signal.SIGKILL):
        return 'a test does not end'
    # The changed compiler stops at a program of a test, or makes one that stops the run.
    return 'a test stops the run'


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('names', nargs='*', metavar='NAME')
    p.add_argument('--compiler', default=ROOT / 'target/twk', type=Path)
    p.add_argument('--jobs', type=int, default=4, help='mistakes at a time (default: 4)')
    args = p.parse_args()
    compiler = args.compiler.resolve()
    sources = {file: (ROOT / 'boot' / file).read_text() for file in (TAILS, OWNERSHIP)}

    wrong = [f'{sources[file].count(old)} times in {file}, not once: {name}'
             for name, file, old, _ in MISTAKES if sources[file].count(old) != 1]
    if wrong:
        print('\n'.join(wrong))
        return 1
    chosen = [m for m in MISTAKES if not args.names or any(n in m[0] for n in args.names)]
    if not chosen:
        print('no mistake has such a name')
        return 1

    code, said = run(compiler, sources)
    if code or STARTED not in said:
        print(f'the suites fail without a mistake:\n{said[-3000:]}')
        return 1
    used = resource.getrusage(resource.RUSAGE_CHILDREN)
    seconds = 30 + 5 * int(used.ru_utime + used.ru_stime)
    print(f'ok      without a mistake; each mistake gets {seconds} s of processor time', flush=True)

    missed = 0
    with ThreadPoolExecutor(args.jobs) as pool:
        runs = pool.map(lambda m: run(compiler, sources, seconds, m[1:]), chosen)
        for (name, *_), (code, said) in zip(chosen, runs):
            noticed = judge(code, said)
            if noticed:
                print(f'ok      {name}: {noticed}', flush=True)
            else:
                missed += 1
                print(f'MISSED  {name}' + (f', the suites did not run:\n{said[-1500:]}' if code else ''), flush=True)
    return 1 if missed else 0


if __name__ == '__main__':
    sys.exit(main())
