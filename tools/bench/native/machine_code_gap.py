#!/usr/bin/env python3
"""How many instructions a program executes in our machine code and in that of clang -O2, function by function.

    tools/bench/native/machine_code_gap.py SOURCE [-- ARG ...]                       the kinds of instructions, and the functions
                                                                               that differ most
    tools/bench/native/machine_code_gap.py SOURCE --show NAME [-- ARG ...]           the code of a function on both sides, with
                                                                               how often each block runs for a call

Both sides count how often each block runs, so the numbers are exact and the same each time. Clang gets the C of the program with all
functions marked `noinline`: this is about the code of single functions, and not about which are merged. Functions of the runtime that
are in C on both sides are left out. One thread runs all tasks. What is built goes to target/machine_code_gap, and stays there for --show.

A tool to find out where instructions go, and whether a change helps. It is not part of the regular checks, and instructions are not
time. Only on macOS with arm64.
"""
import argparse
import bisect
import collections
import glob
import json
import os
import re
import shutil
import struct
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(f'{HERE}/../../..')
sys.path[:0] = [f'{ROOT}/tools/checks/native', f'{ROOT}/tools/checks/native/machine_code']
from check import C_RUNTIME, NOT_RUN, no_machine_code
from loader import build_loader, code_in  # noqa: E402

FOLDER = f'{ROOT}/target/machine_code_gap'
FUNCTION = re.compile(r'^(static|TW_LOCAL|TW_COPY) (?!extern).*?\b\w+\([^()]*\)\s*[;{]$')

# ── Clang ──


def build_theirs(twk, source, folder):
    c = f'{folder}/c'
    subprocess.run([twk, 'build', source, '--c-files', c], check=True, stdout=subprocess.DEVNULL)
    for path in glob.glob(f'{c}/*.c'):
        if os.path.basename(path) != 'collector.c':
            with open(path) as f:
                lines = f.read().split('\n')
            with open(path, 'w') as f:
                f.write('\n'.join(f'__attribute__((noinline)) {line}' if FUNCTION.match(line) else line for line in lines))
    os.makedirs(f'{folder}/blocks')
    subprocess.run(['clang', '-O1', '-c', f'{HERE}/count_blocks.c', '-o', f'{folder}/count_blocks.o'], check=True)
    subprocess.run([f'{C_RUNTIME}/build.sh', c, '-o', f'{folder}/theirs', '--strip-debug', '-DTW_THREADS=1'], check=True,
                   env={**os.environ, 'COUNTING': folder, 'CC': f'{HERE}/counting_clang.py', 'NATIVE_STORE': f'{folder}/store'})


def read_theirs(folder):
    """By function, its blocks as (how often it ran, instructions)."""
    counts = memoryview(open(f'{folder}/theirs.counted', 'rb').read()).cast('Q')
    found = collections.defaultdict(list)
    for path in glob.glob(f'{folder}/blocks/*'):
        with open(path) as f:
            first, blocks = json.load(f)
        for i, (function, instructions) in enumerate(blocks):
            found[function].append((counts[first + i], instructions))
    return found


# ── Ours ──


def build_ours(twk, source, folder):
    # The store of compiled C makes this quick if nothing has changed.
    build_loader(twk, FOLDER, '-DTW_COUNT_BLOCKS', '-DTW_THREADS=1')
    subprocess.run([twk, 'run', f'{ROOT}/src/tests/make_whole_program.tw', '--', source, f'{folder}/ours'], check=True)
    _, _, words, starts = code_of(folder)
    with open(f'{folder}/ours.blocks', 'wb') as f:
        f.write(struct.pack(f'<{len(starts)}I', *(4 * at for at in starts)))
    # The disassembler needs instructions, and not data.
    with open(f'{folder}/ours.s', 'w') as f:
        f.write('.globl _all\n_all:\n' + ''.join(f'.inst {w}\n' for w in words))
    subprocess.run(['clang', '-c', '-march=armv8.5-a', f'{folder}/ours.s', '-o', f'{folder}/ours.o'], check=True)


