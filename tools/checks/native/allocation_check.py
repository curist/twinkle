#!/usr/bin/env python3
"""Count the objects that the programs in tools/checks/native/allocations make and compare with
the number in limits.txt.

    tools/checks/native/allocation_check.py                 all programs
    tools/checks/native/allocation_check.py NAME ...        some of them
    tools/checks/native/allocation_check.py --record        write what is counted to limits.txt

What counts are the objects for 1000 more rounds of a program, so that its start, its end and the
runtime itself do not matter. More of them than the limit is a failure. If there are fewer, the check
says so: `--record` then makes the new number the limit. To print the same as with `twk run` is a part
of the check.
"""
import argparse
import os
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

from check import C_RUNTIME, HERE, LIMIT, ON_NODE, ROOT, jobs, limited, not_killed, outcome

FOLDER = f'{HERE}/allocations'
LIMITS = f'{FOLDER}/limits.txt'
ROUNDS = 1000


def count(name, args, folder):
    """The number of objects for ROUNDS more rounds, or a text with the problem."""
    source, exe = f'{FOLDER}/{name}.tw', f'{folder}/{name}'
    p = subprocess.run([f'{C_RUNTIME}/build.sh', source, '-o', exe, '-O0', '-DTW_COUNT'], capture_output=True, text=True,
                       env={**os.environ, 'NO_COLOR': '1', 'TWK': args.twk})
    if p.returncode:
        return f'cannot be built\n{p.stderr[:3000]}'
    counts = []
    for rounds in (ROUNDS, 2 * ROUNDS):
        want, error, code = outcome([ON_NODE, 'run', source, '--', str(rounds)])
        if code:
            return f'with twk run {error}, exit code {code}'
        # What it prints and the number are of the same run.
        command = [exe, str(rounds)]
        p = subprocess.run(limited(command, LIMIT), capture_output=True, stdin=subprocess.DEVNULL, timeout=20 * LIMIT)
        not_killed(p.returncode, command)
        said = p.stderr.decode(errors='replace')
        if (p.stdout, p.returncode) != (want, 0):
            return f'natively {p.stdout}, exit code {p.returncode}, {said[:600]}, with twk run {want}'
        found = re.search(r'^allocations: (\d+)', said, re.M)
        if not found:
            return f'prints no number of allocations: {said[:600]}'
        counts.append(int(found[1]))
    return counts[1] - counts[0]


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('names', nargs='*', metavar='NAME')
    p.add_argument('--twk', default=os.environ.get('TWK', f'{ROOT}/target/twk'))
    p.add_argument('--record', action='store_true')
    p.add_argument('--jobs', type=int, default=jobs(4))
    args = p.parse_args()
    known = sorted(f[:-3] for f in os.listdir(FOLDER) if f.endswith('.tw'))
    if unknown := set(args.names) - set(known):
        p.error(f'no program {", ".join(sorted(unknown))} in {FOLDER}')
    names = args.names or known
    with open(LIMITS, encoding='utf-8') as f:
        limits = {name: int(n) for name, n in map(str.split, f)}
    failed = fewer = 0
    with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(args.jobs) as pool:
        for name, got in zip(names, pool.map(lambda n: count(n, args, folder), names)):
            limit = limits.get(name)
            if isinstance(got, str):
                failed += 1
                print(f'FAILED {name}: {got}')
            elif args.record:
                limits[name] = got
                print(f'{name}: {got}' + ('' if got == limit else f', was {limit}'))
            elif limit is None or got > limit:
                failed += 1
                print(f'FAILED {name}: {got} objects for {ROUNDS} rounds, '
                      + ('and no limit in limits.txt' if limit is None else f'and the limit is {limit}'))
            elif got < limit:
                fewer += 1
                print(f'fewer  {name}: {got} objects for {ROUNDS} rounds, and the limit is {limit}')
            else:
                print(f'ok     {name}: {got} objects for {ROUNDS} rounds')
    if args.record:
        with open(LIMITS, 'w', encoding='utf-8') as f:
            f.writelines(f'{name} {limits[name]}\n' for name in known if name in limits)
    if fewer:
        print('To keep what was gained, make the new numbers the limits: tools/checks/native/allocation_check.py --record')
    print(f'{len(names)} programs, {failed} failed')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
