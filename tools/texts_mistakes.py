#!/usr/bin/env python3
"""Checks that the tests of the library notice mistakes in how strings are compared, joined and quoted.

    python3 tools/texts_mistakes.py [--compiler TWK] [--jobs N] [NAME ...]

Each mistake is one change in a copy of the compiler with its library. The copy is built, and then compiles and runs the tests. NAME chooses the
mistakes whose name contains it.
"""
import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

sys.dont_write_bytecode = True
import compiler_mistakes
from compiler_mistakes import ROOT

STR, TEXT = 'compiler/codegen/runtime/str.tw', 'compiler/codegen/runtime/text.tw'
VECTOR, JSON = 'prelude/vector.tw', 'stdlib/json.tw'
SUITES = [f'tests/library/{name}.tw' for name in ('string_search', 'vector', 'json')]

# Name, file, the text to change, and what it becomes.
MISTAKES = [
    ('a round of several bytes leaves out the last', STR, 'collect k in 0..compared_at_ONCE {', 'collect k in 0..compared_at_ONCE - 1 {'),
    ('a round of several bytes starts where there are fewer', STR, 'rounds(compared_at_ONCE, "several", several)', 'rounds(compared_at_ONCE - 1, "several", several)'),
    ('the bytes behind the last round are left out', STR, 'rounds(1, "one", leave_if_different(0))', 'rounds(compared_at_ONCE, "one", leave_if_different(0))'),
    ('the order of bytes is the other way round', STR, 'sign(4, 5)', 'sign(5, 4)'),
    ('lengths are not compared', STR, 'give(sign(6, 7))', 'give(int(0))'),
    ('the longer one comes first', STR, 'give(sign(6, 7))', 'give(sign(7, 6))'),
    ('the separator comes before the first as well', TEXT, 'when(local(3), copy(1, 5))', 'copy(1, 5)'),
    ('there is no room for separators', TEXT, 'when(local(3), add(local(5)))', 'when(int(0), add(local(5)))'),
    ('a string is copied to where the one before is', TEXT, '.concat(assign(7, calc(local(7), local(length), .I32Add)))', ''),
    ('one element gets a separator', VECTOR, 'xs.len() == 1 => xs[0],', 'xs.len() == 1 => xs[0].concat(sep),'),
    ('a quoted text loses what is before an escape', JSON, 'out = .concat(s.slice(start, i))', 'out = .concat("")'),
    ('a quoted text has the byte of an escape as well', JSON, 'start = i + 1\n', 'start = i\n'),
    ('a quoted text ends with the last escape', JSON, 'out.concat(s.slice(start, s.len())).concat("\\"")', 'out.concat("\\"")'),
]


def run(compiler, mistake=()):
    """Exit code and output of the tests, or None and why there are none."""
    with tempfile.TemporaryDirectory() as folder:
        shutil.copy(ROOT / 'twinkle.toml', folder)
        shutil.copytree(ROOT / 'boot', f'{folder}/boot')
        shutil.copytree(ROOT / 'tools', f'{folder}/tools')
        for file, old, new in compiler_mistakes.changes(mistake):
            with open(f'{folder}/boot/{file}') as f:
                text = f.read()
            with open(f'{folder}/boot/{file}', 'w') as f:
                f.write(text.replace(old, new))
        wasm = f'{folder}/boot.wasm'
        for command in (['python3', 'tools/generate_core_lib.py'], [compiler, 'build', 'boot/main.tw', '-o', wasm]):
            done = subprocess.run(command, cwd=folder, capture_output=True, text=True)
            if done.returncode:
                return None, done.stdout + done.stderr
        done = subprocess.run(['node', ROOT / 'tools/js_runtime/node_main.mjs', 'test', *(f'boot/{test}' for test in SUITES)], cwd=folder, capture_output=True, text=True,
                              errors='replace', env={**os.environ, 'BOOT_WASM': wasm})
        return done.returncode, re.sub(r'\x1b\[[0-9;]*m', '', done.stdout + done.stderr)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('names', nargs='*', metavar='NAME')
    p.add_argument('--compiler', default=os.environ.get('TWK_BUILDS', f'{ROOT}/target/twk'))
    p.add_argument('--jobs', type=int, default=4, help='mistakes at a time (default: 4)')
    args = p.parse_args()
    compiler = os.path.abspath(args.compiler)
    wrong = compiler_mistakes.not_once(MISTAKES)
    if wrong:
        print('\n'.join(wrong))
        return 1
    code, said = run(compiler)
    if code != 0 or not compiler_mistakes.has_started(said):
        print(f'the tests fail without a mistake:\n{said[-3000:]}')
        return 1
    print('ok      without a mistake', flush=True)
    missed = 0
    chosen = [m for m in MISTAKES if not args.names or any(n in m[0] for n in args.names)]
    with ThreadPoolExecutor(args.jobs) as pool:
        for (name, *_), (code, said) in zip(chosen, pool.map(lambda m: run(compiler, m), chosen)):
            noticed = code is not None and compiler_mistakes.judge(code, said)
            missed += not noticed
            print(f'ok      {name}: {noticed}' if noticed else f'MISSED  {name}:\n{said[-1500:]}', flush=True)
    return 1 if missed else 0


if __name__ == '__main__':
    sys.exit(main())
