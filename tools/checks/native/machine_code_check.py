#!/usr/bin/env python3
"""Runs what the native code generator makes, from memory, and compares with the same functions through Wasm and C.

    tools/checks/native/machine_code_check.py [--seed N] [--groups N] [--no-c] [--mistakes [NAME ...]]

src/tests/make_machine_code.tw writes the files. For each choice of registers that may be given away:

- `NAME.image` and `NAME.calls`: tools/checks/native/machine_code/program.c puts the first into memory and makes the calls, with the runtime and the collector of every
  program. The choices with few registers are there so that much goes to the stack.
- `expected.txt` has what a slow evaluator of SSA gives for the same calls: the programs of src/tests/helpers/numbers.tw, records.tw,
  collections.tw and many_arguments.tw, and random functions.
- `program.tw` makes the calls of the programs. Wasm and C have to give the same, with the same reasons for traps.

Our code runs once as usual, and again with a collection at each allocation, or at some, after which objects move. The collector then checks each
object and writes over all memory that is free. So a reference that it cannot see leads to an object that is gone.

The random functions are compared with Wasm by src/tests/suites/machine_code_suite.tw.

`--mistakes` changes words of the code, which has to be noticed. Only on macOS with arm64 so far.
"""
import argparse
import filecmp
import itertools
import os
import re
import signal
import struct
import subprocess
import sys
import tempfile

from check import C_RUNTIME, HERE, NOT_RUN, ON_NODE, ROOT, no_machine_code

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
from mistakes import Compilers, says_no_to_others  # noqa: E402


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


def answers(folder):
    """What the calls have to give. `?` is for those that need a function that only C has: there Wasm is right."""
    expected = lines(f'{folder}/expected.txt')
    if '?' in expected:
        out, _ = output([ON_NODE, 'run', f'{folder}/program.tw', 'all'])
        plain = [i for i, e in enumerate(expected[:program_calls(folder)]) if not e.startswith('trap ')]
        for i, answer in zip(plain, out.splitlines(), strict=True):
            if expected[i] == '?':
                expected[i] = answer
    return expected


def mistakes(run, folder, expected, elsewhere):
    """A word that does something else, in functions that the calls reach. Each has to be noticed. Writes into the folder `elsewhere`."""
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
            with open(f'{elsewhere}/wrong.image', 'wb') as f:
                f.write(image[:where.start] + struct.pack(f'<{len(wrong)}I', *wrong)[:where.stop - where.start])
            # A loop that does not end is stopped by its processor time, which does not count as noticed. Nor does an error of the loader itself.
            p = subprocess.run(['/bin/sh', '-c', 'ulimit -t 5; exec "$0" "$@"', run, f'{elsewhere}/wrong.image', f'{folder}/all.calls', 'all'],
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
        (ENCODE, '.Save(from, slot) => w.add(«[store(from, frame.place(slot))]»),', 'if from.class == .General { [0xAA2003E0 | from.number << 16 | from.number, store(from, frame.place(slot)), 0xAA2003E0 | from.number << 16 | from.number] } else { [store(from, frame.place(slot))] }'),
        (ENCODE, '.Load(slot, to) => w.add(«[load(frame.place(slot), to)]»),', 'if to.class == .General { [load(frame.place(slot), to), 0xAA2003E0 | to.number << 16 | to.number] } else { [load(frame.place(slot), to)] }'),
        (ENCODE, '.Save(_, _) => 1,', '.Save(r, _) => if mistake_is() and r.class == .General { 3 } else { 1 },'),
        (ENCODE, '.Load(_, _) => 1,', '.Load(_, r) => if mistake_is() and r.class == .General { 2 } else { 1 },'),
    ]),
    ('no type has references', 'all', [(OBJECTS, 'if «!objects.is_followed(f.def.ty)» {', 'f.offset > 0')]),
    ('the elements of arrays are not followed', 'all', [(OBJECTS, '.Some(element) => «[element]»,', '[]')]),
    ('the last reference of each type is missing', 'all', [(OBJECTS, '      references,\n    }', '      references: if mistake_is() { references.take(references.len() - 1) } else { references },\n    }')]),
    # Not those with a reference at the end: there the loader sees it already.
    ('types are smaller than their objects', 'all', [(OBJECTS, '      size: «shape.size»,', 'if references.len() == 0 and shape.element.is_none() and shape.size > 8 { shape.size - 8 } else { shape.size }')]),
    ('the collector does not know the globals', 'all', [(f'{NATIVE}/image.tw', '«p.objects.is_followed(g.ty)»', 'g.name.len() < 0')]),
]


