#!/usr/bin/env python3
"""Random loops that update vectors and records in the variables of one function, partly
through small helpers, with a few statements in between that share, resize or replace them.

    loops.py NEW.wasm REFERENCE.wasm FIRST_SEED LAST_SEED

Some of them are top-level code, where the variables belong to the file. A function may read
those, called from the loops, from a task or only later.

Every program has to print the same as with the reference compiler, and with
TWINKLE_ALWAYS_COPY=1. Programs that differ are kept.
"""
import os
import random
import sys
from concurrent.futures import ThreadPoolExecutor

from modes import OUT, modes, run

MODES = modes(sys.argv[1], sys.argv[2])
seeds = range(int(sys.argv[3]), int(sys.argv[4]))

HEAD = """type R = .{ a: Int, b: Int, x: Float, s: String, xs: Vector<ELEM>, ok: Bool }

type W = .{ r: R, n: Int }

type E = { Vv(Vector<ELEM>), Rr(R), Both(R, Vector<ELEM>), No }

fn elem(i: Int) ELEM { TO }
fn num(e: ELEM) Int { FROM }
fn mk(n: Int, k: Int) Vector<ELEM> { collect i in 0..n { elem(i * 7 + k) } }
fn dg(xs: Vector<ELEM>) Int {
  s := xs.len()
  for x in xs { s = (s * 31 + num(x)) % 1000003 }
  s
}
fn fx(x: Float) Int { if x == x { (x * 4.0).to_int() % 1000 } else { 7 } }
fn mkr(n: Int, k: Int) R { .{ a: k, b: 1, x: 0.5, s: "s", xs: mk(n, k), ok: true } }
fn dr(r: R) Int { r.a * 3 + r.b * 5 + fx(r.x) + r.s.len() * 11 + dg(r.xs) * 13 + if r.ok { 1 } else { 0 } }
fn put(v: Vector<ELEM>, i: Int, e: ELEM) Vector<ELEM> { v[i % v.len()] = e  v }
fn swap(v: Vector<ELEM>, i: Int, j: Int) Vector<ELEM> {
  t := v[i % v.len()]
  v[i % v.len()] = v[j % v.len()]
  v[j % v.len()] = t
  v
}
fn less(v: Vector<ELEM>) Vector<ELEM> { if v.len() > 2 { v.drop_last() } else { v } }
fn at(v: Vector<ELEM>, i: Int) Int { num(v[i % v.len()]) }
fn other(v: Vector<ELEM>, w: Vector<ELEM>, i: Int) Vector<ELEM> { v[i % v.len()] = w[i % w.len()]  w }
fn step(r: R, i: Int) R { r.a = (r.a + i) % 10007  r.ok = !r.ok  r }
fn bump(r: R) R { r = step(r, 1)  r.b = (r.b * 3 + r.a) % 10007  if r.b % 2 == 0 { r.x = r.x + 0.25 }  r }
fn turn(r: R, q: R) R { q.a = r.b  q.b = r.a  q }
fn rput(r: R, i: Int, e: ELEM) R { r.xs[i % r.xs.len()] = e  r }
"""
# A record with a `Float` is mostly not kept in variables, so every other seed does without.
NO_FLOAT = [
    ('x: Float,', 'x: Int,'), ('fn fx(x: Float) Int { if x == x { (x * 4.0).to_int() % 1000 } else { 7 } }', 'fn fx(x: Int) Int { x }'),
    ('x: 0.5,', 'x: 2,'), ('.x + 0.25', '.x + 1'), ('.x + 0.5', '.x + 2'), ('.x = 0.0 / 0.0', '.x = 9'),
]
ELEMENTS = {
    'Int': ('i % 1009', 'e'),
    'Float': ('(i % 1009).to_float() + 0.5', 'e.to_int()'),
    'Byte': ('Byte.from_int(i % 256).unwrap()', 'e.to_int()'),
    'Bool': ('i % 3 == 0', 'if e { 1 } else { 0 }'),
    'String': ('"n${i % 97}"', 'e.len()'),
}


