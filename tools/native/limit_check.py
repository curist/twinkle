#!/usr/bin/env python3
"""Programs that get little memory. One that holds too much has to end with a message, and one that
does not has to go on. Also the limits of the tests themselves: a program that never ends is stopped
after the same amount of work however busy the machine is, and TW_GC_WORK_MB bounds collections.

    tools/native/limit_check.py [--builds O0,O2]
"""
import argparse
import os
import re
import signal
import subprocess
import sys
import tempfile

from check import BUILDS, HERE, ROOT, natively, outcome

sys.path.insert(0, f'{ROOT}/tools/program_fuzz')
import run as program_fuzz  # noqa: E402

FULL = 'out of memory: the program holds too much for 64 MB (TW_HEAP_MB sets another limit)'
NEVER_FREED = 'out of memory: the program used up 64 MB, and never frees any (TW_HEAP_MB sets another limit)'
NO_NUMBER = 'TW_HEAP_MB has to be a number of megabytes'
# The case, TW_HEAP_MB, and what is printed or the error.
CASES = [
    ('small', '64', None, FULL),
    ('medium', '64', None, FULL),
    ('large', '64', None, FULL),
    ('deep', '64', None, FULL),
    ('garbage', '64', '4079800', None),
    ('a third', '64', '652509', None),
    ('garbage', '0', None, NO_NUMBER),
    ('garbage', '64MB', None, NO_NUMBER),
    ('garbage', '99999999999999', None, NO_NUMBER),
]


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--twk', default=os.environ.get('TWK', f'{ROOT}/target/twk'))
    p.add_argument('--builds', default='O0,O2')
    args = p.parse_args()
    failed = 0

    def check(name, exe, case, limit, printed, error):
        nonlocal failed
        got = outcome(natively([exe, case]), {'TW_HEAP_MB': limit})
        want = (f'{printed}\n' if printed else '').encode(), error, 1 if error else 0
        failed += got != want
        print(f'{"ok" if got == want else "FAILED":7}{name} {case}, {limit} MB' + ('' if got == want else f': {got}, wanted {want}'), flush=True)

    def expect(name, right):
        nonlocal failed
        failed += not right
        print(f'{"ok" if right else "FAILED":7}{name}', flush=True)

    with tempfile.TemporaryDirectory() as folder:
        endless = f'{folder}/endless'
        with open(endless, 'w') as f:
            f.write('#!/bin/sh\nwhile :; do :; done\n')
        os.chmod(endless, 0o755)
        expect('a native program that never ends is stopped', outcome(natively([endless]), limit=1) ==
               (b'', 'no end after 1 s of processor time', -signal.SIGXCPU))
        expect('a random program that never ends is stopped', 'no end after 1 s of processor time' in
               str(program_fuzz.outcome(endless, 'any.tw', 1)))

        def build(name, options):
            subprocess.run([f'{HERE}/build.sh', f'{HERE}/limits/holds.tw', '-o', f'{folder}/{name}', *options],
                           check=True, env={**os.environ, 'TWK': args.twk})
            return f'{folder}/{name}'
        for name in args.builds.split(','):
            exe = build(name, BUILDS[name])
            for case in CASES:
                check(name, exe, *case)
            counts = []
            for work in ({}, {'TW_GC_WORK_MB': '1'}, {'TW_GC_WORK_MB': '1'}):
                got = subprocess.run(natively([exe, 'garbage']), capture_output=True, text=True,
                                     env={**os.environ, 'TW_GC_EVERY': '1009', 'TW_GC_STATS': '1', **work})
                counts.append((got.stdout, int(re.search(r'collections: (\d+)', got.stderr)[1])))
            (all_of_them, bounded, again) = counts
            expect(f'{name} bounded collections: {bounded[1]} of {all_of_them[1]}, the same number each time',
                   all_of_them[0] == bounded[0] and 0 < 4 * bounded[1] < all_of_them[1] and bounded == again)
        exe = build('never', ['-DTW_NEVER_FREE'])
        check('never freed', exe, 'garbage', '64', None, NEVER_FREED)
        check('never freed', exe, 'garbage', '1000', '4079800', None)
    print(f'{failed} failed')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
