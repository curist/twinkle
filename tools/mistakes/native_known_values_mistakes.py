#!/usr/bin/env python3
"""Checks that the tests notice mistakes in what our machine code leaves out since it is known already.

    python3 tools/checks/native_known_values_mistakes.py [--compiler TWK] [--jobs N] [NAME ...]

Each mistake is one change in a copy of the compiler: in what is calculated or read again (`known_values.tw`, `known.tw`), in what changes memory
(`loops.tw`, `memory.tw`), in which checks of an index cannot fail (`limits.tw`, `small_numbers.tw`), in how many bits a number needs (`widths.tw`), or in which arrays have room for what an object
counts (`lengths.tw`). NAME chooses the mistakes whose name contains it. See `compiler_mistakes.py`.
"""
import sys

sys.dont_write_bytecode = True
import compiler_mistakes

NATIVE = 'compiler/codegen/native'
VALUES, KNOWN, LIMITS, LOOPS, SMALL, MEMORY, SSA = (
    f'{NATIVE}/{name}.tw' for name in ('known_values', 'known', 'limits', 'loops', 'small_numbers', 'memory', 'ssa'))
WIDTHS = f'{NATIVE}/widths.tw'
LENGTHS = 'compiler/codegen/runtime/lengths.tw'

SUITES = ['native_known_values', 'native_limits']

