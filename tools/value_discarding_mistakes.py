#!/usr/bin/env python3
"""Checks that the test suite notices mistakes in how values are dropped (docs/spec.md, "Value discarding").

    python3 tools/value_discarding_mistakes.py [NAME ...]
"""
import sys

import compiler_mistakes

SUITES = ['value_discarding', 'lint_command']
CHECKER = 'compiler/checker.tw'
LOWER = 'compiler/lower_core.tw'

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
     'if !r.ctx.is_cell_update(expr) {', 'if false {'),
    ('what Cell.update gives back is reported', CHECKER,
     'if !r.ctx.is_cell_update(expr) {', 'if true {'),
    ('a dropped value of unknown type stays unknown', CHECKER,
     '.MetaVar(_) => r.ctx.dropped_types = .append(ty),', '.MetaVar(_) => {},'),
    ('an error in a dropped value is lost', CHECKER,
     '    r.ctx = .maybe_unused_value(expr.span, ty)\n  }\n\n  .{ ty: .Void, ctx: r.ctx, diags: r.diags }',
     '    r.ctx = .maybe_unused_value(expr.span, ty)\n  }\n\n  .{ ty: .Void, ctx: r.ctx, diags }'),
]

if __name__ == '__main__':
    sys.exit(compiler_mistakes.main(__doc__, SUITES, MISTAKES))
