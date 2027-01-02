#!/usr/bin/env python3
"""Counts what the native code generator could leave out if it knew more: checks that cannot fail, questions that are answered already, the same
reads and calls again, and objects that nobody else gets. docs/plans/known-facts.md has the results.

    tools/bench/native/known_facts.py [PROGRAM ...]     some of examples/performance/native, and `compiler`, which checks its source
    tools/bench/native/known_facts.py --all PROGRAM     each kind on its own, with the functions that have most of it
    tools/bench/native/known_facts.py --of NAME PROGRAM what a call of this function does, like rt_arr__get
    tools/bench/native/known_facts.py --mistakes        checks that wrong answers are noticed

The code counts how often each block runs. What could go away is found in the SSA, and given as a part of all instructions that the process
executes. How many instructions a step becomes is an estimate. Each answer that is found is compared with what happened: a way that should never
be taken and was is an error of this tool.

A tool to find out what is worth building. It is not part of the regular checks. Only on macOS with arm64.
"""
import argparse
import collections
import os
import re
import struct
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(f'{HERE}/../../..')
sys.path[:0] = [f'{ROOT}/tools/checks/native', f'{ROOT}/tools/checks/native/machine_code']
from benchmark_check import benchmarks
from check import C_RUNTIME, NOT_RUN, no_machine_code
from loader import build_loader  # noqa: E402
from ssa_facts import Cost, Function, arguments, read, split, used, with_value  # noqa: E402

FOLDER = f'{ROOT}/target/known_facts'
MAIN = f'{ROOT}/src/main.tw'
SOURCES = {**{name: f'{ROOT}/examples/performance/native/{name}.tw' for name in benchmarks.PROGRAMS}, 'compiler': MAIN}
# Functions in C that only write to what they get for that.
QUIET = ('tw_allocate_slowly', 'new_array_filled', 'copy_array', 'new_array_from_data', 'rt_str__eq', 'rt_str__cmp', 'twinkle_text__find',
         'twinkle_text__same_at', 'host_twinkle_runtime_parse_float', 'host_twinkle_runtime_f64_to_string')
REASONS = {'NullReference': 'null', 'IllegalCast': 'type', 'CastOfNull': 'null', 'IndexOutOfBounds': 'index', 'MemoryOutOfBounds': 'index', 'DivisionByZero': 'division',
           'RemainderByZero': 'division', 'QuotientTooLarge': 'division', 'FloatNotAnInt': 'division'}
# What several kinds give together, where one check is only counted once. By how they start.
ROWS = {
    '1a. index, from what was asked and the limits of loops': ('index known', 'error known'),
    '1b. and the array in a vector has its length': ('index known', 'error known', 'index again'),
    '1c. and one check before a loop': ('index known', 'error known', 'index again', 'index of a loop'),
    '1.  all checks of an index': ('index',),
    '1d. and those of them that only the code around an array makes, not the program': ('bound of an array',),
    '2a. the same calculation or read again, no call between': ('same calculation', 'same read, no call'),
    '2b. and with calls between': ('same calculation', 'same read'),
    '2c. the same call again': ('same call',),
    '3a. checks for null': ('null',),
    '3b. and for the type': ('null', 'type'),
    '4.  questions that are answered already': ('question known', 'null known', 'type known'),
    '5a. objects that stay in the function': ('object stays', 'array stays'),
    '5b. and that are only given to functions': ('object stays', 'array stays', 'object called', 'array called'),
}


# ── Programs ──


def run(make, loader, name):
    """Makes the program and runs it with counters, and without to see how many instructions the process takes."""
    base = f'{FOLDER}/{name}'
    args = ['check', MAIN] if name == 'compiler' else []
    subprocess.run([make, SOURCES[name], f'{base}.usual'], check=True)
    p = subprocess.run(['/usr/bin/time', '-l', loader, 'run', f'{base}.usual.image', *args], capture_output=True, text=True,
                       env={k: v for k, v in os.environ.items() if k != 'FACTS'} | {'BLOCKS': os.devnull}, check=True)
    whole = int(re.search(r'(\d+)\s+instructions retired', p.stderr)[1])
    subprocess.run([make, SOURCES[name], base, 'facts'], check=True)
    blocks = []
    with open(f'{base}.ssa') as f:
        for line in f:
            if line[0] == 'F':
                blocks.append(0)
            blocks[-1] += line[0] == 'B'
    with open(f'{base}.facts', 'wb') as f:
        f.write(struct.pack(f'<{len(blocks)}I', *blocks))
    subprocess.run([loader, 'run', f'{base}.image', *args], stdout=subprocess.DEVNULL, check=True,
                   env={**os.environ, 'FACTS': f'{base}.facts', 'COUNTED': f'{base}.counted'})
    return whole, [Function(*f) for f in read(base)]


