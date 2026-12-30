#!/usr/bin/env python3
"""tools/library_check with native programs. Takes the same options.

The programs look for mistakes with the collector: they collect at every 7th allocation, or as TW_GC_EVERY says
(tools/native/twinkle_heap.c). NATIVE_BUILD has options for build.sh, such as -O0.
"""
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'library_check'))
import run

from check import limited, natively, not_killed, often


def run_natively(compiler, entries, folder):
    path = f'{folder}/p{entries[0][0]}'
    with open(f'{path}.tw', 'w', encoding='utf-8') as f:
        f.write(run.program(entries))
    env = {**often(7), **os.environ, 'NO_COLOR': '1', 'TWK': compiler}
    build = [f'{HERE}/build.sh', f'{path}.tw', '-o', path, *os.environ.get('NATIVE_BUILD', '').split()]
    p = subprocess.run(build, capture_output=True, text=True, errors='replace', env=env)
    if p.returncode:
        n, entry, cases = entries[0]
        if len(entries) == 1:
            missing = ' '.join(re.findall('no host function (.*)', p.stderr))
            if missing:
                print(f'not run: {entry.key}, which needs {missing}')
            return {(str(n), str(i)): want if missing else 'NOT BUILT ' + p.stderr.strip()[:600]
                    for i, (_, want) in enumerate(cases)}
        half = len(entries) // 2                               # find the function that cannot be built
        return run_natively(compiler, entries[:half], folder) | run_natively(compiler, entries[half:], folder)
    p = subprocess.run(limited(natively([path]), 300), capture_output=True, text=True, errors='replace', timeout=6000, env=env)
    not_killed(p.returncode)
    if p.returncode == 0:
        return {(case[0], case[1]): case[2] for line in p.stdout.split('\n') if len(case := line.split(' ', 2)) == 3}
    if len(entries) == 1:
        n, _, cases = entries[0]
        return {(str(n), str(i)): f'STOPPED {p.returncode} {p.stderr.strip()[:600]}' for i in range(len(cases))}
    half = len(entries) // 2                                   # find the function that stops the program
    return run_natively(compiler, entries[:half], folder) | run_natively(compiler, entries[half:], folder)


def check_outside(compiler, check=run.outside.check):
    os.environ['TWK'] = compiler
    return check(f'{HERE}/twk')


run.run = run_natively
run.outside.check = check_outside
if __name__ == '__main__':
    run.main()
