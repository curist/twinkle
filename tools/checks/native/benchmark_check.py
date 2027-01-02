#!/usr/bin/env python3
"""Run the benchmarks of examples/performance/native with few rounds and many collections, in which all
objects are checked, and compare their checksums with those on V8. They make more objects, and of more
kinds, than tools/checks/native/programs, and hold old versions of large vectors and dicts.

    tools/checks/native/benchmark_check.py [--builds O0,O2] [--every N] [PROGRAM ...]

With a smaller N there are more collections. A program with a million objects takes long then.
"""
import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

from check import C_RUNTIME, BUILDS, HERE, ON_NODE, ROOT, jobs, often, outcome

sys.path.insert(0, f'{ROOT}/examples/performance/native')
import run as benchmarks

ROUNDS = {'warmup_rounds := 30': 'warmup_rounds := 0', 'measured_rounds := 20': 'measured_rounds := 4'}


def checksums(result):
    printed, error, code = result
    cases = {name: case['checksum'] for name, case in benchmarks.parse_cases(printed.decode()).items()}
    return error or (cases if cases and code == 0 else f'exit code {code}')


def with_few_rounds(folder):
    """Copies the benchmarks to a folder, and gives the path of a program there by its name."""
    # As in the repository, since `awfy` uses programs of the folder beside it by their full path.
    shutil.copytree(f'{ROOT}/examples/performance', f'{folder}/examples/performance')
    shutil.copy(f'{ROOT}/twinkle.toml', folder)
    harness = f'{folder}/examples/performance/native/harness.tw'
    text = open(harness).read()
    for old, new in ROUNDS.items():
        if text.count(old) != 1:
            sys.exit(f'{harness} has no `{old}`')
        text = text.replace(old, new)
    with open(harness, 'w') as f:
        f.write(text)
    return lambda program: f'{folder}/examples/performance/native/{program}.tw'


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('programs', nargs='*', default=benchmarks.PROGRAMS)
    p.add_argument('--twk', default=os.path.abspath(os.environ.get('TWK', f'{ROOT}/target/twk')))
    p.add_argument('--builds', default='O0,O2')
    p.add_argument('--every', type=int, default=20011)
    p.add_argument('--jobs', type=int, default=jobs(4))
    args = p.parse_args()

    with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(args.jobs) as pool:
        source_of = with_few_rounds(folder)

        def judge(program):
            source = source_of(program)
            want = checksums(outcome([ON_NODE, 'run', source]))
            problems = [] if isinstance(want, dict) else [f'on V8: {want}']
            for build in args.builds.split(','):
                exe = f'{folder}/{program}_{build}'
                subprocess.run([f'{C_RUNTIME}/build.sh', source, '-o', exe, *BUILDS[build]],
                               check=True, env={**os.environ, 'TWK': args.twk})
                got = checksums(outcome([exe], often(args.every), 600))
                if got != want:
                    problems.append(f'{build}: {got}, wanted {want}')
            return problems

        failed = 0
        for program, problems in zip(args.programs, pool.map(judge, args.programs)):
            failed += bool(problems)
            print(f'{"FAILED" if problems else "ok":7}{program}' + ''.join(f'\n  {x}' for x in problems), flush=True)
    print(f'{failed} failed')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
