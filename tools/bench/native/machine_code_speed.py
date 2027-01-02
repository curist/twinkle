#!/usr/bin/env python3
"""How fast programs with records are in our machine code, against the C backend with clang's `-O2` and `-O0`, in cycles and instructions.

    tools/bench/native/machine_code_speed.py [NAME ...]

The programs are functions of tools/bench/native/speed_programs.tw. Each runs several times and the least counts, since other programs on the
machine only add. All have to print the same. With `-O0` the runtime is compiled that way too. The one that our code uses has `-O2`, as it would in `twk`.
Only on macOS with arm64.
"""
import argparse
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(f'{HERE}/../../..')
sys.path[:0] = [f'{ROOT}/tools/checks/native', f'{ROOT}/tools/checks/native/machine_code']
from check import C_RUNTIME, NOT_RUN, no_machine_code
from loader import build_loader  # noqa: E402

# How many rounds take long enough.
PROGRAMS = {'trees': 400, 'walks': 6000, 'lists': 20000, 'moved': 40_000_000, 'shapes': 20000}
RUNS = 5


def run(command):
    p = subprocess.run(command, capture_output=True, text=True)
    if p.returncode:
        sys.exit(f'{" ".join(command)}: {p.returncode}\n{p.stdout}{p.stderr}')
    return p


def counted(command):
    """What it prints, and the least cycles and instructions, in millions."""
    found = []
    for _ in range(RUNS):
        p = run(['/usr/bin/time', '-l', *command])
        found.append([int(re.search(rf'(\d+)\s+{what}', p.stderr)[1]) / 1e6 for what in ('cycles elapsed', 'instructions retired')])
    return p.stdout.strip(), [min(column) for column in zip(*found)]


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('names', nargs='*', metavar='NAME')
    p.add_argument('--twk', default=os.environ.get('TWK', f'{ROOT}/target/twk'))
    p.add_argument('--keep', help='a folder for the files')
    args = p.parse_args()
    if no_machine_code():
        return NOT_RUN
    with tempfile.TemporaryDirectory() as temporary:
        folder = args.keep or temporary
        os.makedirs(folder, exist_ok=True)
        loader = build_loader(args.twk, folder)
        print('| Millions | Cycles, ours | `-O2` | `-O0` | Instructions, ours | `-O2` | `-O0` |\n| --- | --- | --- | --- | --- | --- | --- |')
        for name in args.names or PROGRAMS:
            run([args.twk, 'run', f'{ROOT}/src/tests/make_machine_code_for.tw', folder, f'{HERE}/speed_programs.tw', name, str(PROGRAMS[name])])
            path = f'{folder}/{name}'
            ways = {'ours': [loader, f'{path}.image', f'{path}.calls', 'all']}
            for level in ('O2', 'O0'):
                run([f'{C_RUNTIME}/build.sh', f'{path}.tw', '-o', f'{path}_{level}', f'-{level}', '--strip-debug'])
                ways[level] = [f'{path}_{level}']
            results = {way: counted(command) for way, command in ways.items()}
            if len({printed for printed, _ in results.values()}) != 1:
                sys.exit(f'{name}: they print different results: { {way: printed for way, (printed, _) in results.items()} }')
            numbers = [f'{results[way][1][i]:,.0f}' for i in (0, 1) for way in ways]
            print(f'| `{name}` | {" | ".join(numbers)} |', flush=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
