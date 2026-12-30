#!/usr/bin/env python3
"""Run programs natively and compare them with `twk run`: what they print, the error that ends
them, and the exit code.

    tools/native/check.py                      the programs of tools/native/programs
    tools/native/check.py FILE_OR_FOLDER ...   others
    tools/native/check.py --builds O0,O2,types,check
                                               with these builds (default: all four)

`check` has the sanitizers of clang, and no collector. The others run a second time with a collection
at every allocation, where memory is filled after it was freed and all objects are checked
(tools/native/twinkle_heap.c). A program that takes too long that way says how often is enough, with a
line `// collect every N`.

A program that needs a host function without a version in C is counted, and not compared.
"""
import argparse
import collections
import os
import re
import signal
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
BUILDS = {
    'O0': ['-O0'],
    'O2': ['-O2'],
    # With the collector, and a check of the type of each object at each access.
    'types': ['-O1', '-DTW_DEBUG', '-fsanitize=undefined', '-fno-sanitize-recover=all'],
    'check': ['--check'],
}


def often(every):
    """The environment for a program that has to find mistakes with the collector."""
    return {'TW_GC_EVERY': str(every), 'TW_GC_FILL': '1', 'TW_GC_CHECK': '1', 'TW_GC_WORK_MB': '500'}


def limited(command, seconds):
    """The command with a limit of processor time, so that it makes no difference what else is running."""
    return ['/bin/sh', '-c', f'ulimit -t {seconds}; exec "$0" "$@"', *command]


def outcome(command, environment={}, limit=300):
    """Prints, message of the error, exit code."""
    try:
        # The timeout is for programs that wait for something, and far away.
        p = subprocess.run(limited(command, limit), capture_output=True, stdin=subprocess.DEVNULL, timeout=20 * limit,
                           env={**os.environ, 'NO_COLOR': '1', 'TW_HEAP_MB': '6000', **environment})
    except subprocess.TimeoutExpired:
        return b'', f'no end after {20 * limit} s', None
    if p.returncode == -signal.SIGXCPU:
        return b'', f'no end after {limit} s of processor time', p.returncode
    err = re.sub(r'\x1b\[[0-9;]*m', '', p.stderr.decode(errors='replace'))
    error = re.search(r'^error: (.*)$', err, re.M)
    return p.stdout, error[1] if error else None, p.returncode


def every(path):
    with open(path, encoding='utf-8') as f:
        found = re.search(r'^// collect every (\d+)$', f.read(), re.M)
    return int(found[1]) if found else 1


def judge(path, args, folder):
    """The reason why the program cannot run natively, or the differences."""
    base = os.path.join(folder, re.sub(r'\W', '_', os.path.relpath(path, ROOT)))
    p = subprocess.run([args.twk, 'build', path, '-o', f'{base}.c'], capture_output=True, text=True,
                       env={**os.environ, 'NO_COLOR': '1'})
    if p.returncode:
        missing = re.findall(r'^error: the C backend has (.*)$', p.stderr, re.M)
        return (missing or ['does not compile: ' + (p.stderr.strip().split('\n') or [''])[0][:200]]), []
    want = outcome([args.twk, 'run', path])
    problems = []
    for build in args.builds:
        exe = f'{base}_{build}'
        p = subprocess.run([f'{HERE}/build.sh', f'{base}.c', '-o', exe, *BUILDS[build]], capture_output=True, text=True)
        if p.returncode:
            problems.append(f'{build}: clang fails\n{p.stderr[:3000]}')
            continue
        modes = {'': {}}
        if build != 'check':
            modes[' with collections'] = often(every(path))
        for mode, environment in modes.items():
            got = outcome([exe], environment)
            for name, a, b in zip(('prints', 'error', 'exit code'), got, want):
                if a != b:
                    problems.append(f'{build}{mode}: {name}\n    native {str(a)[-600:]}\n    wanted {str(b)[-600:]}')
        os.remove(exe)
    return [], problems


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('paths', nargs='*', default=[f'{HERE}/programs'])
    p.add_argument('--twk', default=os.environ.get('TWK', f'{ROOT}/target/twk'))
    p.add_argument('--builds', default=','.join(BUILDS))
    p.add_argument('--jobs', type=int, default=os.cpu_count())
    args = p.parse_args()
    args.builds = args.builds.split(',')
    files = []
    for path in args.paths:
        if os.path.isdir(path):
            files += sorted(os.path.join(d, f) for d, _, fs in os.walk(path) for f in fs if f.endswith('.tw'))
        else:
            files.append(path)
    reasons, failed = collections.Counter(), 0
    with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(args.jobs) as pool:
        for path, (missing, problems) in zip(files, pool.map(lambda f: judge(f, args, folder), files)):
            for reason in missing:
                reasons[reason] += 1
            if missing:
                print(f'not run  {os.path.relpath(path, ROOT)}: {"; ".join(missing)}')
            if problems:
                failed += 1
                print(f'FAILED   {os.path.relpath(path, ROOT)}\n  ' + '\n  '.join(problems), flush=True)
    print(f'\n{len(files)} programs, {failed} failed')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
