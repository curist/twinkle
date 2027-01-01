#!/usr/bin/env python3
"""Checks that the tests notice mistakes in the names that things get in the compiled output.

    python3 tools/symbol_names_mistakes.py [--compiler TWK] [--jobs N] [NAME ...]

For `symbol_names.tw`, for where the types of a program come from, and for the check of the linker that
no two things have the same name. The same suites have to pass without a mistake, or nothing is checked.
"""
import sys

sys.dont_write_bytecode = True
from compiler_mistakes import main

NAMES = 'compiler/symbol_names.tw'
LINKER = 'compiler/codegen/linker.tw'

SUITES = ['symbol_names', 'compiler/codegen/linker.tw']

# Name, file, the text to change, and what it becomes.
MISTAKES = [
    # What tells things apart
    ('functions without a name share one', NAMES, '"${outer}.fn${n}"', '"${outer}.fn"'),
    ('a module is named by the last part of its path', NAMES,
     '"${place}${escape(rel.strip_suffix(".tw").unwrap_or(rel))}"',
     '"${place}${escape(rel.strip_suffix(".tw").unwrap_or(rel).split("/").last().unwrap())}"'),
    ('a constant is named by its kind', NAMES, 'hash_text(content)', 'hash_text(kind)'),
    ('characters are not escaped', NAMES, 'if is_plain(b) {', 'if is_plain(b) or b != \' \' {'),
    ('the linker keeps one of two things with the same name', LINKER,
     'errors = .concat(duplicate_names(names))', 'errors = errors'),
    # What does not belong in a name
    ('the number of a type is in its name', NAMES, '.Some(origin) => origin,', '.Some(origin) => "${origin}${tid.id}",'),
    ('the folder of the project is in a name', NAMES, '.Extern(rel) => ("@extern/", rel)', '.Extern(_) => ("@extern/", file)'),
    # Where the types come from
    ('the types are those that the first module knows', 'compiler/module_compiler.tw',
     'program_env(state.shared_env, ', 'program_env(result.env, '),
]

if __name__ == '__main__':
    sys.exit(main(__doc__, SUITES, MISTAKES))
