#!/usr/bin/env python3
"""Runs what the native code generator makes, from memory, and compares with the same functions through Wasm and C.

    tools/native/machine_code_check.py [--seed N] [--groups N] [--no-c] [--mistakes]

boot/tests/make_machine_code.tw writes the files. For each choice of registers that may be given away:

- `NAME.code` and `NAME.calls`, which tools/native/machine_code/run.c puts into memory and calls. The choices with few registers are there
  so that much goes to the stack.
- `expected.txt` has what a slow evaluator of SSA gives for the same calls: the programs of boot/tests/helpers/numbers.tw, and random
  functions.
- `program.tw` makes the calls of the programs. Wasm and C have to give the same, with the same reasons for traps.

The random functions are compared with Wasm by boot/tests/suites/machine_code_suite.tw.

`--mistakes` changes words of the code, which has to be noticed. Only on macOS with arm64 so far.
"""
import argparse
import os
import platform
import struct
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(f'{HERE}/../..')
LIMIT = 100
REGISTERS = ['all', 'few', 'lost_in_calls', 'kept_in_calls']


def output(command, codes=(0,)):
    p = subprocess.run(command, capture_output=True, text=True, timeout=LIMIT)
    if p.returncode not in codes:
        sys.exit(f'{" ".join(command)}: {p.returncode}\n{p.stdout[-2000:]}{p.stderr[-4000:]}')
    return p.stdout, p.stderr


def lines(path):
    with open(path, encoding='utf-8') as f:
        return f.read().splitlines()


def differences(what, got, expected, calls):
    """Says where they differ, and how often."""
    if got == expected:
        return 0
    wrong = [i for i, (a, b) in enumerate(zip(got, expected)) if a != b] or [min(len(got), len(expected))]
    i = wrong[0]
    print(f'FAILED {what}: {len(wrong)} of {len(expected)} calls. Call {i} ({calls[i] if i < len(calls) else "none"}) gives '
          f'{got[i] if i < len(got) else "nothing"}, and not {expected[i] if i < len(expected) else "that"}')
    return 1


def backend(what, command, expected, traps):
    """The calls that do not trap in one program, and each of the others in one of its own."""
    out, _ = output([*command, 'all'])
    failed = differences(what, out.splitlines(), [e for i, e in enumerate(expected) if i not in traps], [])
    for i in traps:
        out, error = output([*command, str(i)], codes=(1,))
        reason = expected[i].removeprefix('trap ')
        if out or reason not in error:
            print(f'FAILED {what}: call {i} should end with "{reason}", and says {out}{error}')
            failed += 1
    return failed


def last_trap(expected):
    """Behind the calls of the programs. Random functions do not trap, and come later."""
    return max(i for i, e in enumerate(expected) if e.startswith('trap ')) + 1


def mistakes(run, folder, expected):
    """A word that does something else, in functions that the calls reach. Each has to be noticed."""
    with open(f'{folder}/all.code', 'rb') as f:
        code = f.read()
    words = list(struct.unpack(f'<{len(code) // 4}I', code))
    changes = {
        'an addition becomes a subtraction': lambda w: w ^ 0x40000000 if w & 0x7f200000 == 0x0b000000 else None,
        'a register is saved somewhere else': lambda w: w ^ 1 << 10 if w & 0xffc003e0 == 0xf90003e0 else None,
        'two results of a comparison are exchanged': lambda w: w ^ 1 if w & 0xff000010 == 0x54000000 else None,
        'a register that the caller needs is not loaded':
            lambda w: 0xd503201f if w & 0xffc003e0 == 0xf94003e0 and w & 31 >= 19 else None,
    }
    # In the programs, where nearly all code is run.
    starts = [int(line.split()[0]) // 4 for line in lines(f'{folder}/all.calls')]
    end = max(starts[:last_trap(expected)])
    missed = 0
    for name, change in changes.items():
        at = [i for i, w in enumerate(words[:end]) if change(w) is not None]
        at = at[::len(at) // 10 + 1]
        noticed = 0
        for i in at:
            wrong = words.copy()
            wrong[i] = change(words[i])
            with open(f'{folder}/wrong.code', 'wb') as f:
                f.write(struct.pack(f'<{len(wrong)}I', *wrong))
            # A loop that does not end is stopped by its processor time, which does not count as noticed.
            p = subprocess.run(['/bin/sh', '-c', 'ulimit -t 5; exec "$0" "$@"', run, f'{folder}/wrong.code', f'{folder}/all.calls'],
                               capture_output=True, text=True)
            noticed += p.returncode == 0 and p.stdout.splitlines() != expected
        # Some change nothing: 0 can be added or subtracted.
        enough = 2 * noticed > len(at)
        print(f'{"ok    " if enough else "MISSED"} {name}: {noticed} of {len(at)} noticed')
        missed += not enough
    return missed


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--twk', default=os.environ.get('TWK', f'{ROOT}/target/twk'))
    p.add_argument('--seed', type=int, default=1)
    p.add_argument('--groups', type=int, default=30, help='random functions, in groups of three')
    p.add_argument('--no-c', action='store_true', help='compare with Wasm only')
    p.add_argument('--mistakes', action='store_true')
    args = p.parse_args()
    if (platform.system(), platform.machine()) != ('Darwin', 'arm64'):
        print('nothing to do: machine code is only made for macOS on arm64 so far')
        return 0

    with tempfile.TemporaryDirectory() as folder:
        output([args.twk, 'run', f'{ROOT}/boot/tests/make_machine_code.tw', folder, str(args.seed), str(args.groups)])
        output([os.environ.get('CC', 'clang'), '-O1', '-Wall', '-Wextra', '-Werror', f'{HERE}/machine_code/run.c', '-o', f'{folder}/run'])
        output([sys.executable, f'{HERE}/machine_code/assemble.py'])
        expected = lines(f'{folder}/expected.txt')
        if args.mistakes:
            return min(1, mistakes(f'{folder}/run', folder, expected))
        failed = 0
        for name in REGISTERS:
            got, _ = output([f'{folder}/run', f'{folder}/{name}.code', f'{folder}/{name}.calls'])
            failed += differences(f'registers: {name}', got.splitlines(), expected, lines(f'{folder}/{name}.calls'))
        traps = [i for i, e in enumerate(expected) if e.startswith('trap ')]
        programs = expected[:last_trap(expected)]
        failed += backend('Wasm', [args.twk, 'run', f'{folder}/program.tw'], programs, traps)
        if not args.no_c:
            output([f'{HERE}/build.sh', f'{folder}/program.tw', '-o', f'{folder}/program'])
            failed += backend('C', [f'{folder}/program'], programs, traps)
        print(f'{len(expected)} calls with {len(REGISTERS)} choices of registers, {failed} failed')
        return min(1, failed)


if __name__ == '__main__':
    sys.exit(main())
