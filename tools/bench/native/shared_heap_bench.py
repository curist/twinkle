#!/usr/bin/env python3
"""How much faster several threads make objects than one (twinkle_threads.c, twinkle_heap.c). Each thread makes the same number
of small objects and holds the last few of them (`speed` in system/shared_heap.c), so with twice as many threads there are twice as many objects.

    tools/bench/native/shared_heap_bench.py [--threads 1,2,4,8] [--objects N] [--runs N]

It measures time, so nothing else may run on the machine. The gate of step 6 in docs/plans/parallel-tasks.md: more threads make more
objects in the same time, as long as there are cores for them. Collections are done by one thread while the others wait,
so the number does not grow as fast as that of the threads.
"""
import argparse
import os
import re
import statistics
import subprocess
import sys
import tempfile

import os
ROOT = os.path.normpath(f'{os.path.dirname(os.path.abspath(__file__))}/../../..')
sys.path.insert(0, f'{ROOT}/tools/checks/native')
from shared_heap_check import program_for


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--twk', default=os.path.abspath(os.environ.get('TWK', f'{ROOT}/target/twk')))
    p.add_argument('--threads', default='1,2,4,8')
    p.add_argument('--objects', type=int, default=100_000_000, help='for each thread')
    p.add_argument('--runs', type=int, default=5)
    args = p.parse_args()
    counts = [int(n) for n in args.threads.split(',')]
    with tempfile.TemporaryDirectory() as folder:
        exe, problem = program_for(args.twk, folder)('bench', ['-O2'])
        if problem:
            sys.exit(problem)
        found = {n: [] for n in counts}
        # One after the other, so that a machine that gets slower with time is so for all of them.
        for _ in range(args.runs):
            for n in counts:
                got = subprocess.run([exe, 'speed', str(n), str(args.objects)], capture_output=True, text=True, check=True,
                                     env={**os.environ, 'TW_GC_STATS': '1'})
                collections, ms = re.search(r'collections: (\d+), all: ([\d.]+) ms', got.stderr).groups()
                found[n].append((int(got.stdout.split()[0]), int(collections), float(ms)))
    print('| Threads | Million objects in a second | Times those of the first line | Quartiles | Collections | Their part of the time |')
    print('| --- | --- | --- | --- | --- | --- |')
    first = None
    for n, runs in found.items():
        speeds = [n * args.objects * 1000 / ns for ns, _, _ in runs]
        speed = statistics.median(speeds)
        first = first or speed
        low, _, high = statistics.quantiles(speeds, n=4) if len(speeds) > 1 else (speed, speed, speed)
        ns, collections, ms = (statistics.median(v) for v in zip(*runs))
        print(f'| {n} | {speed:.0f} | {speed / first:.2f} | {low:.0f} to {high:.0f} | {collections:.0f} | {100 * ms * 1e6 / ns:.1f}% |')
    print(f'\nThis machine has {os.cpu_count()} cores.')


if __name__ == '__main__':
    main()