# What only a run shows, since the suites know no more than which registers have what: name, and the changes as above.
WRONG = [
    ('a parameter is taken from the place of another', [(SELECT, '.LoadParameter(of(v), «bytes»)', 'bytes ^ 8')]),
    ('a function that goes on with another does not say how many arguments it got', [(SELECT, '.TailCall(target(callee), real_ones(to), on_stack, «ctx.on_stack()»)', 'on_stack')]),
    ('a function leaves its arguments on the stack', [(SELECT, '.Return(to, «ctx.on_stack()»)', '0')]),
    ('a call does not say how many arguments are on the stack', [(SELECT, '.write([.Call(target(callee), real_ones(from), to, «on_stack»)])', '0')]),
    # Where there are zeros in the upper half
    ('arguments and results count as cut', [(UPPER_HALF, '.Fixed(_) => zeros[to] = false,', '.Fixed(_) => if !mistake_is() { zeros[to] = false },')]),
    ('instructions of 64 bits leave zeros', [(UPPER_HALF, '.X => «false»,', 'true')]),
    ('whatever is read has zeros above it', [(UPPER_HALF, '.Double => «false»,', 'true')]),
    ('a shift by 31 leaves only the lower half', [(UPPER_HALF, '«n >= 32»', 'n >= 31')]),
    ('a constant has nothing in the upper half', [(UPPER_HALF, '.Movk(size, _, _, shift) => «by_size(size) or shift < 32»,', 'true')]),
    ('bits of a float have zeros above them', [(UPPER_HALF, '.FmovToGeneral => «false»,', 'true')]),
    ('a float that becomes a number leaves zeros', [(UPPER_HALF, '.Fcvtzs => «false»,', 'true')]),
    ('a number with its sign has zeros above it', [(UPPER_HALF, '.Sxtw => «false»,', 'true')]),
    ('only the first way into a block counts', [(UPPER_HALF, 'copies = .append((from, s.blocks[to.id].params[i]))', 'if !mistake_is() or to.id > 1000000 { copies = .append((from, s.blocks[to.id].params[i])) }')]),
    ('what is unknown stays with the first copy', [(UPPER_HALF, '        changed = true\n', '        if !mistake_is() { changed = true }\n')]),
    ('a number for bits leaves zeros if it is not below 0', [(UPPER_HALF, '.AndNumber => «by_size(size) or 0 <= n and n < 1 << 32»', 'by_size(size) or 0 <= n')]),
    ('a number for bits below 0 leaves zeros', [(UPPER_HALF, '.AndNumber => «by_size(size) or 0 <= n and n < 1 << 32»', 'by_size(size) or n < 1 << 32')]),
    ('ones that are put in leave zeros', [(UPPER_HALF, '.OrrNumber => «by_size(size)»,', 'true')]),
    # Memory at something with a name
    ('the address of a variable is taken for its value', [(SELECT, '[«.LoadNamed(access, d, sym)»]', '.Address(d, sym)')]),
    ('a write goes to another variable', [(ENCODE, 'w.named(sym, access, memory(access, false, «0») | no(a))', '8')]),
    # Jumps
    ('a number is 0 when it is not', [(SELECT, 'return .Some((v, «false»))', 'true')]),
    ('a jump looks at the upper half', [(SELECT, '.JumpIfZero(«size», of(a), no)', '.X')]),
    ('a jump by one bit goes the other way', [(SELECT, '.JumpIfBit(of(x), bit, «is_zero», no)', '!is_zero')]),
    ('a jump by one of two bits', [(MASKS, 'if «(n & ones(bits))» == 1 << bit {', 'n & ones(bits) & ~0x80000000')]),
    ('a choice looks at the whole register', [(SELECT, '[.JumpTo(«size», of(v), blocks)]', '.X')]),
    ('a choice looks at half of a number', [(SELECT, '[.JumpTo(«size», of(v), blocks)]', '.W')]),
    # Shifts and cuts inside other instructions
    ('a half is cut where the instruction cannot do it', [(SELECT, '«op == .WithZeros and can_be_half»', 'op == .WithZeros')]),
    ('a number with its sign is cut', [(SELECT, '«op == .WithZeros and can_be_half»', '(op == .WithZeros or op == .WithSign) and can_be_half')]),
    ('a half is shifted by 5 in an addition', [(SELECT, '«can_be_half and n <= 4»', 'can_be_half and n <= 5')]),
    ('a shift by more than all is not known', [(SELECT, '& «last_bit(size_of(ctx.f.kind_of(v)))»', '127')]),
    ('the other operand of a subtraction is shifted', [(SELECT, '  if «op == .Sub» {\n    return .None\n  }\n', 'false')]),
    ('the sign is not kept', [(SELECT, '.ShiftRight => .Some((a, «.RightWithSign(n)»))', '.Right(n)')]),
    # Results that do not fit
    ('a sum stops if it does not fit without a sign', [(SELECT, '(c, code, «.Vs»)', '.Hs')]),
    ('a product that does not fit goes on', [(SELECT, '      «.Ne»,\n    )', '.Vs')]),
    ('a product below 0 stops', [(SELECT, 'upper, lower, «.RightWithSign(63)»', '.Right(63)')]),
    ('0 minus a number is the number', [(SELECT, '.Three(«.Sub», size, d, .Fixed(zero), of(b))', '.Add')]),
    ('a function that never returns gets no arguments', [(SELECT, '  .Some(«c.write([.CallForGood(sym, real_ones(to))]).hand_over(args, to)»)', 'c.need(args).write([.CallForGood(sym, real_ones(to))])')]),
]


