#!/usr/bin/env python3
"""Measure the collector (src/collector) in native programs.

- Marking in Twinkle, against the same algorithm in C, and against marks in the header of each object
  (collector_bench.c). All are in one program, compiled with the same options, and mark the same
  heaps in turn. The program runs several times, since the places of code and data in memory differ
  then.
- Allocation: its cost, and the memory that is lost between objects (allocation_bench.c).

    tools/bench/native/collector_bench.py [--runs N] [--rounds N] [CLANG_OPTION ...]
"""
import argparse
import collections
import os
import re
import shutil
import statistics
import subprocess
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(f'{HERE}/../../..')
sys.path.insert(0, f'{ROOT}/tools/checks/native')
from check import C_RUNTIME, ON_NODE, read_c, write_c

# What the files in C call, by its module and name. HEAP_CREATE is `create` in heap.tw there.
FUNCTIONS = ('allocate__from_own', 'allocate__allocate', 'allocate__close_ranges', 'mark__begin', 'mark__add_root', 'mark__trace', 'sweep__sweep',
             *(f'heap__{f}' for f in ('create', 'new_thread', 'use_range', 'start', 'end', 'set_end', 'reserved_end', 'types', 'lines',
                                      'ranges', 'starts', 'marks', 'swap_starts_and_marks', 'memory', 'set_memory', 'most_memory')),
             *(f'marker__{f}' for f in ('of', 'first', 'top', 'set_top', 'queue', 'queue_length')))


def marking(exe, runs, rounds):
    samples = collections.defaultdict(list)
    for _ in range(runs):
        out = subprocess.run([exe, str(rounds)], capture_output=True, text=True, check=True)
        for line in out.stdout.splitlines():
            name, objects, references, *ns = line.split('\t')
            samples[name, int(objects), int(references)].append([float(n) for n in ns])

    print('Marking: medians in ns, and ratios with the quartiles of all rounds.\n')
    print('| | Twinkle, for each object | for each reference | Twinkle / C | C with marks in the header, object | Table / header, both in C |')
    print('| --- | --- | --- | --- | --- | --- |')
    for (name, objects, references), all_rounds in samples.items():
        twinkle, _, header = (statistics.median(v) for v in zip(*all_rounds))

        def ratio(a, b):
            low, middle, high = statistics.quantiles([r[a] / r[b] for r in all_rounds], n=4)
            return f'{middle:.2f} ({low:.2f}-{high:.2f})'
        print(f'| {name} | {twinkle / objects:.2f} | {twinkle / references:.2f} | {ratio(0, 1)} | {header / objects:.2f} | {ratio(1, 2)} |')


def allocation(exe, runs):
    samples = collections.defaultdict(list)
    for _ in range(runs):
        out = subprocess.run([exe], capture_output=True, text=True, check=True)
        for line in out.stdout.splitlines():
            name, *numbers = line.split('\t')
            samples[name].append([int(n) for n in numbers])

    print('\nAllocation: medians. Alive / used lines says how much of the lines that are not free holds objects, and')
    print('heap / alive how much memory all of it takes.\n')
    print('| | Objects | ns for each, all in all | Slow calls for 1000 objects | ns for each call | Collections | ns for each KB allocated | Alive / used lines | Heap / alive |')
    print('| --- | --- | --- | --- | --- | --- | --- | --- | --- |')
    for name, all_runs in samples.items():
        objects, size, ns, calls, slow_ns, count, collect_ns, alive, used, heap = (statistics.median(v) for v in zip(*all_runs))
        space = f'{alive / used:.2f} | {heap / alive:.1f}' if alive else '| '
        print(f'| {name} | {objects:.0f} | {ns / objects:.1f} | {1000 * calls / objects:.1f} | {slow_ns / calls:.1f} | {count:.0f} '
              f'| {1024 * collect_ns / size:.1f} | {space} |')


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--twk', default=os.environ.get('TWK', f'{ROOT}/target/twk'))
    p.add_argument('--runs', type=int, default=5)
    p.add_argument('--rounds', type=int, default=11)
    p.add_argument('--keep', help='a folder for the C and the programs')
    args, options = p.parse_known_args()
    with tempfile.TemporaryDirectory() as temporary:
        folder = args.keep or temporary
        subprocess.run([ON_NODE, 'run', 'src/tests/build_collector_programs.tw', '--', folder], cwd=ROOT, check=True)
        c = {file: text.replace('int main(', 'int unused_main(') for file, text in read_c(f'{folder}/run').items()}
        declared = ''
        for f in FUNCTIONS:
            # Other files can only call it if it is not `static`.
            head = re.compile(rf'(?m)^(?:static|TW_LOCAL) (.*\b(user____collector_{f}_[0-9a-f]+)\(.*\)) \{{$')
            text, name = head.search(''.join(c.values())).groups()
            c = {file: re.sub(rf'(?m)^static (?=.*\b{name}\()', 'TW_LOCAL ', text) for file, text in c.items()}
            macro = f.upper().replace('__', '_')
            declared += f'TW_LOCAL {text};\n#define {macro} {name}\n'

        def build(name):
            with open(f'{HERE}/{name}.c') as f:
                bench = f'#include "twinkle.h"\n{declared}{f.read()}'
            shutil.rmtree(f'{folder}/{name}_c', ignore_errors=True)
            write_c(f'{folder}/{name}_c', {**c, f'{name}.c': bench})
            subprocess.run([f'{C_RUNTIME}/build.sh', f'{folder}/{name}_c', '-o', f'{folder}/{name}', *options], check=True)
            return f'{folder}/{name}'
        marking(build('collector_bench'), args.runs, args.rounds)
        allocation(build('allocation_bench'), min(args.runs, 3))


if __name__ == '__main__':
    main()
