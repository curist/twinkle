#!/usr/bin/env python3
"""What it costs to make machine code: our steps and clang, for the same functions, in instructions.

    tools/checks/native/machine_code_cost.py [--only-growth] [--keep FOLDER]

It counts retired instructions, which hardly depend on what else runs. Ours are counted by a native program that is the code generator,
tools/checks/native/machine_code/cost.tw. It stands for `twk` as a native program.

- `real`: the compiler. Most of its functions are small.
- `longest`: its longest functions, with an empty one for each other function that they call. There the register allocator has the most to do.
- `random`: functions of src/tests/helpers/random_numbers.tw, which are longer than most.
- With a number: functions with much of one thing, from src/tests/helpers/long_functions.tw, once 500 of it and once 2000. **No step may need much more
  than four times the work for the second one.** That is checked.

For clang the C backend writes the same functions, and the cost of an almost empty program with the same types is taken away.
Ours puts functions in place of calls, which counts as SSA, and does not make those that nobody calls any more. What the C backend itself needs to write C is counted as well. Only on macOS with arm64.
"""
import argparse
import os
import shlex
import shutil
import subprocess
import sys
import tempfile

from check import C_RUNTIME, HERE, NOT_RUN, ROOT, no_machine_code
from cost_check import instructions

STEPS = ['SSA', 'select', 'registers', 'bytes']
# As much more for four times the code. Persistent vectors and dicts get a bit deeper: where the instructions of a function no longer fit into two
# levels, that alone is up to 5.6 times, once. With a step that looks at all of them for each of them it would be 16.
MOST_GROWTH = 6
# Steps below this are too short to say how they grow.
LEAST = 2_000_000


def build(folder, name, *options):
    """The program that counts, from a copy of the compiler."""
    if not os.path.exists(f'{folder}/src'):
        shutil.copytree(f'{ROOT}/src', f'{folder}/src')
        shutil.copy(f'{ROOT}/twinkle.toml', folder)
        for file in ('cost.tw', 'counter.h'):
            shutil.copy(f'{HERE}/machine_code/{file}', f'{folder}/src')
        with open(f'{folder}/src/twinkle.toml', 'a') as f:
            f.write('\n[c]\n')
    # With one task, since a step would otherwise get what others do meanwhile.
    subprocess.run([f'{C_RUNTIME}/build.sh', f'{folder}/src/cost.tw', '-o', f'{folder}/{name}', '-DTW_THREADS=1', *options], check=True)
    return f'{folder}/{name}'


def count(command):
    """What the program says: the numbers of each row, and what the C backend needs."""
    rows, c = {}, {}
    for line in subprocess.run(command, check=True, stdout=subprocess.PIPE, text=True, cwd=ROOT).stdout.splitlines():
        name, *numbers = line.split(',')
        if name.startswith('C '):
            c[name[2:]] = int(numbers[0])
        else:
            rows[name] = [int(n) for n in numbers]
    print(f'{"":15}{"functions":>10}{"in Wasm":>9}{"words":>9}   per instruction of Wasm: {"".join(f"{s:>10}" for s in STEPS)}{"all":>10}')
    for name, (functions, size, words, *steps) in rows.items():
        print(f'{name:15}{functions:10,}{size:9,}{words:9,}{"":28}{"".join(f"{n / size:10,.0f}" for n in [*steps, sum(steps)])}')
    return rows, c


def clang(folder, level):
    """For all files with functions. `time` does not count the processes that clang starts, so the compiler inside of it is run alone."""
    count = 0
    for name in sorted(os.listdir(folder)):
        if name.endswith('.c'):
            command = ['clang', '-std=gnu23', '-g0', level, '-w', '-ffp-contract=off', '-fno-strict-aliasing', '-fsigned-char',
                       f'-I{HERE}', f'-I{folder}', '-c', f'{folder}/{name}', '-o', f'{folder}/{name}.o']
            said = subprocess.run([*command, '-###'], check=True, capture_output=True, text=True).stderr
            inner = [line for line in said.splitlines() if '"-cc1"' in line]
            assert len(inner) == 1, said
            count += instructions(shlex.split(inner[0]))[0]
    return count


def growth(rows):
    """Says which step needs too much for four times the code."""
    failed = 0
    for name, row in rows.items():
        if not name.endswith(' 500'):
            continue
        long = rows[name.replace(' 500', ' 2000')]
        for step, few, many in zip(STEPS, row[3:], long[3:]):
            if many > max(LEAST, few * MOST_GROWTH):
                print(f'FAILED {name.removesuffix(" 500")}: {step} needs {many / few:.1f} times the work for four times the code')
                failed += 1
    return failed


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--only-growth', action='store_true', help='without clang and the functions of the compiler')
    p.add_argument('--keep', metavar='FOLDER', help='where the program and the C go, in place of a folder that is deleted')
    args = p.parse_args()
    if no_machine_code():
        return NOT_RUN
    with tempfile.TemporaryDirectory() as temporary:
        folder = args.keep or temporary
        # Without collections, which fall into one step or another, and look through a deep stack for nested code.
        rows, _ = count([build(folder, 'growth', '-DTW_NEVER_FREE')])
        failed = growth(rows)
        if args.only_growth:
            return min(1, failed)
        print()
        for kind in ('random', 'random_empty', 'real', 'real_empty', 'longest', 'longest_empty'):
            os.makedirs(f'{folder}/c/{kind}', exist_ok=True)
        rows, c = count([build(folder, 'cost'), f'{folder}/c', f'{ROOT}/src/main.tw'])
        print()
        for name in rows:
            ours = sum(rows[name][3:])
            print(f'{name}: ours {ours / 1e6:,.0f} M, C backend {(c[name] - c[f"{name}_empty"]) / 1e6:,.0f} M', end='')
            for level in ('-O0', '-O2'):
                cost = clang(f'{folder}/c/{name}', level) - clang(f'{folder}/c/{name}_empty', level)
                print(f', clang {level} {cost / 1e6:,.0f} M ({cost / ours:.1f} times ours)', end='')
            print()
        return min(1, failed)


if __name__ == '__main__':
    sys.exit(main())
