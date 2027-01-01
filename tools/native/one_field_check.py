#!/usr/bin/env python3
"""That a record with one field costs nothing natively: a program makes as many objects with `type Address = .{ at: Int }`
as with a plain number.

    tools/native/one_field_check.py              all programs of boot/tests/fixtures/one_field/addresses
    tools/native/one_field_check.py NAME ...     some of them

The programs differ only in their first lines, so this script makes the one with numbers itself. Both have to print the
same, and what the first one prints with `twk run`. A few seconds of processor time for each program.
"""
import argparse
import os
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

from check import HERE, ROOT, builder, jobs, natively, outcome

FOLDER = f'{ROOT}/boot/tests/fixtures/one_field/addresses'
# What only the lines at the start know, as in boot/tests/suites/one_field_suite.tw.
WITH_NUMBERS = {'type Address = .{ at: Int }\n': 'type Address = Int\n', '  .{ at: n }\n': '  n\n', '  a.at\n': '  a\n'}


def objects(source, exe, args):
    """How many objects the program makes, and what it prints. Or a text with the problem."""
    p = subprocess.run([f'{HERE}/build.sh', source, '-o', exe, '-O0', '-DTW_COUNT'], capture_output=True, text=True,
                       env={**os.environ, 'NO_COLOR': '1', 'TWK': builder(args.twk)})
    if p.returncode:
        return f'cannot be built\n{p.stderr[:3000]}'
    p = subprocess.run(natively([exe]), capture_output=True, text=True)
    found = re.search(r'^allocations: (\d+)', p.stderr, re.M)
    if p.returncode or not found:
        return f'exit code {p.returncode}, and no number of allocations:\n{p.stderr[:1000]}'
    return int(found[1]), p.stdout


def check(name, args, folder):
    """What is wrong with the program, or the number of objects of both."""
    with open(f'{FOLDER}/{name}.tw') as f:
        text = f.read()
    for old, new in WITH_NUMBERS.items():
        if text.count(old) != 1:
            return f'{old.strip()!r} is there {text.count(old)} times'
        text = text.replace(old, new)
    numbers = f'{folder}/{name}_numbers.tw'
    with open(numbers, 'w') as f:
        f.write(text)
    found = [objects(source, f'{folder}/{name}{n}', args) for n, source in enumerate([f'{FOLDER}/{name}.tw', numbers])]
    for problem in found:
        if isinstance(problem, str):
            return problem
    (records, said), (plain, said_plain) = found
    want, _, code = outcome([args.twk, 'run', f'{FOLDER}/{name}.tw'])
    if code != 0 or not said.encode() == said_plain.encode() == want:
        return f'natively {said!r}, with numbers {said_plain!r}, with twk run {want!r}'
    if records != plain:
        return f'{records} objects with records, and {plain} with numbers'
    return plain


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('names', nargs='*', metavar='NAME')
    p.add_argument('--twk', default=os.environ.get('TWK', f'{ROOT}/target/twk'))
    p.add_argument('--jobs', type=int, default=jobs(4))
    args = p.parse_args()
    known = sorted(f[:-3] for f in os.listdir(FOLDER) if f.endswith('.tw'))
    if unknown := set(args.names) - set(known):
        p.error(f'no program {", ".join(sorted(unknown))} in {FOLDER}')
    names, failed = args.names or known, 0
    with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(args.jobs) as pool:
        for name, got in zip(names, pool.map(lambda n: check(n, args, folder), names)):
            wrong = isinstance(got, str)
            failed += wrong
            print(f'FAILED {name}: {got}' if wrong else f'ok     {name}: {got} objects in both', flush=True)
    print(f'{len(names)} programs, {failed} failed')
    return 1 if failed or not names else 0


if __name__ == '__main__':
    sys.exit(main())
