#!/usr/bin/env python3
"""Checks that the tests notice mistakes in the native code generator.

    python3 tools/native_codegen_mistakes.py [--compiler TWK] [--jobs N] [NAME ...]

The suites run no machine code. tools/native/machine_code_check.py does, and has mistakes of its own with `--mistakes`.
"""
import sys

sys.dont_write_bytecode = True
from compiler_mistakes import main

NATIVE = 'compiler/codegen/native'
SSA, MAKING, UNUSED, LIVES = (f'{NATIVE}/{name}.tw' for name in ('make_ssa', 'making', 'unused', 'lifetimes'))
REFERENCES, OBJECTS = f'{NATIVE}/references.tw', f'{NATIVE}/objects.tw'
SHARED = f'{NATIVE}/shared.tw'
ARRAYS, CALLS = f'{NATIVE}/arrays.tw', f'{NATIVE}/calls.tw'
MEMORY, PROGRAM = f'{NATIVE}/memory.tw', f'{NATIVE}/program.tw'
CHOICES = f'{NATIVE}/choices.tw'
FAILURES = f'{NATIVE}/failures.tw'
COPIES = f'{NATIVE}/copies.tw'
KNOWN = f'{NATIVE}/known_branches.tw'
VALUES = f'{NATIVE}/known_values.tw'
PLACE, TRACES = f'{NATIVE}/place.tw', f'{NATIVE}/traces.tw'
MOVES, REGISTERS = f'{NATIVE}/moves.tw', f'{NATIVE}/registers.tw'
INSTRUCTIONS, SELECT, ENCODE = (f'{NATIVE}/arm64/{name}.tw' for name in ('instructions', 'select', 'encode'))

UPPER_HALF = f'{NATIVE}/arm64/upper_half.tw'
MASKS = f'{NATIVE}/arm64/masks.tw'

SUITES = ['native_ssa', 'native_known_values', 'native_shared', 'arm64', 'native_registers', 'machine_code', 'machine_code_traces']