MAKE, MAKE_TYPES = 'tests/make_machine_code.tw', 'tests/make_runtime_types.tw'


def generate(command, folder, seed, groups):
    output([*command, folder, str(seed), str(groups)])


# What the compiler could believe about the runtime that is not so: name, the change as above, and what clang says, before anything runs.
REFUSED = [
    ('the end of the room is somewhere else', [(OBJECTS, '.EndOfRoom => «-15»,', '-23')], 'tw_state, room.limit)'),
    ('a global of the task is somewhere else', [(OBJECTS, '.WasReplace => «-111»,', '-103')], 'tw_state, was_replace)'),
    ('fields have no gaps', [(OBJECTS, 'offset := «round_up(at, bytes_of(width))»', 'at')], 'believes something else of offsetof(struct '),
    ('the headers have other ids', [(OBJECTS, 'id := «first_type_of_program + ts.ids.first_id(name)»', '1 + first_type_of_program + ts.ids.first_id(name)')], 'believes something else of ID_rt_types__String'),
    ('a host function gives another number', [(HOST, '("exists", [.Anyref], «[.I32]»),', '[.I64]')], 'calls host_twinkle_runtime_exists in another way'),
    ('a host function takes one argument less', [(HOST, '("pow", «[.F64, .F64]», [.F64]),', '[.F64]')], 'calls host_Math_pow in another way'),
    ('a host function is not there', [(HOST, '(«"cbrt"», [.F64], [.F64]),', '"cube_root"')], 'host_Math_cube_root'),
    ('two results come like one', [(AGREED, '(«"TW_RESULTS"», "tw_results_di")', '""')], 'calls host_twinkle_runtime_parse_float in another way'),
    ('an array is filled with a smaller number', [(AGREED, 'function(array_filled, «[.Int64, .Int64, .Int64, .Int32]»', '[.Int64, .Int64, .Int32, .Int32]')], 'calls new_array_filled in another way'),
]


def different_files(one, other):
    """The names of the files in two folders that do not have the same bytes. The names of both folders have to be the same."""
    names = sorted(os.listdir(one))
    if names != sorted(os.listdir(other)):
        sys.exit(f'these are not the same files: {names} and {sorted(os.listdir(other))}')
    return [name for name in names if not filecmp.cmp(f'{one}/{name}', f'{other}/{name}', shallow=False)]


def refused(compilers, mistakes, loader_files):
    missed = 0
    for command in compilers.without(MAKE_TYPES):
        with tempfile.TemporaryDirectory() as folder:
            said = runtime_types(command, folder)
            right = not said and all(filecmp.cmp(f'{folder}/{name}', f'{loader_files}/{name}', shallow=False) for name in os.listdir(folder))
        print(f'{"ok    " if right else "MISSED"} without a mistake the runtime is as the compiler believes{": " + said[:500] if said else ""}')
        missed += not right
    for name, number, message in mistakes:
        with tempfile.TemporaryDirectory() as folder:
            said = runtime_types(compilers.command(MAKE_TYPES, number), folder)
        noticed = message in said
        print(f'{"ok    " if noticed else "MISSED"} {name}{"" if noticed else ": " + said[:500]}')
        missed += not noticed
    return missed


