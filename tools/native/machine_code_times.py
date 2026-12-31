#!/usr/bin/env python3
"""How fast programs are in our machine code, and how soon they start, against the C backend with `-O2` and `-O0`, and V8.

    tools/native/machine_code_times.py FOLDER --build         makes all that is measured, which takes minutes and may share the machine
    tools/native/machine_code_times.py FOLDER [PART ...]      measures `benchmarks`, `compiler` or `start`, or all. Nothing else may run

- `benchmarks`: examples/performance/native. The time is the least of a round, as the program itself measures it, and the geometric mean over the
  cases of a program. Cycles and instructions are those of the whole process, so for V8 they have its own compilers and the warm-up in them.
- `compiler`: checks its own source, and makes Wasm of it.
- `start`: from the source to the first line of output. With C the store is empty once, and filled after that. zig's own cache is always filled.
  Of `awfy` it runs no case, since the runtime keeps output back until there is much of it, or the program waits or ends.

The least of several runs counts. Only on macOS with arm64.
"""
import argparse
import os
import platform
import pty
import re
import shlex
import shutil
import subprocess
import sys
import time

from benchmark_check import benchmarks
from check import HERE, ROOT

sys.path.insert(0, f'{HERE}/machine_code')
from loader import build_loader  # noqa: E402

MAIN = f'{ROOT}/boot/main.tw'
SOURCES = f'{ROOT}/examples/performance/native'
SIDES = ['ours', '-O2', '-O0', 'V8']
ONE = '-DTW_THREADS=1'
STARTED = {'hi': [], 'awfy': ['none'], 'compiler': ['--help']}


def run(command, **more):
    p = subprocess.run(command, capture_output=True, text=True, errors='replace', **more)
    if p.returncode:
        sys.exit(f'{" ".join(command)}: {p.returncode}\n{p.stdout[-2000:]}{p.stderr[-2000:]}')
    return p


def build(folder, twk):
    environment = {**os.environ, 'TWK': twk}

    def native(source, out, *options):
        run([f'{HERE}/build.sh', source, '-o', f'{folder}/{out}', '--strip-debug', *options], env=environment)
        print(out, flush=True)

    os.makedirs(folder, exist_ok=True)
    with open(f'{folder}/hi.tw', 'w') as f:
        f.write('println("hi")\n')
    for name, options in {'many': [], 'one': [ONE]}.items():
        native(f'{ROOT}/boot/tests/make_whole_program.tw', f'make_{name}', *options)
        os.makedirs(f'{folder}/{name}_files', exist_ok=True)
        shutil.move(build_loader(twk, f'{folder}/{name}_files', *options), f'{folder}/load_{name}')
        for level in ('-O2', '-O0'):
            native(MAIN, f'compiler{level}_{name}', level, *options)
    run([f'{folder}/make_many', MAIN, f'{folder}/compiler'])
    for program in benchmarks.PROGRAMS:
        source = f'{SOURCES}/{program}.tw'
        run([f'{folder}/make_many', source, f'{folder}/{program}'])
        run([twk, 'build', source, '-o', f'{folder}/{program}.wasm'])
        for level in ('-O2', '-O0'):
            native(source, f'{program}{level}', level)


class Counts:
    """The least of several runs."""

    def __init__(self):
        self.of = {}

    def add(self, **found):
        for name, n in found.items():
            self.of[name] = min(n, self.of.get(name, n))


def counted(command, counts):
    """What the command prints. Its numbers go to `counts`."""
    start = time.perf_counter()
    p = run(['/usr/bin/time', '-l', *command])
    seconds = time.perf_counter() - start

    def number(what):
        return int(re.search(rf'(\d+)\s+{what}', p.stderr)[1])
    work = re.search(r'([\d.]+) real\s+([\d.]+) user\s+([\d.]+) sys', p.stderr)
    counts.add(ms=seconds * 1000, work=(float(work[2]) + float(work[3])) * 1000, cycles=number('cycles elapsed') / 1e6,
               instructions=number('instructions retired') / 1e6, memory=number('peak memory footprint') / 2**20)
    return p.stdout


