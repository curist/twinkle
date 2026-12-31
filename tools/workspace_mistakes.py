#!/usr/bin/env python3
"""Checks that the tests notice mistakes in the analysis of several programs together.

    python3 tools/workspace_mistakes.py [--compiler TWK] [--jobs N] [NAME ...]

Each mistake is one change in a copy of the compiler. One of the suites below has to fail with it. NAME chooses the mistakes whose
name contains it. See `compiler_mistakes.py`.
"""
import sys

sys.dont_write_bytecode = True
import compiler_mistakes

ANALYZE = 'compiler/query/analyze.tw'
CLASHES = 'compiler/query/method_clashes.tw'
PROGRAMS = 'compiler/query/programs.tw'
SERVER = 'lib/lsp/server_core.tw'
DIAGNOSTICS = 'compiler/query/diagnostics.tw'
FILES = 'compiler/query/files.tw'

SUITES = ['one_workspace', 'modules_in_parts']

# Name, file, the text to change, and what it becomes.
MISTAKES = [
    # What it costs
    ('the server analyzes each entry alone', SERVER,
     '''    done := state.checked_programs(
      root,
      entries.concat(docs.map(fn(doc) { doc.uri })),
      progress,
      is_outdated,
    )
''', '''    done := state.checked_programs(root, docs.map(fn(doc) { doc.uri }), progress, is_outdated)
    for entry in entries {
      state.query_cache = done.cache
      done.cache = state.checked_programs(root, [entry], progress, is_outdated).cache
    }
'''),
    ('a file is read for each entry', FILES,
     'wave := entries\n', 'wave := entries\n  for path in entries { reader.note(.Loading, path) }\n'),
    # Which programs a broken file stops
    ('a broken file stops all programs', ANALYZE,
     '}.without(disc.failed)', '}.without(if disc.failed.len() > 0 { canonicals.fold(disc.failed, fn(all, m) { all.set(m, true) }) } else { disc.failed })'),
    ('modules of stopped programs are checked', PROGRAMS,
     'p.units = .filter(fn(members) { kept.has(members[0]) })', 'p.units = .filter(fn(members) { !others.has(members[0]) })'),
    ('one program tells of a file that cannot be read', ANALYZE,
     'for user in programs.first_users(canonical) {', 'for user in programs.first_users(canonical).slice(0, 1) {'),
    # Methods of the same name
    ('programs do not matter for methods', CLASHES,
     'told := before\n', 'told := before\n    if others_with(interfaces, module, method.tid, method.name).len() > 0 and programs.entries.len() > 1 {\n      errors = .append(duplicate_method(method, module))\n    }\n'),
    ('a clash counts in all programs', CLASHES,
     'lost.len() == 0 or programs.entries_with([module]).any(fn(entry) { !lost.has(entry) })', 'lost.len() == 0'),
    ('a clash does not go on to importers', CLASHES,
     'imports.fold(Dict.new(), fn(all, module) { joined(all, c.lost_for(module).keys()) })', 'Dict.new()'),
    ('each program tells of all modules with the method', CLASHES,
     '!told.has(entry) and !not_there.has(entry)', 'true or not_there.has(entry)'),
    ('a program with a clash still has its other errors', ANALYZE,
     'state.interfaces.has(entry) and !state.clashes.breaks(entry)', 'state.interfaces.has(entry)'),
    # Errors that depend on the program
    ('functions count in the first entry only', ANALYZE,
     'for entry in programs.entries {\n    used', 'for entry in programs.entries.slice(0, programs.entries.len().min(1)) {\n    used'),
    ('statements count in wrong programs too', ANALYZE,
     'failing.filter(fn(path) { modules.has(path) })', 'failing.filter(fn(_) { modules.len() >= 0 })'),
    ('the place of an error in a circle is that of the first program', ANALYZE,
     'if members != unit.members {', 'if false {'),
    # The server
    ('an open file outside of the entries is left out', SERVER,
     'entries.concat(docs.map(fn(doc) { doc.uri })),', 'entries,'),
    ('an outdated check goes on', DIAGNOSTICS,
     '.with_end(is_outdated)', '.with_end(fn() { false })'),
]

if __name__ == '__main__':
    sys.exit(compiler_mistakes.main(__doc__, SUITES, MISTAKES))
