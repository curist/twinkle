"""Builds what runs machine code from memory: program.c next to this file, with the runtime of every program and the collector."""
import os
import shutil
import struct
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(f'{HERE}/../../../..')
C_RUNTIME = os.path.normpath(f'{ROOT}/src/runtime/c')
BUILD = os.path.normpath(f'{C_RUNTIME}/build.sh')
BOOT = os.path.normpath(f'{ROOT}/src')
CLANG = ['clang', '-std=gnu2x', f'-I{HERE}/..', f'-I{C_RUNTIME}']


def code_in(image):
    """Where the code is in an image: the fourth and the fifth number behind the fingerprint, see src/compiler/codegen/native/image.tw."""
    at, size = struct.unpack_from('<2Q', image, 64 + 3 * 8)
    return slice(at, at + size)


def runtime_types(make, c):
    """`make` is the command for src/tests/make_runtime_types.tw. Writes what the compiler believes about the runtime for C, and says what clang has against it, or nothing."""
    subprocess.run([*make, c], check=True)
    for file in f'{c}/layouts.c', f'{HERE}/program.c':
        p = subprocess.run([*CLANG, f'-I{c}', '-fsyntax-only', file], capture_output=True, text=True)
        if p.returncode:
            return f'the compiler and the runtime do not agree:\n{p.stderr[:4000]}'
    return ''


def build_loader(twk, folder, *options, source='program.c', build=BUILD):
    """The path of the program. The C of an empty program in Twinkle has the collector, and all else of it is left out. Options are for clang, `source` is another main
    file, and `build` the one of a runtime with a change."""
    c = f'{folder}/loader_c'
    with open(f'{folder}/empty.tw', 'w') as f:
        f.write('x := 1\n')
    for command in ([twk, 'build', f'{folder}/empty.tw', '--c-files', c],):
        subprocess.run(command, check=True, stdout=subprocess.DEVNULL)
    for name in os.listdir(c):
        if name.endswith('.c') and name != 'collector.c':
            os.remove(f'{c}/{name}')
    shutil.copy(f'{HERE}/{source}', c)
    if any(o == '-DTW_COUNT_BLOCKS' for o in options):
        shutil.copy(f'{ROOT}/tools/bench/native/count_blocks.c', c)
    wrong = runtime_types([twk, 'run', f'{BOOT}/tests/make_runtime_types.tw'], c)
    if wrong:
        sys.exit(wrong)
    with open(f'{c}/files.txt', 'w') as f:
        f.write(f'{source}\ncollector.c\n')
    out = f'{folder}/loader'
    p = subprocess.run([build, c, '-o', out, f'-I{c}', *options], env={**os.environ, 'TWK': twk}, capture_output=True, text=True)
    if p.returncode:
        sys.exit(f'the loader does not build:\n{p.stdout}{p.stderr}')
    return out
