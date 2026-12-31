#!/usr/bin/env python3
"""Checks that the tests notice mistakes in what keeps the C files of a program the same.

    python3 tools/c_files_mistakes.py [--compiler TWK] [--jobs N] [NAME ...]

None of these makes a program wrong. They only make clang compile more, or the program slower, so nothing else would
notice them. The same suites have to pass without a mistake, or nothing is checked.
"""
import sys

sys.dont_write_bytecode = True
from compiler_mistakes import main

IDS = 'compiler/codegen/c/type_ids.tw'
FILES = 'compiler/codegen/c/files.tw'
MODULE = 'compiler/codegen/c/module.tw'

SUITES = ['c_files', 'c_backend']

# Name, file, the text to change, and what it becomes.
MISTAKES = [
    # Ids of types
    ('types get their ids in order', IDS, 'hash := hash_text(family.names.get(name).unwrap())', 'hash := 0'),
    ('a type goes to the place beside the one that is taken', IDS, '(hash >> 32 & room - 1 | 1) * size', 'size'),
    ('a family has exactly the ids that it needs', IDS,
     '.Some(subtypes) => family.room(subtypes, 1),', '.Some(subtypes) => 1 + subtypes.len(),'),
    ('a subtype gets the id of the type above', IDS, 'start + at, size, 1)', 'start + at, size, 0)'),
    ('types of the headers have ids like all others', IDS, 'if ids.same.has(name) {', 'if false {'),
    ('another type can have the id of one of the headers', IDS, 'ids.placed(family, top, 0, ids.count, types_of_headers.len())', 'ids.placed(family, top, 0, ids.count, 0)'),
    # Which functions are in a file
    ('files are cut by their size alone', FILES, 'lines >= least_LINES and chosen < n', 'lines >= least_LINES'),
    ('functions are in the order in which they come', FILES, 'names := functions.keys().sort()', 'names := functions.keys()'),
    ('no function goes with its only user', FILES, 'users[i] >= 0 and goes_with_user(name)', 'false and goes_with_user(name)'),
    ('a function with several users goes with the last', FILES, 'users[i] = if users[i] == nobody {',
     'users[i] = if true {'),
    # What is in it
    ('a file has a list of all types', MODULE, 'lines := declare(ctx, file.uses, own)',
     'lines := declare(ctx, file.uses, own).append("// ${ctx.types.ids.count} ${ctx.types.defs.keys()}")'),
    ('`eq` has the types of the program', 'compiler/codegen/runtime/core.tw',
     '[Instr.LocalGet(0), Instr.LocalGet(1), Instr.Call(eq_record_NAME)]', 'record_eq_dispatch(records).append(.I32Const(0))'),
]

if __name__ == '__main__':
    sys.exit(main(__doc__, SUITES, MISTAKES))
