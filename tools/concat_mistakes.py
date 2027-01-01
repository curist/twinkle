#!/usr/bin/env python3
"""Checks that the tests notice mistakes in `+` between values that are not numbers.

    python3 tools/concat_mistakes.py [--compiler TWK] [--jobs N] [NAME ...]

Each mistake is one change in a copy of the compiler: in how the types of the operands are found, or in what the operator
compiles to. One of the tests below has to fail with it. NAME chooses the mistakes whose name contains it. See
`compiler_mistakes.py`.
"""
import sys

sys.dont_write_bytecode = True
import compiler_mistakes

CHECKER = 'compiler/checker.tw'
OPERATORS = 'compiler/lower_core/operators.tw'
CONTRACTS = 'compiler/contracts.tw'

SUITES = ['tests/programs/concat_operator.tw', 'tests/programs/open_operators.tw', 'tests/compiler/first_mistakes.tw']

# Name, file, the text to change, and what it becomes.
MISTAKES = [
    ('numbers satisfy the contract', CHECKER, '.Int => [.Stringify, .Eq, .Ord],', '.Int => [.Stringify, .Eq, .Ord, .Concat],'),
    ('the result tells nothing', CHECKER, 'if is_meta_var(left) and is_meta_var(right) {\n      [ty]', 'if false {\n      [ty]'),
    ('operands of two types are taken', CHECKER,
     'if u.diags.len() > 0 {\n      return before.operands_do_not_fit', 'if false {\n      return before.operands_do_not_fit'),
    ('the contract is not asked for', CHECKER, 'case satisfies_contract(ty, .Concat, ctx) {', 'case satisfies_contract(.String, .Concat, ctx) {'),
    ('short forms are settled before the other operand is known', CHECKER,
     'rr := lr.ctx.synth_operand(rhs, outer, lr.diags)\n\n    return rr', 'rr := lr.ctx.synth(rhs, lr.diags)\n\n    return rr'),
    ('the result has the wrong type', CONTRACTS,
     'method_name: "concat",\n          params: [("value", .Receiver), ("other", .Receiver)],\n          ret: .Receiver,',
     'method_name: "concat",\n          params: [("value", .Receiver), ("other", .Receiver)],\n          ret: .String,'),
    ('the operands are swapped', OPERATORS, '.ContractCall(.Concat, "concat", left, [right])', '.ContractCall(.Concat, "concat", right, [left])'),
    ('the operands of builtin types are swapped', OPERATORS, '.GlobalFunc(id), ty: callee_ty, span: s }, [left, right])', '.GlobalFunc(id), ty: callee_ty, span: s }, [right, left])'),
    ('numbers go by a function', OPERATORS, 'if ast_op == .Add and !is_number(ty) {', 'if ast_op == .Add {'),
    ('what the function needs is not read', 'compiler/body_needs.tw', 'return found.uses_method(ty, "concat", span)', 'return found'),
]

if __name__ == '__main__':
    sys.exit(compiler_mistakes.main(__doc__, SUITES, MISTAKES))
