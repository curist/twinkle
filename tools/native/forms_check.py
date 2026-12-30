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

from check import HERE, ROOT, RUNTIME, builder, jobs

FUNCTIONS = ['numbers', 'names', 'entries', 'sum_of_numbers', 'sum_of_names', 'sum_of_entries', 'change_numbers',
             'change_names', 'change_entries', 'text', 'sum_of_text', 'change_text', 'first_use', 'count', 'counted', 'look',
             'use_buffers', 'append_names']

# What the check has to notice: a name, options, the file, and what is changed in it. PROGRAM stands for all C files of
# the program: which function is in which of them is not decided here.
PROGRAM = 'program'
IN_TREE_OF_DICT = r'(rt_dict__tree_of\([^;{]*\{(?s:.*?))TW_PUBLISH_IN_FIELD\(rt_types__PDict, (.*), f_root, (\w+)\);'
# A free slot is found and taken in two steps.
SWAP_AT = r'TW_SWAP_AT\(rt_types__{}, (\w+), (\w+), (.+), (\w+)\);'
TAKEN = r'TW_AT(rt_types__{0}, \1, \2) == \3 ? (TW_SET_AT(rt_types__{0}, \1, \2, \4), 1) : 0;'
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
    ('a slot behind a vector is taken by an ordinary write', [], PROGRAM, SWAP_AT.format('Array'), TAKEN.format('Array')),
    ('a byte behind a string is taken by an ordinary write', [], PROGRAM, SWAP_AT.format('ArrayByte'), TAKEN.format('ArrayByte')),
    ('a longer tail is there before its new element', [], PROGRAM,
     r'(rt_arr__push\([^;{]*\{(?s:.*?)TW_SWAP_AT(?s:.*?)more_tail_room.*\n(?:.*\n){2})(.*TW_SET_AT.*\n)((?s:.*?)\n      \}\n)', r'\1\3\2'),
    ('an update of a cell is stored by an ordinary write', [], PROGRAM, r'TW_SWAP_FIELD\((\w+), (\S+), (\w+), (\w+), (\w+)\)',
     r'(TW_FIELD(\1, \2, \3) == \4 ? (TW_SET_FIELD(\1, \2, \3, \5), 1) : 0)'),
    ('a module variable or a literal is stored like a number', [], 'twinkle_shared.h', r'(#define TW_PUBLISH\(place, v\)) .*',
     r'\1 ((place) = (v))'),
    ('a string of one byte is stored like a number', [], PROGRAM, 'TW_PUBLISH_AT', 'TW_SET_AT'),
    ('the memory for buffers has no lock', [], 'twinkle_shared.h', r'while \(!__atomic_compare_exchange_n\(&tw_has_memory.*\) \{', 'while (0) {'),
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
        subprocess.run([builder(args.twk), 'build', source, '--c-files', written], check=True, stdout=subprocess.DEVNULL)
        with open(f'{written}/files.txt') as f:
            files = f.read().split()
        # Our functions are `static` where no other file calls them, and here one does.
        heads, names = [], []
        for file in files:
            with open(f'{written}/{file}') as f:
                text = f.read()
            for function in FUNCTIONS:
                name = rf'user___(?!any_|typed_)\w*__{function}_[0-9a-f]+'
                if found := re.search(rf'^(?:static|TW_LOCAL) (.*\b({name})\(.*\)) \{{$', text, re.M):
                    heads.append(f'TW_LOCAL {found[1]};\n')
                    names.append(f'-D{function.upper()}={found[2]}')
                text = re.sub(rf'^static (?=.*\b{name}\(.*\)(;| \{{)$)', 'TW_LOCAL ', text, flags=re.M)
            with open(f'{written}/{file}', 'w') as f:
                f.write(text)
        if len(names) != len(FUNCTIONS):
            print(f'FAILED not all functions are in the C files: {names}')
            return 1
        # The start of the runtime, and what the program itself does.
        with open(f'{written}/program.c') as f:
            text = f.read()
        *start, top_level = re.search(r'^static void program\(void\) \{\n(.*?)^\}$', text, re.M | re.S)[1].splitlines()
        shown = re.search(r'\bglobal_user_\w*__is_shown_\w+', text)[0]
        heads.append(f'#define IS_SHOWN __atomic_load_n(&{shown}, __ATOMIC_ACQUIRE)\n')
        heads.append(f'#define START_RUNTIME() do {{ {" ".join(start)} }} while (0)\n#define TOP_LEVEL() {top_level.strip(" ;")}\n')
        with open(f'{written}/functions.h', 'w') as f:
            f.writelines(heads)

        def result(number, options=(), file=None, old='', new=''):
            here = f'{folder}/{number}'
            shutil.copytree(HERE, here, ignore=shutil.ignore_patterns('programs', '__pycache__'))
            shutil.copytree(written, f'{here}/{PROGRAM}')
            changes = 0
            for place in [f'{PROGRAM}/{f}' for f in files] if file == PROGRAM else [file] if file else []:
                with open(f'{here}/{place}') as f:
                    changed, count = re.subn(old, new, f.read())
                changes += count
                with open(f'{here}/{place}', 'w') as f:
                    f.write(changed)
            if file and not changes:
                return f'{file} has no `{old}`'
            built = subprocess.run(
                [clang, '-std=gnu23', '-O1', '-g', '-w', '-fsanitize=thread', '-ffp-contract=off', '-fno-strict-aliasing',
                 '-fsigned-char', '-DTW_ALLOC_MALLOC', *names, *options, f'-I{here}',
                 f'{here}/system/second_forms.c', *(f'{here}/{PROGRAM}/{f}' for f in files if f != 'program.c'),
                 *(f'{here}/{f}' for f in RUNTIME if f.endswith('.c')),
                 '-lm', '-o', f'{here}/forms'], capture_output=True, text=True)
            if built.returncode:
                return built.stderr
            # The sanitizer says nothing about a race if it has forgotten how the other thread got there, so it has to remember more.
            ran = subprocess.run([f'{here}/forms'], capture_output=True, text=True, timeout=600,
                                 env={**os.environ, 'TSAN_OPTIONS': 'halt_on_error=1:exitcode=66:history_size=7'})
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
