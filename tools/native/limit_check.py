#!/usr/bin/env python3
"""Programs that get little memory. One that holds too much has to end with a message, and one that
does not has to go on, wherever its objects lie. Also the limits of the tests themselves: a program that never ends is stopped
after the same amount of work however busy the machine is, and a program collects as often as TW_GC_EVERY says.

    tools/native/limit_check.py [--builds O0,O2]
"""
import argparse
import os
import re
import subprocess
import sys
import tempfile

from check import BUILDS, HERE, ROOT, judge, natively, outcome

sys.path.insert(0, f'{ROOT}/tools/program_fuzz')
import run as program_fuzz  # noqa: E402

LINUX = 'linux' in os.environ.get('NATIVE_TARGET', sys.platform)
# What is in use at the end, and how large the object is that finds no room.
FULL = r'out of memory: the program holds too much for 64 MB \(TW_HEAP_MB sets another limit\)\. {}\.\d MB are in use, and an object of {} bytes finds no room'
NEVER_FREED = r'out of memory: the program used up 64 MB, and never frees any \(TW_HEAP_MB sets another limit\)'
NO_NUMBER = 'TW_HEAP_MB has to be a number of megabytes'
# The case, TW_HEAP_MB, and what is printed or a pattern for the error.
CASES = [
    ('small', '64', None, FULL.format('6[34]', 32)),
    ('medium', '64', None, FULL.format('6[234]', 808)),
    ('large', '64', None, FULL.format('[234]\\d', 41943048)),
    ('deep', '64', None, FULL.format('6[34]', 32)),
    # More than 45 MB were in use before that, but not at the end.
    ('much, then a large one', '64', None, FULL.format('[23]\\d', 46137352)),
    ('garbage', '64', '4079800', None),
    ('a third', '64', '652509', None),
    ('scattered', '48', '43022640', None),
    # Holds a quarter of the memory, with something alive in every block. If nothing moved, it would need 90 MB: docs/design/moving-objects.md.
    ('gaps', '64', '13115690', None),
    # Half of the memory. It would need 66 MB.
    ('dicts', '62', '730000', None),
    ('garbage', '0', None, NO_NUMBER),
    ('garbage', '64MB', None, NO_NUMBER),
    ('garbage', '99999999999999', None, NO_NUMBER),
]


# What the program of `scattered` may take from the system: the limit and a quarter more, for the tables of
# the collector, the stack and the program itself.
MOST_MB = 60


def largest_memory(exe):
    """In MB, of a program with 48 MB for its objects, which uses far more addresses."""
    environment = {**os.environ, 'TW_HEAP_MB': '48'}
    if not LINUX:
        p = subprocess.Popen([exe, 'scattered'], stdout=subprocess.DEVNULL, env=environment)
        _, status, usage = os.wait4(p.pid, 0)
        p.returncode = os.waitstatus_to_exitcode(status)
        return usage.ru_maxrss / (1 << 20)
    # The program may run in a container, so nobody here can ask the system.
    p = subprocess.run(natively([exe, 'scattered, with its memory']), capture_output=True, text=True, env=environment)
    found = re.search(r'^VmHWM:\s*(\d+) kB', p.stdout, re.M)
    return int(found[1]) / 1024 if found else 0


