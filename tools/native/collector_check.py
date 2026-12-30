#!/usr/bin/env python3
"""Run the tests of the collector (boot/collector) natively, as C at -O0, at -O2 and with the
sanitizers of clang. `twk test` runs short versions of them on Wasm, except for the heap above 4 GB,
which needs addresses that Wasm does not have.

Then every mistake in boot/tests/helpers/collector_mistakes.tw is made, and has to be noticed.

    tools/native/collector_check.py [--builds O0,O2,check] [--seeds N] [--first SEED] [--steps N]
    tools/native/collector_check.py --keep FOLDER     leaves the C and the programs there

If a random program fails, the message has its seed. `FOLDER/run_O0 sequences SEED 1 STEPS` runs it
again.
"""
import argparse
import os
import signal
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

from check import BUILDS, HERE, ROOT, jobs, limited, natively, not_killed

# What has to end with an error, and a part of the message. The sanitizer has a message of its own
# for a bad address.
FAULT = 'touched memory that it does not have'
ERRORS = [
    ('raw_memory', 'load an address of 32 bits', FAULT),
    ('raw_memory', 'store at an address of 32 bits', FAULT),
    ('raw_memory', 'stop', 'the collector stopped, reason 7'),
    ('limit', 'memory', 'out of memory'),
    ('limit', 'large', 'out of memory'),
    ('limit', 'addresses', 'no place for a large object'),
]
SEEDS_IN_ONE_RUN = 10


def run(command, limit):
    """The exit code and the messages. The tests free no memory of their own, so it has a limit."""
    try:
        p = subprocess.run(limited(natively(command), limit), capture_output=True, text=True, errors='replace', timeout=20 * limit,
                           env={'TW_HEAP_MB': '4000', **os.environ})
    except subprocess.TimeoutExpired:
        return None, f'no end after {20 * limit} s'
    not_killed(p.returncode)
    if p.returncode == -signal.SIGXCPU:
        return None, f'no end after {limit} s of processor time'
    return p.returncode, p.stdout + p.stderr


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--twk', default=os.environ.get('TWK', f'{ROOT}/target/twk'))
    p.add_argument('--builds', default=','.join(b for b in ('O0', 'O2', 'check') if b in BUILDS))
    p.add_argument('--first', type=int, default=1)
    p.add_argument('--seeds', type=int, default=200)
    p.add_argument('--steps', type=int, default=6000)
    p.add_argument('--jobs', type=int, default=jobs(6))
    p.add_argument('--keep', help='a folder for the C and the programs')
    args = p.parse_args()
    failed = 0

    def report(name, problem):
        nonlocal failed
        failed += bool(problem)
        print(f'{"FAILED" if problem else "ok":7}{name}' + (f'\n{problem}' if problem else ''), flush=True)

    def build(source, exe, options):
        subprocess.run([f'{HERE}/build.sh', source, '-o', exe, *options], check=True)
        return exe

    with tempfile.TemporaryDirectory() as temporary, ThreadPoolExecutor(args.jobs) as pool:
        folder = args.keep or temporary
        os.makedirs(folder, exist_ok=True)
        write = [args.twk, 'run', 'boot/tests/build_collector_programs.tw', '--', folder]
        # The mistakes take long to write, so they are written beside the tests, and each is tried as soon as it is there.
        mistakes = subprocess.Popen([*write, 'mistakes'], cwd=ROOT, stdout=subprocess.PIPE, text=True)
        if subprocess.run(write, cwd=ROOT).returncode:
            mistakes.kill()
            report('the C of the tests', 'cannot be written')
            return 1
        builds = args.builds.split(',')
        exes = list(pool.map(lambda b: build(f'{folder}/run', f'{folder}/run_{b}', BUILDS[b]), builds))

        def fixed(name, exe, test, message=None):
            """What is wrong with a test that has to pass, or to end with `message`."""
            code, out = run([exe, *test], 300)
            if message:
                return f'{name} {" ".join(test)}', 'no error' if code == 0 else message not in out and out
            return f'{name} {" ".join(test)}', code != 0 and out

        def seeds(name, exe, first):
            code, out = run([exe, 'sequences', str(first), str(min(SEEDS_IN_ONE_RUN, end - first)), str(args.steps)], 600)
            return out if code != 0 else ''

        end = args.first + args.seeds
        # The longest first.
        passing = [('high_memory', '1'), *(('room', str(seed)) for seed in range(1, 6)), ('raw_memory', 'everything'), ('shapes',),
                   *(('little_memory', str(first), '10', '2000') for first in range(1, 41, 10))]
        tests = [pool.submit(fixed, name, exe, test) for test in passing for name, exe in zip(builds, exes)]
        tests += [pool.submit(fixed, name, exe, test, message) for name, exe in zip(builds, exes)
                  for *test, message in ERRORS if not (name == 'check' and message == FAULT)]
        sequences = {name: [pool.submit(seeds, name, exe, first) for first in range(args.first, end, SEEDS_IN_ONE_RUN)]
                     for name, exe in zip(builds, exes)}
        # Without optimization, since clang takes longer than the test.
        def mistake(line):
            kind, c, arguments, name = line.split('\t')
            if kind == 'compiled':
                return name, c, 'by the compiler'
            exe = build(f'{folder}/{c}', f'{folder}/{c}_O0', ['-O0'])
            code, out = run([exe, *arguments.split()], 60)
            problem = {0: 'nobody notices it', None: out}.get(code)
            return name, problem, (out.strip().split('\n') or [''])[-1]

        tried = [pool.submit(mistake, line.rstrip('\n')) for line in mistakes.stdout]
        if mistakes.wait():
            report('the C of the mistakes', 'cannot be written')

        for test in tests:
            report(*test.result())
        for name, parts in sequences.items():
            report(f'{name} {args.seeds} random programs from seed {args.first}', '\n'.join(filter(None, (x.result() for x in parts))))
        for name, problem, how in (x.result() for x in tried):
            report(f'mistake: {name}' + ('' if problem else f' ({how})'), problem)
    print(f'{failed} failed')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
