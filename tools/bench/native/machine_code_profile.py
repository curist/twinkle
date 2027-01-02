#!/usr/bin/env python3
"""Where a program spends its time in our machine code: the functions, and for some of them each instruction.

    tools/bench/native/machine_code_profile.py FOLDER SOURCE [--show N] [-- ARG ...]

FOLDER has `make_many` of machine_code_times.py. The runtime notes about a hundred times a second
where the program is. It has one thread for tasks, since the signal of the timer goes to any thread, also to one that only waits. The last lines say for all of our code
what kind of instruction it was at. A tick counts for the instruction that did not get done, so for the one behind or after a slow one.
Only on macOS with arm64.
"""
import argparse
import bisect
import collections
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(f'{HERE}/../../..')
sys.path.insert(0, f'{ROOT}/tools/checks/native/machine_code')
from loader import build_loader, code_in  # noqa: E402


def disassembled(folder, code, first, last):
    """The instructions between two places, by their place."""
    with open(f'{folder}/some.s', 'w') as f:
        words = [int.from_bytes(code[i:i + 4], 'little') for i in range(first, last, 4)]
        f.write('.globl _some\n_some:\n' + ''.join(f'.long {w}\n' for w in words))
    # Bytes from `.long` count as data for the disassembler, so it gets instructions with the same bytes.
    text = open(f'{folder}/some.s').read().replace('.long', '.inst')
    with open(f'{folder}/some.s', 'w') as f:
        f.write(text)
    subprocess.run(['clang', '-c', '-march=armv8.5-a', f'{folder}/some.s', '-o', f'{folder}/some.o'], check=True)
    said = subprocess.run(['objdump', '-d', '--no-show-raw-insn', f'{folder}/some.o'], check=True, capture_output=True, text=True).stdout
    return {first + int(at, 16): text.replace('\t', ' ') for at, text in re.findall(r'^\s*([0-9a-f]+):\s+(.*)$', said, re.M)}


def kind(text):
    name = text.split()[0]
    on_stack = '[sp' in text or '[x29' in text
    if name.startswith(('ldr', 'ldur', 'ldp', 'ldrb')):
        return 'reads the stack' if on_stack else 'reads'
    if name.startswith(('str', 'stur', 'stp')):
        return 'writes the stack' if on_stack else 'writes'
    if name in ('ldar', 'stlr', 'casal', 'ldarb', 'stlrb'):
        return 'in order'
    if name.startswith(('b.', 'cb', 'tb')) or name == 'b':
        return 'jumps'
    if name in ('bl', 'blr', 'ret', 'br'):
        return 'calls'
    if name.startswith(('mov', 'fmov')):
        return 'moves and constants'
    if name.startswith(('cmp', 'cmn', 'tst', 'fcmp', 'cset', 'csel')) or re.match(r'subs [wx]zr', text):
        return 'comparisons'
    return 'calculates'


def main():
    split = sys.argv.index('--') if '--' in sys.argv else len(sys.argv)
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('folder')
    p.add_argument('source')
    p.add_argument('--show', type=int, default=1, help='the instructions of so many functions')
    p.add_argument('--callers', type=int, default=15, help='how many functions with what they called')
    p.add_argument('--twk', default=os.path.abspath(os.environ.get('TWK', f'{ROOT}/target/twk')))
    args = p.parse_args(sys.argv[1:split])
    folder = os.path.abspath(args.folder)
    if not os.path.exists(f'{folder}/profile/loader'):
        os.makedirs(f'{folder}/profile', exist_ok=True)
        build_loader(args.twk, f'{folder}/profile', '-DTW_PROFILE', '-DTW_THREADS=1')
    out = f'{folder}/profile/program'
    subprocess.run([f'{folder}/make_many', args.source, out], check=True)
    subprocess.run([f'{folder}/profile/loader', 'run', f'{out}.image', *sys.argv[split + 1:]], check=True, stdout=subprocess.DEVNULL,
                   env={**os.environ, 'TW_PROFILE': f'{out}.ticks'})
    symbols = sorted((int(at), name) for at, name in (line.rstrip('\n').split(' ', 1) for line in open(f'{out}.symbols')))
    starts = [at for at, _ in symbols]
    image = open(f'{out}.image', 'rb').read()
    code = image[code_in(image)]
    stacks = [line.split() for line in open(f'{out}.ticks')]
    ticks = [stack[0] for stack in stacks]
    places = collections.Counter(int(t) for t in ticks if t.isdigit())
    functions = collections.Counter({f'runtime: {t}': n for t, n in collections.Counter(t for t in ticks if not t.isdigit()).items()})
    ours = collections.Counter()
    for at, n in places.items():
        i = bisect.bisect_right(starts, at) - 1
        ours[i] += n
        functions[symbols[i][1]] += n
    print(f'{len(ticks)} ticks')
    for name, n in functions.most_common(15):
        print(f'{n / len(ticks):6.1%}  {name}')

    def name_of(place):
        return symbols[bisect.bisect_right(starts, int(place)) - 1][1] if place.isdigit() else f'runtime: {place}'
    asked_by, inside = collections.Counter(), collections.Counter()
    for stack in stacks:
        names = [name_of(place) for place in stack]
        # Vectors, dicts, strings and the runtime work for somebody.
        asked_by[next((n for n in names if n.startswith('user__') and not n.startswith('user__$@prelude')), names[0])] += 1
        inside.update(set(names))
    print('\nWith all that arrays, dicts and the runtime did for it:')
    for name, n in asked_by.most_common(args.callers):
        print(f'{n / len(ticks):6.1%}  {name}')
    print('\nWith all that it called:')
    for name, n in inside.most_common(args.callers):
        print(f'{n / len(ticks):6.1%}  {name}')
    kinds = collections.Counter()
    for rank, (i, _) in enumerate(ours.most_common()):
        end = starts[i + 1] if i + 1 < len(starts) else len(code)
        text = disassembled(folder, code, starts[i], end) if rank < 1000 else {}
        for at in text:
            kinds[kind(text[at])] += places[at]
        if rank < args.show:
            print(f'\n{symbols[i][1]}')
            for at, instruction in text.items():
                print(f'{places[at] / len(ticks):7.1%} {at - starts[i]:5x}  {instruction}' if places[at] else f'{"":7} {at - starts[i]:5x}  {instruction}')
    print('\nIn our code:')
    for name, n in kinds.most_common():
        print(f'{n / len(ticks):6.1%}  {name}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
