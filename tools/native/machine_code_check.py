#!/usr/bin/env python3
"""Runs what the native code generator makes, from memory, and compares with the same functions through Wasm and C.

    tools/native/machine_code_check.py [--seed N] [--groups N] [--no-c] [--mistakes [NAME ...]]

boot/tests/make_machine_code.tw writes the files. For each choice of registers that may be given away:

- `NAME.image` and `NAME.calls`: tools/native/machine_code/program.c puts the first into memory and makes the calls, with the runtime and the collector of every
  program. The choices with few registers are there so that much goes to the stack.
- `expected.txt` has what a slow evaluator of SSA gives for the same calls: the programs of boot/tests/helpers/numbers.tw, records.tw,
  collections.tw and many_arguments.tw, and random functions.
- `program.tw` makes the calls of the programs. Wasm and C have to give the same, with the same reasons for traps.

Our code runs once as usual, and again with a collection at each allocation, or at some, after which objects move. The collector then checks each
object and writes over all memory that is free. So a reference that it cannot see leads to an object that is gone.

The random functions are compared with Wasm by boot/tests/suites/machine_code_suite.tw.

`--mistakes` changes words of the code, which has to be noticed. Only on macOS with arm64 so far.
"""
import argparse
import itertools
import os
import re
import shutil
import signal
import struct
import subprocess
import sys
import tempfile

from check import HERE, NOT_RUN, ROOT, no_machine_code

LIMIT = 100
REGISTERS = ['all', 'few', 'lost_in_calls', 'kept_in_calls']
COLLECTIONS = {
    'as usual': {},
    'a collection at each allocation': {'TW_GC_EVERY': '1', 'TW_GC_CHECK': '1'},
    'at each allocation, and objects move': {'TW_GC_EVERY': '1', 'TW_GC_CHECK': '1', 'TW_GC_MOVE': '1'},
    'at each third one, and objects move': {'TW_GC_EVERY': '3', 'TW_GC_CHECK': '1', 'TW_GC_MOVE': '1'},
}

sys.path.insert(0, f'{HERE}/machine_code')
from loader import build_loader, code_in, runtime_types  # noqa: E402


def output(command, codes=(0,), env=None):
    p = subprocess.run(command, capture_output=True, text=True, timeout=LIMIT, env={**os.environ, **(env or {})})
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


def in_tasks(what, command, expected, env):
    """All calls in one program, each in a task of its own, which goes on when one of them traps."""
    out, said = output([*command, 'tasks'], env={'TW_GC_STATS': '1', **env} if env else None)
    failed = differences(what, out.splitlines(), expected, [])
    if env and not re.search(r'^collections: [1-9]', said, re.M):
        print(f'FAILED {what}: there was no collection')
        failed += 1
    if env and 'TW_GC_MOVE' in env and not re.search(r'objects moved: [1-9]', said):
        print(f'FAILED {what}: no object has moved')
        failed += 1
    return failed


def answers(twk, folder):
    """What the calls have to give. `?` is for those that need a function that only C has: there Wasm is right."""
    expected = lines(f'{folder}/expected.txt')
    if '?' in expected:
        out, _ = output([twk, 'run', f'{folder}/program.tw', 'all'])
        plain = [i for i, e in enumerate(expected[:program_calls(folder)]) if not e.startswith('trap ')]
        for i, answer in zip(plain, out.splitlines(), strict=True):
            if expected[i] == '?':
                expected[i] = answer
    return expected


