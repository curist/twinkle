#!/usr/bin/env python3
"""Objects that move (boot/collector/move.tw), where the runtime has a part in it. With TW_GC_MOVE=1 everything that can moves after each
collection, and the old places are overwritten. check.py runs all programs that way in one thread, the model in boot/tests/collector knows every
object, and places_check.py finds places that nobody corrects.

    tools/native/moving_check.py

Here several threads mark together and share few stacks, so that most tasks have a copy of theirs. Then mistakes in the runtime are made, and
each of them has to be noticed.
"""
import argparse
import os
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

from check import HERE, IN_ORDER, ON_NODE, ROOT, SHARE_SOON, copy_of_runtime, jobs, limited, moving, natively, not_killed

# Those whose tasks print the same lines, in any order.
PROGRAMS = [f'{HERE}/moving/places.tw', *(f'{HERE}/programs/{f}.tw' for f in ('objects', 'task_errors', 'tasks_as_values', 'web_library'))]
THREADS = ['-O2', '-DTW_THREADS=4', '-DTW_RANGES=3', '-DTW_CHECK_STOPS', *SHARE_SOON]
ONE = ['-O2', '-DTW_RANGES=3', '-DTW_CHECK_STOPS', IN_ORDER]
EVERY = 5
HEAP = 'twinkle_heap.c'
# In each collection at least so many blocks have to become empty on average, or this would test nothing.
LEAST_LEFT = 0.3
# A name, the build, the file, a pattern that is there once, what comes in its place, and what the program has to say. After a move all objects and
# places are checked.
OLD_PLACE = 'refers to the old place of another one|refers to an object that was freed'
MISTAKES = [
    ('no place of the runtime is corrected', ONE, HEAP, r'each_place\(change_place, change_place, no_words\)', '{}', OLD_PLACE),
    ('places that keep nothing alive are not corrected', ONE, HEAP, r'each_place\(change_place, change_place, ', 'each_place(change_place, no_place, ', OLD_PLACE),
    ('the old places are free before the runtime is corrected', ONE, HEAP,
     r'(each_place\(change_place, change_place, no_words\);)\n    (tw_collector_end_move\(heap\);)', r'\2\n    tw_collector_sweep(heap);\n    tw_collector_fill_dead(heap);\n    \1', OLD_PLACE),
    ('objects move while others run', THREADS, HEAP,
     r'if \(TW_UNLIKELY\(options\.move\)\) \{\n', 'if (TW_UNLIKELY(options.move)) {\n    tw_go_on();\n', 'objects move while other threads can run'),
]


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--twk', default=os.environ.get('TWK', f'{ROOT}/target/twk'))
    args = p.parse_args()
    failed = 0

    def report(name, problem, more=''):
        nonlocal failed
        failed += bool(problem)
        print(f'{"FAILED" if problem else "ok":7}{name}{more}' + (f'\n{problem}' if problem else ''), flush=True)

    with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(jobs(4)) as pool:
        def run(name, source, options, change=()):
            here = f'{folder}/{name}'.replace(' ', '_')
            if problem := copy_of_runtime(here, *change):
                return '', problem, None
            built = subprocess.run([f'{here}/build.sh', source, '-o', f'{here}/program', *options], capture_output=True, text=True,
                                   env={**os.environ, 'TWK': args.twk})
            if built.returncode:
                return '', built.stderr[:2000], None
            got = subprocess.run(limited(natively([f'{here}/program']), 200), capture_output=True, text=True, errors='replace', stdin=subprocess.DEVNULL,
                                 env={**os.environ, 'NO_COLOR': '1', 'TW_GC_STATS': '1', **moving(EVERY)})
            not_killed(got.returncode, [name])
            return got.stdout, got.stderr, got.returncode

        def one(source):
            name = os.path.basename(source)[:-3]
            wanted = subprocess.run(limited([ON_NODE, 'run', source], 100), capture_output=True, text=True, stdin=subprocess.DEVNULL)
            out, err, code = run(name, source, THREADS)
            if code != wanted.returncode or sorted(out.split('\n')) != sorted(wanted.stdout.split('\n')):
                return f'another end or output, code {code}:\n{out[-1000:]}{err[:2000]}', ''
            collections, moves, left = map(int, re.search(r'collections: (\d+).*objects moved: (\d+) times and left (\d+) blocks', err).groups())
            return left < LEAST_LEFT * collections and 'hardly anything moves', f': {collections} collections, {moves} moves left {left} blocks'
        for source, got in zip(PROGRAMS, pool.map(one, PROGRAMS)):
            report(os.path.basename(source), *got)

        def noticed(mistake):
            name, options, file, pattern, replacement, says = mistake
            out, err, code = run(f'mistake {MISTAKES.index(mistake)}', PROGRAMS[0], options, (file, pattern, replacement))
            return None if code == 70 and re.search(says, err) else f'nobody notices it, code {code}: {out[-300:]}{err[:1000]}'
        for mistake, problem in zip(MISTAKES, pool.map(noticed, MISTAKES)):
            report(f'mistake noticed: {mistake[0]}', problem)
    print(f'{failed} failed')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
