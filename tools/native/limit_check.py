#!/usr/bin/env python3
"""Programs that get little memory. One that holds too much has to end with a message, and one that
does not has to go on.

    tools/native/limit_check.py [--builds O0,O2]
"""
import argparse
import os
import subprocess
import sys
import tempfile

from check import BUILDS, HERE, ROOT, outcome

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
        got = outcome([exe, case], {'TW_HEAP_MB': limit})
        want = (f'{printed}\n' if printed else '').encode(), error, 1 if error else 0
        failed += got != want
        print(f'{"ok" if got == want else "FAILED":7}{name} {case}, {limit} MB' + ('' if got == want else f': {got}, wanted {want}'), flush=True)

    with tempfile.TemporaryDirectory() as folder:
        def build(name, options):
            subprocess.run([f'{HERE}/build.sh', f'{HERE}/limits/holds.tw', '-o', f'{folder}/{name}', *options],
                           check=True, env={**os.environ, 'TWK': args.twk})
            return f'{folder}/{name}'
        for name in args.builds.split(','):
            exe = build(name, BUILDS[name])
            for case in CASES:
                check(name, exe, *case)
        exe = build('never', ['-DTW_NEVER_FREE'])
        check('never freed', exe, 'garbage', '64', None, NEVER_FREED)
        check('never freed', exe, 'garbage', '1000', '4079800', None)
    print(f'{failed} failed')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
