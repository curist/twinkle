#!/usr/bin/env python3
"""Run the tests of the collector (boot/collector) natively, as C at -O0, at -O2 and with the
sanitizers of clang. `twk test` runs the same programs on Wasm, except for `high_memory`, which
needs addresses that Wasm does not have.

    tools/native/collector_check.py [--builds O0,O2,check]
"""
import argparse
import os
import subprocess
import sys
import tempfile

from check import BUILDS, HERE, ROOT

# What ends with an error says so, in this order: the arguments, and a part of the message.
MISUSE = [
    ('load an address of 32 bits', 'touched memory that it does not have'),
    ('store at an address of 32 bits', 'touched memory that it does not have'),
    ('stop', 'the collector stopped, reason 7'),
]


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--twk', default=os.environ.get('TWK', f'{ROOT}/target/twk'))
    p.add_argument('--builds', default='O0,O2,check')
    args = p.parse_args()
    failed = 0

    def report(name, problem):
        nonlocal failed
        failed += bool(problem)
        print(f'{"FAILED" if problem else "ok":7}{name}' + (f'\n{problem}' if problem else ''), flush=True)

    with tempfile.TemporaryDirectory() as folder:
        subprocess.run([args.twk, 'run', 'boot/tests/build_collector_programs.tw', '--', folder,
                        'raw_memory', 'shapes', 'high_memory'], cwd=ROOT, check=True)
        for build in args.builds.split(','):
            def program(name):
                exe = f'{folder}/{name}'
                subprocess.run([f'{HERE}/build.sh', f'{exe}.c', '-o', exe, *BUILDS[build]], check=True)
                return exe

            def run(exe, arg):
                return subprocess.run([exe, arg], capture_output=True, text=True)

            exe = program('raw_memory')
            r = run(exe, 'everything')
            report(f'{build} raw memory', r.returncode and r.stderr)
            # The sanitizer has a message of its own for a bad address.
            for arg, message in MISUSE if build != 'check' else MISUSE[-1:]:
                r = run(exe, arg)
                report(f'{build} raw memory: {arg}', r.returncode == 0 and 'no error' or message not in r.stderr and r.stderr)
            for name in 'shapes', 'high_memory':
                r = run(program(name), 'print')
                report(f'{build} {name}', r.returncode and r.stdout + r.stderr)
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
