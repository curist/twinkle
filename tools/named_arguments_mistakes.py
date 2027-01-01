#!/usr/bin/env python3
"""Checks that the tests notice mistakes in how calls with names of arguments are read, checked, compiled and written
(docs/design/named-arguments.md).

    python3 tools/named_arguments_mistakes.py [NAME ...]
"""
import sys

import compiler_mistakes

SUITES = ['tests/programs/named_arguments.tw']
PARSER = 'compiler/parser.tw'
PLACED = 'compiler/placed_arguments.tw'
CHECKER = 'compiler/checker.tw'
CALLS = 'compiler/lower_core/calls.tw'
PRINTER = 'compiler/fmt/printer.tw'
LINT = 'compiler/lint.tw'

MISTAKES = [
    # Which value is for which parameter
    ('the names are ignored', CHECKER,
     '    order = .Some(placed.order)\n', '    order = .None\n'),
    ('the checker sorts the values, and the program does not', CHECKER,
     '      ctx.argument_orders[callee_id] = places\n', '      {}\n'),
    ('all names have to be in the order of the parameters', PLACED,
     'case names.position(fn(n) { n == name.text }) {',
     'case names.position(fn(n) { n == name.text }).filter(fn(i) { i == at }) {'),
    ('the receiver counts as the first argument', PLACED,
     '  first := if params.has_receiver {', '  first := if false {'),
    # When the values are computed
    ('the values are computed in the order of the parameters', CALLS,
     '    .Some(places) => computed_as_written(call, places),', '    .Some(_) => call,'),
    ('the receiver is computed last', CALLS,
     '  for i in written {', '  for i in written.slice(before, written.len()).concat(written.slice(0, before)) {'),
    # What is refused
    ('an argument without a name can follow one with a name', PLACED,
     '          is_named => {', '          false => {'),
    ('a second value replaces the first', PLACED,
     '      .Some(i) => if places[i] < 0 {', '      .Some(i) => if true {'),
    ('a wrong name makes the others count as missing', PLACED,
     '      .None => {\n        has_wrong_name = true\n', '      .None => {\n'),
    ('names for a function value are ignored', CHECKER,
     'cur_diags = .concat(placed_arguments.refused(arguments, .OfValue(.{ function })))', '{}'),
    ('names for a method of a bound are ignored', CHECKER,
     'diags: placed_arguments.refused(args, .OfBound(.{ method }))', 'diags: []'),
    ('names in a variant are ignored', PARSER,
     '      .Some(name) => if of_variant {', '      .Some(name) => if false {'),
    # How it is written
    ('a short name is not read', PARSER,
     '    .RParen => {},\n    .Eof => {},', '    .Eof => {},'),
    ('the formatter drops the names', PRINTER,
     '    .Some(name) => name.text,\n    .None => return format_expr(arg.value, tm),',
     '    _ => return format_expr(arg.value, tm),'),
    ('the formatter keeps a name that is there twice', PRINTER,
     '  if arg.value.kind == .Ident(name) {', '  if false {'),
    ('the linter takes a short name for the value alone', LINT,
     '      .Some(n) => n.is_short and n.text == name,', '      .Some(_) => false,'),
    ('the linter wants a method call although the first value has a name', CHECKER,
     ' or args[0].name.is_some() {', ' {'),
]

if __name__ == '__main__':
    sys.exit(compiler_mistakes.main(__doc__, SUITES, MISTAKES))
