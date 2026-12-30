#!/usr/bin/env python3
"""Checks that the tests notice mistakes in how `twk build --native` keeps compiled files.

    python3 tools/native_store_mistakes.py [--compiler TWK] [--jobs N] [NAME ...]

With most of these a build takes an old file for a changed one, which nobody would see until a program does something wrong.
The same suite has to pass without a mistake, or nothing is checked.
"""
import sys

sys.dont_write_bytecode = True
from compiler_mistakes import main

BUILD = 'lib/native/build.tw'
STORE = 'lib/native/store.tw'
TOOLS = 'lib/native/toolchain.tw'
RUNTIME = 'lib/native/runtime.tw'

SUITES = ['native_build']

# Name, file, the text to change, and what it becomes.
MISTAKES = [
    # Each part of the key
    ('the options are not in the key', BUILD, '      store.key(tools.options),\n', ''),
    ('what a file in an option has in it is not in the key', BUILD, '      store.key(tools.options.map(content_behind)),\n', ''),
    ('the version of the compiler is not in the key', TOOLS, 'identity: [version, file]', 'identity: [file]'),
    ('the file of the compiler is not in the key', TOOLS, 'identity: [version, file]', 'identity: [version]'),
    ('the path of the compiler is not in the key', BUILD, 'store.key(tools.words)', '""'),
    ('the machine is not in the key', BUILD, '      tools.system,\n', ''),
    ('variables are not in the key', BUILD, 'store.key(variables_of_COMPILERS.map(fn(name) { req.variable(name) }))', '""'),
    ('headers are not in the key', BUILD, '.concat(headers.map(fn(f) { store.key([f.name, f.text]) }))', ''),
    ('the text is not in the key', BUILD, 'key: store.key([b.common, f.name, f.text])', 'key: store.key([b.common, f.name])'),
    ('the name is not in the key', BUILD, 'key: store.key([b.common, f.name, f.text])', 'key: store.key([b.common, f.text])'),
    ('what C by hand includes is not in the key', BUILD, 'key: store.key([b.common, name, hash])', 'key: store.key([b.common, name])'),
    # Files in the store
    ('half an object is kept', BUILD, '  if done.exit_code != 0 {\n    return .Err("the C compiler does not accept ${u.name}',
     '  _ := b.kept.put(u.key, b.in_folder(object), b.folder)\n  if done.exit_code != 0 {\n    return .Err("the C compiler does not accept ${u.name}'),
    ('nothing is kept', BUILD, '  try b.kept\n    .put(', '  if false {\n    return .Err("")\n  }\n  _ := b.kept\n    .put('),
    ('using an object does not count', STORE, '      _ := fs.touch(kept)\n', ''),
    ('the newest goes first', STORE, 'Int.compare(b.modified, a.modified)', 'Int.compare(a.modified, b.modified)'),
    ('there is no limit', STORE, 'if all > store.most_mb << 20', 'if false'),
    ('folders of other builds go', STORE, ' and now - info.modified > seconds_in_DAY', ''),
    ('folders of builds stay', BUILD, '  store.remove_all(folder)\n', ''),
    ('files that are not used are linked too', BUILD, 'f.name.ends_with(".c") })\n', 'f.name.starts_with("t") })\n'),
    # The program
    ('files are in the order of the compiler', BUILD, 'units = .sort_by(fn(x, y) { String.compare(x.name, y.name) })', 'units = units'),
    ('zig makes programs for one distribution', TOOLS, 'if is_zig and req.system == ""', 'if false'),
    ('zig checks nothing without a word', TOOLS, 'checked("") {', 'false {'),
]

if __name__ == '__main__':
    sys.exit(main(__doc__, SUITES, MISTAKES))