def table(head, rows):
    print(f'\n| {" | ".join(head)} |\n|{" --- |" * len(head)}')
    for row in rows:
        print(f'| {" | ".join(row)} |', flush=True)


def ours(folder, program, threads='many'):
    return [f'{folder}/load_{threads}', 'run', f'{folder}/{program}.code', f'{folder}/{program}.plan']


def measure_benchmarks(folder, runs):
    v8 = shlex.split(benchmarks.SIDES['v8'][1].replace('{root}', ROOT))
    rows, all_ratios = [], {side: [] for side in SIDES[1:]}
    for program in benchmarks.PROGRAMS:
        ways = {'ours': ours(folder, program), '-O2': [f'{folder}/{program}-O2'], '-O0': [f'{folder}/{program}-O0'],
                'V8': [w.replace('{out}', f'{folder}/{program}') for w in v8]}
        counts, cases, checksums = {}, {}, set()
        for i in range(runs):
            for side in SIDES if i % 2 == 0 else reversed(SIDES):
                printed = benchmarks.parse_cases(counted(ways[side], counts.setdefault(side, Counts())))
                checksums.add(tuple(sorted((name, c['checksum']) for name, c in printed.items())))
                cases.setdefault(side, Counts()).add(**{name: c['min'] for name, c in printed.items()})
        if len(checksums) != 1:
            sys.exit(f'{program}: other results')
        row = [f'`{program}`']
        for side in SIDES[1:]:
            ratios = [ns / max(cases[side].of[name], 0.001) for name, ns in cases['ours'].of.items()]
            all_ratios[side] += ratios
            row.append(f'{benchmarks.geometric_mean(ratios):.2f}')
        for what in ('cycles', 'instructions'):
            row += [f'{counts[side].of[what]:,.0f}' for side in SIDES]
        rows.append(row)
        worst = sorted(((ns / max(cases['-O2'].of[name], 0.001), name) for name, ns in cases['ours'].of.items()), reverse=True)[:3]
        print(program, 'against -O2, the worst:', ', '.join(f'{name} {ratio:.2f}' for ratio, name in worst), flush=True)
    rows.append(['all cases', *(f'{benchmarks.geometric_mean(all_ratios[side]):.2f}' for side in SIDES[1:]), *[''] * 8])
    table(['', *(f'Time, ours / {side}' for side in SIDES[1:]), *(f'M cycles, {s}' for s in SIDES), *(f'M instructions, {s}' for s in SIDES)], rows)


def measure_compiler(folder, twk, runs):
    ways = {}
    for threads in ('one', 'many'):
        ways[f'ours, {threads}'] = ours(folder, 'compiler', threads)
        for level in ('-O2', '-O0'):
            ways[f'{level}, {threads}'] = [f'{folder}/compiler{level}_{threads}']
    ways['V8'] = [twk]
    rows = []
    for name, arguments in {'check': ['check', MAIN], 'build': ['build', MAIN, '-o', f'{folder}/out.wasm']}.items():
        counts = {side: Counts() for side in ways}
        for i in range(runs):
            for side in ways if i % 2 == 0 else reversed(ways):
                counted([*ways[side], *arguments], counts[side])
        for side, c in counts.items():
            rows.append([name, side, *(f'{c.of[what]:,.0f}' for what in ('ms', 'work', 'cycles', 'instructions', 'memory'))])
    table(['', '', 'ms', 'ms of processors', 'M cycles', 'M instructions', 'MB'], rows)

    rows = []
    for threads in ('one', 'many'):
        counts, steps = Counts(), Counts()
        for _ in range(runs):
            counted([f'{folder}/make_{threads}', MAIN, f'{folder}/again'], counts)
            said = run([f'{folder}/make_{threads}', MAIN, f'{folder}/again'], env={**os.environ, 'TWINKLE_TIMINGS': '1'}).stderr
            steps.add(**{name: float(ms) for name, ms in re.findall(r'\[step (\w+)\] ([\d.]+)', said)})
        rows.append([threads, *(f'{steps.of[s]:,.0f}' for s in ('front', 'ssa', 'code', 'files')),
                     *(f'{counts.of[what]:,.0f}' for what in ('ms', 'cycles', 'instructions', 'memory'))])
    table(['making the compiler', 'ms, source to LinkedModule', 'SSA', 'code', 'files', 'ms, all', 'M cycles', 'M instructions', 'MB'], rows)


