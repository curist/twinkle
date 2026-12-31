#!/usr/bin/env python3
"""The compiler makes the same of a program in one task and in several, whichever has its turn when.

    tools/native/parts_check.py [--seeds N] [--large] [--mistakes]

The suites in boot/tests/in_parts.tw run with -DTW_TASK_SEED: each seed ends turns at other checks, and does so again in the
same places. And they run as a program does, on all processors. With -DTW_TASK_CHECK nothing that a task can get may have an owner. `--large` compiles the compiler itself in several tasks as
well, on all processors, which takes some minutes of processor time.

tools/parts_mistakes.py checks that these suites notice mistakes. Those that only matter if a turn ends between two steps are here:
`--mistakes` builds each into a copy of the compiler, and one of the seeds has to notice it.

Needs about 100 s of processor time, more if the C is not compiled yet. `--large` takes some minutes more, most of it to compile the C.
"""
import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

from check import HERE, ROOT, builder, jobs, natively, outcome

# What tasks do together in one step, done in two: another task can come in between.
PARTS = 'boot/compiler/parts.tw'
MISTAKES = [
    ('a run is taken in two steps', PARTS,
     'run := next.update(fn(n) { n + 1 }) - 1', 'run := next.get()\n      s.before_run(run)\n      next.set(run + 1)'),
    ('a result is kept in two steps', PARTS,
     'finish := work(run * count / runs, (run + 1) * count / runs)\n      done.update(fn(all) { all.set(run, finish).unwrap() })',
     'all := done.get()\n      finish := work(run * count / runs, (run + 1) * count / runs)\n      done.set(all.set(run, finish).unwrap())'),
]

# A program that takes so long has failed.
FAR_AWAY = 1200


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--twk', default=os.environ.get('TWK', f'{ROOT}/target/twk'))
    p.add_argument('--seeds', type=int, default=20)
    p.add_argument('--large', action='store_true')
    p.add_argument('--mistakes', action='store_true')
    args = p.parse_args()
    failed = 0

    def report(name, problem):
        nonlocal failed
        failed += bool(problem)
        print(f'{"FAILED" if problem else "ok":7}{name}' + (f'\n  {problem}' if problem else ''), flush=True)

    with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(jobs(4)) as pool:
        def build(source, *options, root=ROOT, name=None):
            out = f'{folder}/{name or source}'
            subprocess.run([builder(args.twk), 'build', 'boot/tests/' + source + '.tw', '--c-files', f'{out}-c'],
                           check=True, capture_output=True, cwd=root)
            subprocess.run([f'{HERE}/build.sh', f'{out}-c', '-o', out, *options], check=True,
                           env={**os.environ, 'TWK': args.twk})
            return out

        def problem(program, seed):
            """What a run with this seed says is wrong."""
            printed, error, code = outcome(natively([program]), {'TW_TASK_SEED': str(seed)}, FAR_AWAY)
            if code == 0:
                return None
            text = printed.decode(errors='replace')
            return seed, code, error or re.findall(r'x (.*)\n +-> (.*)', text)[:2] or text[-500:]

        def problems(program):
            return [x for x in pool.map(lambda seed: problem(program, seed), range(args.seeds)) if x]

        os.chdir(ROOT)
        checked = ['-O1', '-DTW_DEBUG', '-DTW_TASK_CHECK', '-DTW_TASK_SEED']
        threads = ['-O2', '-DTW_CHECK_STOPS', '-DTW_CHECK_WAITS']
        found = problems(build('in_parts', *checked))
        report(f'the suites with {args.seeds} seeds', found[:3])
        report('the suites on all processors', problem(build('in_parts', *threads, name='on_threads'), 1))
        for i, (name, file, text, becomes) in enumerate(MISTAKES if args.mistakes else []):
            copy = f'{folder}/copy{i}'
            shutil.copytree(f'{ROOT}/boot', f'{copy}/boot')
            shutil.copy(f'{ROOT}/twinkle.toml', copy)
            with open(f'{copy}/{file}') as f:
                source = f.read()
            assert source.count(text) == 1, text
            with open(f'{copy}/{file}', 'w') as f:
                f.write(source.replace(text, becomes))
            noticed = problems(build('in_parts', *checked, root=copy, name=f'mistake{i}'))
            report(f'noticed: {name}', None if noticed else 'no seed notices it')
        if args.large:
            large = build('large_in_parts', *threads)
            report('the compiler compiled in several tasks', problem(large, 1))
    print(f'{failed} failed' if failed else 'all as wanted')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
