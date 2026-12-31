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
    ('the options are not in the key', BUILD, ' store.key(options),', ''),
    ('what a file in an option has in it is not in the key', BUILD, ' store.key(options.map(content_behind)),', ''),
    ('the version of the compiler is not in the key', TOOLS, 'identity: [version, file_of(words[0])]', 'identity: [file_of(words[0])]'),
    ('the file of the compiler is not in the key', TOOLS, 'identity: [version, file_of(words[0])]', 'identity: [version]'),
    ('the version of zig is not in the key', TOOLS, 'identity: [try value("version"), ', 'identity: ['),
    ('the zig behind the one that was started is not in the key', TOOLS, ', behind, file_of(behind)]', ']'),
    ('an answer of zig that is missing is an empty one', TOOLS, """.ok_or(
      "'${asked.join(" ")}' does not say its ${name}. Is this a zig that is too old? CC can name another compiler",
    )""", '.or_else(fn() { .Some("") }).ok_or("")'),
    ('the path of the compiler is not in the key', BUILD, 'store.key(tools.words)', '""'),
    ('the machine is not in the key', BUILD, '      tools.system,\n', ''),
    ('variables are not in the key', BUILD, 'store.key(variables_of_COMPILERS.map(fn(name) { req.variable(name) }))', '""'),
    ('headers are not in the key', BUILD, 'store.key([f.name, f.hash])', '""'),
    ('the text is not in the key', BUILD, 'key: store.key([b.common, b.steps(kind), f.name, f.hash])', 'key: store.key([b.common, b.steps(kind), f.name])'),
    ('the name is not in the key', BUILD, 'key: store.key([b.common, b.steps(kind), f.name, f.hash])', 'key: store.key([b.common, b.steps(kind), f.hash])'),
    ('what C by hand includes is not in the key', BUILD, 'b.steps(kind), name, hash])', 'b.steps(kind), name])'),
    ('the version of the tables is not in the key', BUILD, '    .Traced => b.tables,\n    _ => "",\n', '    _ => "",\n'),
    ('the version of the tables is in every key', BUILD, '    .Traced => b.tables,\n    _ => "",\n', '    _ => b.tables,\n'),
    ('what happens to a file is not in the key', BUILD, 'b.steps(kind), f.name', 'f.name'),
    # Functions of C libraries
    ('headers around calls are not in the key', BUILD, '=> .Calls,\n', '=> .Plain,\n'),
    ('headers of the project are nowhere', BUILD, '["-iquote", b.project]', '[]'),
    ('all files get the folder of the project', BUILD, '.concat(["-I."]).concat(words)', '.concat(["-I.", "-iquote", b.project]).concat(words)'),
    ('errors of declarations stay in C', BUILD, '      .Calls => b.declaration_errors(u.shown_name(), done.stderr),\n', ''),
    ('libraries come after those that they need', BUILD,
     'req.link_options.concat(["-lm", "-lpthread"])', '["-lm", "-lpthread"].concat(req.link_options)'),
    # Files in the store
    ('half an object is kept', BUILD, '  messages = .concat(try b.compile(u, options, ["-c", source, "-o", object]))\n',
     '  compiled := b.compile(u, options, ["-c", source, "-o", object])\n  _ := b.kept.put(u.key, b.in_folder(object), b.folder)\n  messages = .concat(try compiled)\n'),
    ('nothing is kept', BUILD, '.put(u.key, b.in_folder(object), b.folder)', '.put("${u.key} ", b.in_folder(object), b.folder)'),
    ('using an object does not count', STORE, '      _ := fs.touch(kept)\n', ''),
    ('the newest goes first', STORE, 'b.modified.compare(a.modified)', 'a.modified.compare(b.modified)'),
    ('there is no limit', STORE, 'if all > store.most_mb << 20', 'if false'),
    ('folders of other builds go', STORE, ' and now - info.modified > seconds_in_DAY', ''),
    ('folders of builds stay', BUILD, '  defer fs.remove_all(folder)\n', ''),
    # Traces
    ('functions get no tables', BUILD, '    b.tables != "" and f.text', '    false and f.text'),
    ('functions get tables without traces', BUILD, '    b.tables != "" and f.text', '    f.text'),
    ('what shows errors is compiled like the program', BUILD, 'b.unit(.Renderer, f)', 'b.unit(.Plain, f)'),
    ('what shows errors gets the options of the program', BUILD, 'b.tools.always.concat(options_for_RENDERER)', 'b.tools.options.concat(options_for_RENDERER)'),
    ('the C of what shows errors is made each time', BUILD, '  _ := b.kept.put_text(key_of_list(own), as_list(files), b.folder)\n', ''),
    ('the C that a compiler has in itself is that of an older one', BUILD, 'store.key([own.name, own.compiler])', 'store.key([own.name])'),
    ('the collector and what shows errors are taken for the same', BUILD, 'store.key([own.name, own.compiler])', 'store.key([own.compiler])'),
    # Texts that a build knows by their hash
    ('a text of the store is not compared with its hash', BUILD, 'if store.hash(text) == hash {', 'if true {'),
    ('a text that is damaged or gone is made each time', BUILD, 'case b.make_files(own).find(', 'case own.files().map(as_source).find('),
    ('a list with other hashes counts', BUILD, 'if store.hash(lines) != text.slice(0, end) {', 'if false {'),
    ('a file of the runtime has the hash of something else', RUNTIME, 'core_lib.hash(file).unwrap()', 'store.hash(file)'),
    ('debuggers get no lines', BUILD, 'table_name(path.stem(u.name)), b.debugger)', 'table_name(path.stem(u.name)), false)'),
    # The program
    ('a kept program is linked each time', BUILD, 'req.out == .Kept and', 'false and'),
    ('files are not in the key of a program', BUILD, '        store.key([u.name, u.key])\n', '        store.key([u.name])\n'),
    ('how it is linked is not in the key of a program', BUILD, ' store.key(b.last_words(req))]', ']'),
    ('nobody links again for a library', BUILD, '  req.link_options.is_empty()\n', '  true\n'),
    ('using a program does not count', STORE, 'fs.touch(store.program_path(key)).is_ok()', 'fs.exists(store.program_path(key))'),
    ('programs stay for ever', STORE, ' or entry.name.ends_with(end_of_PROGRAMS)', ''),
    ('a store without room has no program to start', BUILD,
     '      b.kept.clean(b.folder)\n      try b.kept.put_program(key, b.in_folder(linked_program))\n',
     '      kept := try b.kept.put_program(key, b.in_folder(linked_program))\n      b.kept.clean(b.folder)\n      kept\n'),
    ('messages have folders that are gone', BUILD, '  done.stderr = .replace("${b.folder}/", "")\n', ''),
    ('files are in the order of the compiler', BUILD, '  units = .sort_by(fn(x, y) { x.name.compare(y.name) })\n', ''),
    ('zig makes programs for one distribution', TOOLS, 'if is_zig and req.system == ""', 'if false'),
    ('zig checks nothing without a word', TOOLS, '(checked("address") or checked("thread"))', 'false'),
    ('the clang of this system compiles for another one', TOOLS, 'req.system == "" and (checked(', '(checked('),
]

if __name__ == '__main__':
    sys.exit(main(__doc__, SUITES, MISTAKES))
