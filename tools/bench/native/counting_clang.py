#!/usr/bin/env python3
"""Stands in for clang, for tools/bench/native/machine_code_gap.py: the programs that it makes count how often each block of code runs.

It works on the assembly that clang writes. COUNTING is a folder: `next` has the first number that no block has yet, and `blocks` a
file for each source, with the number of its first block and, for each block, its function and its instructions as clang wrote them.
"""
import fcntl
import json
import os
import re
import subprocess
import sys

FOLDER = os.environ['COUNTING']
# The collector is the same on both sides. The positions are only data.
NOT_COUNTED = ('collector.c', 'positions.c')
OPPOSITE = {'eq': 'ne', 'lt': 'ge', 'gt': 'le', 'lo': 'hs', 'hi': 'ls', 'mi': 'pl', 'vs': 'vc', 'cbz': 'cbnz', 'tbz': 'tbnz'}
OPPOSITE.update({b: a for a, b in OPPOSITE.items()})
# Registers and flags stay as they are. Leaf functions of Apple use up to 128 bytes below the stack pointer.
COUNT = '''\tstp x16, x17, [sp, #-144]!
\tadrp x16, _block_counts@PAGE+{at}
\tldr x17, [x16, _block_counts@PAGEOFF+{at}]
\tadd x17, x17, #1
\tstr x17, [x16, _block_counts@PAGEOFF+{at}]
\tldp x16, x17, [sp], #144'''


def with_counters(text):
    """The assembly, with a line `count N` at the start of each block, and the blocks."""
    out, blocks = [], []
    function, in_code, by_hand, ended = '', False, False, False

    def start():
        out.append(f'count {len(blocks)}')
        blocks.append((function, []))
    for line in text.split('\n'):
        code = line.split(';')[0].strip()
        if 'InlineAsm' in line:
            # Nothing may come between instructions that only work together.
            by_hand = 'Start' in line
        if code.startswith('.section') or code in ('.text', '.const', '.data'):
            in_code = '__text' in code or code == '.text'
        label = re.match(r'([A-Za-z_$][\w$]*):', line)
        if not in_code or not code or code.startswith('.') and not label or re.match(r'\w+:', code) and not label:
            out.append(line)
        elif label:
            out.append(line)
            if label[1].startswith('_'):
                function = label[1][1:]
            if label[1].startswith(('_', 'LBB')):
                start()
                ended = False
        else:
            if ended and not by_hand:
                start()
                ended = False
            blocks[-1][1].append(code.replace('\t', ' '))
            jump = re.match(r'(b\.|(?=[ct]bn?z))(\w+)\s+(?:(.*),\s*)?(\w+)$', code)
            if jump and not by_hand:
                # The counters move blocks further away than some jumps reach.
                skip = f'Lcounted{len(out)}'
                operands = f'{jump[3]}, {skip}' if jump[3] else skip
                line = f'\t{jump[1]}{OPPOSITE[jump[2]]} {operands}\n\tb {jump[4]}\n{skip}:'
            out.append(line)
            ended = not by_hand and (jump is not None or code.split()[0] in ('b', 'br', 'ret', 'brk'))
    return '\n'.join(out), blocks


def main():
    args = sys.argv[1:]
    sources = [a for a in args if a.endswith('.c')]
    if '-c' not in args or len(sources) != 1 or os.path.basename(sources[0]) in NOT_COUNTED:
        links = '-o' in args and not {'-c', '-S', '-E', '-fsyntax-only'} & set(args)
        os.execvp('clang', ['clang', *args, *([f'{FOLDER}/count_blocks.o'] if links else [])])
    out = args[args.index('-o') + 1]
    assembly = f'{out}.s'
    changed = [{'-c': '-S', out: assembly}.get(a, a) for a in args]
    # Tables of jumps with small numbers have no room for longer distances, and hints for the linker would name what has moved.
    subprocess.run(['clang', *changed, '-mllvm', '-aarch64-enable-compress-jump-tables=false', '-mllvm', '-aarch64-enable-collect-loh=false'],
                   check=True)
    with open(assembly) as f:
        text, blocks = with_counters(f.read())
    with open(f'{FOLDER}/next', 'a+') as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        f.seek(0)
        first = int(f.read() or 0)
        f.truncate(0)
        f.write(str(first + len(blocks)))
    with open(f'{FOLDER}/blocks/{first}.json', 'w') as f:
        json.dump([first, blocks], f)
    with open(assembly, 'w') as f:
        f.write(re.sub(r'^count (\d+)$', lambda m: COUNT.format(at=8 * (first + int(m[1]))), text, flags=re.M))
    subprocess.run(['clang', '-c', '-march=armv8.5-a', assembly, '-o', out], check=True)
    os.remove(assembly)


if __name__ == '__main__':
    main()
