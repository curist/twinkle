#!/usr/bin/env python3
"""Run the tests of the collector (boot/collector) natively, as C at -O2, as every program has it,
and with the sanitizers of clang. `twk test` runs short versions of them on Wasm, except for the heap above 4 GB,
which needs addresses that Wasm does not have.

Then every mistake in boot/tests/helpers/collector_mistakes.tw that a test can notice is made, and has to be noticed with its
message. Those that the compiler rejects are tried by `twk test`, in the suite `collector`. All are in one program, whose last argument says which one is
on, and with none it has to pass the same tests. It is built without optimization, since clang takes longer than the tests.

    tools/native/collector_check.py [--builds O2,check] [--seeds N] [--first SEED] [--steps N]
    tools/native/collector_check.py --keep FOLDER     leaves the C and the programs there

If a random program fails, the message has its seed. `FOLDER/run_O2 sequences SEED 1 STEPS` runs it
again.
"""
import argparse
import os
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

from check import BUILDS, HERE, ON_NODE, ROOT, included, jobs, limited, natively, not_killed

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
    ('limit', 'pins', 'out of memory'),
    ('limit', 'no size', 'the collector found something that is no object'),
    ('limit', 'no type', 'the collector found something that is no object'),
    ('limit', 'no type in a new object', 'the collector found something that is no object'),
    ('limit', 'no end', 'the collector found something that is no object'),
]
SEEDS_IN_ONE_RUN = 10
# These programs have one thread, and wait for nothing outside. One that waits all the same says so and ends, since a limit of processor time
# never does.
NEVER_WAITS = [*included('never_waits.h'), '-DTW_IS_ALONE']


def run(command, limit):
    """The exit code and the messages. The tests free no memory of their own, so it has a limit."""
    p = subprocess.run(limited(natively(command), limit), capture_output=True, text=True, errors='replace', timeout=20 * limit,
                       env={'TW_HEAP_MB': '4000', **os.environ, 'NO_COLOR': '1'})
    not_killed(p.returncode, command)
    return p.returncode, p.stdout + p.stderr


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--twk', default=os.environ.get('TWK', f'{ROOT}/target/twk'))
    p.add_argument('--builds', default=','.join(b for b in ('O2', 'check') if b in BUILDS))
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
        subprocess.run([f'{HERE}/build.sh', source, '-o', exe, *options, *NEVER_WAITS], check=True)
        return exe

    # `room` needs 5 GB with the sanitizers, where nothing is ever freed. Five of them at a time brought down a machine with 16 GB.
    with tempfile.TemporaryDirectory() as temporary, ThreadPoolExecutor(args.jobs) as pool, ThreadPoolExecutor(1) as one_by_one:
        folder = args.keep or temporary
        os.makedirs(folder, exist_ok=True)
        write = [ON_NODE, 'run', 'boot/tests/build_collector_programs.tw', '--', folder]
        if subprocess.run(write, cwd=ROOT).returncode:
            report('the C of the tests', 'cannot be written')
            return 1
        written = subprocess.run([*write, 'mistakes'], cwd=ROOT, stdout=subprocess.PIPE, text=True)
        if written.returncode:
            report('the C of the mistakes', 'cannot be written')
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
        passing = [('high_memory', '1'), *(('room', str(seed)) for seed in range(1, 6)), ('raw_memory', 'everything'), ('shapes',), ('moves',),
                   *(('little_memory', str(first), '10', '2000') for first in range(1, 41, 10))]
        tests = [(one_by_one if (name, test[0]) == ('check', 'room') else pool).submit(fixed, name, exe, test)
                 for test in passing for name, exe in zip(builds, exes)]
        tests += [pool.submit(fixed, name, exe, test, message) for name, exe in zip(builds, exes)
                  for *test, message in ERRORS if not (name == 'check' and message == FAULT)]
        sequences = {name: [pool.submit(seeds, name, exe, first) for first in range(args.first, end, SEEDS_IN_ONE_RUN)]
                     for name, exe in zip(builds, exes)}

        with_mistakes = pool.submit(build, f'{folder}/with_mistakes', f'{folder}/with_mistakes_O0', BUILDS['O0'])

        def mistake(name, test, number, message):
            code, out = run([with_mistakes.result(), *test.split(), number], 60)
            said = [line for line in out.strip().split('\n') if line.startswith('error: ')] or ['no error']
            return name, '' if code and any(m in said[0] for m in message.split('|')) else f'it has to say: {message}\n{out}', said[0]

        mistakes = [line.split('\t') for line in written.stdout.splitlines()]
        for test in sorted({test for test, *_ in mistakes}):
            tests.append(pool.submit(fixed, 'no mistake', with_mistakes.result(), [*test.split(), 'mistake=0']))
        for number, message in [(f'mistake={len(mistakes) + 1}', 'error: no mistake has the number'), ('0', 'error: the last argument has to be mistake=NUMBER')]:
            tests.append(pool.submit(fixed, 'no mistake', with_mistakes.result(), ['shapes', number], message))
        tried = [pool.submit(mistake, name, test, number, message) for test, number, message, name in mistakes]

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
