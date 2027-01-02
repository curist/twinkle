#!/usr/bin/env python3
"""Checks that the tests notice mistakes in how calls with names of arguments are read, checked, compiled and written
(docs/design/named-arguments.md).

    python3 tools/named_arguments_mistakes.py [NAME ...]
"""
import sys

import compiler_mistakes

SUITES = ['tests/programs/named_arguments.tw', 'tests/programs/named_arguments_in_editor.tw',
          'tests/programs/lint_fix.tw', 'tests/programs/unnamed_bool.tw']
PARSER = 'compiler/parser.tw'
PLACED = 'compiler/placed_arguments.tw'
CHECKER = 'compiler/checker.tw'
CALLS = 'compiler/lower_core/calls.tw'
PRINTER = 'compiler/fmt/printer.tw'
LINT = 'compiler/lint.tw'
UNNAMED = 'compiler/unnamed_bool.tw'
WRITTEN = 'compiler/query/written_arguments.tw'
SIGNATURE = 'compiler/query/signature_help.tw'
COMPLETION = 'compiler/query/completion.tw'
HINTS = 'compiler/query/inlay_hints.tw'
PLACES = 'compiler/query/occurrence_build.tw'
RENAME = 'compiler/query/rename.tw'
RENAME_CHECK = 'compiler/query/rename_check.tw'
SERVER = 'lib/lsp/server_core.tw'

MISTAKES = [
    # Which value is for which parameter
    ('the names are ignored', CHECKER,
     '      order = .Some(placed.order)\n', '      order = .None\n'),
    ('the checker sorts the values, and the program does not', CHECKER,
     '    .Some(places) => ctx.argument_orders = match_order(ctx.argument_orders, callee_id, places),',
     '    .Some(places) => {},'),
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
     'cur_diags = .concat(placed_arguments.refused(names, .OfValue(.{ function })))', '{}'),
    ('names for a method of a bound are ignored', CHECKER,
     'diags: placed_arguments.refused(names, .OfBound(.{ method }))', 'diags: []'),
    ('names in a variant are ignored', PARSER,
     '      .Some(named) => if of_variant {', '      .Some(named) => if false {'),
    # How it is written
    ('a short name is not read', PARSER,
     '    .RParen => {},\n    .Eof => {},', '    .Eof => {},'),
    ('the formatter drops the names', PRINTER,
     '    .Some(named) => named.text,\n    .None => return format_expr(value, tm),',
     '    _ => return format_expr(value, tm),'),
    ('the formatter keeps a name that is there twice', PRINTER,
     '  if value.kind == .Ident(name) {', '  if false {'),
    ('the linter takes a short name for the value alone', LINT,
     'if arg.is_short and arg.text == name {', 'if false {'),
    ('the linter wants a method call although the first value has a name', CHECKER,
     ' or named_argument_at(names, 0).is_some() {', ' {'),
    # What is meant by a name that does not exist
    ('a name that is not similar gets no proposal although only one parameter is left', PLACED, 'if open.len() == 1 {', 'if false {'),
    ('a parameter is proposed that has its value', PLACED, '.filter(fn(name) { !written.contains(name) })', ''),
    ('one is proposed that has a value without a name', PLACED, 'names.drop(without_name)', 'names'),
    # The lint rule for `true` and `false`
    ('a type parameter that is a `Bool` is reported', UNNAMED,
     'if is_literal and called.sig.params[first + i] == .Bool {', 'if is_literal {'),
    ('a single argument is reported', UNNAMED, 'args.len() < 2 or ', ''),
    ('the arguments after it get no names', UNNAMED, 'collect at in i..unnamed {', 'collect at in i..(i + 1) {'),
    ('the receiver has a name too', UNNAMED, 'called.sig.param_names.drop(first)', 'called.sig.param_names'),
    ('defaults are not read', UNNAMED,
     'decl.default_values().fold(found, fn(acc, e) { in_expr(checked, acc, e) })', 'found'),
    # In an editor
    ('the parameter at the cursor is counted, whatever its name', WRITTEN,
     '      found.name = arg.name\n', ''),
    ('a comma in a nested call separates arguments', WRITTEN,
     '    if !is_last and (depth > 1 or tok.kind != .Comma) {',
     '    if !is_last and tok.kind != .Comma {'),
    ('a name is offered within an argument', WRITTEN,
     'arg.name.is_none() and offset - start <= arg.first_end', 'true'),
    ('names that are written already are offered', SIGNATURE,
     'call.argument.other_names.contains(name)', 'false'),
    ('a method is unknown until its call is complete', CHECKER,
     '    .Some(meta) => ctx.method_calls[callee_id] = meta,',
     '    .Some(meta) => if args.len() == params.len() { ctx.method_calls[callee_id] = meta },'),
    ('names are offered that do not begin like the word', COMPLETION,
     '    if !name.starts_with(prefix) {\n      continue\n    }\n\n    .{ label: "${name}:"',
     '    .{ label: "${name}:"'),
    ('a hint repeats the name', HINTS,
     '    if named_argument_at(names, i).is_some() {', '    if false {'),
    ('the name of an argument is no use of the parameter', PLACES,
     '  case ctx.parameter_key(callee, name.text) {',
     '  case ctx.parameter_key(callee, name.text).filter(fn(_) { false }) {'),
    ('a rename takes the value of a short name away', RENAME,
     '    .ShorthandName => "${new_name}: ${loc.name}",', '    .ShorthandName => new_name,'),
    ('a rename leaves a second colon', RENAME,
     '  if next.kind == .Colon {', '  if false {'),
    ('a rename does not look at the types of its file', SERVER,
     '\n    and !query_rename.needs_types(local_warm.snap, offset) {', ' {'),
    ('calls with an unknown name are left alone', RENAME_CHECK,
     '      if names_argument(toks, i) {\n        return true\n      }\n', ''),
    ('the name of a field counts as that of an argument', RENAME_CHECK,
     '    if depth < 0 {\n      return false\n    }', '    if depth < 0 {\n      return true\n    }'),
]

if __name__ == '__main__':
    sys.exit(compiler_mistakes.main(__doc__, SUITES, MISTAKES))
