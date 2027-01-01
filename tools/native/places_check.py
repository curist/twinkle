#!/usr/bin/env python3
"""Every place outside of objects that holds the address of one: whether the runtime knows it. Objects can only move if all of them are corrected
(docs/design/moving-objects.md). system/forgotten_places.h finds them in a second way, by looking at all memory of the program
after marking, and ends the program if one is not in the list of `each_place` in twinkle_heap.c.

    tools/native/places_check.py [--every N] [PROGRAM ...]

With few stacks for all tasks, so that they are copied aside, and with several threads too. Then a place is taken out of the list, one
after the other: that shows that the search finds it, and that a program here has one of each kind.
"""
import argparse
import os
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

from check import HERE, IN_ORDER, ON_NODE, ROOT, SHARE_SOON, copy_of_runtime, included, jobs, limited, natively, not_killed

PLACES = f'{HERE}/moving/places.tw'
PROGRAMS = [PLACES, *(f'{HERE}/programs/{f}.tw' for f in (
    'arrays_while_allocating', 'channels', 'files', 'globals', 'host_objects', 'net', 'objects', 'processes', 'task_errors', 'tasks', 'tasks_as_values', 'web_library'))]
# Allocations between two collections: enough of them, and not more than it takes, since a search is slow.
EVERY = {'places.tw': 101, 'objects.tw': 1009, 'web_library.tw': 9973}
OTHERS = 199
SEARCH = ['-O1', '-DTW_SEARCH', '-DTW_RANGES=4', f'-I{HERE}/system', *included('forgotten_places.h')]
BUILDS = {
    'one thread': [*SEARCH, IN_ORDER],
    'several threads': [*SEARCH, '-DTW_THREADS=4', '-DTW_CHECK_STOPS', *SHARE_SOON],
}
FORGOTTEN = 'error: a place that nobody knows holds an object: '
HEAP, TASKS, RANGES = 'twinkle_heap.c', 'twinkle_tasks.c', 'twinkle_ranges.c'
STATE = r'the state of a stack, at \+\d+'
# What is left out of the list, the file, the text that goes away, and where the search has to find it.
MISTAKES = [
    ('a global', HEAP, r'place\(globals\[i\]\);', 'a variable of the program|/program, at'),
    ('the cells in update of the task that runs', HEAP, r'place\(&t->stack->cells_in_update\);', STATE),
    ('the cells in update of a task that waits', RANGES, r'place\(&\(\(struct tw_state \*\)state\)->cells_in_update\);', r'the state of a stack(?: that was copied aside)?, at \+\d+'),
    ('the cells in update of a stack that was copied aside', RANGES, r'(place\(&\(\(struct tw_state \*\)state\)->cells_in_update\);)', 'the state of a stack that was copied aside', r'if (!t->copy) \1'),
    ('the value of a task', TASKS, r'place\(&t->value\);', 'a task, at'),
    ('the error that a task waited for', TASKS, r'place\(\(tw_ref \*\)&t->failure\);', 'a task, at'),
    ('what the program sees of a task', TASKS, r'place\(\(tw_ref \*\)&t->seen_as\);', 'a task, at'),
    ('an error that nobody has asked for', TASKS, r'place\(\(tw_ref \*\)&tw_tasks\.unasked\[i\]\.failure\);', 'the errors that nobody has asked for'),
    ('whose error it is', TASKS, r'weak\(\(tw_ref \*\)&tw_tasks\.unasked\[i\]\.of\);', 'the errors that nobody has asked for'),
]


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--twk', default=os.environ.get('TWK', f'{ROOT}/target/twk'))
    p.add_argument('--every', type=int, help='allocations between two collections')
    p.add_argument('programs', nargs='*', default=PROGRAMS)
    args = p.parse_args()
    failed = 0

    def report(name, problem, more=''):
        nonlocal failed
        failed += bool(problem)
        print(f'{"FAILED" if problem else "ok":7}{name}{more}' + (f'\n{problem}' if problem else ''), flush=True)

    with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(jobs(4)) as pool:
        def run(name, source, options, change=()):
            """The output, the errors without the line about the search, the code, and how often it searched."""
            here = f'{folder}/{name}'.replace(' ', '_')
            if problem := copy_of_runtime(here, *change):
                return '', problem, None, 0
            os.mkdir(f'{here}/files')
            built = subprocess.run([f'{here}/build.sh', source, '-o', f'{here}/program', *options], capture_output=True, text=True,
                                   env={**os.environ, 'TWK': args.twk})
            if built.returncode:
                return '', built.stderr[:2000], None, 0
            got = subprocess.run(limited(natively([f'{here}/program', f'{here}/files']), 100), capture_output=True, text=True, errors='replace', input='one line\n', cwd=here,
                                 env={**os.environ, 'NO_COLOR': '1', 'TW_GC_CHECK': '1', 'TW_GC_EVERY': str(args.every or EVERY.get(os.path.basename(source), OTHERS))})
            not_killed(got.returncode, [name])
            searched = re.search(r'^searched: (\d+) times, (\d+) pages\n', got.stderr, re.M)
            return got.stdout, got.stderr, got.returncode, int(searched[1]) if searched and int(searched[2]) else 0

        def one(job):
            how, source = job
            name = os.path.basename(source)[:-3]
            out, err, code, searches = run(f'{how} {name}', source, BUILDS[how])
            # A program can end with an error of its own, which is 1. 70 is for what the runtime finds wrong, also in the search itself.
            if code not in (0, 1) or not searches:
                return f'code {code}, {searches} searches\n{err}'
            if source == PLACES:
                wanted = subprocess.run(limited([ON_NODE, 'run', source], 100), capture_output=True, text=True)
                # Several threads print what does not depend on each other in any order.
                if code != wanted.returncode or sorted(out.split('\n')) != sorted(wanted.stdout.split('\n')) or not out:
                    return f'another output:\n{out}{err}'
            return searches
        work = [(how, source) for how in BUILDS for source in args.programs]
        for (how, source), got in zip(work, pool.map(one, work)):
            report(f'{how}, {os.path.basename(source)}', got if isinstance(got, str) else None, '' if isinstance(got, str) else f': {got} searches')

        def noticed(mistake):
            name, file, pattern, says, *replacement = mistake
            _, err, code, _ = run(f'without {name}', PLACES, BUILDS['one thread'], (file, pattern, *(replacement or ['{}'])))
            found = re.search(f'{re.escape(FORGOTTEN)}.*', err)
            return None if code == 70 and found and re.search(says, found[0]) else f'nobody notices it, code {code}: {err[:1000]}'
        for mistake, problem in zip(MISTAKES, pool.map(noticed, MISTAKES)):
            report(f'without {mistake[0]}', problem)
    print(f'{failed} failed')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