def distance(word, bits):
    """The words that a jump goes, from a number in the instruction."""
    word &= (1 << bits) - 1
    return word - (word >> bits - 1 << bits)


def code_of(folder):
    """The places and names of the functions, the words of the code, and where its blocks start, all in words."""
    symbols = [line.rstrip('\n').split(' ', 1) for line in open(f'{folder}/ours.symbols')]
    # Behind the functions come jumps to C, and data.
    behind = min(int(at) // 4 for at, name in symbols if name.startswith(('c ', 'data ', 'address ', 'global ')))
    functions = [(int(at) // 4, name) for at, name in symbols if int(at) // 4 < behind]
    image = open(f'{folder}/ours.image', 'rb').read()
    words = struct.unpack_from(f'<{behind}I', image, code_in(image).start)
    starts = {at for at, _ in functions}
    for i, w in enumerate(words):
        if w & 0xfc000000 == 0x14000000:  # b
            starts |= {i + 1, i + distance(w, 26)}
        elif w & 0xff000010 == 0x54000000 or w & 0x7e000000 == 0x34000000:  # b.cond, cbz and cbnz
            starts |= {i + 1, i + distance(w >> 5, 19)}
        elif w & 0x7e000000 == 0x36000000:  # tbz and tbnz
            starts |= {i + 1, i + distance(w >> 5, 14)}
        elif w & 0xfffffc1f in (0xd61f0000, 0xd65f0000):  # br and ret
            starts.add(i + 1)
    return [at for at, _ in functions], [name for _, name in functions], words, sorted(s for s in starts if s < behind)


def read_ours(folder):
    places, names, words, starts = code_of(folder)
    counts = memoryview(open(f'{folder}/ours.counted', 'rb').read()).cast('Q')
    said = subprocess.run(['objdump', '-d', '--no-show-raw-insn', f'{folder}/ours.o'], check=True, capture_output=True, text=True).stdout
    text = [re.sub(r'\s*[<;].*', '', t).replace('\t', ' ') for t in re.findall(r'^\s*[0-9a-f]+:\s+(.*)$', said, re.M)]
    found = collections.defaultdict(list)
    for i, at in enumerate(starts):
        end = starts[i + 1] if i + 1 < len(starts) else len(words)
        found[names[bisect.bisect_right(places, at) - 1]].append((counts[i], text[at:end]))
    return found


# ── Both ──


def kind(text):
    name, rest = (text.replace('\t', ' ').split(None, 1) + [''])[:2]
    on_stack = '[sp' in rest or '[x29' in rest
    kinds = {'constant': ('movk', 'movz', 'movn', 'movi'), 'address of a global': ('adrp', 'adr'), 'jump': ('b', 'br'),
             'jump with a condition': ('cbz', 'cbnz', 'tbz', 'tbnz'), 'comparison': ('cmp', 'cmn', 'tst', 'subs', 'ands', 'adds', 'fcmp', 'ccmp', 'fccmp'),
             'call and return': ('bl', 'blr', 'ret'), 'select': ('csel', 'cset', 'csinc', 'csinv', 'csneg', 'cinc', 'csetm', 'fcsel'),
             'bits': ('and', 'orr', 'eor', 'bic', 'orn', 'eon', 'mvn', 'lsl', 'lsr', 'asr', 'ror', 'ubfx', 'ubfiz', 'sbfx', 'sbfiz', 'bfi', 'bfxil', 'sxtw', 'uxtw')}
    if name.startswith('b.'):
        return 'jump with a condition'
    if name in ('mov', 'fmov'):
        return 'constant' if '#' in rest or 'zr' in rest else 'stack pointer' if 'sp' in rest else 'move'
    if name in ('add', 'sub'):
        return 'stack pointer' if re.search(r'\bsp\b|\bx29\b', rest) else 'addition'
    if name.startswith(('ldr', 'ldur', 'ldp', 'ldar')):
        return 'read of the stack' if on_stack else 'read'
    if name.startswith(('str', 'stur', 'stp', 'stlr')):
        return 'write to the stack' if on_stack else 'write'
    return next((k for k, names in kinds.items() if name in names), 'others')


def total(blocks):
    return sum(n * len(instructions) for n, instructions in blocks)


def pairs(ours, theirs):
    """The name of each of our functions with its name in C, which ends with a hash if the name is not one in C."""
    in_c = collections.defaultdict(list)
    for name in theirs:
        in_c[name].append(name)
        in_c[re.sub(r'_[0-9a-f]{1,8}$', '', name)].append(name)
    for name in ours:
        candidates = set(in_c.get(re.sub(r'\W', '_', name, flags=re.A), []))
        if len(candidates) == 1:
            yield name, candidates.pop()


def show(title, blocks, calls):
    print(f'\n── {title}: {total(blocks) / calls:.1f} instructions for each of {calls:,} calls')
    for n, instructions in blocks:
        if n:
            print(f'{n / calls:10.3f}  ' + f'\n{"":12}'.join(instructions))


def main():
    split = sys.argv.index('--') if '--' in sys.argv else len(sys.argv)
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('source')
    p.add_argument('--show', metavar='NAME', help='a part of the name of the function')
    p.add_argument('--functions', type=int, default=25, help='how many')
    p.add_argument('--twk', default=os.path.abspath(os.environ.get('TWK', f'{ROOT}/target/twk')))
    args = p.parse_args(sys.argv[1:split])
    if no_machine_code():
        return NOT_RUN
    arguments = sys.argv[split + 1:]
    folder = f'{FOLDER}/{os.path.basename(args.source).removesuffix(".tw")}'
    if not args.show or not os.path.exists(f'{folder}/ours.counted'):
        shutil.rmtree(folder, ignore_errors=True)
        os.makedirs(folder)
        build_theirs(args.twk, args.source, folder)
        build_ours(args.twk, args.source, folder)
        for side, command in {'theirs': [f'{folder}/theirs'], 'ours': [f'{FOLDER}/loader', 'run', f'{folder}/ours.image']}.items():
            subprocess.run([*command, *arguments], check=True, stdout=subprocess.DEVNULL,
                           env={**os.environ, 'COUNTED': f'{folder}/{side}.counted', 'BLOCKS': f'{folder}/ours.blocks'})
    ours, theirs = read_ours(folder), read_theirs(folder)
    both = {a: b for a, b in pairs(ours, theirs) if ours[a][0][0]}
    if args.show:
        name = max((n for n in both if args.show in n), key=lambda n: total(ours[n]), default=None)
        if not name:
            sys.exit(f'no function with {args.show} in its name has run')
        calls = ours[name][0][0]
        show(f'ours, {name}', ours[name], calls)
        show(f'clang, {both[name]}', theirs[both[name]], calls)
        return 0
    kinds = {'ours': collections.Counter(), 'clang': collections.Counter()}
    for a, b in both.items():
        for side, blocks in (('ours', ours[a]), ('clang', theirs[b])):
            for n, instructions in blocks:
                for text in instructions if n else ():
                    kinds[side][kind(text)] += n
    all_ours, all_theirs = (sum(k.values()) for k in kinds.values())
    print(f'{"M instructions":24}{"ours":>9}{"clang":>9}{"more":>9}\n{"all":24}{all_ours / 1e6:9,.0f}{all_theirs / 1e6:9,.0f}{(all_ours - all_theirs) / 1e6:9,.0f}')
    for k in sorted({*kinds['ours'], *kinds['clang']}, key=lambda k: kinds['clang'][k] - kinds['ours'][k]):
        a, b = kinds['ours'][k], kinds['clang'][k]
        print(f'{k:24}{a / 1e6:9,.0f}{b / 1e6:9,.0f}{(a - b) / 1e6:9,.0f}')
    more = {a: total(ours[a]) - total(theirs[b]) for a, b in both.items()}
    print(f'\n{"more":>9}{"ours":>9}{"clang":>9}{"calls":>9}')
    for a in sorted(more, key=more.get, reverse=True)[:args.functions]:
        print(f'{more[a] / 1e6:9,.1f}{total(ours[a]) / 1e6:9,.1f}{total(theirs[both[a]]) / 1e6:9,.1f}{ours[a][0][0] / 1e6:9,.1f}  {a}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
