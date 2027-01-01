#!/usr/bin/env python3
"""Checks that the tests notice mistakes in how a record with one field becomes its field.

    python3 tools/one_field_mistakes.py [--compiler TWK] [--jobs N] [NAME ...]

Each mistake is one change in a copy of the compiler: in the pass (`one_field.tw`), in how such records are
compared (`monomorphize.tw`), or in what the host gets of them. One of the suites below has to fail with it. NAME
chooses the mistakes whose name contains it. See `compiler_mistakes.py`.

Most mistakes leave a record somewhere, and then a later pass meets a type without a definition and stops. Others
change what a program prints, or only the objects it makes.
"""
import sys

sys.dont_write_bytecode = True
import compiler_mistakes

PASS = 'compiler/one_field.tw'
MONO = 'compiler/monomorphize.tw'
MODULES = 'compiler/module_compiler.tw'
EMIT = 'compiler/codegen/emit.tw'
CODEGEN = 'compiler/codegen/codegen.tw'

SUITES = ['one_field', 'fixture_output', 'tests/programs/contract_method.tw', 'tests/compiler/lib_export.tw']

# Name, file, the text to change, and what it becomes.
MISTAKES = [
    # Which types these are
    ('a record with two fields counts', PASS,
     'if fields.len() == 1 {', 'if fields.len() == 2 {'),
    ('no record counts', PASS,
     'if fields.len() == 1 {', 'if false {'),
    ('a record around one that contains itself stays', PASS,
     'if tid.id == id {\n          return true\n        }',
     'if tid.id == id or tid.id != id and declared.fields.has(tid.id) and declared.leads_back(tid.id) {\n          return true\n        }'),
    ('a record that holds another one stays', PASS,
     'if tid.id == id {\n          return true\n        }', 'if declared.fields.has(tid.id) {\n          return true\n        }'),
    ('an enum does not end the way', PASS,
     'if !declared.leads_back(id) {',
     'if !declared.leads_back(id) and !(case field.ty { .Named(t, _) => !declared.has(t), _ => false }) {'),
    ('the field of the field stays a record', PASS,
     'field.ty = r.in_full(field.ty)', 'field.ty = field.ty'),
    # Where types are
    ('arguments of a type stay', PASS,
     'r.has(tid) or args.len() > 0 and args.any(fn(a) { r.occurs_in(a) })', 'r.has(tid)'),
    ('elements of a vector stay', PASS,
     '.Vector(inner) => r.occurs_in(inner)', '.Vector(_) => false'),
    ('values of a dict stay', PASS,
     '.Dict(k, v) => r.occurs_in(k) or r.occurs_in(v)', '.Dict(_, _) => false'),
    ('parameters of a function value stay', PASS,
     'r.occurs_in(ret) or params.any(fn(p) { r.occurs_in(p) })', 'r.occurs_in(ret)'),
    ('the result of a function value stays', PASS,
     'r.occurs_in(ret) or params.any(fn(p) { r.occurs_in(p) })', 'params.any(fn(p) { r.occurs_in(p) })'),
    ('what an option holds stays', PASS,
     '.Optional(inner) => r.occurs_in(inner)', '.Optional(_) => false'),
    ('the error of a result stays', PASS,
     'r.occurs_in(ok) or r.occurs_in(err)', 'r.occurs_in(ok)'),
    ('fields of other records stay', PASS,
     'f.ty = r.of(f.ty)', 'f.ty = f.ty'),
    ('payloads of enums stay', PASS,
     'v.fields = .map(fn(ty) { r.of(ty) })', 'v.fields = v.fields'),
    ('variables of the program stay', PASS,
     'm.global_monos = r.of_each(m.global_monos)', 'm.global_monos = m.global_monos'),
    ('variables stay', PASS,
     'f.op_result_mono = r.of_each(f.op_result_mono)', 'f.op_result_mono = f.op_result_mono'),
    ('parameters stay', PASS,
     'Param.{ local: p.local, ty: r.of(p.ty) }', 'Param.{ local: p.local, ty: p.ty }'),
    ('results stay', PASS,
     'f.return_ty = r.of(f.return_ty)', 'f.return_ty = f.return_ty'),
    # What becomes of the operations
    ('nothing in a branch is looked at', PASS,
     '.AIf(_, a, b) => r.has_work(a) or r.has_work(b)', '.AIf(_, _, _) => false'),
    ('nothing in the second branch is looked at', PASS,
     '.AIf(_, a, b) => r.has_work(a) or r.has_work(b)', '.AIf(_, a, _) => r.has_work(a)'),
    ('nothing in a match is looked at', PASS,
     'arms.any(fn(arm) { r.has_work(arm.body) })', 'false'),
    ('nothing in a loop is looked at', PASS,
     '.ALoop(body) => r.has_work(body)', '.ALoop(_) => false'),
    ('nothing in a defer is looked at', PASS,
     '.ADefer(body) => r.has_work(body)', '.ADefer(_) => false'),
    ('a new record alone is no work', PASS,
     '.ARecord(tid, _) => r.has(tid)', '.ARecord(_, _) => false'),
    ('a read alone is no work', PASS,
     '.ARecordGet(_, _, tid) => r.has(tid)', '.ARecordGet(_, _, _) => false'),
    ('an update alone is no work', PASS,
     '.ARecordUpdate(_, _, _, tid) => r.has(tid)', '.ARecordUpdate(_, _, _, _) => false'),
    ('an element alone is no work', PASS,
     '.AIndex(_, _, _, ty) => r.occurs_in(ty)', '.AIndex(_, _, _, _) => false'),
    ('an element has the type of the source', PASS,
     '.AIndex(base, index, kind, r.of(ty))', '.AIndex(base, index, kind, ty)'),
    ('an update keeps the old value', PASS,
     '.ARecordUpdate(_, _, value, tid) => if r.has(tid) {\n      .AInit(value)',
     '.ARecordUpdate(record, _, _, tid) => if r.has(tid) {\n      .AInit(record)'),
    # Comparing
    ('the rule of the record is not asked', MONO,
     'if ctx.eq_method_id(left.ty).is_some() {', 'if false {'),
    ('the rule of the field is not asked', MONO,
     'ctx.one_field.declared_field(left.ty)', 'ctx.one_field.declared_field(left.ty).map(fn(t) { ctx.one_field.of(t) })'),
    ('a record is compared with itself', MONO,
     'args.map(field))\n', '[field(left)])\n'),
    # The host
    ('the host gets the field', MODULES,
     'if host.one_field.has(tid) {', 'if false {'),
    ('a record that contains itself goes to the host', MODULES,
     ' or host.inside.contains(tid) {', ' {'),
    ('a record with a function and more goes to the host', MODULES,
     'if lib_fields.any(fn(f) { holds_function(f.ty) }) {', 'if false {'),
    ('the program has the record in an export', EMIT,
     '.OneField(f) => held_type(f.ty),', '.OneField(f) => .Rec(f.name, "none", [f]),'),
    ('an export does not name the form', CODEGEN,
     '.OneField(_) => true,', '.OneField(_) => false,'),
]

if __name__ == '__main__':
    sys.exit(compiler_mistakes.main(__doc__, SUITES, MISTAKES))
