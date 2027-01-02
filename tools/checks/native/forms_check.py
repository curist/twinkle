#!/usr/bin/env python3
"""Values that threads share while some of them change these (src/compiler/codegen/runtime/flat_vec.tw, flat_dict.tw).
A changed value gets a second form, and nobody who reads the first one may see anything of it. The code that the
compiler writes for system/second_forms.tw runs in real threads (system/second_forms.c), and clang's thread
sanitizer looks for reads and writes that nothing puts in order. It finds these whatever the threads
happen to do at the same time, so it does not matter how busy the machine is.

    tools/checks/native/forms_check.py
"""
import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

from check import C_RUNTIME, HERE, LIMIT, ROOT, RUNTIME, jobs, limited, not_killed

FUNCTIONS = ['numbers', 'names', 'entries', 'sum_of_numbers', 'sum_of_names', 'sum_of_entries', 'change_numbers',
             'change_names', 'change_entries', 'text', 'sum_of_text', 'change_text', 'first_use', 'count', 'counted', 'look',
             'use_buffers', 'free_of_all', 'freed_once', 'append_name', 'append_text']

# What the check has to notice: a name, what shows it, options, the file, and what is changed in it. What shows it is the
# function where two threads meet, or an error that one thread alone gets before others start. PROGRAM stands for all C files of
# the program: which function is in which of them is not decided here.
PROGRAM = 'program'
IN_TREE_OF_DICT = r'(rt_dict__tree_of\([^;{]*\{(?s:.*?))TW_PUBLISH_IN_FIELD\(rt_types__PDict, (.*), f_root, (\w+)\);'
# A free slot is found and taken in two steps, and another thread comes in between.
SWAP_AT = r'TW_SWAP_AT\(rt_types__{}, (\w+), (\w+), (.+), (\w+)\);'
TAKEN = (r'({{ extern void meet_other(void); TW_AT(rt_types__{0}, \1, \2) == \3 ? '
         r'(meet_other(), TW_SET_AT(rt_types__{0}, \1, \2, \4), 1) : 0; }});')


class Race(str):
    """The start of the name of a function."""


MISTAKES = [
    # Zig's clang accepts the sanitizer and then checks nothing.
    ('two threads add to one variable', Race('add'), ['-DRACE'], None, '', ''),
    ('a new form is stored like a number', Race('rt_arr__push'), [], 'twinkle.h',
     r'(#define TW_PUBLISH_IN_FIELD\(T, r, field, v\)) .*', r'\1 TW_SET_FIELD(T, r, field, v)'),
    ('a flat vector becomes a tree', 'array element access out of bounds', [], PROGRAM, r'TW_PUBLISH_IN_FIELD\(rt_types__PVecI64, (.*), f_root, (\w+)\);',
     r'\g<0> TW_SET_FIELD(rt_types__PVecI64, \1, f_shift, 5);'),
    ('a dict loses its entries when it has a tree', 'illegal cast', [], PROGRAM, IN_TREE_OF_DICT,
     r'\g<0> TW_SET_FIELD(rt_types__PDict, \2, f_entries, 0);'),
    ('a tree is made for every change', 'a dict has changed for its readers, or has no second form', [], PROGRAM, IN_TREE_OF_DICT, r'\1'),
    ('a slot behind a vector is taken by an ordinary write', Race('rt_arr__push'), [], PROGRAM, SWAP_AT.format('Array'), TAKEN.format('Array')),
    ('a byte behind a string is taken by an ordinary write', Race('rt_str__concat_long'), [], PROGRAM, SWAP_AT.format('ArrayByte'), TAKEN.format('ArrayByte')),
    ('a longer tail is there before its new element', Race('rt_arr__push'), [], PROGRAM,
     r'(rt_arr__push\([^;{]*\{(?s:.*?)TW_SWAP_AT(?s:.*?)more_tail_room.*\n(?:.*\n){2})(.*TW_SET_AT.*\n)((?s:.*?)\n      \}\n)', r'\1\3\2'),
    ('each free of a buffer releases its memory', 'a buffer was freed more than once', [], PROGRAM, r'(__std_buffer__free_[0-9a-f]+\(tw_ref \w+\) \{\n(?:.*\n){1,20}?  \w+ = \w+ )== 1;',
     r'\1>= 1;'),
    ('an update of a cell is stored by an ordinary write', Race('user__cell_update_'), [], PROGRAM, r'TW_SWAP_FIELD\((\w+), (\S+), (\w+), (\w+), (\w+)\)',
     r'(TW_FIELD(\1, \2, \3) == \4 ? (TW_SET_FIELD(\1, \2, \3, \5), 1) : 0)'),
    ('a module variable or a literal is stored like a number', Race('user___str_'), [], 'twinkle_shared.h',
     # Strings of one byte are in a table, and have the next mistake.
     r'(#define TW_PUBLISH\(place, v\)) .*((?s:.*?)#define TW_PUBLISH_AT.* )TW_PUBLISH\(', r'\1 ((place) = (v))\2TW_PUBLISH_('),
    ('a string of one byte is stored like a number', Race('rt_str__one_byte'), [], PROGRAM, 'TW_PUBLISH_AT', 'TW_SET_AT'),
    ('the memory for buffers has no lock', Race('rt_buf__buf_'), [], 'twinkle_shared.h', r'while \(!__atomic_compare_exchange_n\(&tw_has_memory.*\) \{', 'while (0) {'),
    # Any variable of the runtime will do.
    ('a second result is in a variable', Race('rt_dict__tree_'), [], PROGRAM, r'TW_STATE->was_replace', '*(int32_t *)&tw_start_time'),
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
        subprocess.run([args.twk, 'build', source, '--c-files', written], check=True, stdout=subprocess.DEVNULL)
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
            os.makedirs(f'{here}/system')
            shutil.copy(f'{HERE}/system/second_forms.c', f'{here}/system/second_forms.c')
            for f in RUNTIME:
                shutil.copy(f'{C_RUNTIME}/{f}', f'{here}/{f}')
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
            command = [f'{here}/forms']
            ran = subprocess.run(limited(command, LIMIT), capture_output=True, text=True, timeout=20 * LIMIT,
                                 env={**os.environ, 'NO_COLOR': '1', 'TSAN_OPTIONS': 'halt_on_error=1:exitcode=66'})
            not_killed(ran.returncode, command)
            return ran

        def noticed(shows, ran):
            if isinstance(ran, str):
                return False
            if isinstance(shows, Race):
                # The first line of each of the two calls that do not fit together.
                return 'WARNING: ThreadSanitizer: data race' in ran.stderr and any(
                    name.startswith(shows) for name in re.findall(r'^    #0 (\S+)', ran.stderr, re.M))
            return ran.returncode == 1 and f'error: {shows}\n' in ran.stderr

        cases = [('no thread sees a change', ())] + [(f'noticed: {name}', change) for name, _, *change in MISTAKES]
        failed = 0
        runs = list(pool.map(lambda c: result(c[0], *c[1][1]), enumerate(cases)))
        for (name, _), shows, ran in zip(cases, [None, *(m[1] for m in MISTAKES)], runs):
            fine = noticed(shows, ran) if shows else not isinstance(ran, str) and (
                ran.stdout.endswith('\nright\n') and ran.returncode == 0 and not ran.stderr)
            failed += not fine
            print(f'{"ok" if fine else "FAILED":7}{name}' + ('' if fine else f'\n  {ran}'), flush=True)
    print(f'{failed} failed')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
