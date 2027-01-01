#!/usr/bin/env python3
"""Checks that the tests notice mistakes in how leaves are added to the trees of vectors, and in how trees are joined.

    python3 tools/vector_trees_mistakes.py [--compiler TWK] [--jobs N] [NAME ...]

Each mistake is one change in a copy of the compiler, in the operations of `rt.arr`. NAME chooses the
mistakes whose name contains it. See `compiler_mistakes.py`.
"""
import sys

sys.dont_write_bytecode = True
import compiler_mistakes

ARR = 'compiler/codegen/runtime/arr.tw'

SUITES = ['tests/programs/vector_trees.tw', 'tests/programs/vector_versions.tw']

# Name, file, the text to change, and what it becomes.
MISTAKES = [
    # Trees are right, but have tables or a level too many
    ('a full leaf is always joined', ARR, '.Call("is_even_tree"),\n    .I32Eqz,', '.Call("is_even_tree"),\n    .Drop,\n    .I32Const(1),'),
    ('a tree gets a level too early', ARR, '[.LocalGet(count), .I32Const(rt_BITS), .I32ShrU, .I32Const(1),',
     '[.LocalGet(count), .I32Const(rt_BITS - 1), .I32ShrU, .I32Const(1),'),
    # Elements are in the wrong place
    ('a tree with tables is taken for an even one', ARR,
     '.StructGet(node, vi_SIZES),\n          .RefIsNull,\n          .I32Eqz,', '.StructGet(node, vi_SIZES),\n          .Drop,\n          .I32Const(0),'),
    ('only the root is asked for a table', ARR, '.LocalGet(1),\n          .I32Const(rt_BITS),\n          .I32LeS,\n          .If(.None, [.I32Const(1), .Return], []),',
     '.I32Const(1),\n          .If(.None, [.I32Const(1), .Return], []),'),
    ('a last leaf that is not full does not matter', ARR, '.LocalGet(2),\n      .I32Const(rt_MASK),\n      .I32And,\n      answer_no,', ''),
    ('a full tree gets no new level', ARR, '.concat(is_full_tree(1, 2))\n      .concat([\n        .If(.None, higher, []),',
     '.concat(['),
    ('a leaf goes where the one before is', ARR, '.LocalGet(2),\n        .I32Const(rt_BF),\n        .I32Add,\n        .LocalGet(1),\n        .LocalGet(0),',
     '.LocalGet(2),\n        .LocalGet(1),\n        .LocalGet(0),'),
    ('the level of a higher tree is that of the old one', ARR,
     '.StructNew(t_VEC_INTERNAL),\n    .LocalGet(1),\n    .I32Const(rt_BITS),\n    .I32Add,\n    .Return,', '.StructNew(t_VEC_INTERNAL),\n    .LocalGet(1),\n    .Return,'),
    # Joined vectors have too many small nodes, or a level that they don't need
    ('small nodes beside each other are never joined', ARR,
     '      .Block("brk", .None, [.Loop("lp", .None, step)]),\n      .LocalGet(p_count),', '      .LocalGet(p_count),'),
    ('a root with few grandchildren stays', ARR,
     '              .LocalGet(l_count),\n              .I32Const(rt_ROOT_FILL),\n              .I32GtS,\n              .BrIf("brk"),\n              .I32Const(0),',
     '              .Br("brk"),\n              .I32Const(0),'),
]

if __name__ == '__main__':
    sys.exit(compiler_mistakes.main(__doc__, SUITES, MISTAKES))
