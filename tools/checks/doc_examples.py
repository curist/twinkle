#!/usr/bin/env python3
"""Compile the Twinkle examples of the documentation.

A block that begins with ```tw must pass `twk check` by itself. One that shows a part of a program, or
an error, begins with ```tw fragment instead, and must not pass: the mark would hide a later mistake.

    python3 tools/checks/doc_examples.py [--compiler target/twk] [file ...]
"""
import argparse
import glob
import os
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
BLOCK = re.compile(r'^```(?:tw|twinkle)\b([^\n]*)\n(.*?)^```', re.M | re.S)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--compiler', default=f'{ROOT}/target/twk')
    p.add_argument('files', nargs='*')
    args = p.parse_args()
    files = args.files or [f'{ROOT}/README.md', f'{ROOT}/tools/build/npm/README.md', *sorted(glob.glob(f'{ROOT}/docs/*.md'))]
    blocks = []
    for name in files:
        with open(name, encoding='utf-8') as f:
            text = f.read()
        blocks += [(name, text[:m.start()].count('\n') + 1, m[1].strip(), m[2]) for m in BLOCK.finditer(text)]

    with tempfile.TemporaryDirectory() as folder:
        def check(numbered):
            n, (_, _, _, source) = numbered
            path = f'{folder}/example{n}.tw'
            with open(path, 'w', encoding='utf-8') as f:
                f.write(source)
            return subprocess.run([args.compiler, 'check', path], capture_output=True, text=True, env={**os.environ, 'NO_COLOR': '1'})
        with ThreadPoolExecutor(3) as pool:
            results = list(pool.map(check, enumerate(blocks)))

    wrong = 0
    for (name, line, mark, _), result in zip(blocks, results):
        where = f'{os.path.relpath(name, ROOT)}:{line}'
        if mark not in ('', 'fragment'):
            print(f'{where}: unknown mark `{mark}`')
        elif mark == '' and result.returncode:
            print(f'{where}: does not compile\n{(result.stderr or result.stdout).strip()}\n')
        elif mark and not result.returncode:
            print(f'{where}: compiles, so it is not a fragment')
        else:
            continue
        wrong += 1
    if not blocks:
        sys.exit('no examples found')
    print(f'{len(blocks)} examples, {wrong} wrong')
    sys.exit(bool(wrong))


if __name__ == '__main__':
    main()
