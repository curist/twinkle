#!/usr/bin/env python3
"""Checks that the test suites notice mistakes in how the compiler reads and leaves out test blocks (docs/spec.md, "Test Blocks"),
and in what a `try` does outside of functions.

    python3 tools/test_blocks_mistakes.py [NAME ...]
"""
import sys

import compiler_mistakes

SUITES = [
    'test_blocks',
    'tests/programs/top_level_try.tw',
    'tests/programs/defer_exits.tw',
    'tests/library/errors.tw',
    'lsp_test_blocks',
    'tests/programs/lint_command.tw',
    'lib/debug/demangle.tw',
]
BLOCKS = 'compiler/test_blocks.tw'

MISTAKES = [
    ('a string on the next line starts a test', 'compiler/cursor.tw',
     'begins(next.kind()) and !next.preceded_by_newline()', 'begins(next.kind())'),
    ('an empty name is accepted', 'compiler/parser/test_name.tw',
     'name.trim() == "" =>', 'false =>'),
    ('two tests can have one name', BLOCKS,
     'if seen.has(name) {', 'if false {'),
    ('a value without a name is no statement of its own', BLOCKS,
     '.all(fn(name) { name == "_" })', '.is_empty()'),
    ('imports for tests stay in a program', BLOCKS,
     'used.names.has(name) }) and', 'false }) and'),
    ('an import goes though the rest uses it', BLOCKS,
     ' and !names.any(fn(name) { used.rest.has(name) })', ''),
    ('an import goes though the rest uses an extern block of it', BLOCKS,
     '[imports.module_alias(decl)].concat(used.namespaces(decl))', '[imports.module_alias(decl)]'),
    ('the alias of an imported name is not looked at', BLOCKS,
     'alias.unwrap_or(name)', 'name'),
    ('what only tests use stays in a program', BLOCKS,
     'if from_tests.has(i) and !can_be_used_unseen(module, item) {', 'if false {'),
    ('what is `pub` goes', BLOCKS,
     '.Function(decl) => decl.is_pub\n      or ', '.Function(decl) => '),
    ('a function goes though the rest uses it with a dot', BLOCKS,
     '.concat(at(functions, names[i].behind_dots))', ''),
    ('a function goes though the rest uses it by syntax', BLOCKS,
     '.concat(own_type)', ''),
    ('what the tests lead to is not followed', BLOCKS,
     'next = .concat(uses[i])', '{}'),
    ('an error without a text is accepted', 'compiler/checker.tw',
     '.Report => ErrorDiag.ErrorWithoutText(what)', '.Report => ErrorDiag.CannotInterpolate(what)'),
    ('a function in a test shows its errors', 'compiler/checker.tw',
     '.Function => TryErrors.Returned', '.Function => ctx.boundary.errors'),
    ('a closure ends the program at a `try`', 'compiler/checker.tw',
     '.Function => TryErrors.Returned', '.Function => TryErrors.EndsProgram'),
    ('`.None` can end a program', 'compiler/checker.tw',
     'if ctx.boundary.errors == .EndsProgram {', 'if false {'),
    ('`.None` cannot end a test', 'compiler/checker.tw',
     'if ctx.boundary.errors == .EndsProgram {', 'if true {'),
    ('a `defer` can be left in the middle', 'compiler/checker.tw',
     'if ctx.boundary.kind == .Defer {\n        return ctx.synth_try_in_defer', 'if false {\n        return ctx.synth_try_in_defer'),
    ('`return` leaves a `defer`', 'compiler/checker.tw',
     'if ctx.boundary.kind == .Defer {\n    diags = .append(cannot_jump_out("return"', 'if false {\n    diags = .append(cannot_jump_out("return"'),
    ('`break` leaves a `defer`', 'compiler/checker.tw',
     '  inside.loop_depth = 0\n', ''),
    ('a loop in a `defer` ends the one around it', 'compiler/checker.tw',
     '  r.ctx.loop_depth = ctx.loop_depth\n', ''),
    ('a closure does not return the error', 'compiler/lower_core/closures.tw',
     'ctx.is_outside = false', 'ctx.is_outside = saved_is_outside'),
    ('an error of the library has no text', 'compiler/signatures.tw',
     '"send_error" => .Some("SendError"),\n', ''),
    ('a function that only a test uses is not checked for its types', 'compiler/body_needs.tw',
     'nothing_found(decl.name, decl.test.is_some())', 'nothing_found(decl.name, false)'),
    ('a statement in a module behind the import is not found', 'compiler/query/test_imports.tw',
     'next = .concat(input.dep_plan.dependencies.map(fn(d) { d.canonical_path }))', '{}'),
    ('a module that is loaded anyway is reported', 'compiler/query/test_imports.tw',
     '!loaded.has(other)', 'true'),
    ('a test is offered as a function', 'compiler/query/completion.tw',
     'if name.contains("\\"") {', 'if false {'),
    ('a type ends the name of a test', 'lib/debug/demangle.tw',
     'opening := "::test \\""', 'opening := "::none \\""'),
]

if __name__ == '__main__':
    sys.exit(compiler_mistakes.main(__doc__, SUITES, MISTAKES))