# ── What could go away ──


def leaves(name):
    if isinstance(name, str) and name[:1] == 'v':
        yield name
    elif isinstance(name, tuple):
        for x in name[1:]:
            yield from leaves(x)


def reason(f, b):
    """Which trap the way from b leads to, or `error` for a message of the program."""
    while True:
        block = f.blocks[b]
        if block.end[0] == 'trap':
            return block.end[1]
        if block.end[0] not in ('go', 'branch') or any(op[0] == 'call' for _, op in block.steps):
            return 'error'
        b = int(block.end[1 if block.end[0] == 'go' else 2])


def is_step(f, name, v, deep=0):
    """Whether it is v and a constant, on each way."""
    if name == v:
        return deep > 0
    if deep > 5:
        return False
    if isinstance(name, tuple):
        return name[0] == 'Add' and isinstance(name[2], int) and is_step(f, name[1], v, deep + 1)
    return isinstance(name, str) and f._in_each_round(name, lambda a, _: a == v or is_step(f, a, v, deep + 1))


def kind_of_index(f, question, b):
    """What else says that it is right."""
    for q in question[1:] if question[0] == 'Or' else [question]:
        if not isinstance(q, tuple) or q[0] != 'compare' or not q[1].startswith('Greater'):
            continue
        _, _, index, length = q
        if isinstance(length, tuple) and length[0] == 'read' and length[4:] == (4, '4') and isinstance(length[1], tuple) and length[1][0] == 'read':
            vector = length[1][1]
            if any(x[0] == 'le' and x[1] == index and x[3] == -1 and isinstance(x[2], tuple) and x[2][:2] == ('read', vector) for x in f.facts(b)):
                return 'index again, for the array in a vector'
        v = index[1] if isinstance(index, tuple) and index[0] == 'Add' and isinstance(index[2], int) else index
        if isinstance(v, str) and v in f.parameter and f.at[v] in f.loops[b]:
            start, i = f.parameter[v]
            if (all(is_step(f, f.name(f.handed(p)[i]), v, 1) for p in f.before[start] if p >= start)
                    and all(f.at[x] < start for x in leaves(length))):
                return 'index of a loop, which a check before it could have for all rounds'
        if isinstance(index, tuple) and index[0] == 'And' and index[2] == 31:
            return 'index in a node of a tree, by 5 of its bits'
        if isinstance(index, int):
            return 'index that is a constant'
    return 'index, others'


def questions(f):
    """(kind, block) for each question, and (kind, times) for those whose answer depends on the way to them."""
    found, on_the_way = [], 0
    for b in f.blocks:
        if not b.n or b.end[0] not in ('branch', 'choose'):
            continue
        question = f.name(b.end[1])
        if b.end[0] == 'choose':
            if any(x[:2] == ('equal', question) for x in f.facts(b.id)):
                found.append(('question known', b))
            continue
        yes, no = int(b.end[2]), int(b.end[3])
        answer = f.answer(question, b.id)
        if answer is not None and yes != no and f.blocks[no if answer else yes].n:
            sys.exit(f'{f.symbol}, block {b.id}: this happened, and should not: {question} is {not answer}')
        if f.fails[yes] != f.fails[no]:
            trap = reason(f, yes if f.fails[yes] else no)
            kind = REASONS.get(trap, 'error')
            # The program has asked before whether its own index is right, with an error of its own.
            if trap == 'IndexOutOfBounds':
                found.append(('bound of an array', b))
            # A wrong index in the source ends with a call of `error`.
            if kind == 'error' and isinstance(question, tuple) and (question[0] == 'Or' or 'Unsigned' in question[1]):
                kind = 'index'
            if isinstance(question, tuple) and question[0] == 'overflows':
                kind = f'a result that may not fit, {question[1]}'
            if answer is not None:
                found.append((f'{kind} known', b))
            else:
                found.append((kind_of_index(f, question, b.id) if kind == 'index' and isinstance(question, tuple) else kind, b))
        elif answer is not None:
            found.append(('question known', b))
        else:
            names = list(leaves(question))
            if len(names) == 1 and f.parameter.get(names[0], (0, 0))[0] == b.id > 0:
                i = f.parameter[names[0]][1]
                on_the_way += sum(f.blocks[p].n for p in f.before[b.id]
                                  if f.answer(with_value(question, names[0], f.name(f.handed(p)[i])), p) is not None)
    return found, on_the_way


