#!/usr/bin/env python3
"""Checks that the tests notice mistakes in the text that the compiler makes for records and enums.

    python3 tools/made_text_mistakes.py [--compiler TWK] [--jobs N] [NAME ...]

Each mistake is one change in a copy of the compiler or the prelude: in which types have such a text, in what it
consists of, or in what the error says. One of the tests below has to fail with it. NAME chooses the mistakes whose name
contains it. See `compiler_mistakes.py`.
"""
import sys

sys.dont_write_bytecode = True
import compiler_mistakes

CHECKER = 'compiler/checker.tw'
MADE = 'compiler/made_text.tw'
MONO = 'compiler/monomorphize.tw'
# The prelude as the changed compiler has it in itself.
CORE = 'lib/module/core_lib.tw'
KEPT = 'compiler/core_linker/contract_resolve.tw'

SUITES = ['tests/programs/made_text.tw', 'tests/compiler/kept_methods.tw']

# Name, file, the text to change, and what it becomes.
MISTAKES = [
    ('opaque types are shown', MADE, 'has_parts and entry.opaque_in.is_none()', 'has_parts'),
    ('a value with an identity is shown', MADE, ' and !builtin_refs.identity_type_ids(env).contains(tid)', ''),
    ('strings have no quotes', MADE, '.String => b.call(b.ops.quoted.unwrap(), [value]),', '.String => value,'),
    ('a record in a variant shows the name of its type', MADE, 'if name.contains(".") {', 'if false {'),
    ('payloads share their variables', MADE, 'next_local = next_local + v.fields.len()', 'next_local = first + v.fields.len() - 1'),
    ('the own function does not replace the text', MONO, 'if own.is_none() {\n          return .ShowParts', 'if true {\n          return .ShowParts'),
    ('any function with the name is the text', MADE, 'is_method_signature(sig, ty, 1, .String)', 'true'),
    ('bounds of the own function do not matter', CHECKER, 'proof := if ctx.has_own_rule(zonked, contract) {', 'proof := if false {'),
    ('parts are not asked for', CHECKER, 'ctx = try prove_contract(part, contract, ctx, active, .None)', ''),
    ('recursion while explaining is not noticed', CHECKER, 'if seen.contains(ty) {\n    return .Again', 'if false {\n    return .Again'),
    ('what a part needs is not read', 'compiler/signature_needs.tw', '"to_string" => sig', '"no_such" => sig'),
    ('strings in containers have no quotes', MONO, 'if ctx.is_part_text(gf.func_id) {', 'if false {'),
    ('one container does not ask for the text of a part', CORE, 'String.from_part(k)\\n', 'k.to_string()\\n'),
    ('the linker drops the functions of the parts', KEPT, 'todo = .concat(found)', ''),
    ('the linker drops the function for strings', KEPT, 'refs = .concat(rule.string_part)', ''),
    ('the linker keeps the functions of the parts beside the own one', KEPT, 'if !decided {', 'if true {'),
]

if __name__ == '__main__':
    sys.exit(compiler_mistakes.main(__doc__, SUITES, MISTAKES))
