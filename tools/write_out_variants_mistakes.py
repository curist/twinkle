#!/usr/bin/env python3
"""Checks that the tests notice mistakes in "write out the variants", in the names for the payloads of missing arms, and in
`twk fix`.

    python3 tools/write_out_variants_mistakes.py [--compiler TWK] [--jobs N] [NAME ...]

Each mistake is one change in a copy of the compiler. NAME chooses the mistakes whose name contains it. See
`compiler_mistakes.py`.
"""
import sys

sys.dont_write_bytecode = True
import compiler_mistakes

FIND = 'compiler/catch_alls.tw'
WRITE = 'compiler/query/write_out.tw'
ARMS = 'lib/source/missing_arms.tw'
NAMES = 'compiler/case_coverage.tw'
SERVER = 'lib/lsp/server_core.tw'
COMMAND = 'commands/fix.tw'

SUITES = ['tests/programs/write_out_variants.tw', 'lsp_quick_fix']

MISTAKES = [
    ('a used variable is replaced', WRITE, 'or is_used(module, pattern)', ''),
    ('a cursor behind it does not count', WRITE, 'offset = .dec()', 'offset = offset'),
    ('the body counts as the pattern', WRITE,
     'arms.position(fn(arm) { arm.pattern.span.contains(offset) })', 'arms.position(fn(arm) { arm.span.contains(offset) })'),
    ('the arms after it count too', WRITE, 'place.arms.slice(0, place.index + 1)', 'place.arms.slice(0, place.index + 1).reverse()'),
    ('the whole file is in the edit', WRITE, 'start < shorter and old[start] == new[start]', 'false'),
    ('the end of the file is in the edit', WRITE, 'same < shorter - start and', 'false and'),
    ('the file is not formatted', WRITE, 'try formatter.format_text(written)', 'written'),
    ('a payload is looked at beside others', FIND, 'if subs.len() != 1 {', 'if subs.len() == 0 {'),
    ('the patterns before it with `|` do not matter', FIND,
     'rest := ctx.left_for(alternatives[i], alternatives.slice(0, i), left, ty)', 'rest := left'),
    ('a variant is there for each payload', ARMS, 'if !texts.contains(text) {', 'if true {'),
    ('the payloads stay', ARMS, 'v.payloads = .map(fn(_) { MissingPattern.Any })', 'v.payloads = .map(fn(p) { p })'),
    ('two payloads get the same name', ARMS,
     ' and suggested.filter(fn(n) { n == own }).len() == 1', ''),
    ('a name can be a word of the language', NAMES, ' or is_keyword(found)', ''),
    ('a tuple gives a name', NAMES, 'if is_tuple_type_name(name) or is_keyword(found)', 'if is_keyword(found)'),
    ('it is offered before a check', SERVER,
     'fn written_out(state: State, doc: document_store.Document, offset: Int) SuggestedFix? {\n  if state.diagnostics_pending {',
     'fn written_out(state: State, doc: document_store.Document, offset: Int) SuggestedFix? {\n  if false {'),
    ('the kinds that the client wants do not count', SERVER,
     'if action_params.wants_kind(lsp_code_action.rewrite) {', 'if true {'),
    ('the line does not count', COMMAND, 'start >= from and start <= to', 'start >= 0'),
    ('the column does not count', COMMAND, '(first + column - 1, first + column - 1)', '(first + column - column, end)'),
    ('the first of several changes is made', COMMAND, 'if !found.contains(fix) {', 'if found.len() == 0 {'),
]

if __name__ == '__main__':
    sys.exit(compiler_mistakes.main(__doc__, SUITES, MISTAKES))
