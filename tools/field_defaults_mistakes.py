#!/usr/bin/env python3
"""Checks that the tests notice mistakes in how defaults of fields are read, checked, compiled and shown
(docs/design/named-arguments.md).

    python3 tools/field_defaults_mistakes.py [NAME ...]
"""
import sys

sys.dont_write_bytecode = True
import compiler_mistakes

SUITES = ['tests/programs/field_defaults.tw', 'tests/programs/field_defaults_in_editor.tw',
          'tests/programs/inside_expressions.tw', 'compiler/query/fingerprint.tw']
AST = 'compiler/ast.tw'
PARSER = 'compiler/parser.tw'
RESOLVER = 'compiler/resolver.tw'
CHECKER = 'compiler/checker.tw'
LEFT_OUT = 'compiler/left_out_fields.tw'
DEFAULTS = 'compiler/field_defaults.tw'
NEEDS = 'compiler/body_needs.tw'
SETTLE = 'compiler/signature_needs.tw'
RECORDS = 'compiler/lower_core/records.tw'
PRINTER = 'compiler/fmt/printer.tw'
LINT = 'compiler/lint.tw'
FINGERPRINT = 'compiler/query/fingerprint.tw'
OPEN = 'compiler/query/open_fields.tw'
COMPLETION = 'compiler/query/completion.tw'
CACHE = 'compiler/query/cache.tw'
DECLARED = 'compiler/query/declaration_text.tw'
HOVER = 'compiler/query/hover.tw'
PLACES = 'compiler/query/occurrence_build.tw'
FIND = 'compiler/query/find_inside.tw'
WRITTEN = 'compiler/query/written_arguments.tw'

MISTAKES = [
    # What a literal without the field has
    ('a default replaces what is written', LEFT_OUT,
     '    if entries.any(fn(e) { e.name == field.name }) {\n      continue\n    }\n', ''),
    ('the value goes to another field', RECORDS, '.{ id: left_out.at }', '.{ id: 0 }'),
    ('the function has all type parameters', RESOLVER,
     'type_params.filter(fn(p) { field.ty.mentions_param(p.name) })', 'type_params'),
    ('the records of variants have no defaults', DEFAULTS, '    .Sum(_) => decl\n      .record_variants()',
     '    .Sum(_) => decl\n      .record_variants()\n      .filter(fn(_) { false })'),
    ('others do not get the functions', RESOLVER,
     'all.reach_type(field.ty).reach_function(function.name)', 'all.reach_type(field.ty)'),
    # What is refused
    ('all fields can be left out', CHECKER,
     'if f.default.is_none() and !entries.any(fn(e) { e.name == f.name }) {', 'if false {'),
    ('a short form with a field left out fits no type', CHECKER,
     'fields.all(fn(f) { f.default.is_some() or entries', 'fields.all(fn(f) { entries'),
    ('a default is a function like others', CHECKER, 'ctx.enter(.FieldDefault)', 'ctx.enter(.Function)'),
    ('needs of a default are forgotten', NEEDS,
     '    found.body.uses = .append(.Function(left_out.default, record.span))\n', ''),
    ('a closure in a default counts as what it computes', NEEDS, '  r.in_closure = true\n', ''),
    ('only a default that needs itself directly is refused', SETTLE,
     '      pending = .concat(uses[key].unwrap_or([]).map(fn(used) { used.function.key() }))\n', ''),
    # How it is written
    ('the formatter drops the defaults', PRINTER,
     '    .Some(value) => format_assigned(\n      declared.append(doc.text(" = ")),\n      value,\n'
     '      format_expr(value, tm),\n      tm,\n    ),\n    .None => doc.concat(declared),',
     '    _ => doc.concat(declared),'),
    ('the formatter puts a long default on the line', PRINTER,
     '    case f.default {\n      .Some(value) => expr_is_multiline(value, tm),',
     '    case f.default {\n      .Some(_) => false,'),
    ('the linter does not look into defaults', LINT,
     '          out = .concat(lint_redundant_prefix_decl(d.as_function(), env, source))\n', ''),
    ('the linter takes a record with defaults for a copy', LINT,
     '  if ctx.leaves_fields_out(result, found.entries) {', '  if false {'),
    ('rules do not see the defaults in variants', AST, '          .Record(fields) => fields,\n', ''),
    # In an editor
    ('others do not learn that a default is gone', FINGERPRINT,
     '        if f.default.is_some() {', '        if false {'),
    ('fields are offered that are there already', OPEN, '!others.any(fn(e) { e.name == f.name })', 'true'),
    ('the fields are offered in the order of the declaration', OPEN,
     '    .filter(fn(f) { f.default.is_none() })\n    .concat(open.filter(fn(f) { f.default.is_some() }))\n', ''),
    ('the fields are offered with the parameters of their type', OPEN,
     'subst_type_params_lenient(f.ty, params, args)', 'f.ty'),
    ('a field is offered within a value', OPEN,
     '  if !argument_at(source, record.span.start(), offset).can_begin {', '  if false {'),
    ('a comma without an entry is an error that hides the fields', COMPLETION,
     ' or is_empty_entry(source, offset)', ''),
    ('what is before the brace counts as an entry', WRITTEN,
     '    if first == 0 and tok.kind != .Eof {\n      continue\n    }\n', ''),
    ('fields are offered that do not begin like the word', COMPLETION,
     '    if !field.name.starts_with(prefix) {\n      continue\n    }\n', ''),
    ('hover shows all lines of a default', CACHE, 'if text.contains("\\n") {', 'if false {'),
    ('hover does not show the default', DECLARED, '      "${text} = ${value}"', '      text'),
    ('hover finds nothing within a default', HOVER, 'try find_node_in_expr(try f.default, ctx.offset)',
     'try find_node_in_expr(try f.default, 0)'),
    ('names in defaults are no uses', PLACES,
     '  td.default_values().fold(b, fn(found, value) { inner.walk_expr(found, env, value) })', '  b'),
    ('defaults are not searched', FIND, 
     '.Type(decl) => decl.default_values().fold(nothing, unless_found(in_expr))', '.Type(_) => .None'),
]

if __name__ == '__main__':
    sys.exit(compiler_mistakes.main(__doc__, SUITES, MISTAKES))
