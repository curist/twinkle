#!/usr/bin/env python3
"""Checks that the test suite notices mistakes in how the compiler divides its work between tasks.

    python3 tools/parts_mistakes.py [NAME ...]

tools/native/parts_check.py runs the same suites natively, with many orders of turns.
"""
import sys

import compiler_mistakes

SUITES = ['parts', 'parts_turns', 'parts_output', 'files_in_parts', 'modules_in_parts', 'module_environment', 'debug_lines']
PARTS = 'compiler/parts.tw'
OWNERSHIP = 'compiler/backend/runtime_ownership.tw'
POSITIONS = 'compiler/codegen/debug_lines.tw'
BYTES = 'compiler/codegen/wasm.tw'
GENERIC = 'compiler/monomorphize.tw'
FILES = 'compiler/query/files.tw'
ANALYSIS = 'compiler/query/analyze.tw'

MISTAKES = [
    ('results are put together from the end', PARTS,
     'all = join(all, found[i])', 'all = join(found[i], all)'),
    ('a run is done twice', PARTS,
     '(run + 1) * count / runs)', '((run + 1) * count / runs + 1).min(count))'),
    ('no other task is started', PARTS,
     'in 1..s.tasks.min(needs.len())', 'in 1..1'),
    ('nobody is woken when a thing is finished', PARTS,
     'p.waiting.min(p.ready.len() - 1).max(0)', '0'),
    ('things start with the last one that is ready', PARTS,
     '.sort_by(fn(a, b) { a.compare(b) })', '.sort_by(fn(a, b) { b.compare(a) })'),
    ('one missing thing is enough to start', PARTS,
     'if p.missing[user] == 0 {', 'if p.missing[user] <= 1 and !p.ready.contains(user) {'),
    ('the errors of a method do not keep others from being checked', ANALYSIS,
     'if unit.interfaces.len() < known {', 'if unit.interfaces.len() > known {'),
    ('methods are not compared with those of other modules', ANALYSIS,
     'names.errors.concat(state.duplicate_methods(names))', 'names.errors'),
    ('a unit that nobody has checked is no matter', ANALYSIS,
     '.None => found.result.ok = false,', '.None => {},'),
    ('units are not checked again if their methods are kept', 'compiler/query/unit.tw',
     'changes: unit.members.map(fn(m) { StoreChange.StillPublished(m, key) })', 'changes: []'),
    ('modules of a cycle do not tell each other the types that they know', 'compiler/query/cycle_check.tw',
     'check_envs = with_types_of_cycle(check_envs)', 'check_envs = check_envs.map(fn(e) { e })'),
    ('functions that retire fields keep the ids of their run', OWNERSHIP,
     'if other_ids.len() == 0 {', 'if other_ids.len() >= 0 {'),
    ('a record that contains itself leads to vectors', OWNERSHIP,
     'if contains_itself(ctx.env, ty) {', 'if ctx.cache.get().len() > 0 and contains_itself(ctx.env, ty) {'),
    ('origins keep the numbers of their run', POSITIONS,
     'e.origin = number_of[e.origin]', 'e.origin = e.origin'),
    ('bodies are placed as in the first run', BYTES,
     'cf.body_start = start + cf.body_start', 'cf.body_start = pieces[0].bytes.len + cf.body_start'),
    ('the last fault of a run is reported', 'compiler/codegen/stack_check.tw',
     'parts.first(\n    funcs,', 'parts.first(\n    funcs.reverse(),'),
    ('locals are shared by one task', 'compiler/codegen/share_locals.tw',
     'parts.map(\n    m.funcs,', 'm.funcs.map('),
    ('texts are read by one task', FILES,
     'parts.map(wave,', 'wave.map('),
    ('files are parsed by one task', FILES,
     'parts.map(numbered,', 'numbered.map('),
    ('modules that cannot be read are errors where they are read first', ANALYSIS,
     'for dep in dependencies {', 'for dep in dependencies.reverse() {'),
    ('a later run replaces what an earlier one compares', GENERIC,
     'if !queue.parts_eqs.has(key) {', 'if queue.parts_eqs.has(key) {'),
    ('a later run says where a function is used first', GENERIC,
     'for key, value in more.bodiless_values {\n    if !queue.bodiless_values.has(key) {',
     'for key, value in more.bodiless_values {\n    if true {'),
    ('one task renumbers functions', 'compiler/core_linker.tw',
     'parts.map(found,', 'found.map('),
    ('those that need a thing wait for its rest', PARTS,
     '    rest := work(thing)\n', '    work(thing)()\n    rest := fn() {}\n'),
    ('one task lowers modules', ANALYSIS,
     '  (.{ unit, found: found_in(result, entry) }, fn() { keeping.kept_of(unit, result) })',
     '  kept := keeping.kept_of(unit, result)\n  (.{ unit, found: found_in(result, entry) }, fn() { kept })'),
    ('a check keeps what it finds of a module', ANALYSIS,
     '      keep: fn(_, _) {\n        {}\n      },\n      changes: fn(_) {\n        []\n      },',
     '      keep: fn(_, found) { found.changes },\n      changes: fn(changes) { changes },'),
    ('errors for the methods of a cycle get lost', ANALYSIS, 'concat(names.taken)', 'concat([])'),
]

if __name__ == '__main__':
    sys.exit(compiler_mistakes.main(__doc__, SUITES, MISTAKES))
