#!/usr/bin/env python3
"""Checks that the tests notice mistakes in the native code generator.

    python3 tools/native_codegen_mistakes.py [--compiler TWK] [--jobs N] [NAME ...]

The suites run no machine code. tools/native/machine_code_check.py does, and has mistakes of its own with `--mistakes`.
"""
import sys

sys.dont_write_bytecode = True
from compiler_mistakes import main

NATIVE = 'compiler/codegen/native'
SSA, UNUSED, LIVES = f'{NATIVE}/make_ssa.tw', f'{NATIVE}/unused.tw', f'{NATIVE}/lifetimes.tw'
MOVES, REGISTERS = f'{NATIVE}/moves.tw', f'{NATIVE}/registers.tw'
INSTRUCTIONS, SELECT, ENCODE = (f'{NATIVE}/arm64/{name}.tw' for name in ('instructions', 'select', 'encode'))

SUITES = ['native_ssa', 'arm64', 'native_registers', 'machine_code']

# Name, file, the text to change, and what it becomes.
MISTAKES = [
    # SSA
    ('the second branch begins with the variables of the first', SSA, '  b.locals = locals\n', ''),
    ('only variables that are set directly in a loop go around', SSA, '_ => set_locals(inside(instr), found)', '_ => found'),
    ('a variable that is set by `local.tee` does not go around', SSA, '.LocalTee(i) => found.set(i, true)', '.LocalTee(_) => found'),
    ('operands below a block are lost', SSA, 'b.stack = outer.concat(b.stack)', 'b.stack = b.stack'),
    ('a quotient that is too large does not trap', SSA, 'b.check_division(kind, smallest, op == .DivSigned)',
     'b.check_division(kind, smallest, false)'),
    ('a division by 0 is not checked when the divisor is known', SSA, 'known != .Some(0) and ', ''),
    ('the largest float that is no integer does not trap', SSA, '.ConstFloat(limit)).compare(.Less)', '.ConstFloat(limit)).compare(.LessEqual)'),
    ('a value that is only handed over counts as unused', UNUSED, 'waiting = .append(jump.args[i])', '_ := jump.args[i]'),
    ('an outer block does not know what was set in one inside', SSA, 'b.set = .take(set_before).concat(since)', 'b.set = .take(set_before)'),
    # How long values live
    ('a loop inside does not make the one around it longer', LIVES, 'last = .max(ends[i].unwrap_or(0))', '_ := ends[i]'),
    ('values do not live through the whole loop', LIVES, 'to: blocks[last].to', 'to: range.to'),
    ('calls destroy nothing', LIVES, '.{ from: p + 1, to: p + 2 })', '.{ from: p + 1, to: p + 1 })'),
    # Moves at the same time
    ('one move after the other', MOVES, 'if readers.has(t.to.number()) {', 'if readers.len() < 0 {'),
    ('the moves of a circle do not know what stepped aside', MOVES, 'waiting[first].from = .In(aside)', '_ := aside'),
    ('both kinds of scratch are the same register', f'{NATIVE}/arm64/processor.tw', '(general(16), general(17))', '(general(16), general(16))'),
    # Registers
    ('a value is not saved when it is a parameter of a block', REGISTERS, 'd.saved(n, here.from)', '[]'),
    ('a value goes to a register that is free only for a time', REGISTERS, 'if until >= end {', 'if until > now {'),
    ('values are not moved on the way to the next block', REGISTERS, 'handed_over.concat(d.on_the_way(number, to.id))', 'handed_over'),
    ('a value that comes back a second time is not found', REGISTERS, 'stays[behind - 1].place', 'stays[(behind - 1).min(2)].place'),
    ('a place on the stack is given away too early', REGISTERS, 'if end <= lives.of[value].start() {', 'if end > 0 {'),
    ('a register that has a holder counts as free', REGISTERS, 'if other.life.end() > part.life.start() {', 'if other.life.end() < part.life.start() {'),
    ('a label inside hides the one outside for good', SSA, '.Some(i) => b.labels[label] = i,', '.Some(_) => b.labels = .remove(label),'),
    ('values are not moved behind a branch', REGISTERS, 'd.moved(d.on_the_way(from, number))', '[]'),
    # arm64
    ('a call leaves a register alone that it destroys', INSTRUCTIONS, 'destroys: destroyed_by_calls', 'destroys: destroyed_by_calls.drop(8)'),
    ('`movk` only writes', INSTRUCTIONS, '.{ reads: [], changes: [d], writes: [], destroys: [] }', 'made(d, [])'),
    ('an operand is not listed', INSTRUCTIONS, '.Msub(_, d, a, b, c) => made(d, [a, b, c])', '.Msub(_, d, a, b, _) => made(d, [a, b])'),
    ('two conditions are no opposites', INSTRUCTIONS, '.Hi => .Ls,', '.Hi => .Lo,'),
    ('two operands are exchanged', ENCODE, 'no(b) << 16 | no(c) << 10', 'no(c) << 16 | no(b) << 10'),
    ('an empty block is written', ENCODE, 'i == 0 or o.leads_to[i] == i', 'i >= 0 or o.leads_to[i] == i'),
    ('a loop that does nothing is taken for an end', ENCODE, 'leads_to[at] == on_the_way or ', ''),
    ('a saved register is not loaded', ENCODE, 'out := collect r, i in frame.saved {', 'out := collect r, i in frame.saved.drop(1) {'),
    ('a call goes one word too far', ENCODE, 'words := (there - here) / 4', 'words := (there - here) / 4 + 1'),
]

if __name__ == '__main__':
    sys.exit(main(__doc__, SUITES, MISTAKES))
