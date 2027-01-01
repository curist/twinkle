#!/usr/bin/env python3
"""tools/library_check with native programs. Takes the same options.

The programs look for mistakes with the collector: they collect at every 7th allocation, or as TW_GC_EVERY says
(tools/native/twinkle_heap.c). NATIVE_BUILD has options for build.sh, such as -O0.
"""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'library_check'))
import run

from check import natively, often


def run_natively(compiler, entries, folder):
    path = f'{folder}/p{entries[0][0]}'
    with open(f'{path}.tw', 'w', encoding='utf-8') as f:
        f.write(run.program(entries))
    p = subprocess.run([f'{HERE}/build.sh', f'{path}.tw', '-o', path, *os.environ.get('NATIVE_BUILD', '').split()],
                       capture_output=True, text=True, errors='replace', env={**os.environ, 'NO_COLOR': '1', 'TWK': compiler})
    if p.returncode:
        raise SystemExit(f'the program with {len(entries)} functions cannot be built:\n{p.stderr.strip()[:3000]}')
    return run.answers(natively([path]), entries, f'{path}.inputs')


def check_outside(compiler, check=run.outside.check):
    os.environ['TWK'] = compiler
    return check(f'{HERE}/twk', has_client=False)


run.run = run_natively
run.outside.check = check_outside
if __name__ == '__main__':
    os.environ.update({k: v for k, v in often(7).items() if k not in os.environ})
    run.main()