def between(f, a, b, i, op, name, writes):
    """What can have changed a field since the same read in the block a, if this is step i of the block b."""
    def worst(steps):
        out = 0
        for _, other in steps:
            if other[0] in ('write', 'publish') and other[4:6] == op[4:6] and not f.is_stack(other[1]) or other[0] == 'check':
                out = max(out, 1 if other[0] != 'check' else 2)
            elif other[0] == 'call' and not (other[1] == 'c' and other[2] in QUIET and other[2] != 'copy_array'):
                out = max(out, 2 if other[1] == 'known' and not writes.get(other[2], 'unknown') else 3)
        return out
    first = next(k for k, (_, o) in enumerate(f.blocks[a].steps) if o[0] == 'read' and f.name_of_read(o) == name)
    if a == b and first < i:
        out = worst(f.blocks[a].steps[first + 1:i])
    else:
        out, seen, waiting = max(worst(f.blocks[a].steps[first + 1:]), worst(f.blocks[b].steps[:i])), {a}, list(f.before[b])
        while waiting:
            x = waiting.pop()
            if x not in seen:
                seen.add(x)
                out = max(out, worst(f.blocks[x].steps))
                waiting += f.before[x]
    return ('no call between', 'no call between, but a write of this kind', 'a call between that writes nothing', 'another call between')[out]


def repeated(f, cost, writes, whole_cost):
    seen = collections.defaultdict(list)
    for b in f.blocks:
        for i, (results, op) in enumerate(b.steps):
            if op[0] == 'call' and op[1] == 'known':
                name, kind = (op[2], *map(f.name, arguments(op))), 'same call'
                n = whole_cost.get(op[2], 0) + 1 + len(arguments(op))
                kind += ', which writes nothing' if not writes.get(op[2], 'unknown') else ', which writes something'
            elif op[0] in ('read', 'calc', 'compare', 'convert') and cost.step(results, op):
                name, kind, n = f.name_of_read(op) if op[0] == 'read' else f.name(results[0]), 'same calculation', cost.step(results, op)
                # An address in an object is only good until objects move.
                address = op[0] == 'calc' and any(f.made.get(v, [''])[:2] == ['convert', 'AsAddress'] for v in op[2:4])
                if isinstance(name, (int, str)) or address or 'stack' in str(name):
                    continue
            else:
                continue
            before = [x for x in seen[op[0], name] if f.dominates(x, b.id)]
            if b.n and before:
                if op[0] == 'read':
                    kind = 'same read, ' + ('of what never changes' if op[6] == 'Never' else between(f, before[-1], b.id, i, op, name, writes))
                yield kind, b.n, n
            seen[op[0], name].append(b.id)


def made_objects(f):
    """(value, block, `object` or `array`)"""
    for b in f.blocks:
        for i, v in enumerate(b.params):
            if b.id and any(f.made.get(a, [])[:3] == ['call', 'c', 'tw_allocate_slowly'] for p in f.before[b.id] for a in f.handed(p)[i:i + 1]):
                yield v, b, 'object'
        for results, op in b.steps:
            if op[:2] == ['call', 'c'] and op[2] in ('new_array_filled', 'new_array_from_data'):
                yield results[0], b, 'array'


def users_of(f):
    out = collections.defaultdict(list)
    for b in f.blocks:
        for results, op in [*b.steps, ([], b.end)]:
            for v in used(op):
                out[v].append((b, results, op))
    return out


def leaves_by(f, v, users, harmless):
    """How an object gets to somebody else: `stored`, `called` or `returned`, or `stays`. `harmless` are parameters that stay in their function."""
    seen, waiting, called = {v}, [v], False
    while waiting:
        x = waiting.pop()
        for _, results, op in users[x]:
            more = []
            if op[0] in ('write', 'publish', 'writecell', 'swap') and x in op[6:]:
                return 'stored'
            if op[0] in ('convert', 'calc', 'either'):
                more = [r for r in results if f.kind(r) in 'rl']
            elif op[0] in ('call', 'tail'):
                known = op[0] == 'call' and op[1] == 'known' and all((op[2], i) in harmless for i, a in enumerate(arguments(op)) if a == x)
                called = called or known
                if not known and not (op[1] == 'c' and op[2] in QUIET):
                    return 'called'
            elif op[0] == 'go':
                more = [p for p, a in zip(f.blocks[int(op[1])].params, arguments(op)) if a == x]
            elif op[0] == 'return':
                return 'returned'
            waiting += [r for r in more if r not in seen]
            seen.update(more)
    return 'stays, and others use it meanwhile' if called else 'stays'


