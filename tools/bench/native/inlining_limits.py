#!/usr/bin/env python3
"""What other limits for putting functions in place of calls would give: instructions of the benchmarks and of the compiler, and what it costs to
make their code.

    tools/bench/native/inlining_limits.py [--runs N] [--programs NAME,...] [LIMITS ...]

LIMITS is a list like `COPIED=40,MOVED=100`, with names of the fields of `Limits` in src/compiler/codegen/native/inline_choice.tw: COPIED, MOVED
and GROWTH. What is not in it is as usual. The first column is what the compiler has now, and all others are compared with it. Without LIMITS
it goes through those below.

Instructions, and the least of several runs. Cycles are for tools/bench/native/machine_code_cycles.py, since they need a quiet machine. A tool for us, not a
part of the regular checks. Only on macOS with arm64.
"""
import argparse
import math
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(f'{HERE}/../../..')
sys.path[:0] = [f'{ROOT}/tools/checks/native', f'{ROOT}/tools/checks/native/machine_code', f'{ROOT}/examples/performance/native']
from check import C_RUNTIME, NOT_RUN, no_machine_code
import run as benchmarks  # noqa: E402
from loader import build_loader, code_in  # noqa: E402

FOLDER = f'{ROOT}/target/inlining_limits'
MAIN = f'{ROOT}/src/main.tw'
WAYS = ['COPIED=0,MOVED=0', 'COPIED=0', 'COPIED=10', 'COPIED=30', 'COPIED=40', 'COPIED=80', 'MOVED=0', 'MOVED=50', 'MOVED=100', 'MOVED=400', 'MOVED=1000',
        'GROWTH=50', 'GROWTH=1000']


def counted(command, env):
    p = subprocess.run(['/usr/bin/time', '-l', *command], capture_output=True, text=True, env={**os.environ, **env})
    if p.returncode:
        sys.exit(f'{" ".join(command)}: {p.returncode}\n{p.stderr[-2000:]}')
    return int(re.search(r'(\d+)\s+instructions retired', p.stderr)[1]) / 1e6, p.stdout


def results(name, out):
    """What has to be the same with all limits."""
    if name == 'compiler':
        with open(f'{FOLDER}/out.wasm', 'rb') as f:
            return f.read()
    return {case: found['checksum'] for case, found in benchmarks.parse_cases(out).items()}


def table(title, names, rows):
    print(f'\n{title}\n\n| | now | {" | ".join(names[1:])} |\n|{" --- |" * (len(names) + 1)}')
    for row, values in rows:
        print(f'| {row} | {values[0]:,.0f} | {" | ".join(f"{(v / values[0] - 1) * 100:+.1f}%" for v in values[1:])} |')
    means = [math.exp(sum(math.log(v[i] / v[0]) for _, v in rows) / len(rows)) for i in range(len(names))]
    print(f'| mean | | {" | ".join(f"{(m - 1) * 100:+.1f}%" for m in means[1:])} |', flush=True)


def size_of_code(base):
    with open(f'{base}.image', 'rb') as f:
        code = code_in(f.read())
    return code.stop - code.start


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('limits', nargs='*', metavar='LIMITS')
    p.add_argument('--runs', type=int, default=3)
    p.add_argument('--programs', help='benchmarks, or `compiler` (default: all)')
    p.add_argument('--twk', default=os.environ.get('TWK', f'{ROOT}/target/twk'))
    args = p.parse_args()
    if no_machine_code():
        return NOT_RUN
    os.makedirs(f'{FOLDER}/files', exist_ok=True)
    loader = build_loader(args.twk, f'{FOLDER}/files', '-DTW_THREADS=1')

    def maker(name, *options):
        subprocess.run([f'{C_RUNTIME}/build.sh', f'{ROOT}/src/tests/make_whole_program.tw', '-o', f'{FOLDER}/{name}', '--strip-debug', '-DTW_THREADS=1',
                        *options], check=True, env={**os.environ, 'TWK': args.twk})
        return f'{FOLDER}/{name}'

    # A small program is made without the collector, since when that starts would be noise in what the code costs.
    makers = {False: maker('make_small', '-DTW_NEVER_FREE'), True: maker('make')}

    ways = ['', *(args.limits or WAYS)]
    wanted = args.programs.split(',') if args.programs else [*benchmarks.PROGRAMS, 'compiler']
    cost, size, work = [], [], []
    for name in wanted:
        source, arguments = (MAIN, ['build', MAIN, '-o', f'{FOLDER}/out.wasm']) if name == 'compiler' else (
            f'{ROOT}/examples/performance/native/{name}.tw', [])
        bases = [f'{FOLDER}/{i}_{name}' for i in range(len(ways))]
        envs = [{f'INLINE_{part.split("=")[0]}': part.split('=')[1] for part in way.split(',') if part} for way in ways]
        cost.append((name, [min(counted([makers[name == 'compiler'], source, base], env)[0] for _ in range(args.runs)) for base, env in zip(bases, envs)]))
        size.append((name, [size_of_code(base) for base in bases]))
        least, right = [math.inf] * len(ways), None
        for _ in range(args.runs):
            for i, base in enumerate(bases):
                count, out = counted([loader, 'run', f'{base}.image', *arguments], {})
                least[i] = min(least[i], count)
                found = results(name, out)
                right = right or found
                if found != right:
                    sys.exit(f'{name} gives something else with {ways[i] or "the usual limits"}')
        work.append((name, least))
    table('M instructions when it runs', ways, work)
    table('Bytes of code', ways, size)
    table('M instructions from the source to the code', ways, cost)
    return 0


if __name__ == '__main__':
    sys.exit(main())
