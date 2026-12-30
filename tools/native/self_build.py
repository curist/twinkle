#!/usr/bin/env python3
"""The compiler as a native program builds the compiler, and must write the same as on V8: the same
Wasm and the same C. The largest program there is, and it needs most of the runtime.

    tools/native/self_build.py [--keep FOLDER] [CLANG_OPTION ...]
    tools/native/self_build.py --every 3000000       looks for mistakes with the collector: collects at
                                                     every so many allocations, and checks all objects
    tools/native/self_build.py --entry FILE          the native compiler builds another program, and not itself,
                                                     where the memory is too small for that
    TW_HEAP_MB=20000 tools/native/self_build.py -DTW_NEVER_FREE
                                                     without the collector, which takes 9 GB

Other options go to build.sh, such as -O0. Prints time and the largest memory of both, and what the
collector says about its work.
"""
import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

from check import HERE, ROOT, natively, often

COMPILER = 'boot/main.tw'


def run(command, environment={}):
    """Seconds, the largest memory in MB, and the line of the collector. Ends everything if the command
    fails."""
    # `run_wasm` has no version in C, and building does not need it. The program
    # traps if it does.
    env = {**os.environ, 'NO_COLOR': '1', 'TWINKLE_C_MISSING_HOSTS_TRAP': '1', 'TW_GC_STATS': '1', **environment}
    start = time.time()
    with tempfile.TemporaryFile('w+') as log:
        p = subprocess.Popen(command, cwd=ROOT, env=env, stdout=log, stderr=log)
        _, status, usage = os.wait4(p.pid, 0)
        code = p.returncode = os.waitstatus_to_exitcode(status)
        log.seek(0)
        text = log.read()
        if code:
            sys.exit(f'FAILED with {code}: {" ".join(command)}\n{text[-3000:]}')
        collections = re.search('^collections: .*', text, re.M)
    unit = 1 << 20 if sys.platform == 'darwin' else 1 << 10
    return time.time() - start, usage.ru_maxrss / unit, collections[0] if collections else ''


def content(output):
    """Of the file, or of each file in the folder, by its path in there."""
    if os.path.isfile(output):
        with open(output, 'rb') as f:
            return f.read()
    return {name: content(f'{output}/{name}') for name in os.listdir(output)}


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--twk', default=os.environ.get('TWK', f'{ROOT}/target/twk'))
    p.add_argument('--keep', help='a folder for all files')
    p.add_argument('--entry', default=COMPILER, help='what both compilers build')
    p.add_argument('--every', type=int, help='collect at every so many allocations')
    args, options = p.parse_known_args()
    environment = often(args.every) if args.every else {}
    failed = False
    with tempfile.TemporaryDirectory() as temporary:
        folder = os.path.abspath(args.keep or temporary)
        os.makedirs(folder, exist_ok=True)
        # The arguments of a program start with its own file, as with `twk run`, and the compiler knows it by
        # the end of the name.
        native = f'{folder}/twk.tw'
        measured = []
        # Files of an earlier program would be a difference.
        for maker in 'v8', 'native':
            shutil.rmtree(f'{folder}/{maker}_c', ignore_errors=True)
        for kind, option, end in ('c', '--c-files', '_c'), ('wasm', '-o', '.wasm'):
            measured.append((f'{kind}, on V8', run([args.twk, 'build', args.entry, option, f'{folder}/v8{end}'])))
            if kind == 'c':
                source = f'{folder}/v8_c'
                if args.entry != COMPILER:
                    source = f'{folder}/compiler_c'
                    run([args.twk, 'build', COMPILER, option, source])
                run([f'{HERE}/build.sh', source, '-o', native, *options])
            measured.append((f'{kind}, native', run(natively([native, 'build', args.entry, option, f'{folder}/native{end}']), environment)))
            equal = content(f'{folder}/v8{end}') == content(f'{folder}/native{end}')
            failed |= not equal
            print(f'{"ok" if equal else "FAILED":7}the {kind} of {args.entry} is {"" if equal else "not "}the same', flush=True)
    for name, (seconds, memory, collections) in measured:
        # In a container the memory would be that of the command that waits for it.
        known = 'native' not in name or not os.environ.get('NATIVE_RUN')
        shown = f'{memory:8.0f} MB' if known else ''
        print(f'       {name:14}{seconds:6.2f} s{shown}   {collections}'.rstrip())
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
