#!/usr/bin/env python3
"""Checks that the programs of `records` notice the mistakes of a compiler that keeps the fields of
records in variables.

    python3 tools/program_fuzz/record_mistakes.py [--seeds N] [--first SEED] [--show KIND]

No compiler is needed. A mistake is made on purpose in the model of a program, which is the same
program in Python. What the changed model prints is what a compiler with this mistake would print,
and the comparison with the wanted output has to fail. Many changes do nothing, for example where a
record is not looked at again, so only a part of them can be noticed. The check fails if a kind of
mistake is noticed too rarely to be found in a short run.
"""
import argparse
import ast
import copy
import functools
import random
import sys

sys.dont_write_bytecode = True
import records
from case import agrees


@functools.lru_cache(1000)
def nodes(scope):
    """The nodes of a function or of the top level, in the order of the text, without the bodies of
    the functions inside, whose variables are their own. All mistakes are found before one is made,
    so the tree does not change in between."""
    out = []

    def visit(node):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.FunctionDef):
                out.append(child)
                for default in child.args.defaults:
                    out.append(default)
                    visit(default)
            else:
                out.append(child)
                visit(child)
    visit(scope)
    return out


def place(node):
    return node.lineno, node.col_offset


def is_record(name):
    return name[0] == 'r' and name[1:].isdigit()


def named(node, name=None):
    return isinstance(node, ast.Name) and (is_record(node.id) if name is None else node.id == name)


def called(node, name=None):
    """Whether the node calls the function, or by default makes a record."""
    return isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and (
        node.func.id == name if name else node.func.id[0] == 'R')


def called_function(node):
    """Whether the node calls a function or a closure of the program, which may print."""
    return isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id[0] in 'fc' and node.func.id != 'float'


@functools.lru_cache(1000)
def assignments(scope):
    """Name -> the nodes that give it a value. Parameters have one more."""
    out = {}
    for node in nodes(scope):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            out.setdefault(node.id, []).append(node)
    if isinstance(scope, ast.FunctionDef):
        for a in scope.args.args:
            out.setdefault(a.arg, []).append(a)
    return out


class Gone(Exception):
    """Another mistake has replaced this part of the program."""


def replace(scope, old, new):
    """Puts `new` in the place of the node `old`."""
    for node in ast.walk(scope):
        for field, value in ast.iter_fields(node):
            if value is old:
                setattr(node, field, new)
                return
            if isinstance(value, list):
                for i, x in enumerate(value):
                    if x is old:
                        value[i:i + 1] = new if isinstance(new, list) else [new]
                        return
    raise Gone


def parsed(text):
    return ast.parse(text).body


def made_once(scope):
    """The records that are made by a literal and get no other value: the assignment, and which
    fields were made from a variable that gets several values."""
    values = assignments(scope)
    for node in nodes(scope):
        if isinstance(node, ast.Assign) and named(node.targets[0]) and called(node.value):
            if len(values[node.targets[0].id]) == 1:
                yield node, [k for k in node.value.keywords
                             if isinstance(k.value, ast.Name) and len(values.get(k.value.id, [])) > 1]


# Each kind yields functions that make one mistake in the scope.

def stale_variable(scope):
    """A field is read from the variable that it was made from, which has another value by now."""
    for node, fields in made_once(scope):
        for k in fields:
            reads = [n for n in nodes(scope) if isinstance(n, ast.Attribute) and named(n.value, node.targets[0].id)
                     and n.attr == k.arg and place(n) > place(node.value)]
            if reads:
                yield lambda k=k, reads=reads: [replace(scope, n, copy.deepcopy(k.value)) for n in reads]


def made_too_late(scope):
    """A record is made where it is needed, from variables that have other values by now."""
    for node, fields in made_once(scope):
        if fields and not any(isinstance(n, ast.NamedExpr) or called_function(n) for n in ast.walk(node.value)):
            for use in uses(scope, node.targets[0].id):
                yield lambda use=use, node=node: replace(scope, use, copy.deepcopy(node.value))


def uses(scope, name):
    """Where the variable is read, but for its fields."""
    of_fields = {id(n.value) for n in nodes(scope) if isinstance(n, ast.Attribute)}
    return [n for n in nodes(scope) if named(n, name) and isinstance(n.ctx, ast.Load) and id(n) not in of_fields]


def needed_whole(scope):
    """Where records are needed as objects. Not to print or to update them, where only the fields
    matter, nor in the list of what a function captures."""
    fields_only = set()
    for n in nodes(scope):
        if isinstance(n, ast.Attribute):
            fields_only.add(id(n.value))
        elif called(n, 'S') or called(n, 'upd'):
            fields_only.add(id(n.args[0]))
        elif isinstance(n, ast.FunctionDef):
            fields_only.update(map(id, n.args.defaults))
    return [n for n in nodes(scope) if named(n) and isinstance(n.ctx, ast.Load) and id(n) not in fields_only]


def made_again(scope):
    """A record that exists is made once more, so that there are two. Only a record that is not equal
    to itself field by field can show it, and only those count."""
    for use in needed_whole(scope):
        yield lambda use=use: replace(scope, use, parsed(f'again({use.id})')[0].value)


