#!/usr/bin/env python3
"""How long the same work in each of several tasks takes, natively with all processors (parallel/speed.tw).

    tools/bench/native/parallel_bench.py [--tasks 1,2,4,8] [--runs N]

It measures time, so nothing else may run on the machine. The gate of step 7 in docs/plans/parallel-tasks.md: four independent
calculations take not much more than the time of one. The last column is a build that has one thread.
"""
import argparse
import os
import statistics
import subprocess
import sys
import tempfile
import time

import os
ROOT = os.path.normpath(f'{os.path.dirname(os.path.abspath(__file__))}/../../..')
sys.path.insert(0, f'{ROOT}/tools/checks/native')
from check import C_RUNTIME, HERE

ROUNDS = {'calculate': 300_000_000, 'objects': 10_000_000, 'channels': 1_000_000}


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--twk', default=os.environ.get('TWK', f'{ROOT}/target/twk'))
    p.add_argument('--tasks', default='1,2,4,8')
    p.add_argument('--runs', type=int, default=5)
    p.add_argument('--share', type=float, default=1, help='of the usual number of rounds')
    args = p.parse_args()
    counts = [int(n) for n in args.tasks.split(',')]
    with tempfile.TemporaryDirectory() as folder:
        for name, options in ('all', []), ('one', ['-DTW_THREADS=1']):
            subprocess.run([f'{C_RUNTIME}/build.sh', f'{HERE}/parallel/speed.tw', '-o', f'{folder}/{name}', *options], check=True,
                           env={**os.environ, 'TWK': args.twk})
        rows = [(kind, n) for kind in ROUNDS for n in counts]
        found = {(*row, exe): [] for row in rows for exe in ('all', 'one')}
        # One after the other, so that a machine that gets slower with time is so for all of them.
        for _ in range(args.runs):
            for kind, n, exe in found:
                start = time.perf_counter()
                subprocess.run([f'{folder}/{exe}', kind, str(n), str(int(ROUNDS[kind] * args.share))], check=True, stdout=subprocess.DEVNULL)
                found[kind, n, exe].append(time.perf_counter() - start)
    print('| Work | Tasks | Seconds | Times one task | Least and most | One thread |')
    print('| --- | --- | --- | --- | --- | --- |')
    for kind, n in rows:
        times = found[kind, n, 'all']
        first = statistics.median(found[kind, counts[0], 'all'])
        print(f'| {kind} | {n} | {statistics.median(times):.2f} | {statistics.median(times) / first:.2f} | {min(times):.2f} to {max(times):.2f} '
              f'| {statistics.median(found[kind, n, "one"]):.2f} |')
    return 0


if __name__ == '__main__':
    sys.exit(main())