# Name, file, the text to change, and what it becomes.
MISTAKES = [
    # What is the same
    ('what one way has made is there behind both', VALUES, 'common(before, a, b)', 'a.max(b)'),
    ('a difference can be exchanged', KNOWN, '    .Sub => false,', '    .Sub => true,'),
    ('constants of 32 and of 64 bits are the same', KNOWN, '.None => w.first32[n] = v.id,',
     '.None => {\n            w.first32[n] = v.id\n            w.first64[n] = v.id\n          },'),
    ('the other one of two values is known', VALUES, '          if is_zero {\n            b', '          if !is_zero {\n            b'),
    ('the same place in two objects is the same', KNOWN, 'pack(kind_of_read(width), w.names[base.id], offset)', 'pack(kind_of_read(width), 0, offset)'),
    ('all fields of an object are the same', KNOWN, 'pack(kind_of_read(width), w.names[base.id], offset)', 'pack(kind_of_read(width), w.names[base.id], 0)'),
    ('a value that is added to 0 is lost', VALUES, '(.Some(0), _) => .Some(.Same(b))', '(.Some(0), _) => .Some(.Same(a))'),
    ('a part of an `and` need not be 0', VALUES, 'is(known, w, a, 0) or is(known, w, b, 0) =>', 'is(known, w, a, 1) or is(known, w, b, 0) =>'),
    ('an `and` with 1 is any number', VALUES, 'is(known, w, a, 1) and is_answer(w, b)', 'is(known, w, a, 1)'),
    ('an `or` with 0 is 0', VALUES, 'is(known, w, a, 0) => .Some(.Same(b))', 'is(known, w, a, 0) => .Some(.Same(a))'),
    ('a block that nothing leads to stays', VALUES, 'is_gone[at] = true', 'is_gone[at] = false'),
    # What changes memory, and when
    ('a call on one of two ways is not seen behind them', VALUES, 'in_loop.moves or ways.any(fn(n) { n.since != first.since })', 'in_loop.moves'),
    ('a write on one of two ways is not seen behind them', VALUES, 'in_loop.fields or ways.any(fn(n) { n.fields != first.fields })', 'in_loop.fields'),
    ('a loop changes nothing at its start', VALUES, 'in_loop := loop.unwrap_or(nothing_changed)', 'in_loop := nothing_changed'),
    ('addresses inside of objects stay at a call', LOOPS, '.Call(_, _) => .{ moves: true,', '.Call(_, _) => .{ moves: false,'),
    ('addresses inside of objects stay at a check', LOOPS, '.Check => .{ moves: true,', '.Check => .{ moves: false,'),
    ('a call writes to no field', LOOPS, '.Call(_, _) => .{ moves: true, lengths: false, fields: true,', '.Call(_, _) => .{ moves: true, lengths: false, fields: false,'),
    ('a call writes to no element', LOOPS, 'fields: true, places: true },\n    // Other', 'fields: true, places: false },\n    // Other'),
    ('another task writes to no element', LOOPS, '.Check => .{ moves: true, lengths: false, fields: false, places: true }',
     '.Check => .{ moves: true, lengths: false, fields: false, places: false }'),
    ('a write to a field is not seen', LOOPS, 'fields: is_object, places', 'fields: false, places'),
    ('a write to an element is not seen', LOOPS, 'places: !is_object', 'places: false'),
    ('whoever reads a cell sees nothing new', LOOPS, '.ReadCell(_, _) => of_cells', '.ReadCell(_, _) => nothing_changed'),
    ('what was read is the same whatever was written', VALUES, 'earlier.since == known.now.since and earlier.read == known.state_of(w, op)',
     'earlier.since == known.now.since'),
    ('what is made again is the same whatever was written', VALUES, 'if earlier.read == read {', 'if true {'),
    # What C can change at any time
    ('memory of C only changes at a call', MEMORY, '.Read(at(place, 0), width, .AnyTime, .Anything)', '.Read(at(place, 0), width, .Sometimes, .Anything)'),
    ('memory of C never changes', MEMORY, '.Read(at(place, 0), width, .AnyTime, .Anything)', '.Read(at(place, 0), width, .Never, .Anything)'),
    ('memory that can change at any time is read once', KNOWN, 'changes != .AnyTime and', ''),
    ('a read of memory of C that nobody needs goes away', SSA, '    .Read(_, _, .AnyTime, _) => false,\n', ''),
    # Questions
    ('a question has the answer of the other way', VALUES, 'yes.id == at', 'yes.id != at'),
    ('a question goes the wrong way', VALUES, 'to: if is_zero {', 'to: if !is_zero {'),
    ('floats that are not less are larger', KNOWN, '  is_float := w.kinds[a.id] == .Float64', '  is_float := false'),
    ('a number without a sign is less if it is with one', KNOWN, '.IsLessUnsigned(x, y) => pack(3, x, y)', '.IsLessUnsigned(x, y) => pack(2, x, y)'),
    ('an answer is not the opposite of another one', LIMITS, 'yes != asked.opposite', 'yes'),
    ('a value that is no number is one', LIMITS, '        if is_so {\n          case known.number(w, y)', '        if true {\n          case known.number(w, y)'),
    ('one part of an `and` is enough', LIMITS, '.Some(.Calculate(.And, a, b)) => if yes {', '.Some(.Calculate(.And, a, b)) => if true {'),
    ('one part of an `or` is enough', LIMITS, '.Some(.Calculate(.Or, a, b)) => if yes {', '.Some(.Calculate(.Or, a, b)) => if false {'),
    # Limits
    ('a number that is less can be equal', LIMITS, 'and is_at_most(known, w, x, y, -1, deepest)', 'and is_at_most(known, w, x, y, 0, deepest)'),
    ('a number that is less with its sign can be equal', LIMITS, 'is_at_most(known, w, x, y, -1, deepest) => .Some(true)', 'is_at_most(known, w, x, y, 0, deepest) => .Some(true)'),
    ('a number that is not less with its sign is less', LIMITS, 'is_at_most(known, w, y, x, 0, deepest) => .Some(false)', 'is_at_most(known, w, y, x, 1, deepest) => .Some(false)'),
    ('floats have limits', LIMITS, 'if w.kinds[x] == .Float64 {', 'if false {'),
    ('a number that is not less is', LIMITS, '    } else {\n      with_most(known, w, y, x, 0)', '    } else {\n      with_most(known, w, y, x, -1)'),
    ('a number that is not less without a sign is', LIMITS, 'is_at_least(known, w, x, 0, deepest) => with_most(known, w, y, x, 0)',
     'is_at_least(known, w, x, 0, deepest) => with_most(known, w, y, x, -1)'),
    ('a negative number is less than one that it is not below without a sign', LIMITS, 'is_at_least(known, w, x, 0, deepest) => with_most(known, w, y, x, 0)',
     '!is_so => with_most(known, w, y, x, 0)'),
    ('a sum is as far below the limit as what it is made of', LIMITS, 'is_at_most(known, w, a, y, -1 - more, deepest)', 'is_at_most(known, w, a, y, -more, deepest)'),
    ('a sum of a negative number is not negative', LIMITS, 'and is_at_least(known, w, a, 0, deepest)\n          and is_at_most(known, w, a, y, -1 - more, deepest)',
     'and is_at_most(known, w, a, y, -1 - more, deepest)'),
    ('a sum of 32 bits never goes over the end', LIMITS, 'w.bits[x] < all_of(w.kinds[x]) - 1', 'w.bits[x] < all_of(w.kinds[x])'),
    ('a difference of 32 bits is far from the least number', LIMITS, 'or w.kinds[x] == .Int64\n    and case difference', 'or case difference'),
    ('32 bits have no sign', KNOWN, 'n << 32 >> 32', 'n & 4294967295'),
    ('the first of two values says what both are at least', LIMITS, '\n      and is_at_least(learn(known, w, c, false), w, w.names[b.id], n, deep - 1)', ''),
    ('the second value is at least what the other answer says', LIMITS, 'is_at_least(learn(known, w, c, false), w, w.names[b.id], n, deep - 1)', 'is_at_least(learn(known, w, c, true), w, w.names[b.id], n, deep - 1)'),
    ('a negative number gets smaller without its last bits', LIMITS, 'is_at_least(known, w, x, 0, deep) and is_at_most(known, w, x, limit, n, deep)', 'is_at_most(known, w, x, limit, n, deep)'),
    ('half of 0 is less than 0', LIMITS, 'is_shifted and is_at_least(known, w, x, 1, deep)', 'is_shifted and is_at_least(known, w, x, 0, deep)'),
    ('half of a number is two less', LIMITS, 'limit, n + 1, deep)', 'limit, n + 2, deep)'),
    ('a number that is shifted by nothing is smaller', LIMITS, '0 < by and by < 32', '0 <= by and by < 32'),
    ('an index can be negative', LIMITS, 'is_at_least(known, w, x, 0, deepest) and is_at_most(', 'is_at_most('),
    ('a negative number is less without a sign too', LIMITS, '!is_at_least(known, w, y, 0, deepest) => known,', '!is_so and !is_at_least(known, w, y, 0, deepest) => known,'),
    # Which results fit
    ('any sum of a number with 63 bits fits', LIMITS, 'w.bits[x] < unknown - 1 and w.bits[y] < unknown - 1', 'w.bits[x] < unknown and w.bits[y] < unknown'),
    ('a product of 64 bits fits', LIMITS, 'w.bits[x] + w.bits[y] < unknown', 'w.bits[x] + w.bits[y] <= unknown'),
    ('a number that is at most another one has room for one more', LIMITS, '        (_, n) := limit\n        n < 0', '        (_, n) := limit\n        n <= 1'),
    ('two more fit where one does', LIMITS, 'or more == 1\n', 'or more >= 1\n'),
    ('one less always fits', LIMITS, '    _ => is_far_from_least(known, w, x, deepest),', '    _ => true,'),
    ('a difference fits if the left number is not negative', LIMITS, '.None => is_at_least(known, w, x, 0, deepest) and is_at_least(known, w, y, 0, deepest),', '.None => is_at_least(known, w, x, 0, deepest),'),
    ('any factor is 1', LIMITS, 'known.number(w, x) == .Some(1)', 'known.number(w, x).is_some()'),
    ('a sum needs no more bits', WIDTHS, '      x.max(y) + 1\n', '      x.max(y)\n'),
    ('a product needs one bit less', WIDTHS, '      x + y\n', '      x + y - 1\n'),
    ('an `and` needs the bits of the left number', WIDTHS, '.And => x.min(y)', '.And => x.min(y - 1)'),
    ('an `or` needs the bits of the shorter number', WIDTHS, '.Or => x.max(y)', '.Or => x.min(y)'),
    ('an `xor` needs the bits of the shorter number', WIDTHS, '.Xor => x.max(y)', '.Xor => x.min(y)'),
    ('a rest needs one bit less than the divisor', WIDTHS, '      x.min(y)\n', '      x.min(y - 1)\n'),
    ('shifted up it needs one bit less', WIDTHS, 'x + (n & all - 1)', 'x + (n & all - 1) - 1'),
    ('shifted down it needs one bit less', WIDTHS, '.ShiftRightUnsigned => x - w.shift(all, b).min(x)', '.ShiftRightUnsigned => x - (w.shift(all, b) + 1).min(x)'),
    ('shifted down with its sign it needs one bit less', WIDTHS, '      x - w.shift(all, b).min(x)\n', '      x - (w.shift(all, b) + 1).min(x)\n'),
    ('a number of 32 bits has no sign', WIDTHS, 'if w.bits[a.id] < 32 {', 'if w.bits[a.id] <= 32 {'),
    ('a half needs 31 bits', WIDTHS, '.Convert(.WithZeros, a) => w.bits[a.id],', '.Convert(.WithZeros, a) => w.bits[a.id].min(31),'),
    ('one of two numbers is always the first', WIDTHS, 'w.bits[a.id].max(w.bits[b.id])', 'w.bits[a.id].min(w.bits[b.id])'),
    ('only the first way to a block has numbers', WIDTHS, 'w.bits[jump.args[i].id], jump.to.id <= at)', 'if w.bits[p.id] == 0 { w.bits[jump.args[i].id] } else { 0 }, jump.to.id <= at)'),
    ('a jump back changes nothing', WIDTHS, 'jump.to.id <= at', 'jump.to.id < 0'),
    ('the arguments need no bits', WIDTHS, 'w.bits[p.id] = all_of(f.kinds[p.id])', 'w.bits[p.id] = 0'),
    ('what is added does not count', LIMITS, 'is_at_most(known, w, a, limit, n - more, deep - 1) {\n        return true', 'is_at_most(known, w, a, limit, n, deep - 1) {\n        return true'),
    ('what is added to a number below does not count', LIMITS, 'return is_at_least(known, w, a, n - more, deep - 1)', 'return is_at_least(known, w, a, n, deep - 1)'),
    ('a sum never goes over the end', LIMITS, 'and (more <= 0 and n >= 0 or more > 0 and has_room(known, w, a, more))', ''),
    ('a sum never goes below the least number', LIMITS, '(more >= 0 or is_far_from_least(known, w, a, deep - 1))\n        and ', ''),
    ('a sum is not below another limit', LIMITS, '        (_, n) := limit\n        n < 0', '        (_, n) := limit\n        n <= 0'),
    ('a difference is below what it is taken from, whatever the sign', LIMITS, 'if is_at_least(known, w, b, 0, deep - 1)\n          and is_at_least', 'if is_at_least'),
    ('a difference is not negative', LIMITS, '\n        and is_at_most(known, w, b, a, -n, deep - 1)', ''),
    ('what follows from a difference is too much', LIMITS, 'append((a, -n))', 'append((a, -n - 1))'),
    ('one of two values is enough', LIMITS, '\n      and is_at_most(learn(known, w, c, false), w, w.names[b.id], limit, n, deep - 1) {', ' {'),
    ('the second value is there if the condition is so', LIMITS, 'is_at_most(learn(known, w, c, false), w, w.names[b.id]', 'is_at_most(learn(known, w, c, true), w, w.names[b.id]'),
    ('a limit that is a sum is as large without it', LIMITS, 'is_at_most(known, w, x, a, n + more, deep - 1)', 'is_at_most(known, w, x, a, n, deep - 1)'),
    # Small numbers
    ('each step is small', SMALL, 'constants[v.id] <= largest_step', 'true'),
    ('each constant is small', SMALL, '0 <= n and n <= largest_start', '0 <= n'),
    ('parameters are small', SMALL, '    small[p.id] = false\n  }\n  for b in f.blocks', '    small[p.id] = true\n  }\n  for b in f.blocks'),
    ('only the first value of a variable counts', SMALL, 'if small[p.id] and !small[jump.args[i].id] {', 'if false {'),
    ('a sum of 32 bits is small', SMALL, 'f.kind_of(a) == .Int64\n      and ', ''),
    ('a number with its sign is small', SMALL, '.Convert(.WithSign, a) => small[a.id]', '.Convert(.WithSign, _) => true'),
    # Arrays
    ('each vector is flat', LENGTHS, 'flat: [(pv_SHIFT, 0), (pv_OWN, own_FLAT)]', 'flat: []'),
    ('a flat vector has another mark', LENGTHS, '(pv_SHIFT, 0)', '(pv_SHIFT, 5)'),
    ('the last array has room for a whole tree', LENGTHS, 'length: pv_TAIL_LEN', 'length: pv_LEN'),
    ('an array has room for what its object counted before', LIMITS, 'earlier.read == 0 or earlier.read == room.lengths', 'true'),
    ('an array has room for what another object counts', LIMITS, 'case known.rooms[array] {', 'case known.rooms.values().get(0) {'),
]

if __name__ == '__main__':
    sys.exit(compiler_mistakes.main(__doc__, SUITES, MISTAKES))