def wrong_branch(scope):
    """After a branch, a record has the value from before it."""
    done = set()
    parameters = {a.arg for a in scope.args.args} if isinstance(scope, ast.FunctionDef) else set()
    for owner in [scope] + nodes(scope):
        if isinstance(owner, ast.FunctionDef) and owner is not scope:
            continue
        for field in ('body', 'orelse'):
            block = getattr(owner, field, None)
            known = set(parameters) if owner is scope else set()
            for statement in block if isinstance(block, list) else []:
                if isinstance(statement, ast.Assign) and named(statement.targets[0]):
                    known.add(statement.targets[0].id)
                if isinstance(statement, ast.FunctionDef):
                    continue
                for branch in [statement] + nodes(statement):
                    for x in branch.body + branch.orelse if isinstance(branch, ast.If) else []:
                        if isinstance(x, ast.Assign) and named(x.targets[0]) and x.targets[0].id in known and id(x) not in done:
                            done.add(id(x))
                            yield lambda x=x: replace(scope, x, ast.Expr(x.value))


def first_round(scope):
    """Every round of a loop sees the fields that a record had before the loop."""
    for loop in nodes(scope):
        if not isinstance(loop, (ast.For, ast.While)):
            continue
        for name in assignments(loop):
            if is_record(name) and any(place(n) < place(loop) for n in assignments(scope)[name]):
                first = min(place(n) for n in assignments(loop)[name])
                # The value of `r = P(r.x)` is read before the assignment, though it stands after it.
                reads = [n for n in nodes(loop) if isinstance(n, ast.Attribute) and named(n.value, name)
                         and n.lineno <= first[0]]
                if reads:
                    def mistake(loop=loop, name=name, reads=reads):
                        before = f'{name}_before_{loop.lineno}'
                        for n in reads:
                            n.value.id = before
                        replace(scope, loop, parsed(f'{before} = {name}') + [loop])
                    yield mistake


def one_after_the_other(scope):
    """`r = P.{ x: r.y, y: r.x }` stores one field after the other, so that a later one sees it."""
    for node in nodes(scope):
        if isinstance(node, ast.Assign) and named(node.targets[0]) and called(node.value):
            r = node.targets[0].id
            if sum(isinstance(n, ast.Attribute) and named(n.value, r) for n in ast.walk(node.value)) > 1:
                def mistake(node=node, r=r):
                    steps = parsed('\n'.join(f'{r} = upd({r}, "{k.arg}", 0)' for k in node.value.keywords))
                    for step, k in zip(steps, node.value.keywords):
                        step.value.args[2] = k.value
                    replace(scope, node, steps)
                yield mistake


def shared_update(scope):
    """An update stores into a record that has another name as well."""
    for node in nodes(scope):
        if called(node, 'upd'):
            yield lambda node=node: setattr(node.func, 'id', 'store')


KINDS = [stale_variable, made_too_late, made_again, wrong_branch, first_round, one_after_the_other, shared_update]
# The share of the programs that have to notice a mistake that is made everywhere, in percent. Well
# below what is usual, so that a small change of the generator does not fail.
LEAST = 5


def changed(model, kind, choose):
    """The model with some of the possible mistakes of a kind, or None if there are none."""
    tree = ast.parse(model)
    mistakes = [m for scope in [tree] + [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)] for m in kind(scope)]
    if mistakes:
        for make in choose(mistakes):
            try:
                make()
            except Gone:
                pass
        return ast.fix_missing_locations(tree)


def outcome(code, tree, kind):
    """What the changed model prints. None if a record is made again that equals any copy of itself."""
    seen = []

    def again(m, r):
        new = records.Rec(r.type, m.fields(r))
        seen.append(not all(m.equal(getattr(r, f), getattr(r, f)) for f in m.types[r.type]))
        return new

    def store(m, r, field, value):
        setattr(r, field, value)
        return r
    printed = records.run_model(code, compile(tree, 'model', 'exec'), again=again, store=store)
    return None if kind is made_again and not any(seen) else printed


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--first', type=int, default=1)
    p.add_argument('--seeds', type=int, default=100)
    p.add_argument('--show', metavar='KIND', help='print the first model where one mistake of this kind was noticed')
    args = p.parse_args()
    # Kind -> how often it was noticed and how often it was made, in one place and everywhere.
    counts = {kind: [[0, 0], [0, 0]] for kind in KINDS}
    for seed in range(args.first, args.first + args.seeds):
        code, _, model, want = records.program(seed)
        for kind in KINDS:
            r = random.Random(f'{kind.__name__} {seed}')
            for count, choose in zip(counts[kind], (lambda found: [r.choice(found)], lambda found: found)):
                tree = changed(model, kind, choose)
                try:
                    got = tree and outcome(code, tree, kind)
                except (records.TooLong, RecursionError):
                    continue
                if got:
                    count[1] += 1
                    count[0] += not agrees(got, want)
                    if args.show == kind.__name__ and count is counts[kind][0] and count[0]:
                        print(f'seed {seed}\n{ast.unparse(tree)}')
                        return 0
    failed = False
    for kind, ((one, of), (every, of_every)) in counts.items():
        rare = every * 100 < LEAST * args.seeds
        failed |= rare
        print(f'{"FAILED" if rare else "ok":7}{kind.__name__:20} noticed in {every:4} of {of_every:4} programs if made '
              f'everywhere, in {one:4} of {of:4} if made once')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