def gen(r, idx, seen=None, tasks=False):
    # `seen` is a list for top-level code: the variables that the function `see` reads, also
    # in a task if there are any.
    top = seen is not None
    vs, rs = ['v0', 'v1', 'v2'], ['r0', 'r1']
    lines = []
    count = [0]

    def fresh(p):
        count[0] += 1
        return f'{p}{count[0]}'

    def num(at):
        c = r.randrange(9)
        v, q = r.choice(vs), r.choice(rs)
        return [str(r.randrange(70)), at, at, f'({at} + {r.randrange(40)})', f'at({v}, {at})',
                f'num({v}[{at} % {v}.len()])', f'{q}.a', f'{q}.b', f'num({q}.xs[{at} % {q}.xs.len()])'][c]

    # Mostly the accesses that loops are made of; `rare` ones share or replace something.
    def stmt(ind, depth, at, rare):
        p = '  ' * ind
        v, w, q, u = r.choice(vs), r.choice(vs), r.choice(rs), r.choice(rs)
        if seen and r.random() < 0.04:
            lines.append(p + f'acc = (acc + {r.choice(["see()", "call(see)"])}) % 1000003')
        i, j = num(at), num(at)
        if r.random() < rare:
            c = r.randrange(19)
            lines.append(p + [
                f'{v} = {w}', f'{v} = .append(elem({i}))', f'kept = .append({v})', f'{v} = {q}.xs', f'{q}.xs = {v}',
                f'{q} = {u}', f'rows = .append({q})', f'fs = .append(fn() {{ dg({v}) }})', f'fs = .append(fn() {{ dr({q}) }})',
                f'{v} = mk({v}.len() % 90 + 2, {at})', f'{v} = other({v}, {w}, {i})', f'{q} = turn({q}, {u})',
                f'{v} = if {i} % 2 == 0 {{ {v} }} else {{ {w} }}', f'o.r = {q}', f'{q} = o.r', f'acc = (acc + dr({q})) % 1000003',
                f'{v} = less({v})', f'{q}.xs = less({q}.xs).append(elem({i}))', f'{v} = less({w}).append(elem({j}))'][c])
            return
        c = r.randrange(22)
        if c < 5:
            lines.append(p + f'{v}[{i} % {v}.len()] = elem({j})')
        elif c < 7:
            lines.append(p + f'{v} = {r.choice([f"put({v}, {i}, elem({j}))", f"{v}.set_at({i} % {v}.len(), elem({j}))", f"swap({v}, {i}, {j})"])}')
        elif c < 9:
            lines.append(p + f'acc = (acc * 3 + {i}) % 1000003')
        elif c < 13:
            f = r.choice(['a', 'b'])
            lines.append(p + f'{q}.{f} = ({q}.{r.choice("ab")} + {i}) % 10007')
        elif c == 13:
            lines.append(p + r.choice([f'{q}.x = {q}.x + 0.5', f'{q}.x = 0.0 / 0.0', f'{q}.ok = {i} % 2 == 0', f'{q}.s = "t${{{at} % 13}}"']))
        elif c < 16:
            lines.append(p + r.choice([f'{q} = step({q}, {i})', f'{q} = bump({q})', f'{q} = rput({q}, {i}, elem({j}))', f'{q}.xs[{i} % {q}.xs.len()] = elem({j})']))
        elif c == 16:
            lines.append(p + f'o.r.a = (o.r.a + {i}) % 10007')
        elif c == 17 and depth < 3:
            lines.append(p + f'if {i} % {r.choice([2, 3, 7])} == {r.randrange(2)} {{')
            for _ in range(r.randrange(1, 4)):
                stmt(ind + 1, depth + 1, at, rare)
            lines.append(p + '}')
        elif c == 18 and depth < 3:
            lines.append(p + f'if {i} % 11 == 10 {{ {r.choice(["break", "continue", "break" if top else f"return acc + dg({v}) + dr({q})"])} }}')
        elif c == 19 and depth < 2:
            loop(ind, depth + 1, rare)
        elif c == 20:
            match(ind, depth, at, rare)
        else:
            lines.append(p + f'{v}[{at} % {v}.len()] = {v}[({at} + 1) % {v}.len()]')

    # The names that a match binds are used like the other variables in the arm.
    def match(ind, depth, at, rare):
        p, x, q = '  ' * ind, fresh('x'), fresh('q')
        if r.random() < 0.5:
            lines.append(p + f'case d.get({num(at)} % 5) {{')
            arms = [(f'.Some({x})', x, None), ('.None', None, None)]
        else:
            lines.append(p + f'case es[{num(at)} % es.len()] {{')
            arms = [(f'.Vv({x})', x, None), (f'.Rr({q})', None, q), (f'.Both({q}, {x})', x, q), ('.No', None, None)]
        for pattern, vec, rec in arms:
            lines.append(p + f'  {pattern} => {{')
            vs.extend([vec] * 3 if vec else [])
            rs.extend([rec] * 3 if rec else [])
            for _ in range(r.randrange(1, 4)):
                stmt(ind + 2, max(depth, 1), at, rare)
            if vec:
                lines.append(p + f'    acc = (acc + dg({vec})) % 1000003')
                del vs[-3:]
            if rec:
                lines.append(p + f'    acc = (acc + dr({rec})) % 1000003')
                del rs[-3:]
            lines.append(p + '  },')
        lines.append(p + '}')

    def loop(ind, depth, rare):
        p, at = '  ' * ind, fresh('i')
        end = r.choice(['0', '1', '3', '9', '20', 'n % 40', 'v0.len() % 40', 'r0.b % 9'])
        if depth > 1:
            end = r.choice(['0', '2', '5', 'n % 7'])
        lines.append(p + f'for {at} in 0..{end} {{')
        for _ in range(r.randrange(1, 7)):
            stmt(ind + 1, depth, at, rare)
        lines.append(p + '}')

    if top:
        n = r.choice([2, 31, 33, 65, 200])
        lines += [f'n := {n}', 'v0 := mk(n, 1)', 'r0 := mkr(n, 2)']
    else:
        lines.append(f'fn t{idx}(n: Int, v0: Vector<ELEM>, r0: R) Int {{')
    lines += [f'  v1 := {r.choice(["mk(n, 3)", "v0", "r0.xs", "mk(40, 1)"])}', '  v2 := mk(n + 1, 4)',
              f'  r1 := {r.choice(["mkr(n, 5)", "r0"])}', '  o := W.{ r: mkr(n, 6), n }', '  acc := 0',
              '  kept: Vector<Vector<ELEM>> = []', '  rows: Vector<R> = []', '  fs: Vector<fn() Int> = []']
    lines += ['  d: Dict<Int, Vector<ELEM>> = Dict.new()', '  for k in 1..4 { d[k] = mk(n + k, k) }',
              '  es: Vector<E> = [.Vv(v1), .No, .Rr(r1), .Both(r0, v0), .Vv(mk(5, 5))]']
    if seen and tasks:
        lines.append(f'task{idx} := Task.spawn(fn() Int {{ see() }})')
        lines.append(f'acc = (acc + task{idx}.await()) % 1000003')
    for _ in range(r.randrange(1, 4)):
        for _ in range(r.randrange(3)):
            stmt(1, 3, 'n', 0.5)
        loop(1, 1, r.choice([0, 0, 0.05, 0.2]))
    lines.append('  for x in kept { acc = (acc * 3 + dg(x)) % 1000003 }')
    lines.append('  for x in rows { acc = (acc * 3 + dr(x)) % 1000003 }')
    lines.append('  for f in fs { acc = (acc * 3 + f()) % 1000003 }')
    lines.append('  acc = (acc + dg(v0) + dg(v1) * 3 + dg(v2) * 5 + dr(o.r)) % 1000003')
    lines.append('  for x in d.values() { acc = (acc * 3 + dg(x)) % 1000003 }')
    lines.append('  same := if r0 == r1 { 1 } else { 0 }')
    if top:
        lines.append(f'println("top {idx} ${{acc * 10 + dr(r0) * 7 + dr(r1) * 11 + same}}")')
    else:
        lines.append('  acc * 10 + dr(r0) * 7 + dr(r1) * 11 + same')
        lines.append('}')
    return '\n'.join(lines) + '\n'


