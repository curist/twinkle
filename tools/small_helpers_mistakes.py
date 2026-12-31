#!/usr/bin/env python3
"""Checks that the tests notice mistakes in how small helpers are put in place of their calls.

    python3 tools/small_helpers_mistakes.py [--compiler TWK] [--jobs N] [NAME ...]

Each mistake is one change in a copy of the compiler: in the pass that copies the helpers
(`inline.tw`), or in the one that moves what follows a `return` into the other branches
(`value_at_end.tw`). One of the suites below has to fail with it. NAME chooses the mistakes whose name
contains it. See `compiler_mistakes.py`.

Some mistakes change what a program prints. Others only leave calls, copies or records that need not be
there, or let the code grow.

Two changes are not here, because no program is known that shows them: that the result of `x = f(x)` may
have another use, as so far every such result has its own variable, which is used once; and that the
assignment stays after a helper that runs straight through. The second only decides which copies are left
over.
"""
import sys

sys.dont_write_bytecode = True
import compiler_mistakes

INLINE = 'compiler/opt/inline.tw'
VALUE = 'compiler/opt/value_at_end.tw'
BRANCHES = 'compiler/opt/branch_simp.tw'

SUITES = ['tests/programs/small_helpers.tw', 'fixture_output', 'tests/programs/loop_optimizations.tw']

# Name, file, the text to change, and what it becomes.
MISTAKES = [
    # The end of a helper
    ('a return leaves the function around the helper', VALUE,
     'return .Some(bind_all(steps, .Atom(a.unwrap_or(.ALitVoid))))', 'return .Some(bind_all(steps, rest))'),
    ('what stands before a branch is lost', VALUE,
     'return .Some(bind_all(steps, last))', 'return .Some(last)'),
    ('the value of a way that goes on is lost', VALUE,
     'is_discarded(local, types) => .Atom(.ALitVoid)', 'true => .Atom(.ALitVoid)'),
    ('what follows is lost', VALUE,
     'splice_branch(branch, local, after, types)', 'branch'),
    ('what follows several ways is there several times', VALUE,
     'if copied and has_statements(after) {', 'if false {'),
    ('a way that never ends counts as one that goes on', VALUE,
     'if never_there(.ALocal(local), types) {\n          return false', 'if false {\n          return false'),
    # What is a helper, and where it goes
    ('a match is no helper', INLINE,
     'fn(left, arm) { room_after(arm.body, left - 1, plain) },', 'fn(_, _) { -1 },'),
    ('branches do not count', INLINE,
     'room_after(b, room_after(a, room - 1, plain), plain)', 'room - 1'),
    ('what an early return leaves behind counts', INLINE,
     '.AInit(_) => if plain {', '.AInit(_) => if true {'),
    ('a function that calls itself is a helper', INLINE,
     'if collect_func_refs(f.body, true, Dict.new()).has(f.func_id.id) {', 'if false {'),
    ('calls outside of loops too', INLINE,
     'if in_loop or h.tiny {', 'if true {'),
    ('a match alone is plain', INLINE,
     '.AMatch(_, _) => return false,', '.AMatch(_, _) => {},'),
    ('an early return is plain', INLINE,
     '.Return(_) => return at_end,', '.Return(_) => return true,'),
    # What a copy saves
    ('a record from elsewhere counts as made', INLINE,
     'if records.reads[i] and t.made.has(l.id) {', 'if records.reads[i] {'),
    ('a record that is needed whole counts as read', INLINE,
     'if records.makes and t.read.has(b.local.id) {', 'if records.makes {'),
    ('a record that the helper makes does not count', INLINE,
     'if records.makes and t.read.has(b.local.id) {', 'if false {'),
    ('a record that the helper reads does not count', INLINE,
     'if records.reads[i] and t.made.has(l.id) {', 'if false {'),
    ('copies of a record are not followed', INLINE,
     'if t.read.has(to) and !t.read.has(from) {', 'if false {'),
    ('a helper in a helper is not followed', INLINE,
     'body = inl.walk(body, in_loop, nesting + 1)', 'body = inl.walk(body, false, nesting + 1)'),
    # Code that nothing leads to
    ('code after a branch that nothing leaves stays', BRANCHES,
     'if !r.goes_on {', 'if false {'),
    ('a loop without a break ends', BRANCHES,
     'goes_on: r.breaks,', 'goes_on: true,'),
    # Variables
    ('two copies of a helper share their variables', INLINE,
     'names[id] = inl.fresh(f.op_result_mono[id])', 'names[id] = id'),
    ('a variable that is passed twice is changed under both names', INLINE,
     '.len() == 1\n', '.len() >= 1\n'),
    ('a variable of a pattern keeps the type of a removed one', INLINE,
     '.None => if inl.types.get().has(id) {', '.None => if false {'),
    # `x = f(x)`
    ('every way counts as one that updates x', INLINE,
     'a == .ALocal(x) => .Atom(.ALitVoid),', 'true => .Atom(.ALitVoid),'),
    ('ways are joined before x is assigned', INLINE,
     'if rest == .Atom(.ALocal(local)) and bodies(op).len() > 0 {', 'if false {'),
    ('the assignment after the helper stays', INLINE,
     'followed_by(inl.stored_in(body, target.unwrap(), sp), without_assign(rest), inl.types.get())',
     'followed_by(inl.stored_in(body, target.unwrap(), sp), rest, inl.types.get())'),
]

if __name__ == '__main__':
    sys.exit(compiler_mistakes.main(__doc__, SUITES, MISTAKES))