def what_writes(functions):
    """By function, whether it writes to something that it has not made, or calls one that does or that nobody knows."""
    calls, writes = {}, {}
    for f in functions:
        new, before = {v for v, _, _ in made_objects(f)}, -1
        while len(new) != before:
            before = len(new)
            for b in f.blocks:
                new.update(r for results, op in b.steps if op[0] in ('convert', 'calc') and new & set(used(op)) for r in results)
                new.update(v for i, v in enumerate(b.params) if b.id and all(f.handed(p)[i] in new for p in f.before[b.id]))
        called, wrong = set(), False
        for b in f.blocks:
            if f.fails[b.id]:
                continue
            for _, op in [*b.steps, ([], b.end)]:
                if op[0] in ('write', 'publish'):
                    wrong = wrong or op[1] not in new and not f.is_stack(op[1])
                elif op[0] in ('writecell', 'swap', 'readcell'):
                    wrong = True
                elif op[0] in ('call', 'tail') and op[1] == 'known':
                    called.add(op[2])
                elif op[0] in ('call', 'tail'):
                    wrong = wrong or op[1] == 'closure' or op[2] not in QUIET or op[2] == 'copy_array' and arguments(op)[1] not in new
        calls[f.symbol], writes[f.symbol] = called, wrong
    changed = True
    while changed:
        more = [f for f in writes if not writes[f] and any(writes.get(c, True) for c in calls[f])]
        writes.update((f, True) for f in more)
        changed = bool(more)
    return writes


def with_callees(functions, costs):
    """About how many instructions a call of each function takes, with what it calls."""
    calls = {}
    for f in functions:
        calls[f.symbol] = collections.Counter()
        for b in f.blocks:
            for _, op in [*b.steps, ([], b.end)]:
                if b.n and op[0] in ('call', 'tail') and op[1] == 'known' and op[2] != f.symbol:
                    calls[f.symbol][op[2]] += b.n
    times = {f.symbol: max(1, f.blocks[0].n) for f in functions}
    alone = {f: costs[f].all() / times[f] for f in times}
    out = alone
    for _ in range(30):
        out = {f: min(1e9, alone[f] + sum(n * out.get(g, 0) for g, n in calls[f].items()) / times[f]) for f in times}
    return out


def count(functions):
    """By kind and function (times, instructions)."""
    out = collections.defaultdict(lambda: collections.defaultdict(lambda: [0, 0]))

    def add(kind, f, times, instructions):
        out[kind][f.symbol][0] += times
        out[kind][f.symbol][1] += instructions
    functions = [f for f in functions]
    costs = {f.symbol: Cost(f) for f in functions}
    writes, whole_cost = what_writes(functions), with_callees([f for f in functions if f.blocks[0].n], costs)
    users = {f.symbol: users_of(f) for f in functions}
    harmless, before = {(f.symbol, i) for f in functions for i, v in enumerate(f.blocks[0].params) if f.kind(v) == 'r'}, -1
    while len(harmless) != before:
        before = len(harmless)
        harmless -= {(f.symbol, i) for f in functions for i, v in enumerate(f.blocks[0].params)
                     if (f.symbol, i) in harmless and not leaves_by(f, v, users[f.symbol], harmless).startswith('stays')}
    for f in functions:
        if not f.blocks[0].n:
            continue
        cost = costs[f.symbol]
        found, on_the_way = questions(f)
        for kind in {kind for kind, _ in found}:
            blocks = [b for k, b in found if k == kind]
            add(kind, f, sum(b.n for b in blocks), cost.without(blocks))
        for row, starts in ROWS.items():
            blocks = [b for k, b in found if k.startswith(starts)]
            add(row, f, sum(b.n for b in blocks), cost.without(blocks))
        add('question known on some ways to it', f, on_the_way, 2 * on_the_way)
        others = [(kind, n, n * each) for kind, n, each in repeated(f, cost, writes, whole_cost)]
        for v, b, what in made_objects(f):
            if b.n:
                # Taking the room, or a call that also fills it, and what is read and written there.
                more = sum(x.n for x, _, op in users[f.symbol][v] if op[0] in ('read', 'write'))
                others.append((f'{what} {leaves_by(f, v, users[f.symbol], harmless)}', b.n, (9 if what == 'object' else 40) * b.n + more))
        for kind, times, instructions in others:
            add(kind, f, times, instructions)
            for row, starts in ROWS.items():
                if kind.startswith(starts):
                    add(row, f, times, instructions)
    return out


