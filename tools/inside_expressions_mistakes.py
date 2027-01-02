#!/usr/bin/env python3
"""Checks that the tests notice mistakes in what an editor finds inside of expressions.

    python3 tools/inside_expressions_mistakes.py [--compiler TWK] [--jobs N] [NAME ...]

Each mistake is one change in a copy of the compiler: a part that `fold_parts` or `fold_stmt` leaves out, or a query that does
not ask the parts. NAME chooses the mistakes whose name contains it. See `compiler_mistakes.py`.
"""
import sys

sys.dont_write_bytecode = True
import compiler_mistakes

AST = 'compiler/ast.tw'
FIND = 'compiler/query/find_inside.tw'
FOLDING = 'compiler/query/folding_range.tw'
HINTS = 'compiler/query/inlay_hints.tw'
DEFINITION = 'compiler/query/definition.tw'
COMPLETION = 'compiler/query/completion.tw'
SIGNATURE = 'compiler/query/signature_help.tw'
WALK = 'compiler/query/ast_walk.tw'
PATH = 'compiler/query/ast_path.tw'

SUITES = ['lsp_definition', 'lsp_hover', 'tests/programs/inside_expressions.tw', 'compiler/query/ast_path.tw']

# Name, file, the text to change, and what it becomes.
MISTAKES = [
    # A part is left out
    ('interpolations have no parts', AST, '.Interpolation(e) => on_expr(cur, e)', '.Interpolation(_) => cur'),
    ('arguments with names have no parts', AST,
     '.Call(callee, args, _) => args.fold(on_expr(acc, callee), on_expr),',
     '.Call(callee, args, names) => case names {\n      .Some(_) => on_expr(acc, callee),\n      .None => args.fold(on_expr(acc, callee), on_expr),\n    },'),
    ('tuples have no parts', AST, '.Tuple(elems) => elems.fold(acc, on_expr),\n    .Record', '.Tuple(_) => acc,\n    .Record'),
    ('records have no parts', AST, '.Record(entries) => entries.fold(acc, on_entry)', '.Record(_) => acc'),
    ('named records have no parts', AST, '.NamedRecord(_, entries) => entries.fold(acc, on_entry)',
     '.NamedRecord(_, _) => acc'),
    ('variants have no parts', AST, '.Variant(_, args) => args.fold(acc, on_expr)', '.Variant(_, _) => acc'),
    ('an index has no parts', AST, 'on_expr(on_expr(acc, base), idx)', 'on_expr(acc, base)'),
    ('conditions of `cond` are left out', AST,
     'on_expr(fold_optional(arm.condition, cur, on_expr), arm.body)', 'on_expr(cur, arm.body)'),
    ('a binding of several names has no parts', AST, '.LetPattern(lp) => on_expr(acc, lp.value)', '.LetPattern(_) => acc'),
    ('`defer` has no parts', AST, '.Defer(ds) => on_expr(acc, ds.expr)', '.Defer(_) => acc'),
    ('statements are not searched', FIND, 'stmt.fold_stmt(.None, unless_found(ask_expr)',
     'stmt.fold_stmt(.None, fn(found, _) { found }'),
    # A query does not ask, or asks too much
    ('nothing in parts can be folded', FOLDING, 'expr.fold_parts(found, add_expr, add_block)', 'found'),
    ('closures cannot be folded', FOLDING, '.Closure(_, _, _) => true', '.Closure(_, _, _) => false'),
    ('no hints in parts', HINTS, '  expr.fold_parts(\n    acc,\n    fn(cur, e) { ctx.add_expr(cur, e) }',
     '  expr.fold_parts(\n    acc,\n    fn(cur, _) { cur }'),
    ('a binding with a type is not searched', DEFINITION, '.Let(ls) => find_annotation(ls.ty, offset)', '.Let(_) => .None'),
    ('a binding of several names with a type is not searched', DEFINITION,
     '.LetPattern(lp) => find_annotation(lp.ty, offset)', '.LetPattern(_) => .None'),
    ('the types of host functions are not searched', DEFINITION,
     '.ExternFunction(decl) => find_type_ref_in_signature(decl.params, decl.return_type, offset)',
     '.ExternFunction(_) => .None'),
    ('the result of a closure is not searched', DEFINITION, 'find_type_ref_in_signature(params, ret, offset)',
     'find_type_ref_in_signature(params, .None, offset)'),
    ('patterns with unknown values are not searched', DEFINITION,
     'fn(arm) { find_pattern_variant_in_pattern(arm.pattern, offset, scrutinee) }', 'fn(_) { .None }'),
    ('the outer `case` counts', COMPLETION, '.Case(scrutinee, arms, _) => .Some(.{ scrutinee, arms })',
     '.Case(scrutinee, arms, _) => .Some(.{ scrutinee, arms: arms.slice(0, 0) })'),
    ('the function of a call counts as its arguments', SIGNATURE, 'if offset > callee.span.end() {', 'if true {'),
    ('a pattern counts as its value', WALK, '.Some(.PatternNode(arm.pattern, .Some(scrutinee)))', '.None'),
    ('the path leaves arms out', PATH, '[NodeRef.Arm(arm)].concat(inner)', 'inner'),
    ('the path skips values of `case`', PATH, '.Case(scrutinee, arms, _) => path_in_expr(scrutinee, offset)',
     '.Case(_, arms, _) => find_map([], fn(_: Int) Vector<NodeRef>? { .None })'),
]

if __name__ == '__main__':
    sys.exit(compiler_mistakes.main(__doc__, SUITES, MISTAKES))
