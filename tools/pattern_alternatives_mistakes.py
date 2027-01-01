#!/usr/bin/env python3
"""Checks that the tests notice mistakes in arms with several patterns (docs/spec.md, "Several patterns in one arm"), and in types without variants.

    python3 tools/pattern_alternatives_mistakes.py [NAME ...]
"""
import sys

import compiler_mistakes

SUITES = ['tests/programs/no_variants.tw', 'tests/programs/case_coverage.tw', 'tests/programs/pattern_alternatives.tw', 'tests/compiler/first_mistakes.tw', 'fixture_output']
PARSER = 'compiler/parser.tw'
CHECKER = 'compiler/checker.tw'
COVERAGE = 'compiler/case_coverage.tw'
RESOLVER = 'compiler/resolver.tw'
OTHER = 'compiler/other_syntax.tw'
LOWER = 'compiler/lower_core/patterns.tw'
PATTERNS = 'compiler/codegen/emit/patterns.tw'
MATCH = 'compiler/codegen/emit/match.tw'
TABLE = 'compiler/codegen/dense_table_plan.tw'

MISTAKES = [
    # How they are written
    ('a `|` before the first pattern is taken', PARSER,
     'parsed.diagnostics = [wrong].concat(parsed.diagnostics)', '{}'),
    ('an error in a later pattern is lost', PARSER,
     '    alternatives = .append(parsed.value)\n    diagnostics_out = .concat(parsed.diagnostics)\n',
     '    alternatives = .append(parsed.value)\n'),
    ('parentheses around patterns are an unclear error', PARSER,
     'n == 1 and parsed.value[0].alternatives().len() > 1', 'false'),
    ('`or` between patterns is not noticed', OTHER,
     '.Or => scan.pattern_separator_at(i),', '.Or => .None,'),
    ('`||` between patterns is not noticed', OTHER,
     '.PipePipe => scan.pattern_separator_at(i),', '.PipePipe => .None,'),
    ('a comma between patterns is not noticed', OTHER,
     '.Comma => return if scan.is_between_patterns(j, open) {', '.Comma => return if false {'),
    # Names and types
    ('a name that one pattern lacks is no error', CHECKER,
     'if missing.len() > 0 and !pat.has_error_pattern() {', 'if false {'),
    ('a name with two types is no error', CHECKER,
     'u := ctx.unify_exact(ty, first.ty, at, [])', 'u := ctx.unify_exact(ty, ty, at, [])'),
    ('only the names of the first pattern count', CHECKER,
     '.None => shared = .append(.{ name, ty, at }),',
     '.None => if shared.len() == 0 { shared = .append(.{ name, ty, at }) },'),
    ('a loop takes alternatives', CHECKER, '  if pat.has_alternatives() {\n', '  if false {\n'),
    # Completeness
    ('only the first pattern of an arm is taken for the whole arm', CHECKER,
     'cover_all(covered, arm.pattern.alternatives(), scrut_ty, ctx, diags)',
     'cover_all(covered, [arm.pattern.alternatives()[0]], scrut_ty, ctx, diags)'),
    ('patterns inside of others are not compared', CHECKER,
     'cover_all([], alternatives, expected, r.ctx, r.diags).diags', 'r.diags'),
    ('only the first pattern counts for completeness', COVERAGE,
     'row[last].alternatives().map(', 'row[last].alternatives().slice(0, 1).map('),
    # Names become variables
    ('each pattern has variables of its own', LOWER,
     '.Some(local) => shared = .append((name, local)),', '.Some(_) => {},'),
    ('a pattern that takes everything does not count', LOWER,
     '      .Wildcard => return .{ pattern: .Wildcard, ctx },\n      _ => {},', '      _ => {},'),
    # The code
    ('only the first pattern is tested', PATTERNS,
     'out = .concat(c).append(.I32Or)', '{}'),
    ('the second half of the patterns counts as fitting', PATTERNS,
     'any_condition(patterns.slice(half, n), conditions.slice(half, n)),', '[.I32Const(1)],'),
    ('the last pattern does not have to fit', PATTERNS,
     '        next := if i == last {\n          fail\n', '        next := if i == last {\n          fits\n'),
    ('the code goes on with the next pattern after one that fits', PATTERNS,
     'way.append(.Br(fits))', 'way'),
    ('a variant around alternatives is not tested', PATTERNS,
     '      if !is_record_scrutinee(scrutinee_mono, ctx.env) {\n        itself',
     '      if false {\n        itself'),
    ('the variables of alternatives get no values', PATTERNS,
     '    .AnyOf(alternatives) => alternatives[0].pattern_slots().len() > 0\n      or alternatives.any(binds_in_alternatives),',
     '    .AnyOf(_) => false,'),
    ('a jump by the variant runs into the next way', MATCH,
     'nested_body = .append(.Br(meeting))', '{}'),
    ('all variants of an arm take the way of the first', MATCH,
     'if bindings.len() > 0 or own.len() == 0 or own[own.len() - 1].bindings.len() > 0 {',
     'if own.len() == 0 {'),
    ('numbers of one arm are not looked up', TABLE,
     'for pattern in arm.pattern.alternatives() {', 'for pattern in [arm.pattern] {'),
    ('a text of an arm jumps to the arm after it', MATCH,
     'string_case_arm_label(mc.result_idx, head.arm_index)', 'string_case_arm_label(mc.result_idx, 0)'),
    ('the code of an arm is there for each text', MATCH,
     '    has_several_texts(arm) => [Instr', '    false => [Instr'),
    # The editor
    ('alternatives stay on one line', 'compiler/fmt/printer.tw',
     'Doc.Fill(parts).indent().group()', 'doc.concat(parts)'),
    ('a name is another one in each pattern', 'compiler/query/occurrence_build.tw',
     '.Some(bound) => w.b = ctx.ref_binding(w.b, bound, name, .Declaration, at, .None),',
     '.Some(_) => w = ctx.declare(w.b, w.env, name, at, kind),'),
    ('nothing is offered after `|`', 'compiler/query/cursor_context.tw',
     '        or before_dot.kind == .Pipe\n', ''),
    ('a variant before `|` is offered again', 'compiler/query/completion.tw',
     'for pat in arm.pattern.alternatives() {', 'for pat in [arm.pattern] {'),
    ('the uses in a later pattern are not seen', 'compiler/unused_imports.tw',
     'for p in alternatives {', 'for p in alternatives.slice(0, 1) {'),
    # Types without variants, and `Never`
    ('a type without variants is fine', RESOLVER, 'if variants.len() == 0 {', 'if false {'),
    ('nothing is said about it', RESOLVER, 'diags = .concat(no_variants(decl))', '{}'),
    ('a reserved name gets a second error', RESOLVER,
     'if is_reserved_type_name(decl.name) {\n    return []', 'if false {\n    return []'),
    ('a `case` on a `Never` needs an arm where its type is known', CHECKER,
     'if sr.ty == .Never {\n    return .{ ctx', 'if false {\n    return .{ ctx'),
    ('a variant with a `Never` needs an arm', COVERAGE, 'c.payloads.contains(.Never)', 'false'),
]

if __name__ == '__main__':
    sys.exit(compiler_mistakes.main(__doc__, SUITES, MISTAKES))
