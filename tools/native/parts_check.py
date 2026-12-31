#!/usr/bin/env python3
"""The compiler makes the same of a program in one task and in several, whichever has its turn when.

    tools/native/parts_check.py [--seeds N] [--large] [--mistakes]

The suites in boot/tests/in_parts.tw run with -DTW_TASK_SEED: each seed ends turns at other checks, and does so again in the
same places. And they run as a program does, on all processors. One seed also runs with checks: -DTW_DEBUG looks at the type of each
object, and with -DTW_TASK_CHECK nothing that a task can get may have an owner. What these find depends little on the turns, and they
make the suites many times slower. `--large` compiles the compiler itself in several tasks as well, on all processors.

tools/parts_mistakes.py checks that these suites notice mistakes. Those that only matter if a turn ends between two steps are here:
`--mistakes` builds each into a small program with the suite about dividing work, and one of the seeds has to notice it.

Needs about 400 s of processor time, most of it to compile the C of the suites three times, or one if that is not new. `--large` takes some
minutes more.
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
    ('a thing is taken in two steps', PARTS,
     'now := progress.update(take)',
     'before := progress.get()\n      s.before_run(0)\n      now := before.take()\n      progress.set(now)'),
    ('a thing is finished in two steps', PARTS,
     'progress.update(fn(p) { p.finish(users[thing]) }).to_wake',
     '{\n            before := progress.get()\n            s.before_run(0)\n            '
     'progress.set(before.finish(users[thing]))\n            progress.get().to_wake\n          }'),
    ('what a run found is kept in two steps', PARTS,
     'finish := work(run * count / runs, (run + 1) * count / runs)\n      done.update(fn(all) { all.set(run, finish).unwrap() })',
     'all := done.get()\n      finish := work(run * count / runs, (run + 1) * count / runs)\n      done.set(all.set(run, finish).unwrap())'),
    ('a result for others is kept in two steps', PARTS,
     'results.update(fn(all) { all.set(thing, .Some(result)).unwrap() })', 'results.set(found.set(thing, .Some(result)).unwrap())'),
]
# Seeds for each of them. The program that they are built into has only the tests of dividing work, so it is small and runs at once.
SEEDS_OF_MISTAKES = 50

# How the programs are built: with an order of turns for each seed, or for all processors.
IN_TURNS = ['-O1', '-DTW_TASK_SEED']
THREADS = ['-O2', '-DTW_CHECK_STOPS', '-DTW_CHECK_WAITS']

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
        def c_of(source, root=ROOT, name=None, **env):
            out = f'{folder}/{name or source}-c'
            subprocess.run([builder(args.twk), 'build', 'boot/tests/' + source + '.tw', '--c-files', out],
                           check=True, capture_output=True, cwd=root, env={**os.environ, **env})
            return out

        def compiled(c, *options):
            out = f'{c}-{"".join(options)}'
            subprocess.run([f'{HERE}/build.sh', c, '-o', out, *options], check=True,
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
        checked = [*IN_TURNS, '-DTW_DEBUG', '-DTW_TASK_CHECK']
        suites = c_of('in_parts')
        with_checks = pool.submit(
            lambda: problem(compiled(c_of('in_parts', name='followed', TWINKLE_TASK_CHECK='1'), *checked), 0))
        on_threads = pool.submit(lambda: problem(compiled(suites, *THREADS), 1))
        program = compiled(suites, *IN_TURNS)

        def noticed(numbered):
            i, (_, file, text, becomes) = numbered
            copy = f'{folder}/copy{i}'
            shutil.copytree(f'{ROOT}/boot', f'{copy}/boot')
            shutil.copy(f'{ROOT}/twinkle.toml', copy)
            with open(f'{copy}/{file}') as f:
                source = f.read()
            assert source.count(text) == 1, text
            with open(f'{copy}/{file}', 'w') as f:
                f.write(source.replace(text, becomes))
            wrong = compiled(c_of('dividing', root=copy, name=f'mistake{i}'), *IN_TURNS)
            return any(problem(wrong, seed) for seed in range(SEEDS_OF_MISTAKES))

        found = [x for x in pool.map(lambda seed: problem(program, seed), range(args.seeds)) if x]
        report(f'the suites with {args.seeds} seeds', found[:3])
        if args.mistakes:
            for (name, *_), was in zip(MISTAKES, pool.map(noticed, enumerate(MISTAKES))):
                report(f'noticed: {name}', None if was else 'no seed notices it')
        report('the suites with checks', with_checks.result())
        report('the suites on all processors', on_threads.result())
        if args.large:
            large = compiled(c_of('large_in_parts'), *THREADS)
            report('the compiler compiled in several tasks', problem(large, 1))
    print(f'{failed} failed' if failed else 'all as wanted')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
