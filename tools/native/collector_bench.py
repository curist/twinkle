#!/usr/bin/env python3
"""Compare marking in Twinkle (boot/collector) with the same algorithm in C (collector_bench.c).

Both are in one program, compiled with the same options, and mark the same heaps in turn. The
whole program runs several times, since the places of code and data in memory differ then.

    tools/native/collector_bench.py [--runs N] [--rounds N] [CLANG_OPTION ...]
"""
import argparse
import collections
import os
import re
import statistics
import subprocess
import tempfile

from check import HERE, ROOT

FUNCTIONS = {'CREATE': 'create', 'TRACE': 'trace'}


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--twk', default=os.environ.get('TWK', f'{ROOT}/target/twk'))
    p.add_argument('--runs', type=int, default=5)
    p.add_argument('--rounds', type=int, default=11)
    p.add_argument('--keep', help='a folder for the C and the program')
    args, options = p.parse_known_args()
    samples = collections.defaultdict(list)
    with tempfile.TemporaryDirectory() as temporary:
        folder = args.keep or temporary
        subprocess.run([args.twk, 'run', 'boot/tests/build_collector_programs.tw', '--', folder, 'shapes'],
                       cwd=ROOT, check=True)
        c = open(f'{folder}/shapes.c').read()
        names = {macro: re.search(rf'\b(user___f\d+_collector_{name})\(', c)[1] for macro, name in FUNCTIONS.items()}
        subprocess.run([f'{HERE}/build.sh', f'{HERE}/collector_bench.c', '-o', f'{folder}/bench', *options,
                        f'-DPROGRAM="{folder}/shapes.c"', *(f'-D{m}={n}' for m, n in names.items())], check=True)
        for _ in range(args.runs):
            out = subprocess.run([f'{folder}/bench', str(args.rounds)], capture_output=True, text=True, check=True)
            for line in out.stdout.splitlines():
                name, objects, references, twinkle, in_c = line.split('\t')
                samples[name, int(objects), int(references)].append((float(twinkle), float(in_c)))

    print('Medians in ns. The ratio is Twinkle / C, with the quartiles of all rounds.\n')
    print('| | Objects | Twinkle, object | C, object | Twinkle, reference | C, reference | Ratio |')
    print('| --- | --- | --- | --- | --- | --- | --- |')
    for (name, objects, references), pairs in samples.items():
        twinkle, in_c = (statistics.median(v) for v in zip(*pairs))
        low, middle, high = statistics.quantiles([a / b for a, b in pairs], n=4)
        print(f'| {name} | {objects} | {twinkle / objects:.2f} | {in_c / objects:.2f} | {twinkle / references:.2f} '
              f'| {in_c / references:.2f} | {middle:.2f} ({low:.2f}-{high:.2f}) |')


if __name__ == '__main__':
    main()
