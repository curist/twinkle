#!/usr/bin/env python3
"""How long a complete build of the compiler takes with nothing stored, for each compiler that is given. Only means something on a
machine that does nothing else.

    tools/native/fresh_build_time.py [--rounds 3] [--jobs 8,10] TWK...

Each TWK is a native `twk`, such as target/twk-native and one from before a change. They take turns, and the least time counts.
"""
import argparse
import os
import resource
import subprocess
import tempfile
import time

from check import ROOT


def build(twk, jobs):
    """Elapsed and processor time, in seconds."""
    with tempfile.TemporaryDirectory() as folder:
        environment = {**os.environ, 'TWINKLE_STORE': f'{folder}/store'}
        environment.pop('TWINKLE_JOBS', None)
        if jobs:
            environment['TWINKLE_JOBS'] = jobs
        before, start = resource.getrusage(resource.RUSAGE_CHILDREN), time.time()
        subprocess.run([twk, 'build', f'{ROOT}/boot/main.tw', '--native', '-o', f'{folder}/twk'], check=True, capture_output=True,
                       env=environment)
        elapsed, after = time.time() - start, resource.getrusage(resource.RUSAGE_CHILDREN)
        return elapsed, after.ru_utime + after.ru_stime - before.ru_utime - before.ru_stime


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('twk', nargs='+', type=os.path.abspath)
    p.add_argument('--rounds', type=int, default=3)
    p.add_argument('--jobs', default='', help='how many files at once, several numbers with commas. Without it, what `twk` chooses')
    args = p.parse_args()
    found = {(twk, jobs): [] for twk in args.twk for jobs in args.jobs.split(',')}
    for _ in range(args.rounds):
        for (twk, jobs), times in found.items():
            times.append(build(twk, jobs))
    for (twk, jobs), times in found.items():
        print(f'{min(t[0] for t in times):6.1f} s, {min(t[1] for t in times):6.1f} s of processor time  {twk}' + (f', {jobs} jobs' if jobs else ''))


if __name__ == '__main__':
    main()
