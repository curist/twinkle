"""Builds what runs machine code from memory: program.c next to this file, with the runtime of every program and the collector."""
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
BUILD = os.path.normpath(f'{HERE}/../build.sh')
BOOT = os.path.normpath(f'{HERE}/../../../boot')
CLANG = ['clang', '-std=gnu2x', f'-I{HERE}/..']


def runtime_types(twk, c, boot=BOOT):
    """Writes what the compiler believes about the runtime for C, and says what clang has against it, or nothing."""
    subprocess.run([twk, 'run', f'{boot}/tests/make_runtime_types.tw', c], check=True)
    for file in f'{c}/layouts.c', f'{HERE}/runtime.c':
        p = subprocess.run([*CLANG, f'-I{c}', '-fsyntax-only', file], capture_output=True, text=True)
        if p.returncode:
            return f'the compiler and the runtime do not agree:\n{p.stderr[:4000]}'
    return ''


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
    for name in ('program.c', 'runtime.c', 'count_blocks.c'):
        shutil.copy(f'{HERE}/{name}', c)
    wrong = runtime_types(twk, c)
    if wrong:
        sys.exit(wrong)
    with open(f'{c}/files.txt', 'w') as f:
        f.write('program.c\nruntime.c\ncollector.c\n')
    out = f'{folder}/loader'
    p = subprocess.run([BUILD, c, '-o', out, f'-I{c}', *options], env={**os.environ, 'TWK': twk}, capture_output=True, text=True)
    if p.returncode:
        sys.exit(f'the loader does not build:\n{p.stdout}{p.stderr}')
    return out
