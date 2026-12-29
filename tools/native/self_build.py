#!/usr/bin/env python3
"""The compiler as a native program builds the compiler, and must write the same as on V8: the same
Wasm and the same C. The largest program there is, and it needs most of the runtime.

    tools/native/self_build.py [--keep FOLDER] [CLANG_OPTION ...]

Other options go to build.sh, such as -O0. Prints time and the largest memory of both.
"""
import argparse
import os
import subprocess
import sys
import tempfile
import time

from check import HERE, ROOT

ENTRY = 'boot/main.tw'


def run(command, executable=None):
    """Seconds, and the largest memory in MB. Ends everything if the command fails."""
    # Tasks and `run_wasm` have no version in C, and building does not need them. The program
    # traps if it does. The heap is only address space until it is used.
    env = {**os.environ, 'NO_COLOR': '1', 'TWINKLE_C_MISSING_HOSTS_TRAP': '1'}
    env.setdefault('TW_HEAP_MB', '20000')
    start = time.time()
    with tempfile.TemporaryFile('w+') as log:
        p = subprocess.Popen(command, executable=executable, cwd=ROOT, env=env, stdout=log, stderr=log)
        _, status, usage = os.wait4(p.pid, 0)
        code = p.returncode = os.waitstatus_to_exitcode(status)
        if code:
            log.seek(0)
            sys.exit(f'FAILED with {code}: {" ".join(command)}\n{log.read()[-3000:]}')
    unit = 1 << 20 if sys.platform == 'darwin' else 1 << 10
    return time.time() - start, usage.ru_maxrss / unit


def same(a, b):
    with open(a, 'rb') as x, open(b, 'rb') as y:
        return x.read() == y.read()


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--twk', default=os.environ.get('TWK', f'{ROOT}/target/twk'))
    p.add_argument('--keep', help='a folder for all files')
    args, options = p.parse_known_args()
    failed = False
    with tempfile.TemporaryDirectory() as temporary:
        folder = os.path.abspath(args.keep or temporary)
        os.makedirs(folder, exist_ok=True)
        native = f'{folder}/twk'
        measured = []
        for kind in 'c', 'wasm':
            measured.append((f'{kind}, on V8', run([args.twk, 'build', ENTRY, '-o', f'{folder}/v8.{kind}'])))
            if kind == 'c':
                run([f'{HERE}/build.sh', f'{folder}/v8.c', '-o', native, *options])
            # The arguments of a program start with its own file, as with `twk run`.
            measured.append((f'{kind}, native', run([ENTRY, 'build', ENTRY, '-o', f'{folder}/native.{kind}'], native)))
            equal = same(f'{folder}/v8.{kind}', f'{folder}/native.{kind}')
            failed |= not equal
            print(f'{"ok" if equal else "FAILED":7}the {kind} of the compiler is {"" if equal else "not "}the same', flush=True)
    for name, (seconds, memory) in measured:
        print(f'       {name:14}{seconds:6.2f} s{memory:8.0f} MB')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
