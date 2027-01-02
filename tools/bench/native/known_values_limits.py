#!/usr/bin/env python3
"""What the parts of `known_values` and `limits` bring, and how far to search: instructions of the benchmarks and of the compiler, and what it costs to
make their code.

    tools/bench/native/known_values_limits.py [--runs N] [--programs NAME,...] [WAY ...]

Each WAY is one change in a copy of the code generator, see below. WAY chooses those whose name contains it. All are compared with the code generator as
it is. Instructions, and the least of several runs. A tool for us, not a part of the regular checks. Only on macOS with arm64.
"""
import argparse
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(f'{HERE}/../../..')
sys.path[:0] = [f'{ROOT}/tools/checks/native', f'{ROOT}/tools/checks/native/machine_code']
from check import C_RUNTIME, NOT_RUN, no_machine_code
import inlining_limits
from inlining_limits import MAIN, benchmarks, build_loader, counted, results, size_of_code, table

FOLDER = f'{ROOT}/target/known_values_limits'
inlining_limits.FOLDER = FOLDER
NATIVE = 'src/compiler/codegen/native'
DEEPEST = (f'{NATIVE}/limits.tw', 'deepest := 8')
WAYS = {
    **{f'{n} steps': (*DEEPEST, f'deepest := {n}') for n in (0, 2, 4, 6, 12)},
    'what can change is read again': (f'{NATIVE}/known_values.tw', '  if earlier.since == known.now.since and',
                                      '  if earlier.read == 0 and earlier.since == known.now.since and'),
    'no questions with a sign': (f'{NATIVE}/limits.tw', '.IsLess(x, y) => cond {\n', '.IsLess(x, y) => cond {\n        true => .None,\n'),
    'arrays have no room': (f'{NATIVE}/limits.tw', 'or is_in_room(known, w, x, y)', ''),
}


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('ways', nargs='*', metavar='WAY')
    p.add_argument('--runs', type=int, default=3)
    p.add_argument('--programs', help='benchmarks, or `compiler` (default: all)')
    p.add_argument('--twk', default=os.environ.get('TWK', f'{ROOT}/target/twk'))
    args = p.parse_args()
    if no_machine_code():
        return NOT_RUN
    os.makedirs(f'{FOLDER}/files', exist_ok=True)
    loader = build_loader(args.twk, f'{FOLDER}/files', '-DTW_THREADS=1')
    chosen = {name: way for name, way in WAYS.items() if not args.ways or any(w in name for w in args.ways)}
    names, makers = ['now', *chosen], []
    for i, name in enumerate(names):
        copy = f'{FOLDER}/copy'
        shutil.rmtree(copy, ignore_errors=True)
        shutil.copytree(f'{ROOT}/src', f'{copy}/src')
        shutil.copy(f'{ROOT}/twinkle.toml', copy)
        if i:
            file, old, new = chosen[name]
            with open(f'{copy}/{file}') as f:
                text = f.read()
            if text.count(old) != 1:
                sys.exit(f'{name}: the text to change has to be in {file} once')
            with open(f'{copy}/{file}', 'w') as f:
                f.write(text.replace(old, new))
        makers.append(f'{FOLDER}/make{i}')
        subprocess.run([f'{C_RUNTIME}/build.sh', f'{copy}/src/tests/make_whole_program.tw', '-o', makers[i], '--strip-debug', '-DTW_THREADS=1'],
                       check=True, env={**os.environ, 'TWK': args.twk})
    cost, size, work = [], [], []
    for name in args.programs.split(',') if args.programs else [*benchmarks.PROGRAMS, 'compiler']:
        source, arguments = (MAIN, ['build', MAIN, '-o', f'{FOLDER}/out.wasm']) if name == 'compiler' else (
            f'{ROOT}/examples/performance/native/{name}.tw', [])
        bases = [f'{FOLDER}/{i}_{name}' for i in range(len(names))]
        cost.append((name, [min(counted([make, source, base], {})[0] for _ in range(args.runs)) for make, base in zip(makers, bases)]))
        size.append((name, [size_of_code(base) for base in bases]))
        ran = [[counted([loader, 'run', f'{base}.image', *arguments], {}) for _ in range(args.runs)] for base in bases]
        if name != 'compiler' and any(results(name, out) != results(name, ran[0][0][1]) for runs in ran for _, out in runs):
            sys.exit(f'{name} gives something else')
        work.append((name, [min(count for count, _ in runs) for runs in ran]))
    table('M instructions when it runs', names, work)
    table('Bytes of code', names, size)
    table('M instructions from the source to the code', names, cost)
    return 0


if __name__ == '__main__':
    sys.exit(main())
