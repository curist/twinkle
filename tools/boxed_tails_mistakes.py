#!/usr/bin/env python3
"""Checks that the tests notice mistakes in how boxed vectors grow and shrink in place.

    python3 tools/boxed_tails_mistakes.py [--compiler TWK] [--jobs N] [NAME ...]

Each mistake is one change in a copy of the compiler: in the operations of the runtime
(`owned_tail.tw`), or in the pass that decides who gives a vector up (`runtime_ownership.tw`). One of
the suites below has to fail with it. NAME chooses the mistakes whose name contains it. See
`compiler_mistakes.py`.
"""
import sys

sys.dont_write_bytecode = True
import compiler_mistakes

TAILS = 'compiler/codegen/runtime/owned_tail.tw'
OWNERSHIP = 'compiler/backend/runtime_ownership.tw'

SUITES = ['tests/programs/vector_versions.tw', 'tests/programs/vector_trees.tw', 'tests/programs/value_alias.tw']

# Name, file, the text to change, and what it becomes.
MISTAKES = [
    # Who may change the tail
    ('drop_last does not ask for the owner', TAILS,
     '.concat(owns(own_TAIL))\n      .concat(only_tail_changes())\n      .concat([.I32And, ',
     '.concat(only_tail_changes())\n      .concat(['),
    ('append does not ask for the owner', TAILS,
     '.concat(owns(own_TAIL))\n      .append(.If(.None, in_place, []))',
     '.append(.I32Const(1))\n      .append(.If(.None, in_place, []))'),
    ('a shared tail is reused with a lower length', TAILS,
     '.concat(field(pv_TAIL))\n    .concat(before_last)\n    .concat(before_last)\n    .append(.Call("longer_leaf"))',
     '.concat(field(pv_TAIL))'),
    ('the empty vector that all share gets an owner', TAILS,
     '[.LocalTee(2), .I32Const(1), .I32LeU, .If(.None, to_none, [])]', '[.LocalSet(2)]'),
    # What stays behind
    ('a dropped element stays in its slot', TAILS,
     '.concat(before)\n    .concat([.RefNull(.None_), .ArraySet(t_LEAF)])', '.concat([.Drop])'),
    ('a leaf that became the tail stays in the tree', TAILS,
     '.put_down([.RefNull(.Eq)])\n    .concat(w.set_owns_child([.I32Const(0)]))',
     '.set_owns_child([.I32Const(0)])'),
    ('a node still owns the leaf that became the tail', TAILS,
     '.concat(w.set_owns_child([.I32Const(0)]))\n    .concat([.I32Const(0), .LocalSet(4)])',
     '.concat([.I32Const(0), .LocalSet(4)])'),
    # Leaves that change between the tail and the tree
    ('a shared tail becomes an owned leaf', TAILS,
     '.concat(w.set_owns_child(owns(own_TAIL)))', '.concat(w.set_owns_child([.I32Const(1)]))'),
    ('a shared leaf becomes the tail without a copy', TAILS,
     '.RefCast(false, .Named(t_LEAF)),\n    .LocalSet(10),\n    .LocalGet(3),',
     '.RefCast(false, .Named(t_LEAF)),\n    .LocalSet(10),\n    .I32Const(1),'),
    # Nodes that other versions have too
    ('append changes a shared root', TAILS,
     'own_root: Vector<Instr> = [.LocalGet(4), .RefAsNonNull, .Call("copy_node"), .LocalSet(4)]',
     'own_root: Vector<Instr> = []'),
    ('append changes a shared node below the root', TAILS,
     'new_child, w.owns_child().append(.If(.None, [], own_child))', 'new_child, []'),
    ('drop_last changes a shared root', TAILS,
     'own_root: Vector<Instr> = [\n    .LocalGet(2),\n    .RefAsNonNull,\n    .Call("copy_node"),\n    .LocalSet(2),\n',
     'own_root: Vector<Instr> = [\n'),
    ('drop_last changes a shared node below the root', TAILS,
     '[.LocalGet(3), .If(.None, [], own_child)], leaves', '[], leaves'),
    ('a new root owns a shared one below it', TAILS,
     'owns(own_ROOT).concat([.I32Const(1), .I32ShrU])', '[.I32Const(1)]'),
    ('a copy of the tail makes the tree owned too', TAILS,
     '.concat(owns(own_ROOT))\n    .concat([.I32Const(own_TAIL), .I32Or, .StructNew(t_VEC), .Return])',
     '.concat([.I32Const(own_ROOT + own_TAIL), .StructNew(t_VEC), .Return])'),
    # Trees where the digits of an index do not tell the way
    ('append takes every tree for an even one', TAILS,
     '.concat([.Call("is_even"), .I32Eqz, .I32Or])', '.concat([.Drop, .Drop, .I32Const(0)])'),
    ('drop_last takes every tree for an even one', TAILS,
     '.Call("is_even"),\n    .If(.None, [.LocalGet(0), .Call("pull_leaf"), .Return], []),',
     '.Call("pull_leaf"),\n    .Return,'),
    # The compiler
    ('a vector that is used later is given up', OWNERSHIP,
     'places.place_of(vec).is_some() and !targets.any(fn(t) { t.atom == vec })',
     'places.place_of(vec).is_some() or targets.is_empty()'),
    ('a vector that is stored elsewhere keeps its owner', OWNERSHIP,
     '.Escape => retires = add_retire(retires, e.key, u.target),', '.Escape => {},'),
]

if __name__ == '__main__':
    sys.exit(compiler_mistakes.main(__doc__, SUITES, MISTAKES))
