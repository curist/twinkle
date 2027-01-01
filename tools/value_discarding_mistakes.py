#!/usr/bin/env python3
"""Checks that the test suite notices mistakes in how values are dropped (docs/spec.md, "Value discarding").

    python3 tools/value_discarding_mistakes.py [NAME ...]
"""
import sys

import compiler_mistakes

SUITES = ['tests/programs/value_discarding.tw', 'tests/programs/unused_values.tw', 'tests/programs/lint_command.tw']
CHECKER = 'compiler/checker.tw'
LOWER = 'compiler/lower_core.tw'
UNUSED = 'compiler/unused_values.tw'

MISTAKES = [
    # What is evaluated
    ('a dropped value is not evaluated', LOWER,
     '[.Expr(.{ expr, span: expr.span })],', '[],'),
    ('a dropped value is evaluated twice', LOWER,
     '[.Expr(.{ expr, span: expr.span })],',
     '[.Expr(.{ expr, span: expr.span }), .Expr(.{ expr, span: expr.span })],'),
    ('the value stays instead of being dropped', CHECKER,
     '    ctx.dropped[expr.id] = true\n', '    {}\n'),
    # Where a value is dropped
    ('a body with a result of unknown type drops its value', CHECKER,
     '  if ret != .Void {', '  if ret != .Void and !is_meta_var(ret) {'),
    ('no body drops its value', CHECKER,
     '  if ret != .Void {', '  if true {'),
    ('a type parameter that is Void asks to drop', CHECKER,
     '    .Void => .MetaVar(found_void),', '    .Void => .Void,'),
    ('a dropped if keeps the values of its branches', CHECKER,
     'return then_r.ctx.synth_for(else_e, value_use, then_r.diags)',
     'return then_r.ctx.synth_for(else_e, .Kept, then_r.diags)'),
    ('a dropped cond keeps the values of its arms', CHECKER,
     'joined = .join_arm(joined.ctx.synth_for(arm.body, value_use, joined.diags), arm.span)',
     'joined = .join_arm(joined.ctx.synth_for(arm.body, .Kept, joined.diags), arm.span)'),
    ('a dropped case keeps the values of its arms', CHECKER,
     'body_r := pr.ctx.synth_for(arm.expr, value_use, pr.diags)',
     'body_r := pr.ctx.synth_for(arm.expr, .Kept, pr.diags)'),
    ('a dropped block keeps its value', CHECKER,
     'r := cur_ctx.synth_for(tail_expr, value_use, cur_diags)',
     'r := cur_ctx.synth_for(tail_expr, .Kept, cur_diags)'),
    ('every case drops the values of its arms', CHECKER,
     'body_r := pr.ctx.synth_for(arm.expr, value_use, pr.diags)',
     'body_r := pr.ctx.synth_for(arm.expr, .Dropped, pr.diags)'),
    # What is said about it
    ('a dropped Result is not reported', CHECKER,
     'if !value_use.is_deferred() and !r.ctx.is_cell_update(expr) {', 'if false {'),
    ('what Cell.update gives back is reported', CHECKER,
     '!value_use.is_deferred() and !r.ctx.is_cell_update(expr)', '!value_use.is_deferred()'),
    ('a Result that is the value of a defer is reported', CHECKER,
     'if !value_use.is_deferred() and !r', 'if !r'),
    ('nothing in a defer is reported', CHECKER,
     'if !value_use.is_deferred() and !r', 'if ctx.boundary.kind != .Defer and !r'),
    ('a deferred if without else counts as another statement', CHECKER,
     'value_use = .of_half(s, .If)\n  }',
     'value_use = .of_half(s, .If)\n  } else if else_expr.is_none() and value_use.is_deferred() {\n    value_use = .Dropped\n  }'),
    ('a deferred cond without a last arm counts as another statement', CHECKER,
     'value_use = .of_half(s, .Cond)\n  }',
     'value_use = .of_half(s, .Cond)\n  } else if !has_default and value_use.is_deferred() {\n    value_use = .Dropped\n  }'),
    ('a dropped value of unknown type stays unknown', CHECKER,
     '.MetaVar(_) => r.ctx.dropped_types = .append(ty),', '.MetaVar(_) => {},'),
    ('an error in a dropped value is lost', CHECKER,
     '    r.ctx.unused_values = .append(expr)\n  }\n\n  .{ ty: .Void, ctx: r.ctx, diags: r.diags }',
     '    r.ctx.unused_values = .append(expr)\n  }\n\n  .{ ty: .Void, ctx: r.ctx, diags }'),
    # A dropped `Result`
    ('a dropped result is no error', CHECKER,
     'r.ctx.dropped_results[expr.id] = expr.span', '{}'),
    ('the result of a defer is an error', CHECKER,
     'if !value_use.is_deferred() and can_be_result(ty) {', 'if can_be_result(ty) {'),
    ('a result whose type comes later is dropped without an error', CHECKER,
     '    .Result(_, _) => true,\n    .MetaVar(_) => true,', '    .Result(_, _) => true,\n    .MetaVar(_) => false,'),
    # What the linter says of values without an effect
    ('a dropped value is not looked at', CHECKER,
     'r.ctx.unused_values = .append(expr)', '{}'),
    ('a value is reported each time it is checked', UNUSED,
     '    seen[expr.id] = true\n', ''),
    ('a dropped option is reported by both rules', UNUSED,
     'l.rule != "unused-must-use" or !unused.has(l.span.start())', 'true'),
    ('a dropped Void is reported', UNUSED,
     '    .Void => return .None,\n', ''),
    ('only operators are reported', UNUSED,
     'if !changed and !ctx.has_no_effect(expr) and !ctx.only_computes(expr) {', 'if !changed and !ctx.only_computes(expr) {'),
    ('an operator on a call is not reported', UNUSED,
     'if !changed and !ctx.has_no_effect(expr) and !ctx.only_computes(expr) {', 'if !changed and !ctx.has_no_effect(expr) {'),
    ('an interpolation that can run a function is reported', UNUSED,
     'no_effect(value) and ctx.is_built_in(value)', 'no_effect(value)'),
    ('a comparison that can run a function is reported', UNUSED,
     '.Eq => ctx.is_built_in(left)', '.Eq => true'),
    ('a vector of records counts as built in', UNUSED,
     '.Vector(part) => is_built_in_type(part)', '.Vector(_) => true'),
    ('the right side of `and` is not looked at', UNUSED,
     'computes and no_effect(left) and no_effect(right)', 'computes and no_effect(left)'),
    ('an `and` counts as an operator that only computes', UNUSED,
     '.LogicalAnd => false', '.LogicalAnd => true'),
    ('a division by any number is reported', UNUSED,
     '.Div => is_nonzero_number(right)', '.Div => true'),
    ('a remainder by any number is reported', UNUSED,
     '.Mod => is_nonzero_number(right)', '.Mod => true'),
    ('a division by zero is reported', UNUSED,
     '.IntLit(n) => n != 0,', '.IntLit(_) => true,'),
    ('any call is taken for a variant', UNUSED,
     'and (names_variant(callee)\n', 'and (true\n'),
    ('the parts of a vector are not looked at', UNUSED,
     '.Array(parts) => parts.all(no_effect)', '.Array(_) => true'),
    ('the fields of a record are not looked at', UNUSED,
     'entry.value.map(fn(value) { ctx.has_no_effect(value) }).unwrap_or(true)', 'entry.value.map(fn(_) { true }).unwrap_or(true)'),
    ('an operator at the start of a line is not noticed', UNUSED,
     'if at.after_line_break {', 'if false {'),
    ('an operator in the middle of a line is taken for one at its start', UNUSED,
     'if at.after_line_break {', 'if true {'),
    ('an operator in parentheses is said to begin a line', UNUSED,
     'if ctx.has_parentheses(expr) {', 'if false {'),
    ('a comment before the operator is not skipped', UNUSED,
     "if c != '/' or ctx.source.get(pos + 1) != .Some('/') {", 'if true {'),
    ('a long operand is written out', UNUSED,
     'if text.len() > 30 or text.contains("\\n") {', 'if false {'),
]

if __name__ == '__main__':
    sys.exit(compiler_mistakes.main(__doc__, SUITES, MISTAKES))
