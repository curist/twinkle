#!/usr/bin/env python3
"""Checks that the tests notice mistakes in how a variant is read without its `Void` payload, and in the text of `Void`.

    python3 tools/void_payload_mistakes.py [--compiler TWK] [--jobs N] [NAME ...]

Each mistake is one change in a copy of the compiler: where `.Ok` is checked, where the payload is put
back, where the arms of a `case` are counted, or where `twk fmt` leaves the payload out. One of the suites
below has to fail with it. NAME chooses the mistakes whose name contains it. See `compiler_mistakes.py`.
"""
import sys

sys.dont_write_bytecode = True
import compiler_mistakes

CHECKER = 'compiler/checker.tw'
COVERAGE = 'compiler/case_coverage.tw'
FMT = 'compiler/fmt/printer.tw'

SUITES = ['tests/programs/void_payload.tw', 'tests/programs/function_value.tw', 'tests/programs/fmt_same_program.tw']

# Name, file, the text to change, and what it becomes.
MISTAKES = [
    # The checker
    ('any payload can be left out', CHECKER,
     'u := ctx.unify(.Void, payload, s, [])\n\n  if u.diags.len() == 0 {',
     'u := ctx.unify(.Void, payload, s, [])\n\n  if true {'),
    ('a payload of an open type stays open', CHECKER,
     'return .{ ctx: u.ctx, diags }\n  }\n\n  ty := ctx.type_as_written', 'return .{ ctx, diags }\n  }\n\n  ty := ctx.type_as_written'),
    ('one of several payloads can be left out', CHECKER,
     'if args.len() == 0 and payloads.len() == 1 {', 'if args.len() == 0 and payloads.len() > 0 {'),
    ('the expected type is not used with the name of the type', CHECKER,
     'pu := ctx.pre_unify_return(ty, expected, s, diags)\n  r := pu.ctx.leave',
     'pu := ctx.pre_unify_return(ty, .None, s, diags)\n  r := pu.ctx.leave'),
    ('no hint where a function is expected', CHECKER,
     '.Some(.Function(_, _)) => return ctx\n', '.Some(.Never) => return ctx\n'),
    ('no hint for a short form where a function is expected', CHECKER,
     'if payload_count > 0 {', 'if false {'),
    # Putting the payload back
    ('an expression gets no payload', 'compiler/lower_core/variants.tw',
     'if args.len() == 0 and variant_field_types(ty, name, ctx.env).len() == 1 {', 'if false {'),
    ('an expression with the name of the type gets no payload', 'compiler/lower_core/records.tw',
     'if variant_field_types(ty, field_name, ctx.env).len() == 1 {', 'if false {'),
    ('empty parentheses after the name of the type give no payload', 'compiler/lower_core/calls.tw',
     'if args.len() == 0 and variant_field_types(ty, field_name, ctx.env).len() == 1 {', 'if false {'),
    ('a pattern gets no payload', 'compiler/lower_core/patterns.tw',
     'if sub_pats.len() == 0 and field_tys.len() == 1 {', 'if false {'),
    # The text of `Void`
    ('Void has no equality', CHECKER, '    .Void => [.Stringify, .Eq],\n', ''),
    ('the text is not found for a type parameter', 'compiler/mono_type.tw',
     '    .Byte => .Some("Byte"),\n    .Void => .Some("Void"),\n', '    .Byte => .Some("Byte"),\n'),
    ('the text is not found for a value', 'compiler/resolver.tw', '    .Void => env.lookup_method("Void", method_name),\n', ''),
    ('the function has no name', CHECKER, '    "Byte",\n    "Void",\n  ]', '    "Byte",\n  ]'),
    # The arms of a `case`
    ('a pattern does not take the values of the variant', COVERAGE,
     'if given.len() == 0 and c.payloads.len() == 1 {', 'if false {'),
    ('an arm that is added names the payload', COVERAGE,
     'if payloads.len() == 1 and c.payloads[0] == .Void {', 'if false {'),
    # The formatter
    ('a comment beside the payload is lost', FMT,
     'if has_comment_in_trivia(tm.tokens[idx].trailing_trivia) {\n      return false\n    }\n\n    idx = .inc()\n\n    if has_comment_in_trivia(tm.tokens[idx].leading_trivia) {',
     'idx = .inc()\n\n    if false {'),
    ('what follows on the line is not looked at', FMT,
     '.LParen => tm.tokens[next].preceded_by_newline,\n    .LBracket => tm.tokens[next].preceded_by_newline,',
     '.LParen => true,\n    .LBracket => true,'),
    ('a method on the next line is not looked at', FMT,
     'and (tm.tokens[next + 1].kind != .Ident or is_upper_name(tm.tokens[next + 1].text)),', ','),
    ('a parenthesis on the next line opens a payload', 'compiler/cursor.tw',
     'c.kind() == .LParen and !c.preceded_by_newline()\n}', 'c.kind() == .LParen\n}'),
    ('any function call without arguments is a variant', FMT,
     '.Field(base, name) => is_upper_name(name) and is_dotted_name(base),', '.Field(base, _) => is_dotted_name(base),'),
]

if __name__ == '__main__':
    sys.exit(compiler_mistakes.main(__doc__, SUITES, MISTAKES))
