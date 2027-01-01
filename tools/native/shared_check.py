#!/usr/bin/env python3
"""What tasks share is safe, wherever a turn ends.

    tools/native/shared_check.py [--seeds N]

The suites in boot/tests/in_any_order.tw run with -DTW_TASK_SEED: each seed ends turns at other checks, and does so again
in the same places. With -DTW_TASK_CHECK nothing that a task can get may have an owner. Then mistakes, each of which these suites have to notice.

Needs about 40 s of processor time.
"""
import argparse
import os
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

from check import HERE, ROOT, builder, copy_of_runtime, jobs, natively, often, outcome, read_c, write_c

# A program that takes so long has failed, and no mistake counts as noticed that way.
FAR_AWAY = 600
UPDATE = r'(\w* user__cell_update_\w+\([^)]*\) \{(?s:.*?)'
# A name, the file of the runtime or the program, the change, and what has to be noticed.
PROGRAM = 'program'
MISTAKES = [
    ('update does not look at the cell again', PROGRAM, r'TW_SWAP_FIELD\((\w+), (\S+), (\w+), (\w+), (\w+)\)',
     r'(TW_STORE_CELL(\1, \2, \3, \5), 1)'),
    ('a value keeps its owner when it is shared', PROGRAM, r'TW_CHANGE_SHARED_NUMBER\(\w+, .*, f_own, 0\);', ';'),
    ('a dict keeps its owner when it is shared', PROGRAM, r'TW_CHANGE_SHARED_NUMBER\(rt_types__PDict, .*, f_own, 0\);', ';'),
    ('nobody refuses a change of the cell', PROGRAM, r'user__cell_must_not_be_in_update\(\w+\);', ';'),
    ('an update stays in the list', PROGRAM, UPDATE + r'loop0(?s:.*?))TW_STATE->cells_in_update = \w+;', r'\1'),
    ('all tasks have one list', PROGRAM, r'TW_STATE->cells_in_update', '(*(tw_ref *)&tw_memory)'),
    ('a task gets the list of one that failed', 'twinkle_loop.c', r'memset\(t->stack, 0, offsetof\(struct tw_state, asked\)\);', 'tw_ref left = t->stack->cells_in_update;\n    memset(t->stack, 0, offsetof(struct tw_state, asked));\n    t->stack->cells_in_update = left;'),
]


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--twk', default=os.environ.get('TWK', f'{ROOT}/target/twk'))
    p.add_argument('--seeds', type=int, default=40)
    args = p.parse_args()
    failed = 0

    def report(name, problem):
        nonlocal failed
        failed += bool(problem)
        print(f'{"FAILED" if problem else "ok":7}{name}' + (f'\n  {problem}' if problem else ''), flush=True)

    with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(jobs(4)) as pool:
        def write(out, **env):
            subprocess.run([builder(args.twk), 'build', f'{ROOT}/boot/tests/in_any_order.tw', '--c-files', f'{folder}/{out}'],
                           check=True, capture_output=True, env={**os.environ, **env})

        write('c', TWINKLE_TASK_CHECK='1')
        texts = read_c(f'{folder}/c')

        def build(c, out, runtime=HERE):
            subprocess.run([f'{runtime}/build.sh', c, '-o', f'{folder}/{out}', '-O1', '-DTW_DEBUG', '-DTW_TASK_SEED', '-DTW_TASK_CHECK'], check=True,
                           env={**os.environ, 'TWK': args.twk})

        def problems(out, seeds):
            """The seeds with which a test fails, and what it says."""
            found = []
            for seed in seeds:
                # Some of them also with a collection at many allocations.
                printed, error, code = outcome(natively([f'{folder}/{out}']),
                                               {'TW_TASK_SEED': str(seed), **(often(101) if seed % 4 == 0 else {})}, FAR_AWAY)
                if code != 0:
                    tests = re.findall(r'x (.*)\n +-> (.*)', printed.decode(errors='replace'))
                    found.append((seed, code, error or tests[:2]))
            return found

        build(f'{folder}/c', 'right')
        write('not_followed')
        refused = subprocess.run([f'{HERE}/build.sh', f'{folder}/not_followed', '-o', f'{folder}/none', '-O1', '-DTW_TASK_CHECK'],
                                 capture_output=True, text=True, env={**os.environ, 'TWK': args.twk})
        report('C with owners that nobody follows is refused',
               '' if refused.returncode and 'needs C that was written with' in refused.stderr else refused.stderr or 'it was built')
        parts = [range(k, args.seeds, 4) for k in range(4)]
        found = [x for part in pool.map(lambda seeds: problems('right', seeds), parts) for x in part]
        report(f'the suites with {args.seeds} seeds', found[:3])

        def mistake(n):
            name, file, pattern, replacement = MISTAKES[n]
            c, runtime = f'{folder}/c', HERE
            if file == PROGRAM:
                changed = {f: re.sub(pattern, replacement, t) for f, t in texts.items()}
                if changed == texts:
                    return 'the text to change is not there'
                c = f'{folder}/c{n}'
                write_c(c, changed)
            else:
                runtime = f'{folder}/runtime{n}'
                reason = copy_of_runtime(runtime, file, pattern, replacement)
                if reason:
                    return reason
            build(c, f'mistake{n}', runtime)
            got = problems(f'mistake{n}', range(1, 9))
            if any(str(error).startswith('no end') for _, _, error in got):
                return f'a program does not end: {got[:3]}'
            return '' if got else 'nobody noticed'

        for n, problem in enumerate(pool.map(mistake, range(len(MISTAKES)))):
            report(f'mistake noticed: {MISTAKES[n][0]}', problem)
    print(f'{failed} failed' if failed else 'all as wanted')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
