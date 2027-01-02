#!/usr/bin/env python3
"""Whether a change of the code generator saves cycles: the compiler that writes itself as Wasm, and `awfy`, as our machine code on one thread.

    tools/bench/native/machine_code_cycles.py --keep NAME              makes both with the code generator as it is now
    tools/bench/native/machine_code_cycles.py [--runs N] NAME NAME ... compares what was kept, all with the first one
    tools/bench/native/machine_code_cycles.py --each NAME NAME ...     the same for each case of `awfy`, and the other programs of examples/performance/native

The least of several runs counts. The versions take turns, so that a busy moment meets all of them. The second least shows how much is noise: about 0.5%
for the compiler, and 4% for `awfy`, where it matters at which places the code is.

The source that is compiled, and that runs, is the one from the first `--keep` for all of them. What is made stays in target/machine_code_cycles. A tool
for us, not a part of the regular checks. Only on macOS with arm64.
"""
import argparse
import os
import re
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(f'{HERE}/../../..')
sys.path[:0] = [f'{ROOT}/tools/checks/native', f'{ROOT}/tools/checks/native/machine_code']
from benchmark_check import benchmarks
from check import C_RUNTIME, NOT_RUN, no_machine_code
from loader import build_loader  # noqa: E402

FOLDER = f'{ROOT}/target/machine_code_cycles'
MAIN = f'{FOLDER}/source/src/main.tw'
BENCHMARKS = f'{FOLDER}/source/examples/performance/native'
SOURCES = {'compiler': MAIN, **{name: f'{BENCHMARKS}/{name}.tw' for name in benchmarks.PROGRAMS}}
CASES = ['bubble', 'mandelbrot', 'sieve', 'list', 'queens', 'permute', 'towers', 'bounce', 'storage', 'nbody', 'json']
# What is run: one of the sources, and its arguments.
WHOLE = {'compiler': ('compiler', ['build', MAIN, '-o', f'{FOLDER}/out.wasm']), 'awfy': ('awfy', [])}
EACH = {**{case: ('awfy', [case]) for case in CASES}, **{name: (name, []) for name in benchmarks.PROGRAMS if name != 'awfy'}}


def keep(twk, name):
    if not os.path.exists(f'{FOLDER}/source'):
        for part in ('src', 'examples'):
            shutil.copytree(f'{ROOT}/{part}', f'{FOLDER}/source/{part}', dirs_exist_ok=True)
        shutil.copy(f'{ROOT}/twinkle.toml', f'{FOLDER}/source')
    # Code and runtime fit each other, so each version has its own.
    os.makedirs(f'{FOLDER}/{name}/files', exist_ok=True)
    os.replace(build_loader(twk, f'{FOLDER}/{name}/files', '-DTW_THREADS=1'), f'{FOLDER}/{name}/loader')
    make = f'{FOLDER}/{name}/make'
    subprocess.run([f'{C_RUNTIME}/build.sh', f'{ROOT}/src/tests/make_whole_program.tw', '-o', make, '--strip-debug'], check=True, env={**os.environ, 'TWK': twk})
    for program, source in SOURCES.items():
        subprocess.run([make, source, f'{FOLDER}/{name}/{program}'], check=True)


def run(name, program, args):
    """Cycles and instructions of the whole process, in millions."""
    base = f'{FOLDER}/{name}/{program}'
    p = subprocess.run(['/usr/bin/time', '-l', f'{FOLDER}/{name}/loader', 'run', f'{base}.image', *args], capture_output=True, text=True)
    if p.returncode:
        sys.exit(f'{base}: {p.returncode}\n{p.stderr[-2000:]}')
    return [int(re.search(rf'(\d+)\s+{what}', p.stderr)[1]) / 1e6 for what in ('cycles elapsed', 'instructions retired')]


def compare(names, runs, programs):
    print('| | | M cycles | second least | against the first | M instructions | against the first |\n| --- | --- | --- | --- | --- | --- | --- |')
    for program, (source, args) in programs.items():
        found = {name: [] for name in names}
        for i in range(runs):
            for name in names if i % 2 == 0 else reversed(names):
                found[name].append(run(name, source, args))
        first = None
        for name in names:
            cycles, instructions = (sorted(column) for column in zip(*found[name]))
            first = first or (cycles[0], instructions[0])
            print(f'| {program} | {name} | {cycles[0]:,.0f} | {cycles[1]:,.0f} | {(cycles[0] / first[0] - 1) * 100:+.1f}% '
                  f'| {instructions[0]:,.0f} | {(instructions[0] / first[1] - 1) * 100:+.1f}% |', flush=True)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('names', nargs='*', metavar='NAME')
    p.add_argument('--keep', metavar='NAME')
    p.add_argument('--each', action='store_true')
    p.add_argument('--runs', type=int, default=7)
    p.add_argument('--twk', default=os.environ.get('TWK', f'{ROOT}/target/twk'))
    args = p.parse_args()
    if no_machine_code():
        return NOT_RUN
    if args.keep:
        keep(args.twk, args.keep)
    if args.names:
        compare(args.names, max(2, args.runs), EACH if args.each else WHOLE)
    return 0


if __name__ == '__main__':
    sys.exit(main())
