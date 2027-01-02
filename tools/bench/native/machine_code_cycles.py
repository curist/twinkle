#!/usr/bin/env python3
"""Whether a change of the code generator saves cycles: the compiler checking its source and writing itself as Wasm, and `awfy`, as our machine code on one thread.

    tools/bench/native/machine_code_cycles.py --keep NAME              makes both with the code generator as it is now
    tools/bench/native/machine_code_cycles.py [--runs N] NAME NAME ... compares what was kept, all with the first one
    tools/bench/native/machine_code_cycles.py --each NAME NAME ...     the same for each case of `awfy`, and the other programs of examples/performance/native
    tools/bench/native/machine_code_cycles.py --static NAME NAME ...   counts arm64 words including padding without running images
    tools/bench/native/machine_code_cycles.py --json FILE NAME NAME ... also saves exact counts and every sample

The emitted field includes alignment NOPs between functions. Use twk ir --layout to separate body instructions and padding.
The least of several runs counts. The versions take turns, so that a busy moment meets all of them. The second least shows how much is noise: about 0.5%
for the compiler, and 4% for `awfy`, where it matters at which places the code is.

The source that is compiled, and that runs, is the one from the first `--keep` for all of them. What is made stays in target/machine_code_cycles or $TW_CYCLES_DIR. A tool
for us, not a part of the regular checks. Only on macOS with arm64.
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(f'{HERE}/../../..')
sys.path[:0] = [f'{ROOT}/tools/checks/native', f'{ROOT}/tools/checks/native/machine_code']
from benchmark_check import benchmarks
from check import C_RUNTIME, NOT_RUN, no_machine_code
from loader import build_loader  # noqa: E402

FOLDER = os.path.abspath(os.environ.get('TW_CYCLES_DIR', f'{ROOT}/target/machine_code_cycles'))
MAIN = f'{FOLDER}/source/src/main.tw'
BENCHMARKS = f'{FOLDER}/source/examples/performance/native'
SOURCES = {'compiler': MAIN, **{name: f'{BENCHMARKS}/{name}.tw' for name in benchmarks.PROGRAMS}}
CASES = ['bubble', 'mandelbrot', 'sieve', 'list', 'queens', 'permute', 'towers', 'bounce', 'storage', 'nbody', 'json']
# What is run: one of the sources, and its arguments.
WHOLE = {'check': ('compiler', ['check', MAIN]), 'build': ('compiler', ['build', MAIN]), 'awfy': ('awfy', [])}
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


def emitted(base):
    """Function area in 4-byte words including padding, up to the first C stub or data."""
    with open(f'{base}.symbols') as symbols:
        entries = (line.split(' ', 1) for line in symbols)
        boundaries = (int(at) for at, name in entries if name.startswith(('c ', 'data ', 'address ', 'global ')))
        end = min(boundaries, default=0)
    if end <= 0 or end % 4:
        sys.exit(f'{base}: invalid function boundary {end}')
    return end // 4


def run(name, program, args):
    """Whole-process counters and a result to check against the first run."""
    base = f'{FOLDER}/{name}/{program}'
    building = program == 'compiler' and args[0] == 'build'
    command = ['/usr/bin/time', '-l', f'{FOLDER}/{name}/loader', 'run', f'{base}.image', *args]
    with tempfile.TemporaryDirectory(dir=FOLDER) as tmp:
        if building:
            command.extend(['-o', f'{tmp}/out.wasm'])
        p = subprocess.run(command, capture_output=True, text=True)
        if p.returncode:
            sys.exit(f'{base}: {p.returncode}\n{p.stderr[-2000:]}')
        if building:
            with open(command[-1], 'rb') as wasm:
                result = hashlib.sha256(wasm.read()).hexdigest()
        elif program == 'compiler':
            result = p.stdout
        else:
            result = {case: row['checksum'] for case, row in benchmarks.parse_cases(p.stdout).items()}
            if not result or (program == 'awfy' and set(result) != set(args or CASES)):
                sys.exit(f'{base}: unexpected cases {list(result)}')
    sample = {}
    for key, what in [('cycles', 'cycles elapsed'), ('retired', 'instructions retired')]:
        match = re.search(rf'(\d+)\s+{what}', p.stderr)
        if not match or not int(match[1]):
            sys.exit(f'{base}: missing counter for {what}')
        sample[key] = int(match[1])
    return sample, result


def compare(names, runs, programs):
    report = {'parent': names[0], 'emitted': {}, 'samples': {}, 'results': {}}
    print('| Image | Version | Emitted words incl. padding | Change from parent |\n| --- | --- | ---: | ---: |')
    for source in dict.fromkeys(source for source, _ in programs.values()):
        counts = {name: emitted(f'{FOLDER}/{name}/{source}') for name in names}
        report['emitted'][source] = counts
        for name, count in counts.items():
            print(f'| {source} | {name} | {count:,} | {count - counts[names[0]]:+,} |')
    if not runs:
        return report
    print('\n| Workload | Version | M cycles | Second least | Change | M retired | Change |\n| --- | --- | ---: | ---: | ---: | ---: | ---: |')
    for program, (source, args) in programs.items():
        found = {name: [] for name in names}
        report['samples'][program] = found
        for i in range(runs):
            for name in names if i % 2 == 0 else reversed(names):
                sample, result = run(name, source, args)
                if result != report['results'].setdefault(program, result):
                    sys.exit(f'{program}: {name} output differs from {names[0]}')
                found[name].append(sample)
        parent = found[names[0]]
        parent_cycles = min(row['cycles'] for row in parent)
        parent_retired = min(row['retired'] for row in parent)
        for name in names:
            cycles = sorted(row['cycles'] for row in found[name])
            retired = min(row['retired'] for row in found[name])
            print(f'| {program} | {name} | {cycles[0] / 1e6:,.2f} | {cycles[1] / 1e6:,.2f} | {(cycles[0] / parent_cycles - 1):+.2%} '
                  f'| {retired / 1e6:,.2f} | {(retired / parent_retired - 1):+.2%} |', flush=True)
    return report


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('names', nargs='*', metavar='NAME')
    p.add_argument('--keep', metavar='NAME')
    p.add_argument('--static', action='store_true')
    p.add_argument('--json', metavar='FILE')
    p.add_argument('--each', action='store_true')
    p.add_argument('--runs', type=int, default=7)
    p.add_argument('--twk', default=os.environ.get('TWK', f'{ROOT}/target/twk'))
    args = p.parse_args()
    if len(set(args.names)) != len(args.names):
        p.error('use distinct snapshot names')
    if args.static and args.keep:
        p.error('--static only reads saved images')
    if (args.json or args.static) and not args.names:
        p.error('supply saved names to compare')
    if not args.static and no_machine_code():
        return NOT_RUN
    if args.keep:
        keep(args.twk, args.keep)
    if args.names:
        report = compare(args.names, 0 if args.static else max(2, args.runs), EACH if args.each else WHOLE)
        if args.json:
            with open(args.json, 'w') as out:
                json.dump(report, out, indent=2)
                out.write('\n')
    return 0


if __name__ == '__main__':
    sys.exit(main())
