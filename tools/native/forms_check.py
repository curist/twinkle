#!/usr/bin/env python3
"""Values that threads share while some of them change these (boot/compiler/codegen/runtime/flat_vec.tw, flat_dict.tw).
A changed value gets a second form, and nobody who reads the first one may see anything of it. The code that the
compiler writes for system/second_forms.tw runs in real threads (system/second_forms.c), and clang's thread
sanitizer looks for reads and writes that nothing puts in order. It finds these whatever the threads
happen to do at the same time, so it does not matter how busy the machine is.

    tools/native/forms_check.py
"""
import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

from check import HERE, ROOT, jobs

FUNCTIONS = ['numbers', 'names', 'entries', 'sum_of_numbers', 'sum_of_names', 'sum_of_entries', 'change_numbers',
             'change_names', 'change_entries']

# What the check has to notice: a name, options, the file, and what is changed in it.
PROGRAM = 'program.c'
IN_TREE_OF_DICT = r'(rt_dict__tree_of\([^;{]*\{(?s:.*?))TW_PUBLISH_IN_FIELD\(rt_types__PDict, (.*), f_root, (\w+)\);'
MISTAKES = [
    # Zig's clang accepts the sanitizer and then checks nothing.
    ('two threads add to one variable', ['-DRACE'], None, '', ''),
    ('a new form is stored like a number', [], 'twinkle.h',
     r'(#define TW_PUBLISH_IN_FIELD\(T, r, field, v\)) .*', r'\1 TW_SET_FIELD(T, r, field, v)'),
    ('a flat vector becomes a tree', [], PROGRAM, r'TW_PUBLISH_IN_FIELD\(rt_types__PVecI64, (.*), f_root, (\w+)\);',
     r'\g<0> TW_SET_FIELD(rt_types__PVecI64, \1, f_shift, 5);'),
    ('a dict loses its entries when it has a tree', [], PROGRAM, IN_TREE_OF_DICT,
     r'\g<0> TW_SET_FIELD(rt_types__PDict, \2, f_entries, 0);'),
    ('a tree is made for every change', [], PROGRAM, IN_TREE_OF_DICT, r'\1'),
    # Any variable of the runtime will do.
    ('a second result is in a variable', [], PROGRAM, r'TW_STATE->was_replace', '*(int32_t *)&tw_start_time'),
]


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--twk', default=os.path.abspath(os.environ.get('TWK', f'{ROOT}/target/twk')))
    p.add_argument('--jobs', type=int, default=jobs(4))
    args = p.parse_args()

    clang = shutil.which('clang')
    if not clang:
        print('left out: threads need the clang of the system, for its thread sanitizer')
        return 0

    with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(args.jobs) as pool:
        source, written = f'{HERE}/system/second_forms.tw', f'{folder}/{PROGRAM}'
        subprocess.run([args.twk, 'build', source, '-o', written], check=True, stdout=subprocess.DEVNULL)
        text = open(written).read()

        def result(number, options=(), file=None, old='', new=''):
            here = f'{folder}/{number}'
            shutil.copytree(HERE, here, ignore=shutil.ignore_patterns('programs', '__pycache__'))
            shutil.copy(written, here)
            if file:
                changed, count = re.subn(old, new, open(f'{here}/{file}').read())
                if not count:
                    return f'{file} has no `{old}`'
                with open(f'{here}/{file}', 'w') as f:
                    f.write(changed)
            names = [f'-D{f.upper()}={re.search(rf"(user___f[0-9]+_{f})[(]", text)[1]}' for f in FUNCTIONS]
            built = subprocess.run(
                [clang, '-std=gnu23', '-O1', '-g', '-w', '-fsanitize=thread', '-ffp-contract=off', '-fno-strict-aliasing',
                 '-fsigned-char', '-DTW_ALLOC_MALLOC', f'-DPROGRAM="../{PROGRAM}"', *names, *options, f'-I{here}',
                 f'{here}/system/second_forms.c', *(f'{here}/{f}.c' for f in ('twinkle', 'twinkle_heap', 'twinkle_tasks')),
                 '-lm', '-o', f'{here}/forms'], capture_output=True, text=True)
            if built.returncode:
                return built.stderr
            ran = subprocess.run([f'{here}/forms'], capture_output=True, text=True, timeout=600,
                                 env={**os.environ, 'TSAN_OPTIONS': 'halt_on_error=1:exitcode=66'})
            races = re.findall(r'WARNING: ThreadSanitizer: .*|SUMMARY: .*', ran.stderr)
            return (ran.stdout.split('\n')[-2:-1], ran.returncode, races)

        cases = [('no thread sees a change', ())] + [(f'noticed: {name}', change) for name, *change in MISTAKES]
        failed = 0
        for (name, change), got in zip(cases, pool.map(lambda c: result(cases.index(c), *c[1]), cases)):
            fine = isinstance(got, tuple) and (got[1] != 0 or got[0] == ['wrong'] if change else got == (['right'], 0, []))
            failed += not fine
            print(f'{"ok" if fine else "FAILED":7}{name}' + ('' if fine else f'\n  {got}'), flush=True)
    print(f'{failed} failed')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