def mistakes(run, folder, expected):
    """A word that does something else, in functions that the calls reach. Each has to be noticed."""
    with open(f'{folder}/all.image', 'rb') as f:
        image = f.read()
    where = code_in(image)
    code = image[where]
    # Constants come last, and can end anywhere.
    code += bytes(-len(code) % 4)
    words = list(struct.unpack(f'<{len(code) // 4}I', code))
    changes = {
        'an addition becomes a subtraction': lambda w: w ^ 0x40000000 if w & 0x7f200000 == 0x0b000000 else None,
        'a register is saved somewhere else': lambda w: w ^ 1 << 10 if w & 0xffc003e0 == 0xf90003e0 else None,
        'two results of a comparison are exchanged': lambda w: w ^ 1 if w & 0xff000010 == 0x54000000 else None,
        'a register that the caller needs is not loaded':
            lambda w: 0xd503201f if w & 0xffc003e0 == 0xf94003e0 and w & 31 >= 19 else None,
    }
    # In the programs, where nearly all code is run. The random functions come behind them.
    starts = [int(line.split()[1]) // 4 for line in lines(f'{folder}/all.calls')]
    end = max(starts[:program_calls(folder)])
    right = [e for e in expected if not e.startswith('trap ')]
    missed = 0
    for name, change in changes.items():
        at = [i for i, w in enumerate(words[:end]) if change(w) is not None]
        at = at[::len(at) // 10 + 1]
        noticed = 0
        for i in at:
            wrong = words.copy()
            wrong[i] = change(words[i])
            with open(f'{folder}/wrong.image', 'wb') as f:
                f.write(image[:where.start] + struct.pack(f'<{len(wrong)}I', *wrong)[:where.stop - where.start])
            # A loop that does not end is stopped by its processor time, which does not count as noticed. Nor does an error of the loader itself.
            p = subprocess.run(['/bin/sh', '-c', 'ulimit -t 5; exec "$0" "$@"', run, f'{folder}/wrong.image', f'{folder}/all.calls', 'all'],
                               capture_output=True, text=True, env={**os.environ, 'TW_HEAP_MB': '200'})
            noticed += p.returncode in (0, 1) and p.stdout.splitlines() != right
        # Some change nothing: 0 can be added or subtracted. And some end the program with a signal.
        enough = 2 * noticed > len(at)
        print(f'{"ok    " if enough else "MISSED"} {name}: {noticed} of {len(at)} noticed')
        missed += not enough
    return missed


NATIVE = 'compiler/codegen/native'
ENCODE, SELECT, OBJECTS = f'{NATIVE}/arm64/encode.tw', f'{NATIVE}/arm64/select.tw', f'{NATIVE}/objects.tw'
HOST, AGREED = 'compiler/codegen/c/host.tw', f'{NATIVE}/agreed.tw'
UPPER_HALF, MASKS = f'{NATIVE}/arm64/upper_half.tw', f'{NATIVE}/arm64/masks.tw'
# What the code generator could do wrong for the collector: name, the choice of registers that shows it, and the changes: a file, the text to change,
# and what it becomes. Without a collection the programs have to give the right results even so, which shows that only the collections notice it.
HIDDEN = [
    # `mvn` turns all bits around, before the register is saved and again behind it.
    ('references are on the stack with other bits', 'few', [
        (ENCODE, '.Save(from, slot) => w.add([store(from, frame.place(slot))]),',
         '.Save(from, slot) => w.add(if from.class == .General { [0xAA2003E0 | from.number << 16 | from.number, store(from, frame.place(slot)), '
         '0xAA2003E0 | from.number << 16 | from.number] } else { [store(from, frame.place(slot))] }),'),
        (ENCODE, '.Load(slot, to) => w.add([load(frame.place(slot), to)]),',
         '.Load(slot, to) => w.add(if to.class == .General { [load(frame.place(slot), to), 0xAA2003E0 | to.number << 16 | to.number] } else { [load(frame.place(slot), to)] }),'),
        (ENCODE, '.Save(_, _) => 1,', '.Save(r, _) => if r.class == .General { 3 } else { 1 },'),
        (ENCODE, '.Load(_, _) => 1,', '.Load(_, r) => if r.class == .General { 2 } else { 1 },'),
    ]),
    ('no type has references', 'all', [(OBJECTS, 'if !objects.is_followed(f.def.ty) {', 'if f.offset > 0 {')]),
    ('the elements of arrays are not followed', 'all', [(OBJECTS, '.Some(element) => [element],', '.Some(_) => [],')]),
    ('the last reference of each type is missing', 'all', [
        (OBJECTS, '      references,\n    }', '      references: references.take(references.len() - 1),\n    }')]),
    # Not those with a reference at the end: there the loader sees it already.
    ('types are smaller than their objects', 'all', [
        (OBJECTS, '      size: shape.size,', '      size: if references.len() == 0 and shape.element.is_none() and shape.size > 8 { shape.size - 8 } else { shape.size },')]),
    ('the collector does not know the globals', 'all', [
        (f'{NATIVE}/image.tw', 'p.objects.is_followed(g.ty)', 'g.name.len() < 0')]),
]


# What only a run shows, since the suites know no more than which registers have what: name, and the changes as above.
WRONG = [
    ('a parameter is taken from the place of another', [(SELECT, '.LoadParameter(of(v), bytes)', '.LoadParameter(of(v), bytes ^ 8)')]),
    ('a function that goes on with another does not say how many arguments it got', [
        (SELECT, '.TailCall(target(callee), real_ones(to), on_stack, ctx.on_stack())', '.TailCall(target(callee), real_ones(to), on_stack, on_stack)')]),
    ('a function leaves its arguments on the stack', [(SELECT, '.Return(to, ctx.on_stack())', '.Return(to, 0)')]),
    ('a call does not say how many arguments are on the stack', [
        (SELECT, '.write([.Call(target(callee), real_ones(from), to, on_stack)])', '.write([.Call(target(callee), real_ones(from), to, 0)])')]),
    # Where there are zeros in the upper half
    ('arguments and results count as cut', [(UPPER_HALF, '.Fixed(_) => zeros[to] = false,', '.Fixed(_) => {},')]),
    ('instructions of 64 bits leave zeros', [(UPPER_HALF, '.X => false,', '.X => true,')]),
    ('whatever is read has zeros above it', [(UPPER_HALF, '.Double => false,', '.Double => true,')]),
    ('a shift by 31 leaves only the lower half', [(UPPER_HALF, 'n >= 32', 'n >= 31')]),
    ('a constant has nothing in the upper half', [(UPPER_HALF, '.Movk(size, _, _, shift) => by_size(size) or shift < 32,', '.Movk(_, _, _, _) => true,')]),
    ('bits of a float have zeros above them', [(UPPER_HALF, '.FmovToGeneral => false,', '.FmovToGeneral => true,')]),
    ('a float that becomes a number leaves zeros', [(UPPER_HALF, '.Fcvtzs => false,', '.Fcvtzs => true,')]),
    ('a number with its sign has zeros above it', [(UPPER_HALF, '.Sxtw => false,', '.Sxtw => true,')]),
    ('only the first way into a block counts', [(UPPER_HALF, 'copies = .append((from, s.blocks[to.id].params[i]))', 'if to.id > 1000000 { copies = .append((from, s.blocks[to.id].params[i])) }')]),
    ('what is unknown stays with the first copy', [(UPPER_HALF, '        changed = true\n', '')]),
    ('a number for bits leaves zeros if it is not below 0', [(UPPER_HALF, 'by_size(size) or 0 <= n and n < 1 << 32', 'by_size(size) or 0 <= n')]),
    ('a number for bits below 0 leaves zeros', [(UPPER_HALF, 'by_size(size) or 0 <= n and n < 1 << 32', 'by_size(size) or n < 1 << 32')]),
    ('ones that are put in leave zeros', [(UPPER_HALF, '.OrrNumber => by_size(size),', '.OrrNumber => true,')]),
    # Memory at something with a name
    ('the address of a variable is taken for its value', [(SELECT, '.LoadNamed(access, d, sym)', '.Address(d, sym)')]),
    ('a write goes to another variable', [(ENCODE, 'w.named(sym, access, memory(access, false, 0) | no(a))', 'w.named(sym, access, memory(access, false, 8) | no(a))')]),
    # Jumps
    ('a number is 0 when it is not', [(SELECT, 'return .Some((v, false))', 'return .Some((v, true))')]),
    ('a jump looks at the upper half', [(SELECT, '.JumpIfZero(size, of(a), no)', '.JumpIfZero(.X, of(a), no)')]),
    ('a jump by one bit goes the other way', [(SELECT, '.JumpIfBit(of(x), bit, is_zero, no)', '.JumpIfBit(of(x), bit, !is_zero, no)')]),
    ('a jump by one of two bits', [(MASKS, 'if (n & ones(bits)) == 1 << bit {', 'if (n & ones(bits) & ~0x80000000) == 1 << bit {')]),
    ('a choice looks at the whole register', [(SELECT, '[.JumpTo(size, of(v), blocks)]', '[.JumpTo(.X, of(v), blocks)]')]),
    ('a choice looks at half of a number', [(SELECT, '[.JumpTo(size, of(v), blocks)]', '[.JumpTo(.W, of(v), blocks)]')]),
    # Shifts and cuts inside other instructions
    ('a half is cut where the instruction cannot do it', [(SELECT, 'op == .WithZeros and can_be_half', 'op == .WithZeros')]),
    ('a number with its sign is cut', [(SELECT, 'op == .WithZeros and can_be_half', '(op == .WithZeros or op == .WithSign) and can_be_half')]),
    ('a half is shifted by 5 in an addition', [(SELECT, 'can_be_half and n <= 4', 'can_be_half and n <= 5')]),
    ('a shift by more than all is not known', [(SELECT, '& last_bit(size_of(ctx.f.kind_of(v)))', '& 127')]),
    ('the other operand of a subtraction is shifted', [(SELECT, '  if op == .Sub {\n    return .None\n  }\n', '')]),
    ('the sign is not kept', [(SELECT, '.ShiftRight => .Some((a, .RightWithSign(n)))', '.ShiftRight => .Some((a, .Right(n)))')]),
    # Results that do not fit
    ('a sum stops if it does not fit without a sign', [(SELECT, '(c, code, .Vs)', '(c, code, .Hs)')]),
    ('a product that does not fit goes on', [(SELECT, '      .Ne,\n    )', '      .Vs,\n    )')]),
    ('a product below 0 stops', [(SELECT, 'upper, lower, .RightWithSign(63)', 'upper, lower, .Right(63)')]),
    ('0 minus a number is the number', [(SELECT, '.Three(.Sub, size, d, .Fixed(zero), of(b))', '.Three(.Add, size, d, .Fixed(zero), of(b))')]),
    ('a function that never returns gets no arguments', [(SELECT, '.Some(c.write([.CallForGood(sym, real_ones(to))]).hand_over(args, to))', '.Some(c.need(args).write([.CallForGood(sym, real_ones(to))]))')]),
]


def generate(twk, boot, folder, seed, groups):
    output([twk, 'run', f'{boot}/tests/make_machine_code.tw', folder, str(seed), str(groups)])


# What the compiler could believe about the runtime that is not so: name, the change as above, and what clang says, before anything runs.
REFUSED = [
    ('the end of the room is somewhere else', (OBJECTS, '.EndOfRoom => -15,', '.EndOfRoom => -23,'), 'tw_state, room.limit)'),
    ('a global of the task is somewhere else', (OBJECTS, '.WasReplace => -111,', '.WasReplace => -103,'), 'tw_state, was_replace)'),
    ('fields have no gaps', (OBJECTS, 'offset := round_up(at, bytes_of(width))', 'offset := at'), 'believes something else of offsetof(struct '),
    ('the headers have other ids', (OBJECTS, 'id := first_type_of_program + ts', 'id := 1 + first_type_of_program + ts'), 'believes something else of ID_rt_types__String'),
    ('a host function gives another number', (HOST, '("exists", [.Anyref], [.I32]),', '("exists", [.Anyref], [.I64]),'), 'calls host_twinkle_runtime_exists in another way'),
    ('a host function takes one argument less', (HOST, '("pow", [.F64, .F64], [.F64]),', '("pow", [.F64], [.F64]),'), 'calls host_Math_pow in another way'),
    ('a host function is not there', (HOST, '("cbrt", [.F64], [.F64]),', '("cube_root", [.F64], [.F64]),'), 'host_Math_cube_root'),
    ('two results come like one', (AGREED, '("TW_RESULTS", "tw_results_di")', '("", "tw_results_di")'), 'calls host_twinkle_runtime_parse_float in another way'),
    ('an array is filled with a smaller number', (AGREED, 'function(array_filled, [.Int64, .Int64, .Int64, .Int32]', 'function(array_filled, [.Int64, .Int64, .Int32, .Int32]'),
     'calls new_array_filled in another way'),
]


def changed_compiler(folder, changes):
    shutil.copy(f'{ROOT}/twinkle.toml', folder)
    shutil.copytree(f'{ROOT}/boot', f'{folder}/boot')
    for file, old, new in changes:
        with open(f'{folder}/boot/{file}', encoding='utf-8') as f:
            text = f.read()
        if text.count(old) != 1:
            sys.exit(f'{text.count(old)} times in {file}, not once: {old}')
        with open(f'{folder}/boot/{file}', 'w', encoding='utf-8') as f:
            f.write(text.replace(old, new))


def refused(twk, mistakes):
    missed = 0
    for name, change, message in mistakes:
        with tempfile.TemporaryDirectory() as folder:
            changed_compiler(folder, [change])
            said = runtime_types(twk, folder, f'{folder}/boot')
        noticed = message in said
        print(f'{"ok    " if noticed else "MISSED"} {name}{"" if noticed else ": " + said[:500]}')
        missed += not noticed
    return missed


def wrong_results(twk, run, mistakes):
    missed = 0
    for name, changes in mistakes:
        with tempfile.TemporaryDirectory() as folder:
            changed_compiler(folder, changes)
            generate(twk, f'{folder}/boot', folder, 1, 1)
            # The evaluator knows nothing of the instructions of the processor, so it is still right. Each call is in a task, so those that stop count too.
            right = lines(f'{folder}/expected.txt')
            p = subprocess.run(['/bin/sh', '-c', 'ulimit -t 20; exec "$0" "$@"', run, f'{folder}/all.image', f'{folder}/all.calls', 'tasks'],
                               capture_output=True, text=True, errors='replace')
        noticed = p.returncode not in (-signal.SIGXCPU, -signal.SIGKILL) and any(
            e not in ('?', got) for e, got in itertools.zip_longest(right, p.stdout.splitlines()))
        print(f'{"ok    " if noticed else "MISSED"} {name}')
        missed += not noticed
    return missed


def hidden_from_the_collector(twk, run, right, mistakes):
    missed = 0
    for name, registers, changes in mistakes:
        with tempfile.TemporaryDirectory() as folder:
            changed_compiler(folder, changes)
            generate(twk, f'{folder}/boot', folder, 1, 1)
            command = ['/bin/sh', '-c', 'ulimit -t 20; exec "$0" "$@"', run, f'{folder}/{registers}.image', f'{folder}/{registers}.calls', 'all']
            answers = {how: subprocess.run(command, capture_output=True, text=True, errors='replace', env={**os.environ, **env}) for how, env in COLLECTIONS.items()}
        usual = answers.pop('as usual')
        if usual.returncode or usual.stdout.splitlines()[:len(right)] != right:
            print(f'MISSED {name}: the programs are wrong without a collection too, which says nothing about collections')
            missed += 1
            continue
        # Running out of processor time is not noticing.
        noticed = [how for how, p in answers.items() if p.returncode not in (-signal.SIGXCPU, -signal.SIGKILL) and p.stdout != usual.stdout]
        print(f'{"ok    " if noticed else "MISSED"} {name}: {", ".join(noticed) or "nothing"}')
        missed += not noticed
    return missed


def program_calls(folder):
    """How many of the calls are of the programs. Those of random functions come later."""
    return sum('println(' in line and 'which ==' in line for line in lines(f'{folder}/program.tw'))


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--twk', default=os.environ.get('TWK', f'{ROOT}/target/twk'))
    p.add_argument('--seed', type=int, default=1)
    p.add_argument('--groups', type=int, default=30, help='random functions, in groups of three')
    p.add_argument('--no-c', action='store_true', help='compare with Wasm only')
    p.add_argument('--mistakes', nargs='*', metavar='NAME', help='all, or those with one of these in the name')
    args = p.parse_args()
    if no_machine_code():
        return NOT_RUN

    with tempfile.TemporaryDirectory() as folder:
        generate(args.twk, f'{ROOT}/boot', folder, args.seed, args.groups)
        loader = build_loader(args.twk, folder)
        output([sys.executable, f'{HERE}/machine_code/assemble.py'])
        expected = answers(args.twk, folder)
        if args.mistakes is not None:
            right = [e for e in expected[:program_calls(folder)] if not e.startswith('trap ')]
            missed = 0 if args.mistakes else mistakes(loader, folder, expected)
            chosen = [[m for m in kind if not args.mistakes or any(name in m[0] for name in args.mistakes)] for kind in (REFUSED, WRONG, HIDDEN)]
            if not any(chosen):
                sys.exit('no mistake has such a name')
            return min(1, missed + refused(args.twk, chosen[0]) + wrong_results(args.twk, loader, chosen[1])
                       + hidden_from_the_collector(args.twk, loader, right, chosen[2]))
        failed = 0
        traps = [i for i, e in enumerate(expected) if e.startswith('trap ')]
        for name in REGISTERS:
            command = [loader, f'{folder}/{name}.image', f'{folder}/{name}.calls']
            for how, env in COLLECTIONS.items():
                failed += in_tasks(f'registers: {name}, {how}', command, expected, env)
            if name == 'all':
                failed += backend('without tasks', command, expected, traps)
        programs = expected[:program_calls(folder)]
        traps = [i for i in traps if i < len(programs)]
        failed += backend('Wasm', [args.twk, 'run', f'{folder}/program.tw'], programs, traps)
        if not args.no_c:
            output([f'{HERE}/build.sh', f'{folder}/program.tw', '-o', f'{folder}/program'])
            failed += backend('C', [f'{folder}/program'], programs, traps)
        print(f'{len(expected)} calls with {len(REGISTERS)} choices of registers and {len(COLLECTIONS)} ways to collect, {failed} failed')
        return min(1, failed)


if __name__ == '__main__':
    sys.exit(main())
