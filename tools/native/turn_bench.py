#!/usr/bin/env python3
"""What the checks in loops and circles of calls cost (boot/compiler/codegen/c/checks.tw).

    tools/native/turn_bench.py --base FOLDER [--time] [PROGRAM ...]

Every case of the benchmarks (examples/performance/native) runs in a program that also starts a task. One side comes from
`--base`, another checkout such as one of before a change, the other side from this one. Each has its own compiler and runtime, as
one does not fit the other for long. target/twk has to be there in both.

It counts instructions on macOS, which other programs do not change much. With --time, the time of each side as well, the
best of several runs taken in turn: only if nothing else is running.
"""
import argparse
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

from check import ROOT, jobs

sys.path.insert(0, f'{ROOT}/examples/performance/native')
import run as benchmarks

# A program that starts a task, and runs only the case that is its argument.
CHANGES = {
    'use @std.date\n': 'use @std.date\nuse @std.proc\n',
    'warmup_rounds := 30': 'warmup_rounds := 0',
    'pub fn run_all(benches: Vector<Benchmark>) {\n':
        'pub fn run_all(benches: Vector<Benchmark>) {\n  Task.spawn(fn() { {} }).await()\n  only := proc.args().last().unwrap()\n',
    '    b.run_one()': '    if only == "--names" {\n      println("NAME ${b.name}")\n    }\n    if b.name != only {\n      continue\n    }\n'
                       '    b.run_one()',
}


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('programs', nargs='*', default=benchmarks.PROGRAMS)
    p.add_argument('--base', required=True, type=os.path.abspath)
    p.add_argument('--time', action='store_true')
    p.add_argument('--runs', type=int, default=3)
    args = p.parse_args()
    sides = {'base': args.base, 'new': ROOT}

    with tempfile.TemporaryDirectory() as folder:
        shutil.copytree(f'{ROOT}/examples/performance', f'{folder}/examples/performance')
        shutil.copy(f'{ROOT}/twinkle.toml', folder)
        harness = f'{folder}/examples/performance/native/harness.tw'
        text = open(harness).read()
        for old, new in CHANGES.items():
            if text.count(old) != 1:
                sys.exit(f'{harness} has no `{old}`')
            text = text.replace(old, new)
        with open(harness, 'w') as f:
            f.write(text)

        def build(side, program):
            source = f'{folder}/examples/performance/native/{program}.tw'
            subprocess.run([f'{sides[side]}/tools/native/build.sh', source, '-o', f'{folder}/{side}_{program}'], check=True,
                           env={**{k: v for k, v in os.environ.items() if k != 'TWK_BUILDS'}, 'TWK': f'{sides[side]}/target/twk'})

        def run(side, program, case):
            done = subprocess.run(['/usr/bin/time', '-l', f'{folder}/{side}_{program}', case], capture_output=True, text=True, check=True)
            measured = benchmarks.parse_cases(done.stdout)[case]
            return int(re.search(r'(\d+)\s+instructions retired', done.stderr)[1]), measured['median'], measured['checksum']

        with ThreadPoolExecutor(jobs(4)) as pool:
            list(pool.map(lambda x: build(*x), [(side, program) for side in sides for program in args.programs]))
        logs = {'instructions': [], 'time': []}
        for program in args.programs:
            names = subprocess.run([f'{folder}/new_{program}', '--names'], capture_output=True, text=True, check=True).stdout
            for case in re.findall(r'^NAME (.*)$', names, re.M):
                got = {side: [] for side in sides}
                for _ in range(args.runs):
                    for side in sides:
                        got[side].append(run(side, program, case))
                if len({c for runs in got.values() for _, _, c in runs}) != 1:
                    sys.exit(f'{program}, {case}: the two sides do not calculate the same')
                line = f'{program:22}{case:28}'
                for column, name in enumerate(logs if args.time else ['instructions']):
                    base, new = (min(r[column] for r in got[side]) for side in sides)
                    logs[name].append(math.log(new / base))
                    line += f'{100 * (new / base - 1):+9.2f}% {name}'
                print(line, flush=True)
        for name, values in logs.items():
            if values:
                print(f'geometric mean, {name}: {100 * (math.exp(sum(values) / len(values)) - 1):+.2f}%')
        size = {side: sum(os.path.getsize(f'{folder}/{side}_{x}') for x in args.programs) for side in sides}
        print(f'bytes of the programs: {size["base"]} -> {size["new"]}')


if __name__ == '__main__':
    main()