def script(path, command):
    with open(path, 'w') as f:
        f.write(f'#!/bin/sh\n{command}\n')
    os.chmod(path, 0o755)
    return path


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
        right = (got[0], got[2]) == (want[0], want[2]) and (bool(got[1]) and bool(re.fullmatch(error, got[1])) if error else not got[1])
        failed += not right
        print(f'{"ok" if right else "FAILED":7}{name} {case}, {limit} MB' + ('' if right else f': {got}, wanted {want}'), flush=True)

    def expect(name, right):
        nonlocal failed
        failed += not right
        print(f'{"ok" if right else "FAILED":7}{name}', flush=True)

    with tempfile.TemporaryDirectory() as folder:
        # That a system counts processor time is not looked at here: one program says which limit it has, and the other sends itself
        # the signal of a system that has counted enough.
        limit, reaches_it = script(f'{folder}/limit', 'ulimit -S -t'), script(f'{folder}/reaches_it', 'kill -XCPU $$')
        expect('a native program has the limit that a check asks for', outcome(natively([limit]), limit=7) == (b'7\n', None, 0))
        # Never as an outcome, which somebody could take for a mistake that was noticed.
        try:
            stopped = str(outcome(natively([reaches_it])))
        except RuntimeError as error:
            stopped = str(error)
        expect('a native program that reaches it is an error of the check', stopped.startswith('no end within the limit of processor time'))
        expect('a random program has the limit', program_fuzz.outcome(limit, 'any.tw', 7) == program_fuzz.Ran('7\n'))
        expect('a random program that reaches it is stopped', 'no end after 7 s of processor time' in
               str(program_fuzz.outcome(reaches_it, 'any.tw', 7)))

        # One that cannot be built has to fail, and not to run on Wasm or to be left out.
        args.builds, builds = ['O0'], args.builds
        for name, source, said in [
                ('needs a host function that is only elsewhere', 'extern twinkle_runtime {\n  fn elsewhere() Int\n}\nprintln(twinkle_runtime.elsewhere())\n',
                 'error: a native program has no host function `twinkle_runtime.elsewhere`'),
                ('does not compile', 'println(elsewhere)\n', 'error: ')]:
            path = f'{folder}/cannot.tw'
            with open(path, 'w') as f:
                f.write(source)
            problems = judge(path, args, folder)
            expect(f'a program that {name} fails in check.py', len(problems) == 1 and problems[0].startswith('does not compile\n') and said in problems[0])
            p = subprocess.run([f'{HERE}/twk', 'run', path], capture_output=True, text=True, env={**os.environ, 'NO_COLOR': '1', 'TWK': args.twk})
            expect(f'a program that {name} fails in twk', p.returncode == 1 and said in p.stderr)
        args.builds = builds

        # A native compiler cannot work with so little memory.
        built = subprocess.run([f'{HERE}/twk', 'run', f'{HERE}/programs/control_flow.tw'], capture_output=True,
                               env={**os.environ, 'TWK': args.twk, 'TW_HEAP_MB': '8'})
        expect('what is asked of the collector is not for the compiler', built.returncode == 0)

        def build(name, options):
            subprocess.run([f'{HERE}/build.sh', f'{HERE}/limits/holds.tw', '-o', f'{folder}/{name}', *options],
                           check=True, env={**os.environ, 'TWK': args.twk})
            return f'{folder}/{name}'
        for name in args.builds.split(','):
            exe = build(name, BUILDS[name])
            for case in CASES:
                check(name, exe, *case)
            memory = largest_memory(exe)
            expect(f'{name} the limit holds for the memory and not only for the count: {memory:.0f} MB', 24 < memory < MOST_MB)
            # A test that asks for collections has to get all of them.
            got = subprocess.run(natively([exe, 'garbage']), capture_output=True, text=True,
                                 env={**os.environ, 'TW_GC_EVERY': '1009', 'TW_GC_STATS': '1'})
            twice = subprocess.run(natively([exe, 'garbage']), capture_output=True, text=True,
                                   env={**os.environ, 'TW_GC_EVERY': '2018', 'TW_GC_STATS': '1'})
            many, half = (int(re.search(r'collections: (\d+)', p.stderr)[1]) for p in (got, twice))
            expect(f'{name} no collection is left out: {many} and {half} at half as many allocations',
                   half > 100 and abs(many - 2 * half) <= 2 and got.stdout == twice.stdout)
        exe = build('never', ['-DTW_NEVER_FREE'])
        check('never freed', exe, 'garbage', '64', None, NEVER_FREED)
        check('never freed', exe, 'garbage', '1000', '4079800', None)
    print(f'{failed} failed')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
