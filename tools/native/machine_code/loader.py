"""Builds what runs machine code from memory: program.c next to this file, with the runtime of every program and the collector."""
import os
import re
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
BUILD = os.path.normpath(f'{HERE}/../build.sh')
BOOT = os.path.normpath(f'{HERE}/../../../boot')
CLANG = ['clang', '-std=gnu2x', f'-I{HERE}/..']
# The functions of the host, and those that only have a version in C, see boot/compiler/codegen/c/versions.tw.
IN_C = r'\b(host_\w+|twinkle_raw__\w+|twinkle_text__\w+|rt_str__\w+|rt_task__\w+|rt_buf__\w+)\('


def write_functions(c):
    """Some of them are made by macros, so clang reads them first."""
    text = '#include "twinkle.h"\n#include "types.h"\n#include "twinkle_host.h"\n#include "twinkle_text.h"\n'
    p = subprocess.run([*CLANG, f'-I{c}', '-E', '-xc', '-'], input=text, capture_output=True, text=True, check=True)
    names = sorted(set(re.findall(IN_C, p.stdout)))
    with open(f'{c}/functions.inc', 'w') as f:
        f.writelines(f'FUNCTION({name})\n' for name in names)


def runtime_types(twk, c, boot=BOOT):
    """Writes the types of the compiler for C, and says what clang has against them, or nothing."""
    subprocess.run([twk, 'run', f'{boot}/tests/make_runtime_types.tw', c], check=True)
    p = subprocess.run([*CLANG, '-fsyntax-only', f'{c}/layouts.c'], capture_output=True, text=True)
    return f'clang puts something in another place than the compiler:\n{p.stderr[:4000]}' if p.returncode else ''


def build_loader(twk, folder, *options):
    """The path of the program. The C of an empty program in Twinkle has the collector, and all else of it is left out. Options are for clang."""
    c = f'{folder}/loader_c'
    with open(f'{folder}/empty.tw', 'w') as f:
        f.write('x := 1\n')
    for command in ([twk, 'build', f'{folder}/empty.tw', '--c-files', c],):
        subprocess.run(command, check=True, stdout=subprocess.DEVNULL)
    for name in os.listdir(c):
        if name.endswith('.c') and name != 'collector.c':
            os.remove(f'{c}/{name}')
    for name in ('program.c', 'runtime.c', 'tables.c', 'count_blocks.c'):
        shutil.copy(f'{HERE}/{name}', c)
    wrong = runtime_types(twk, c)
    if wrong:
        sys.exit(wrong)
    write_functions(c)
    with open(f'{c}/files.txt', 'w') as f:
        f.write('program.c\nruntime.c\ntables.c\ncollector.c\n')
    out = f'{folder}/loader'
    p = subprocess.run([BUILD, c, '-o', out, f'-I{c}', *options], env={**os.environ, 'TWK': twk}, capture_output=True, text=True)
    if p.returncode:
        sys.exit(f'the loader does not build:\n{p.stdout}{p.stderr}')
    return out