def one(seed):
    r = random.Random(seed)
    ty = list(ELEMENTS)[seed % len(ELEMENTS)]
    to, back = ELEMENTS[ty]
    src = HEAD.replace('TO }', to + ' }').replace('FROM', back)
    count = 30
    for i in range(count):
        src += gen(r, i)
    seen = [f'dg({v})' for v in ['v0', 'v1', 'v2'] if r.random() < 0.3]
    seen += [f'dr({q})' for q in ['r0', 'r1', 'o.r'] if r.random() < 0.3] + ['acc'] * (r.random() < 0.3)
    if seen:
        src += f'fn call(f: fn() Int) Int {{ f() }}\nfn see() Int {{ ({" + ".join(seen)}) % 1000003 }}\n'
    tasks = r.random() < 0.3
    for i in range(8):
        src += gen(r, i, seen, tasks and i % 3 == 0)
    # The arguments are still used after the call.
    for i in range(count):
        src += (f'for n in [2, 31, 33, 65, 200] {{\n  a := mk(n, 1)\n  b := mkr(n, 2)\n'
                f'  println("t{i} ${{n}} ${{t{i}(n, a, b)}} ${{dg(a)}} ${{dr(b)}}")\n}}\n')
    if seed // len(ELEMENTS) % 2:
        for old, new in NO_FLOAT:
            src = src.replace(old, new)
    src = src.replace('ELEM', ty)
    path = f'{OUT}/loops_{seed}.tw'
    with open(path, 'w') as f:
        f.write(src)
    results = {m: run(path, *how) for m, how in MODES.items()}
    base = results['reference']
    problems = []
    if base[0]:
        problems.append(f'{seed} does not run: {base[1][:300]} {base[2]}')
    for m, got in results.items():
        if got[:2] != base[:2]:
            differ = [(a, b) for a, b in zip(base[1].splitlines(), got[1].splitlines()) if a != b][:2]
            problems.append(f'{seed} {m} differs, exit {got[0]}: {differ} {got[2]}')
    if not problems:
        os.remove(path)
    return problems


bad = 0
with ThreadPoolExecutor(4) as ex:
    for problems in ex.map(one, seeds):
        for p in problems:
            print(p)
            bad += 1
print('programs', len(seeds), 'problems', bad)
sys.exit(bad > 0)
