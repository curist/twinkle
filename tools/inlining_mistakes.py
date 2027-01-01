#!/usr/bin/env python3
"""Checks that the tests notice mistakes in how our machine code puts functions in place of calls.

    python3 tools/inlining_mistakes.py [--compiler TWK] [--jobs N] [NAME ...]

Each mistake is one change in a copy of the compiler: in what goes in place of a call (`inline.tw`), in which functions do (`inline_choice.tw`), or in
the order in which they are finished (`inline_order.tw`). NAME chooses the mistakes whose name contains it. See `compiler_mistakes.py`.

Mistakes in the places that traces show are in tools/native/machine_code_traces.py, and one that lets a task run for good is in
tools/native/machine_code_tasks.py.
"""
import sys

sys.dont_write_bytecode = True
import compiler_mistakes

INLINE = 'compiler/codegen/native/inline.tw'
CHOICE = 'compiler/codegen/native/inline_choice.tw'
ORDER = 'compiler/codegen/native/inline_order.tw'

SUITES = ['native_inline']

# Name, file, the text to change, and what it becomes.
MISTAKES = [
    # What goes in place
    ('the steps before a call are lost', INLINE,
     'if at > 0 {\n    w.params =', 'if true {\n    w.params ='),
    ('parameters are not replaced by arguments', INLINE,
     'new[p.id] = args[i]\n', 'new[p.id] = .{ id: first + p.id }\n'),
    ('arguments are in the other order', INLINE,
     'new[p.id] = args[i]\n', 'new[p.id] = args[args.len() - 1 - i]\n'),
    ('a body keeps the numbers of its values', INLINE,
     'Value.{ id: first + id }', 'Value.{ id }'),
    ('the caller goes on behind a body that returns in several places with the steps of its last block', INLINE,
     'if body.exits > 1 {\n    w.params =', 'if false {\n    w.params ='),
    ('a call at the end of a body does not come back', INLINE,
     '      .TailCall(callee, args) => {\n        results', '      .TailCall(_, _) if false => {\n        results'),
    ('the block that returns stays where it is', INLINE,
     'if exits.len() == 1 and exits[0] != f.blocks.len() - 1 {', 'if false {'),
    ('jumps of the caller lead to where the blocks were', INLINE,
     'w = .finish(b.end.renumbered(place), b)', 'w = .finish(b.end, b)'),
    ('checks are left out', INLINE,
     'for s in b.steps {\n    s.span =', 'for s in b.steps.filter(fn(s) { s.op != .Check }) {\n    s.span ='),
    # Which ones
    ('calls on ways that end in an error too', CHOICE,
     'if is_cold[at] {\n        return .None', 'if false {\n        return .None'),
    ('a function that breaks a circle goes in place', CHOICE,
     'if c.order.breaks_circle[i] {', 'if false {'),
    ('a function that somebody refers to goes away', CHOICE,
     'sites == 1 and !order.is_value[i] and', 'sites == 1 and'),
    ('a function that is still called goes away', CHOICE,
     '.Some(n) => waiting = .append(n),', '.Some(n) => if n < 0 {\n          waiting = .append(n)\n        },'),
    ('no function goes away', CHOICE,
     'left := c.needed(is_made,', 'left := c.needed(is_made.map(fn(_) { true }),'),
    ('large functions in a function that calls itself', CHOICE,
     'size > limit or size > room.get()', 'size < 0'),
    # The order
    ('the order has nothing to do with the calls', ORDER,
     'order = .concat(group)', 'order = group.concat(order)'),
    ('a function that calls itself breaks no circle', ORDER,
     'calls.contains(i)\n', 'calls.contains(-1 - i)\n'),
    ('a second call is the only one', ORDER,
     'sites[i] = .inc()', 'sites[i] = 1'),
]

if __name__ == '__main__':
    sys.exit(compiler_mistakes.main(__doc__, SUITES, MISTAKES))
