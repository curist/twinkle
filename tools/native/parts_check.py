#!/usr/bin/env python3
"""The compiler makes the same of a program in one task and in several, whichever has its turn when.

    tools/native/parts_check.py [--seeds N] [--large]

The suites in boot/tests/in_parts.tw run with -DTW_TASK_SEED: each seed ends turns at other checks, and does so again in the
same places. With -DTW_TASK_CHECK nothing that a task can get may have an owner. `--large` compiles the compiler itself in several tasks as
well, which takes some minutes of processor time.

tools/parts_mistakes.py checks that these suites notice mistakes.

Needs about 100 s of processor time, more if the C is not compiled yet. `--large` takes some minutes more, most of it to compile the C.
"""
import argparse
import os
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

from check import HERE, ROOT, builder, jobs, natively, outcome

# A program that takes so long has failed.
FAR_AWAY = 1200


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--twk', default=os.environ.get('TWK', f'{ROOT}/target/twk'))
    p.add_argument('--seeds', type=int, default=30)
    p.add_argument('--large', action='store_true')
    args = p.parse_args()
    failed = 0

    def report(name, problem):
        nonlocal failed
        failed += bool(problem)
        print(f'{"FAILED" if problem else "ok":7}{name}' + (f'\n  {problem}' if problem else ''), flush=True)

    with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(jobs(4)) as pool:
        def build(source, *options):
            out = f'{folder}/{source}'
            subprocess.run([builder(args.twk), 'build', f'{ROOT}/boot/tests/{source}.tw', '--c-files', f'{out}-c'],
                           check=True, capture_output=True)
            subprocess.run([f'{HERE}/build.sh', f'{out}-c', '-o', out, '-DTW_TASK_SEED', *options], check=True,
                           env={**os.environ, 'TWK': args.twk})
            return out

        def problem(program, seed):
            """What a run with this seed says is wrong."""
            printed, error, code = outcome(natively([program]), {'TW_TASK_SEED': str(seed)}, FAR_AWAY)
            if code == 0:
                return None
            text = printed.decode(errors='replace')
            return seed, code, error or re.findall(r'x (.*)\n +-> (.*)', text)[:2] or text[-500:]

        os.chdir(ROOT)
        suites = build('in_parts', '-O1', '-DTW_DEBUG', '-DTW_TASK_CHECK')
        found = [x for x in pool.map(lambda seed: problem(suites, seed), range(args.seeds)) if x]
        report(f'the suites with {args.seeds} seeds', found[:3])
        if args.large:
            large = build('large_in_parts', '-O2')
            report('the compiler compiled in several tasks', problem(large, 1))
    print(f'{failed} failed' if failed else 'all as wanted')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