# Name, file, the text to change, and what it becomes.
MISTAKES = [
    # SSA
    ('the second branch begins with the variables of the first', MAKING, '  b.locals = locals\n', ''),
    ('only variables that are set directly in a loop go around', SSA, '_ => set_locals(inside(instr), found)', '_ => found'),
    ('a variable that is set by `local.tee` does not go around', SSA, '.LocalTee(i) => found.set(i, true)', '.LocalTee(_) => found'),
    ('operands below a block are lost', MAKING, 'b.stack = outer.concat(b.stack)', 'b.stack = b.stack'),
    ('a quotient that is too large does not trap', SSA, 'check_division(b, kind, smallest, op == .DivSigned)',
     'check_division(b, kind, smallest, false)'),
    ('a division by 0 is not checked when the divisor is known', SSA, 'known != .Some(0) and ', ''),
    ('the largest float that is no integer does not trap', SSA, '.ConstFloat(limit)).compare(.Less)', '.ConstFloat(limit)).compare(.LessEqual)'),
    ('a value that is only handed over counts as unused', UNUSED, 'waiting = .append(jump.args[i])', '_ := jump.args[i]'),
    ('an outer block does not know what was set in one inside', MAKING, 'b.set = .take(parted.set).concat(since)', 'b.set = .take(parted.set)'),
    # References
    ('what one branch knows of a reference is used in the other', MAKING, '  b.refs = parted.refs\n  (after_no', '  (after_no'),
    ('a null reference is not noticed', REFERENCES, 'b = is_null(b, v).trap_if_top(.NullReference)', 'b = b'),
    ('the room is given out twice', REFERENCES, '.Bytes8, behind)', '.Bytes8, object)'),
    ('the object that fills the room takes a call too', REFERENCES, 'try b\n    .compare(.LessEqualUnsigned)', 'try b\n    .compare(.LessUnsigned)'),
    ('an object can end behind the room', REFERENCES, 'try b\n    .compare(.LessEqualUnsigned)', 'try b\n    .compare(.GreaterEqualUnsigned)'),
    ('an object has the header of another type', REFERENCES, 'allocate(b.drop_operands(values.len()), s.size, s.id)',
     'allocate(b.drop_operands(values.len()), s.size, s.id + 1)'),
    ('a subtype is not of its parent type', REFERENCES, 'if s.last == s.id {', 'if s.last >= s.id {'),
    ('a small number is taken for an object', REFERENCES, 'is_small_number(b, v).trap_if_top(.IllegalCast)', 'b'),
    ('a cast to nothing but null takes null when it must not', REFERENCES, 'nullable => try is_null', 'true => try is_null'),
    ('fields overlap', OBJECTS, 'at = offset + bytes_of(width)', 'at = offset + 1'),
    # What tasks share
    ('a field is not published', SHARED, '    } else {\n      .Published\n    },\n    .AsCell', '    } else {\n      .WritePlain\n    },\n    .AsCell'),
    ('without tasks a field is not published for the threads of the collector', SHARED, '    } else {\n      .Published\n    },\n    .AsCell',
     '    } else {\n      published_if(switches, true)\n    },\n    .AsCell'),
    ('a cell is read like a field', SHARED, '.Anywhere => .ReadAsCell', '.Anywhere => .ReadPlain'),
    ('a cell is written like a field', SHARED, '.Anywhere => .WriteAsCell', '.Anywhere => .WritePlain'),
    ('a number that tasks read is always written', SHARED, '.Anywhere => .OnlyIfOther', '.Anywhere => .WritePlain'),
    ('elements are not published', SHARED, '      .WhileRead => true,\n', '      .WhileRead => false,\n'),
    ('a global of the top level is not published', SHARED, '.ByTopLevel => true', '.ByTopLevel => false'),
    ('a global that is made when needed is not published', SHARED, '.AtFirstUse => true', '.AtFirstUse => false'),
    ('a value is published with an ordinary write', SELECT, '    access => .Ok(c.write(before.append(.StoreInOrder(access, of(v), to)))),',
     '    access => .Ok(c.write(before.append(.Store(access, of(v), to, 0)))),'),
    ('a float is published with an ordinary write', SELECT, '.append(.StoreInOrder(.Double, bits, to))', '.append(.Store(.Double, bits, to, 0))'),
    ('a cell is read with an ordinary instruction', SELECT, '.LoadInOrder(access, d, from)', '.Load(access, d, from, 0)'),
    ('a swap has no order', ENCODE, '| 0x00E0FC00 |', '| 0x00A07C00 |'),
    ('a swap says that it worked when it did not', SELECT, '.Cset(d, .Eq),\n          ])', '.Cset(d, .Ne),\n          ])'),
    ('a swap writes the old value', REFERENCES, 'b.peek(1), b.peek(0)))\n', 'b.peek(1), b.peek(1)))\n'),
    ('a swap compares what is above a byte', REFERENCES, '.push_op(.Int32, .ConstInt(255))', '.push_op(.Int32, .ConstInt(-1))'),
    ('a check looks at something else', OBJECTS, '.Asked => -39,', '.Asked => -43,'),
    ('a check is no call', ENCODE, '.Check(_) => calls = true', '.Check(_) => {}'),
    # The linear memory
    ('the last bytes of the memory cannot be used', MEMORY, '.compare(.GreaterUnsigned)', '.compare(.GreaterEqualUnsigned)'),
    ('an access can end behind the memory', MEMORY, 'offset + bytes_of(width)', 'offset'),
    ('the offset does not count for the end', MEMORY, '.ConstInt(offset + bytes_of(width))', '.ConstInt(bytes_of(width))'),
    ('the offset is forgotten', MEMORY, '  if offset > 0 {', '  if offset < 0 {'),
    ('an address in the upper half is below the memory', MEMORY, '.convert(.Int64, .WithZeros)', '.convert(.Int64, .WithSign)'),
    ('pages have another size', MEMORY, '.ConstInt(16)', '.ConstInt(15)'),
    # Checks and long arrays
    ('a piece of a loop is as long as the whole', CALLS, '.Either(is_long, next, end)', '.Either(is_long, end, end)'),
    ('the counter is above the end behind a loop', CALLS, 'compare(.Less).taken()', 'compare(.Greater).taken()'),
    ('elements further away are written to the first places', ARRAYS, 'size_of_header + i * bytes_of(width)', 'size_of_header'),
    # What is known already
    ('what one way has made is there behind both', VALUES, 'common(before, a, b)', 'a.max(b)'),
    ('a call on one of two ways is not seen behind them', VALUES, 'at_end[p].since != at_end[ways[0]].since', 'p < 0'),
    ('a call in a loop is not seen at its start', VALUES, 'if calls[at] or ways', 'if ways'),
    ('nothing is forgotten at a call', VALUES, '    .Call(_, _) => true,', '    .Call(_, _) => false,'),
    ('addresses inside of objects stay at a call', VALUES, 'earlier.since == known.since', 'true'),
    ('a difference can be exchanged', VALUES, '    .Sub => false,', '    .Sub => true,'),
    ('a question has the answer of the other way', VALUES, 'yes.id == at', 'yes.id != at'),
    ('a question goes the wrong way', VALUES, 'to: if is_zero {', 'to: if !is_zero {'),
    ('floats that are not less are larger', VALUES, '  is_float := w.kinds[a.id] == .Float64', '  is_float := false'),
    ('a number without a sign is less if it is with one', VALUES, '.IsLessUnsigned(x, y) => pack(3, x, y)', '.IsLessUnsigned(x, y) => pack(2, x, y)'),
    ('an answer is not the opposite of another one', VALUES, 'yes != asked.opposite', 'yes'),
    ('a value that is no number is one', VALUES, '        if is_so {\n          case known.number(w, y)', '        if true {\n          case known.number(w, y)'),
    ('constants of 32 and of 64 bits are the same', VALUES, '.None => w.first32[n] = v.id,', '.None => {\n            w.first32[n] = v.id\n            w.first64[n] = v.id\n          },'),
    ('the other one of two values is known', VALUES, '          if is_zero {\n            b', '          if !is_zero {\n            b'),
    ('what can change is remembered', VALUES, '.Read(at, width, .Never) =>', '.Read(at, width, _) =>'),
    ('something that never changes can be written', REFERENCES, '.Err("internal: something that never changes is written")', '.Ok'),
    ('the same place in two objects is the same', VALUES, 'pack(kind_of_read(width), w.names[at.base.id], at.offset)', 'pack(kind_of_read(width), 0, at.offset)'),
    ('all fields of an object are the same', VALUES, 'pack(kind_of_read(width), w.names[at.base.id], at.offset)', 'pack(kind_of_read(width), w.names[at.base.id], 0)'),
    # Whole programs
    ('tests begin like programs', PROGRAM, 'starts != .Once', 'false'),
    ('a program with tasks that others cannot stop is taken', PROGRAM, 'linked.switches == .AtWaits and has_tasks', 'false'),
    ('a library is taken for a program', PROGRAM, 'linked.exports.any(fn(e) { e.wasm_name.starts_with("__lib_") })', 'false'),
    ('only the first problem is named', PROGRAM, '.Err(problem) => problems = .append(problem)', '.Err(problem) => problems = [problem]'),
    # Arguments on the stack
    ('the room for arguments is not taken again behind a call', ENCODE, 'w.called().add(change_stack_pointer(0xD10003FF, handed))', 'w.called()'),
    ('arguments for another function are moved from the first to the last', ENCODE, 'i := handed / 8 - 1 - back', 'i := back'),
    ('a value is where the arguments go', ENCODE, 'frame.outgoing / 8 + slot', 'slot'),
    ('arguments on the stack are not at a multiple of 16', INSTRUCTIONS, '.len().inc() / 2 * 16', '.len() * 8'),
    # Arrays and functions as values
    ('an index below 0 counts as small', ARRAYS, '.compare(.GreaterEqualUnsigned)', '.compare(.GreaterEqual)'),
    ('the place behind the last element counts as one', ARRAYS, '.compare(.GreaterEqualUnsigned)', '.compare(.GreaterUnsigned)'),
    ('no array has elements', ARRAYS, 'b = check_null(b, array).push(index)', 'b = b.push(index)'),
    ('no array has a length', ARRAYS, 'b = check_null(b, array).drop_operands(1)', 'b = b.drop_operands(1)'),
    ('nothing is copied from no array', ARRAYS, '  b = check_null(b, values[2])\n', ''),
    ('elements are further apart than they are large', ARRAYS, '.Bytes4 => 2,', '.Bytes4 => 3,'),
    ('an array does not know its length', ARRAYS, 's.id | n << 32', 's.id'),
    ('where to copy and from where are exchanged', ARRAYS, 'values := b.top(5)', 'v := b.top(5)\n  values := [v[2], v[3], v[0], v[1], v[4]]'),
    ('a constant is longer than it is', ARRAYS, 'bytes_of(width_of_element(s)), bytes]', 'bytes_of(width_of_element(s)), bytes + 1]'),
    ('no function is called', CALLS, 'b = check_null(b, f).drop_operands(1)\n  args', 'b = b.drop_operands(1)\n  args'),
    ('no function is called at the end', CALLS, 'b = check_null(b, f).drop_operands(1)\n  b.leave', 'b = b.drop_operands(1)\n  b.leave'),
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
    ('a label inside hides the one outside for good', MAKING, '.Some(i) => b.labels[label] = i,', '.Some(_) => b.labels = .remove(label),'),
    ('values are not moved behind a branch', REGISTERS, 'd.moved(d.on_the_way(from, number))', '[]'),
    # Zeros in the upper half. The rest of these mistakes needs machine code that runs, see machine_code_check.py.
    ('an instruction of 32 bits is not known to leave zeros', UPPER_HALF, '.W => true,', '.W => false,'),
    ('a constant has nothing in the upper half', UPPER_HALF, '.Movz(size, _, _, shift) => by_size(size) or shift < 32,', '.Movz(_, _, _, _) => true,'),
    # Numbers for bits
    ('a number for 32 bits is looked at as if it had 64', MASKS, '.W => n & 0xFFFFFFFF | n << 32,', '.W => n,'),
    ('a number is turned the wrong way', MASKS, 'is_64 << 22 | turns << 16', 'is_64 << 22 | (length - turns) % length << 16'),
    ('a part that comes back is taken for one of 64 bits', MASKS, 'length > 2 and', 'length > 4 and'),
    # Jumps by one bit
    ('a long function has short jumps', ENCODE, 'if words >= -reach and words < reach {', 'if words >= -2 * reach and words < 2 * reach {'),
    ('a jump back is measured up to the last one that is too far', ENCODE, 'if words >= -reach and', 'if words >= -reach - 1 and'),
    ('no function is long', ENCODE, '  words >= shortest\n', '  words >= 4 * shortest\n'),
    ('distances are measured with short jumps', ENCODE, '(.Runs(.FarJump(i)), at)', '(.Runs(i), at)'),
    ('the opposite of a jump by one bit is the same', ENCODE, '.JumpIfBit(a, bit, !is_one, to)', '.JumpIfBit(a, bit, is_one, to)'),
    ('a far jump keeps its condition', ENCODE, 'word(j.or_else(j.to), fn(_) { 2 })', 'word(jump, fn(_) { 2 })'),
    ('a far jump goes one word too far', ENCODE, 'jump_word(starts[j.to.id] - here - 1)', 'jump_word(starts[j.to.id] - here)'),
    # Rows of questions
    # The order of blocks
    ('failures stay where they are', FAILURES, '.Trap(_) => true,', '.Trap(_) => false,'),
    ('a block is a failure if one of its ways is', FAILURES, 'fails[yes.id] and fails[no.id]', 'fails[yes.id] or fails[no.id]'),
    ('only the last way of a choice counts', FAILURES, 'fails[other.id] and blocks.all(fn(to) { fails[to.id] })', 'fails[other.id]'),
    ('jumps lead to where the blocks were', FAILURES, 'b.end = .renumbered(new)', 'b.end = b.end'),
    ('the places between the numbers lead to the first block', CHOICES, 'Vector.make(most - first + 1, r.other)', 'Vector.make(most - first + 1, r.blocks[0])'),
    ('a choice does not start at its first number', CHOICES, '    x = from_first\n', ''),
    ('questions about another value are in the same row', CHOICES, 'if next.x != r.x or', 'if'),
    ('a number that comes twice leads to its second block', CHOICES, 'or seen.has(next.number)', ''),
    ('what happens between two questions is lost', CHOICES, '      _ => false,\n    }\n  })', '      _ => true,\n    }\n  })'),
    ('a question that is turned around stays as it was', CHOICES, '      yes = other\n      no = same\n', ''),
    ('numbers that are too far apart for a number', CHOICES, 'most - first < 0 or', ''),
    ('a jump over the row ends in the row', ENCODE, '4 + count << 5', '3 + count << 5'),
    ('a choice of many places has fewer', ENCODE, '0x52800010 | count << 5', '0x52800010 | (count - 1) << 5'),
    ('the row starts one jump too early', ENCODE, '0x10000070', '0x10000050'),
    # Copies
    ('a copy of what changes is left out', COPIES, 'if !changes[from] and', 'if'),
    ('a copy that changes is left out', COPIES, 'and !changes[to] and', 'and'),
    ('who reads the copy of a copy reads the first copy', COPIES, 'for original[at] != at {', 'if original[at] != at {'),
    ('a number is read from the register of a float', COPIES, 'and s.classes[from] == s.classes[to]', ''),
    ('a copy that is gone is handed over', COPIES, 'values.map(fn(n) { original[n] })', 'values'),
    # Branches that are known
    ('a known condition leads to the wrong block', KNOWN, 'if n != 0 {', 'if n == 0 {'),
    ('a condition that something else needs is skipped', KNOWN, 'uses[f.blocks[at].params[0].id] != 1', 'false'),
    ('a number of 64 bits becomes a condition', KNOWN, 'f.kind_of(b.params[0]) != .Int32', 'false'),
    ('a condition that is turned around stays as it was', KNOWN, '.Some(.{ yes: no, no: yes })', '.Some(.{ yes, no })'),
    ('a block that nothing leads to stays', VALUES, 'is_gone[at] = true', 'is_gone[at] = false'),
    ('a question behind another one stays', KNOWN, 'questions = questions_in(f)\n', 'questions = Dict.new()\n'),
    ('the start of a loop is skipped', KNOWN, 'if jump.to.id <= at {', 'if jump.to.id < 0 {'),
    # arm64
    ('the second comparison comes when the first one has decided', SELECT, '(first, j.last.opposite())', '(first.opposite(), j.last.opposite())'),
    ('`or` is taken for `and`', SELECT, '.Or => (false, x, y)', '.Or => (true, x, y)'),
    ('a comparison that is turned around stays as it was', SELECT, '.Some((c, d, condition.opposite()))', '.Some((c, d, condition))'),
    ('a number that is too large goes into a comparison', SELECT, 'n < 32', 'n < 64'),
    ('the opposite of a jump is the same', ENCODE, '.JumpIf(c.opposite(), to)', '.JumpIf(c, to)'),
    ('a jump over a jump stays', ENCODE, 'if o.leads_to[turned.next.unwrap().id] == o.behind[i]', 'if false'),
    ('a loop ends with a jump to its question', ENCODE, 'if asks and words <= most_copied {', 'if false {'),
    ('a long question is written twice', ENCODE, 'if asks and words <= most_copied {', 'if asks {'),
    ('a loop jumps over its last jump', ENCODE, '        or o.leads_to[b.next.unwrap().id] <= i {', '{'),
    ('a loop goes on behind another question', ENCODE, '.{ code: b.code.concat(start.code), next: start.next }', '.{ code: b.code.concat(start.code), next: b.next }'),
    ('the flags are those of the opposite', ENCODE, '.Le => 4,', '.Le => 0,'),
    ('a call leaves a register alone that it destroys', INSTRUCTIONS, 'destroys: destroyed_by_calls', 'destroys: destroyed_by_calls.drop(8)'),
    ('`movk` only writes', INSTRUCTIONS, '.{ reads: [], changes: [d], writes: [], destroys: [] }', 'made(d, [])'),
    ('an operand is not listed', INSTRUCTIONS, '.Msub(_, d, a, b, c) => made(d, [a, b, c])', '.Msub(_, d, a, b, _) => made(d, [a, b])'),
    ('two conditions are no opposites', INSTRUCTIONS, '.Hi => .Ls,', '.Hi => .Lo,'),
    ('two operands are exchanged', ENCODE, 'no(b) << 16 | no(c) << 10', 'no(c) << 16 | no(b) << 10'),
    ('an empty block is written', ENCODE, 'i == 0 or o.leads_to[i] == i', 'i >= 0 or o.leads_to[i] == i'),
    ('a loop that does nothing is taken for an end', ENCODE, 'leads_to[at] == on_the_way or ', ''),
    ('a saved register is not loaded', ENCODE, 'fn load_saved(frame: Frame) Vector<Int> {\n  collect r, i in frame.saved {', 'fn load_saved(frame: Frame) Vector<Int> {\n  collect r, i in frame.saved.drop(1) {'),
    ('a field is written into its neighbour', ENCODE, '1 << 24 | offset / size << 10', '1 << 24 | offset / size + 1 << 10'),
    ('an address in a page lacks its last part', ENCODE, '(there & 0xFFF) << 10', '(there & 0xFF0) << 10'),
    ('the upper part of a large frame is forgotten', ENCODE, 'change | 1 << 22 | high << 10', 'change | high << 10'),
    ('the function of a call is where an argument is', INSTRUCTIONS, 'address_of_call := general(8)', 'address_of_call := general(1)'),
    ('a call goes one word too far', ENCODE, 'words := (there - here) / 4', 'words := (there - here) / 4 + 1'),
    ('a function is filled in as if it was the first one', PLACE, 'start + f.at, there', 'f.at, there'),
    ('what is behind the functions counts from the first byte', PLACE, 'starts[symbol] = end + behind.len()', 'starts[symbol] = behind.len()'),
    ('a place in a page does not count in steps', ENCODE, '(there & 0xFFF) / size << 10', '(there & 0xFFF) << 10'),
    ('an access by name says nothing of its size', ENCODE, 'kind: .StepsInPage(access.size_of_access())', 'kind: .OffsetInPage'),
    ('addresses come right behind the code', PLACE, 'Vector.make(-end & 7,', 'Vector.make(0,'),
    # Traces
    ('a call returns to itself', ENCODE, 'w.calls = .append((4 * w.words.len(), w.span))', 'w.calls = .append((4 * w.words.len() - 4, w.span))'),
    ('the call of a check is not noted', ENCODE, 'w.add(words).called()', 'w.add(words)'),
    ('a call that never comes back is not noted', ENCODE, 'w.add([0x94000000]).called()', 'w.add([0x94000000])'),
    ('calls have no place', ENCODE, '      w.span = at\n', ''),
    ('a frame is there from the start', ENCODE, 'if frame.exists {\n      8', 'if frame.exists {\n      0'),
    ('each function has a frame', ENCODE, '      8\n    } else {\n      0', '      8\n    } else {\n      8'),
    ('the last functions are in no table', TRACES, '(pieces.len() + functions_in_table - 1) / functions_in_table', 'pieces.len() / functions_in_table'),
    ('functions have the names of the first table', TRACES, 'name := t.names.len() / key_size', 'name := 0'),
    ('distances count from the start of the function', TRACES, '      before = at\n      line = place.line', '      line = place.line'),
    ('a table does not know where it is', TRACES, 'starts[symbol].unwrap() - at', 'starts[symbol].unwrap()'),
    ('each call has the line behind it', TRACES, 'n.line_of[at.number] = n.sites.len()', 'n.line_of[at.number] = n.sites.len() + 1'),
    ('a function without positions says that it has some', TRACES, 'if !has_positions(piece) {', 'if piece.calls.len() == 0 {'),
    ('a program without positions has tables', PLACE, 'if all.positions.len() == 0 {', 'if all.positions.len() < 0 {'),
]

if __name__ == '__main__':
    sys.exit(main(__doc__, SUITES, MISTAKES))