def show(functions, symbol, whole):
    """How many instructions of a call are checks, and how many are in loops."""
    f = next(f for f in functions if f.symbol == symbol)
    cost, times = Cost(f), max(1, f.blocks[0].n)
    print(f'{symbol}: {times / 1e6:.2f} M calls, {cost.all() / times:.1f} instructions each, {100 * cost.all() / whole:.1f}% of all')
    found = collections.defaultdict(list)
    for kind, b in questions(f)[0]:
        found[f'checks: {kind}' if not kind.startswith('question') else kind].append(b)
    rows = {'to enter and leave': 8 * times, **{kind: cost.without(blocks) for kind, blocks in found.items()}}
    rows['the rest in loops'] = sum(b.n * (cost.block(b) - (b.end[0] == 'branch' and any(b is x for v in found.values() for x in v)) * cost.end(b.end))
                                    for b in f.blocks if f.loops[b.id])
    for what, n in rows.items():
        print(f'    {n / times:6.1f}  {what}')
    for b in f.blocks:
        for _, op in [*b.steps, ([], b.end)]:
            if b.n and op[0] in ('call', 'tail'):
                print(f'    {b.n / times:6.2f}  calls of {op[2]}')


def notices_mistakes(functions):
    """Whether limits that are one off give an answer that the run contradicts."""
    ok = True
    for what, off in (('at_most', 1), ('at_least', -1)):
        right = getattr(Function, what)
        setattr(Function, what, lambda f, v, *rest, right=right, off=off, n=1 if what == 'at_most' else 0:
                right(f, v, *rest[:n], rest[n] + off, *rest[n + 1:]))
        try:
            count(functions)
            ok = False
            print(f'MISSED  {what} is one off')
        except SystemExit:
            print(f'ok      {what} is one off')
        setattr(Function, what, right)
    return ok


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('programs', nargs='*', metavar='PROGRAM')
    p.add_argument('--all', action='store_true')
    p.add_argument('--of', metavar='NAME')
    p.add_argument('--mistakes', action='store_true')
    p.add_argument('--twk', default=os.environ.get('TWK', f'{ROOT}/target/twk'))
    args = p.parse_args()
    if no_machine_code():
        return NOT_RUN
    programs = args.programs or (['parser'] if args.mistakes else list(SOURCES))
    os.makedirs(FOLDER, exist_ok=True)
    make = f'{FOLDER}/make'
    subprocess.run([f'{C_RUNTIME}/build.sh', f'{ROOT}/src/tests/make_whole_program.tw', '-o', make, '--strip-debug'], check=True,
                   env={**os.environ, 'TWK': args.twk})
    loader = build_loader(args.twk, FOLDER, '-DTW_COUNT_BLOCKS', '-DTW_THREADS=1')
    table = {}
    for name in programs:
        whole, functions = run(make, loader, name)
        if args.mistakes:
            count(functions)
            return 0 if notices_mistakes([Function(f.symbol, f.kinds, f.blocks) for f in functions]) else 1
        if args.of:
            show(functions, args.of, whole)
            continue
        found = count(functions)
        table[name] = {kind: 100 * sum(x[1] for x in by.values()) / whole for kind, by in found.items()}
        if args.all:
            print(f'{name}: {whole / 1e6:,.0f} M instructions')
            for kind, by in sorted(found.items()):
                most = ', '.join(f'{f} {100 * n / whole:.1f}' for f, (_, n) in sorted(by.items(), key=lambda x: -x[1][1])[:3])
                print(f'{kind:70}{sum(x[0] for x in by.values()) / 1e6:10.2f} M times{table[name][kind]:7.2f}%   {most}')
    if args.of:
        return 0
    print('\n| In % of all instructions | ' + ' | '.join(f'`{name}`' for name in programs) + ' |\n|' + ' --- |' * (len(programs) + 1))
    for row in ROWS:
        print(f'| {row} | ' + ' | '.join(f'{table[name].get(row, 0):.1f}' for name in programs) + ' |')
    return 0


if __name__ == '__main__':
    sys.exit(main())