def first_line(command, environment):
    """Milliseconds until the first byte of output, on a terminal, where a program does not keep it back."""
    ours, theirs = pty.openpty()
    start = time.perf_counter()
    p = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=theirs, stderr=subprocess.PIPE, env={**os.environ, **environment})
    os.close(theirs)
    try:
        said = os.read(ours, 1)
    except OSError:
        said = b''
    if not said:
        sys.exit(f'{command} prints nothing: {p.stderr.read()[-2000:]}')
    ms = (time.perf_counter() - start) * 1000
    os.close(ours)
    # The rest does not matter, and benchmarks take long.
    p.kill()
    p.communicate()
    return ms


def measure_start(folder, twk, runs):
    sources = {'hi': f'{folder}/hi.tw', 'awfy': f'{SOURCES}/awfy.tw', 'compiler': MAIN}
    store = f'{folder}/store'
    c = {'TWINKLE_STORE': store, 'TWINKLE_STORE_MB': '2000', 'TWINKLE_C_RUNTIME': HERE, 'ZIG_GLOBAL_CACHE_DIR': f'{ROOT}/target/zig-cache'}
    rows = []
    for name, arguments in STARTED.items():
        source, out = sources[name], f'{folder}/started'
        more = shlex.join(arguments)
        both = {
            'ours': f'"{folder}/make_many" "{source}" "{out}" && exec "{folder}/load_many" run "{out}.code" "{out}.plan" {more}',
            'C': f'"{folder}/compiler-O2_many" build "{source}" --native -o "{out}" >&2 && exec "{out}" {more}',
        }
        shutil.rmtree(store, ignore_errors=True)
        empty = first_line(['sh', '-c', both['C']], c)
        counts = Counts()
        for _ in range(runs):
            counts.add(ours=first_line(['sh', '-c', both['ours']], {}), C=first_line(['sh', '-c', both['C']], c),
                       V8=first_line([twk, 'run', source, *(['--', *arguments] if arguments else [])], {}))
        only = Counts()
        for _ in range(runs):
            only.add(ours=first_line([f'{folder}/load_many', 'run', f'{out}.code', f'{out}.plan', *arguments], {}))
        rows.append([f'`{name}`', *(f'{n:,.0f}' for n in (counts.of['ours'], empty, counts.of['C'], counts.of['V8'], only.of['ours']))])
    table(['ms to the first line', 'ours', 'C, empty store', 'C, filled store', 'V8', 'ours, without making the code'], rows)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('folder')
    p.add_argument('parts', nargs='*', metavar='PART')
    p.add_argument('--build', action='store_true')
    p.add_argument('--runs', type=int, default=3)
    p.add_argument('--twk', default=os.path.abspath(os.environ.get('TWK', f'{ROOT}/target/twk')))
    args = p.parse_args()
    if (platform.system(), platform.machine()) != ('Darwin', 'arm64'):
        print('nothing to do: machine code is only made for macOS on arm64 so far')
        return 0
    folder = os.path.abspath(args.folder)
    if args.build:
        build(folder, args.twk)
        return 0
    print(f'commit {run(["git", "-C", ROOT, "rev-parse", "--short", "HEAD"]).stdout.strip()}, load {os.getloadavg()[0]:.1f}, {args.runs} runs')
    parts = {'benchmarks': lambda: measure_benchmarks(folder, args.runs), 'compiler': lambda: measure_compiler(folder, args.twk, args.runs),
             'start': lambda: measure_start(folder, args.twk, args.runs)}
    for part in args.parts or parts:
        parts[part]()
    print(f'\nload {os.getloadavg()[0]:.1f}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
