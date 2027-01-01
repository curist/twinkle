#!/usr/bin/env python3
"""Checks that the tests notice mistakes in what `twk build --native` says when the C compiler or the linker fails.

    python3 tools/native_failures_mistakes.py [--compiler TWK] [--jobs N] [NAME ...]

The same tests have to pass without a mistake, or nothing is checked.
"""
import sys

sys.dont_write_bytecode = True
from compiler_mistakes import main

FAILURES = 'lib/native/failures.tw'
BUILD = 'lib/native/build.tw'
DECLARATIONS = 'lib/native/declarations.tw'
TOOLS = 'lib/native/toolchain.tw'

SUITES = [FAILURES, 'native_build']

# Name, file, the text to change, and what it becomes.
MISTAKES = [
    ('a signal is a usual end', FAILURES, 'exit_code > 128 and exit_code < 160', 'false'),
    ('a signal that clang tells about is lost', FAILURES, '["unable to execute command: Killed"]', '["nobody says this"]'),
    ('nobody says that memory may be the reason', FAILURES, 'number == 9 or number == 6', 'false'),
    ('silence is not told', FAILURES, '.None => if said.trim() == "" {', '.None => if false {'),
    ('what the compiler said is left out', FAILURES, '    "${happened}:\\n${said.trim_end()}"', '    "${happened}:"'),
    ('a line of a file counts as a reason', FAILURES, 'is_link or line.starts_with("error: ")', 'true or line.starts_with("error: ")'),
    ('undefined names in a file count as missing in the program', FAILURES, 'is_link and says(["undefined symbol"', 'says(["undefined symbol"'),
    ('the library of clang on a Mac has no name', FAILURES, '("library \'", "\' not found"),', ''),
    ('the library of GNU ld has no name', FAILURES, '("cannot find -l", ":"),', ''),
    ('zig on Linux gets the advice of clang', FAILURES, 'setting.is_alone => [clang_instead, with_c_files],', ''),
    ('a program for another system gets the advice for this one', BUILD, '    system: req.system,\n', '    system: "",\n'),
    ('nobody knows that the program brings its C library', TOOLS, '    tools.is_alone = true\n', ''),
    ('a file of the project has the name of its copy', BUILD, 'u.by_hand.map(fn(file) { Step.OwnFile(file) })', 'u.by_hand.map(fn(_) { Step.File(u.shown_name()) })'),
    ('a missing header does not fit', DECLARATIONS, 'message.ends_with(" file not found")', 'false'),
    ('a header of the project counts as one of the system', FAILURES, 'is_of_runtime and setting.system', 'setting.system'),
    ('a missing header has no advice', BUILD, 'b.setting.help_for_header(done.stderr)', '[]'),
    ('GCC is taken', TOOLS, 'version.contains("Free Software Foundation")', 'false'),
    ('any name is a system', FAILURES, 'if known_processor and known_system {', 'if true {'),
]

if __name__ == '__main__':
    sys.exit(main(__doc__, SUITES, MISTAKES))
