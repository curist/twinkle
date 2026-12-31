#!/usr/bin/env python3
"""The runtime compiles for each system that native programs are for, from this one: Linux with GNU's C library and with
musl, on both processors. They declare different things, and the other tests only build for one of them. Programs are
only built here. To run them there is linux_check.sh.

    tools/native/systems_check.py

It needs zig, which has the headers of all of them.
"""
import os
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

from check import HERE, ROOT, builder, copy_of_runtime, jobs

# The one with a number is for systems with that version of GNU's library, or a later one.
SYSTEMS = ['aarch64-linux-gnu', 'aarch64-linux-gnu.2.36', 'aarch64-linux-musl', 'x86_64-linux-gnu', 'x86_64-linux-musl']


def main():
    failed = 0

    def report(name, problem=''):
        nonlocal failed
        failed += bool(problem)
        print(f'{"FAILED" if problem else "ok":7}{name}' + (f': {problem}' if problem else ''), flush=True)

    with tempfile.TemporaryDirectory() as folder:
        # The headers of the runtime for the outside are in each file, so one program is enough. This one uses the network,
        # which has a file of its own.
        subprocess.run([builder(os.environ.get('TWK', f'{ROOT}/target/twk')), 'build', f'{HERE}/programs/net.tw',
                        '--c-files', f'{folder}/c'], check=True, stdout=subprocess.DEVNULL)

        def built(system, tools=HERE):
            p = subprocess.run([f'{tools}/build.sh', f'{folder}/c', '-o', f'{folder}/{system}'], capture_output=True, text=True,
                               env={**os.environ, 'NATIVE_TARGET': system, 'NATIVE_BUILD': '-O0', 'NO_COLOR': '1'})
            return p.returncode, p.stderr

        with ThreadPoolExecutor(jobs(4)) as pool:
            for system, (code, said) in zip(SYSTEMS, pool.map(built, SYSTEMS)):
                report(system, said[:2000] if code else '')

        # As it once was: GNU's library hides a function, and nobody noticed here.
        problem = copy_of_runtime(f'{folder}/hidden', 'twinkle.h', r'#define _GNU_SOURCE\n', '')
        code, said = built('x86_64-linux-gnu', f'{folder}/hidden')
        noticed = code and 'undeclared' in said
        report('a function that only one library hides is noticed', problem or ('' if noticed else f'exit {code}: {said[:500]}'))
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
