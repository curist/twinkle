#!/usr/bin/env python3
"""Checks that the tests notice mistakes in the functions that return the fields of a new record.

    python3 tools/record_results_mistakes.py [--compiler TWK] [--jobs N] [NAME ...]

Like `records_in_variables_mistakes.py`, for the choice of these functions (`record_results.tw`),
for their calls and results in the pass that keeps records in variables, and for the fields as a
value in the backend. The same suites have to pass without a mistake, or nothing is checked.

Two parts of the compiler find out whether a returned record is new: a quick look at the function
and the walk that follows its records. A mistake in one of them changes nothing if the other is
right. So the walk is tested together with a look that takes every record for a new one, and the
suites have to pass with this look alone.

Not here: that the walk rejects a parameter that is returned and was given by its fields. No second
version of a function takes a parameter by fields if it returns it.
"""
import sys

sys.dont_write_bytecode = True
import compiler_mistakes
from records_in_variables_mistakes import PASS, FACTS

RESULTS = 'compiler/opt/record_results.tw'
EMIT = 'compiler/codegen/emit/records.tw'
LAYOUT = 'compiler/codegen/wasm_layout.tw'
VERIFIER = 'compiler/backend/verify_slots.tw'

SUITES = ['tests/programs/record_results.tw', 'backend_verify', 'fixture_output']

# The look at a function finds that every record it returns is new.
BLIND = (RESULTS, 'k.fits = k.fits and !k.held.whole.has(i)', 'k.fits = k.fits',
         RESULTS, '.None => k.fits = false,', '.None => {},')

# Name, file, the text to change, and what it becomes, perhaps several times.
MISTAKES = [
    # Which functions
    ('any number of values', RESULTS, 'max_VALUES := 6', 'max_VALUES := 60'),
    ('one value less', RESULTS, 'max_VALUES := 6', 'max_VALUES := 5'),
    ('an option is one value', RESULTS, 'count + passed_types(t, env).len()', 'count + 1'),
    ('no caller has to read the result', RESULTS, 'c.with_known_results().with_readers()', 'c.with_known_results()'),
    ('a caller of a caller does not count', RESULTS,
     'if s.returned {\n          open = .append(s.callee)', 'if false {\n          open = .append(s.callee)'),
    ('a result that is returned counts as read', RESULTS, '!s.whole and !s.returned and !s.is_copy', '!s.whole and !s.is_copy'),
    ('a result that is needed counts as read', RESULTS, '!s.whole and !s.returned and !s.is_copy', '!s.returned and !s.is_copy'),
    ('what is needed on one way is needed on all', RESULTS,
     'if k.held.whole.has(site) and !ways[n].whole.has(site) {', 'if false {'),
    ('what a round needs is not needed of the one before', RESULTS, 'if since <= first {\n      for next', 'if false {\n      for next'),
    ('a loop is left with what was there before', RESULTS,
     'if left.since[x].unwrap_or(0) <= first {', 'if false {'),
    ('what fails has a result', RESULTS, 'k.types[l.id] == .Some(.Never)', 'false'),
    ('the version is made of what was walked already', RESULTS, 'source := sources[id].unwrap_or(id)', 'source := id'),
    ('callers that only read are not walked', RESULTS, 'made.has(s.callee) and s.is_read()', 'false'),
    ('the last call of itself keeps its frame', RESULTS, 'f.body = returning(f.body, source)', 'f.body = f.body'),
    ('the record is made of the fields in another order', RESULTS,
     '.append(.{ field: .{ id: i }, value: .ALocal(local) })',
     '.append(.{ field: .{ id: field_types(env, f.return_ty).unwrap().len() - 1 - i }, value: .ALocal(local) })'),
    # What is returned
    ('a record inside of the result is not made', PASS,
     '    (w1, v) := w.read(id, i)\n    (w2, value) := w1.made_whole(v)\n    w = w2\n    atoms = .append(.{ field: .{ id: i }, value })\n  }\n  w.hold(.ARecord(r.tid.fields_type_id',
     '    (w2, v) := w.read(id, i)\n    value := case v {\n      .Plain(a) => a,\n      _ => Atom.ALitVoid,\n    }\n    w = w2\n    atoms = .append(.{ field: .{ id: i }, value })\n  }\n  w.hold(.ARecord(r.tid.fields_type_id'),
    # The same with a look that does not see it
    ('a record that is made is returned by fields', *BLIND, PASS,
     'if r.made == no and w.given_ids(id).len() == 0 {', 'if w.given_ids(id).len() == 0 {'),
    ('a record that is made or not is taken for one that is not', *BLIND, PASS,
     'if r.made == no and w.given_ids(id).len() == 0 {', 'if r.made != yes and w.given_ids(id).len() == 0 {'),
    ('any value is returned as it is', *BLIND, PASS, 'found == .Some(ty) => (w, x),', 'found != .None => (w, x),'),
    ('a call of a function that is left out stays', *BLIND, RESULTS,
     'if left_out.has(id) or calls_one {', 'if left_out.has(id) {'),
    # Calls
    ('a returned call of another function keeps its frame', PASS,
     '(.Returned, .None) => return w.push(local, .ACall(.AGlobalFunc(f), args), sp),', '(.Returned, .None) => {},'),
    ('a returned call of a function by fields keeps its frame', PASS,
     '(_, .Some(ty)) => {\n      w.types[local.id] = ty', '(.Last, .Some(ty)) => {\n      w.types[local.id] = ty'),
    ('a call that is not returned counts as one', PASS, '    _ => .Used,\n  }\n}\n\n// What the function returns',
     '    _ => .Last,\n  }\n}\n\n// What the function returns'),
    ('the result of a call is made at once', PASS, 'base: .None, made: no, whole: .None, body: w.body })\n      w3.state',
     'base: .None, made: yes, whole: .None, body: w.body })\n      w3.state'),
    ('the fields of a result change places', PASS,
     'get := AnfOp.ARecordGet(given, .{ id: i }, tid.fields_type_id())',
     'get := AnfOp.ARecordGet(given, .{ id: if field_types(w.ctx.env, ty).unwrap().all(fn(x) { x == t }) { 0 } else { i } }, tid.fields_type_id())'),
    ('a way that fails needs the record', PASS, 'all.filter(fn(way) { !way.fails })', 'all'),
    ('what is returned is used after it', PASS, 'if !is_end and w.facts.is_used_after(name, local.id) {', 'if w.facts.is_used_after(name, local.id) {'),
    ('a result in a loop is no new record', FACTS, '.ACall(.AGlobalFunc(f), _) => if s.results.has(f.id) {', '.ACall(.AGlobalFunc(_), _) => if false {'),
    # The fields as a value
    ('a field is looked for as if all took one value', EMIT, 'first = first + passed_types(types[i], ctx.env).len()', 'first = first + 1'),
    ('the fields travel in one value', LAYOUT, '.Some(.Record(_, _, _)) => ty.is_fields(),', '.Some(.Record(_, _, _)) => false,'),
    ('the verifier accepts an object for the fields', VERIFIER, '.TypedRef(mono) => if mono.is_fields() {', '.TypedRef(mono) => if false {'),
    ('the verifier accepts a record by its fields', VERIFIER, '!mono.is_fields() => return', 'false => return'),
]

# What changes nothing, so that all suites have to pass.
HARMLESS = [('the look takes every record for a new one', *BLIND)]

if __name__ == '__main__':
    sys.exit(compiler_mistakes.main(__doc__, SUITES, MISTAKES, HARMLESS))