def wrong_results(compilers, run, mistakes):
    missed = 0
    for name, number in mistakes:
        with tempfile.TemporaryDirectory() as folder:
            generate(compilers.command(MAKE, number), folder, 1, 1)
            # The evaluator knows nothing of the instructions of the processor, so it is still right. Each call is in a task, so those that stop count too.
            right = lines(f'{folder}/expected.txt')
            p = subprocess.run(['/bin/sh', '-c', 'ulimit -t 20; exec "$0" "$@"', run, f'{folder}/all.image', f'{folder}/all.calls', 'tasks'],
                               capture_output=True, text=True, errors='replace')
        noticed = p.returncode not in (-signal.SIGXCPU, -signal.SIGKILL) and any(
            e not in ('?', got) for e, got in itertools.zip_longest(right, p.stdout.splitlines()))
        print(f'{"ok    " if noticed else "MISSED"} {name}')
        missed += not noticed
    return missed


def hidden_from_the_collector(compilers, run, right, mistakes):
    missed = 0
    for name, number, registers in mistakes:
        with tempfile.TemporaryDirectory() as folder:
            generate(compilers.command(MAKE, number), folder, 1, 1)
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


def mistakes_that_nobody_notices(folder, made, loader, expected, args):
    def chosen(names):
        return [(i, name) for i, name in enumerate(names, 1) if not args.mistakes or any(part in name for part in args.mistakes)]

    beliefs = chosen(name for name, *_ in REFUSED)
    others = chosen(name for name, *_ in [*WRONG, *HIDDEN])
    if not beliefs and not others:
        sys.exit('no mistake has such a name')
    missed = 0 if args.mistakes else mistakes(loader, made, expected, folder)
    if beliefs:
        compilers = Compilers(f'{folder}/types', [changes for _, changes, _ in REFUSED])
        missed += refused(compilers, [(name, i, REFUSED[i - 1][2]) for i, name in beliefs], f'{folder}/loader_c')
    if others:
        compilers = Compilers(f'{folder}/code', [*(changes for _, changes in WRONG), *(changes for *_, changes in HIDDEN)])
        # The copies have to be right without a mistake. What they make is what the real compiler does, whose code passes all tests.
        for command, wanted, what in [*((command, True, 'without a mistake the code is that of the real compiler') for command in compilers.without(MAKE)),
                                      (compilers.command(MAKE, 1), False, 'a mistake that is always on would be seen by that')]:
            with tempfile.TemporaryDirectory() as copy:
                generate(command, copy, args.seed, args.groups)
                different = different_files(made, copy)
            right = (not different) == wanted
            print(f'{"ok    " if right else "MISSED"} {what}{"" if right else f": {different} differ"}')
            missed += not right
        right = says_no_to_others(compilers, MAKE)
        print(f'{"ok    " if right else "MISSED"} a number without a mistake is an error')
        missed += not right
        missed += wrong_results(compilers, loader, [(name, i) for i, name in others if i <= len(WRONG)])
        right = [e for e in expected[:program_calls(made)] if not e.startswith('trap ')]
        missed += hidden_from_the_collector(compilers, loader, right, [(name, i, HIDDEN[i - len(WRONG) - 1][1]) for i, name in others if i > len(WRONG)])
    return missed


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
        made = f'{folder}/made'
        os.mkdir(made)
        generate([args.twk, 'run', f'{ROOT}/src/{MAKE}'], made, args.seed, args.groups)
        loader = build_loader(args.twk, folder)
        output([sys.executable, f'{HERE}/machine_code/assemble.py'])
        expected = answers(made)
        if args.mistakes is not None:
            return 1 if mistakes_that_nobody_notices(folder, made, loader, expected, args) else 0
        failed = 0
        traps = [i for i, e in enumerate(expected) if e.startswith('trap ')]
        for name in REGISTERS:
            command = [loader, f'{made}/{name}.image', f'{made}/{name}.calls']
            for how, env in COLLECTIONS.items():
                failed += in_tasks(f'registers: {name}, {how}', command, expected, env)
            if name == 'all':
                failed += backend('without tasks', command, expected, traps)
        programs = expected[:program_calls(made)]
        traps = [i for i in traps if i < len(programs)]
        failed += backend('Wasm', [ON_NODE, 'run', f'{made}/program.tw'], programs, traps)
        if not args.no_c:
            output([f'{C_RUNTIME}/build.sh', f'{made}/program.tw', '-o', f'{folder}/program'])
            failed += backend('C', [f'{folder}/program'], programs, traps)
        print(f'{len(expected)} calls with {len(REGISTERS)} choices of registers and {len(COLLECTIONS)} ways to collect, {failed} failed')
        return min(1, failed)


if __name__ == '__main__':
    sys.exit(main())
