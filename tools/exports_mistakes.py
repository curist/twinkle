#!/usr/bin/env python3
"""Checks that the tests notice mistakes in what a module offers to others, and in what the names of an import stand for.

    python3 tools/exports_mistakes.py [--compiler TWK] [--jobs N] [NAME ...]

Each mistake is one change in a copy of the compiler. One of the suites below has to fail with it. NAME chooses the mistakes whose
name contains it. See `compiler_mistakes.py`.
"""
import sys

sys.dont_write_bytecode = True
import compiler_mistakes

CHECKER = 'compiler/checker.tw'
RESOLVER = 'compiler/resolver.tw'
FINGERPRINT = 'compiler/query/fingerprint.tw'
CYCLE = 'compiler/query/cycle_check.tw'
UNIT = 'compiler/query/unit.tw'

SUITES = [
    'exports',
    'tests/programs/module_names.tw',
    'tests/programs/module_environment.tw',
    'query_diagnostics',
    'tests/programs/cyclic_results.tw',
    'opaque_types',
    'lsp_completion',
    'modules_in_parts',
]

# Name, file, the text to change, and what it becomes.
MISTAKES = [
    # What a name stands for
    ('the prelude hides a selected function', RESOLVER,
     '.Some(sig) => env = .bind_function(binding, sig.id),',
     '.Some(sig) => env = if env.function_bindings.has(binding) { env } else { env.bind_function(binding, sig.id) },'),
    ('the functions of the prelude have names of their own', RESOLVER,
     '    env = .bind_type(t.name, t.entry.id)\n  }\n\n  env\n',
     '    env = .bind_type(t.name, t.entry.id)\n  }\n\n  for name, sig in exports.functions {\n    if sig.is_pub and !env.function_bindings.has(name) {\n'
     '      env = .bind_function(name, sig.id)\n    }\n  }\n\n  env\n'),
    ('a private function gets a name', RESOLVER,
     '!sig.is_pub => {},', '!sig.is_pub and sig.type_params.len() > 9 => {},'),
    ('a private function can be selected', RESOLVER,
     'exports.functions[name].filter(fn(sig) { sig.is_pub })', 'exports.functions[name]'),
    ('an imported function hides one of the module in a cycle', CYCLE,
     '.Function(decl) => tc_env = .bind_function(\n          decl.name,\n          tc_env.functions[decl.name].unwrap().id,\n        ),',
     '.Function(_) => {},'),
    # What a message calls it
    ('a message calls a function as its own module does', RESOLVER,
     'if bound == id {\n      return name', 'if bound == id and name == id.name {\n      return name'),
    ('the help names no function of a module that is not imported', RESOLVER,
     '.and_then(fn(owner) { env.known[owner] })', '.and_then(fn(owner) { if env.type_bindings.values().contains(tid) { env.known[owner] } else { .None } })'),
    # What comes without a name
    ('the modules that an import rests on are missing', UNIT,
     'merged.with_modules(interface.below)', 'merged'),
    ('only the modules right below are there', RESOLVER,
     'next = .concat(exports.rests_on)', 'next = next'),
    ('private methods of a type of another module are not offered', RESOLVER,
     'r = env.own_methods_of(tid).fold(r, fn(all, m) { all.reach_function(m.function.name) })', 'r = r'),
    ('an editor lists types that nothing here leads to', RESOLVER,
     'if !found.has(entry.id.id) and env.known.has(origin(entry.id)) {', 'if false {'),
    ('an editor lists types by their modules first', RESOLVER,
     'case a._0.compare(b._0) {', 'case a._1.compare(a._1) {'),
    ('types of one name are listed as they came', RESOLVER,
     '.Eq => a._1.compare(b._1),', '.Eq => .Eq,'),
    # When an importer is checked again
    ('a module does not change with what it rests on', FINGERPRINT,
     'h = mix_word(mix_word(h, keys.hash_text(other)), offered.types_fingerprint)', 'h = mix_word(h, keys.hash_text(other))'),
    # Cycles
    ('a member does not know the modules of the others', RESOLVER,
     'envs.fold(env, fn(all, other) { all.with_modules(other.known) })', 'env'),
    ('a member sees the results of others as they were', CHECKER,
     'tops[i].ctx.env = with_result_type(tops[i].ctx.env, f.id, result)',
     'tops[i].ctx.env = if f.id.module == tops[i].ctx.env.module_path { with_result_type(tops[i].ctx.env, f.id, result) } else { tops[i].ctx.env }'),
]

if __name__ == '__main__':
    sys.exit(compiler_mistakes.main(__doc__, SUITES, MISTAKES))
