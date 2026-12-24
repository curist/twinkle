#!/usr/bin/env python3
"""Random programs that move Int and Bool vectors through containers, checked against a
list model: vectors, dicts, options, tuples, records, closures and generic functions.

Usage, from the repository root:

    python3 tools/vector_fuzz/containers.py boot.wasm FIRST_SEED LAST_SEED
"""
import os
import random
import sys
from concurrent.futures import ThreadPoolExecutor

sys.dont_write_bytecode = True
from modes import MODES, OUT, run

wasm = sys.argv[1]
seeds = range(int(sys.argv[2]), int(sys.argv[3]))
NAMES = 'abc'
SIZES = [0, 1, 3, 31, 32, 33, 64, 65, 100, 1056, 1057, 2100]
HEAD = """type R<T> = .{ xs: Vector<T>, tag: Int }
type Held<T> = { Nothing, One(Vector<T>), Two(Vector<T>, Vector<T>) }
fn ints(n: Int, k: Int) Vector<Int> { collect i in 0..n { (i * 7 + k) % 101 } }
fn bools(n: Int, k: Int) Vector<Bool> { collect i in 0..n { (i * 7 + k) % 3 == 0 } }
fn di(xs: Vector<Int>) Int { s := xs.len()  for x in xs { s = (s * 31 + x) % 1000003 }  s }
fn db(xs: Vector<Bool>) Int { s := xs.len()  for x in xs { s = (s * 31 + if x { 1 } else { 2 }) % 1000003 }  s }
fn put<T>(xs: Vector<T>, i: Int, v: T) Vector<T> { if xs.len() > 0 { xs[i % xs.len()] = v }  xs }
fn same<T>(xs: Vector<T>) Vector<T> { xs }
fn last_of<T>(xss: Vector<Vector<T>>) Vector<T> { xss[xss.len() - 1] }
fn twice<T>(f: fn(Vector<T>) Vector<T>, xs: Vector<T>) Vector<T> { f(f(xs)) }
"""


def digest(xs):
    s = len(xs)
    for x in xs:
        s = (s * 31 + (x if type(x) is int else 1 if x else 2)) % 1000003
    return s


def function(r, t):
    """The source of one function, and what it prints."""
    of_int = r.random() < 0.6
    ty, make, dg = ('Int', 'ints', 'di') if of_int else ('Bool', 'bools', 'db')

    def value():
        return r.randrange(101) if of_int else r.random() < 0.5

    def lit(v):
        return str(v) if of_int else str(v).lower()

    def fresh():
        n, k = r.choice(SIZES), r.randrange(100)
        return f'{make}({n}, {k})', [(i * 7 + k) % 101 if of_int else (i * 7 + k) % 3 == 0 for i in range(n)]

    out = []
    want = []
    vs = {}
    for v in NAMES:
        src, vs[v] = fresh()
        out.append(f'{v} := {src}')
    rows = [vs['a'], vs['b'], vs['a']]
    out.append(f'rows: Vector<Vector<{ty}>> = [a, b, a]')
    out.append(f'held: Held<{ty}> = .Nothing')
    out.append(f'groups: Dict<Int, Vector<{ty}>> = Dict.new()')
    groups = {}
    rec = vs['c']
    out.append(f'recs: Vector<R<{ty}>> = [.{{ xs: c, tag: 1 }}]')
    held = None
    for step in range(r.randrange(15, 40)):
        v, x, y = (r.choice(NAMES) for _ in range(3))
        c = r.randrange(24)
        w = value()
        i = r.choice([0, 1, 31, 32, 33, 64, 1055, 2099, r.randrange(2100)])
        j = r.randrange(len(rows))
        k = r.randrange(4)

        def updated(xs):
            if xs:
                xs = xs[:]
                xs[i % len(xs)] = w
            return xs

        if c < 3:
            out.append(f'if {v}.len() > 0 {{ {v}[{i} % {v}.len()] = {lit(w)} }}')
            vs[v] = updated(vs[v])
        elif c == 3:
            out.append(f'if rows[{j}].len() > 0 {{ rows[{j}][{i} % rows[{j}].len()] = {lit(w)} }}')
            rows[j] = updated(rows[j])
        elif c == 4:
            out.append(f'rows[{j}] = {v}')
            rows[j] = vs[v]
        elif c == 5:
            out.append(f'{v} = rows[{j}]')
            vs[v] = rows[j]
        elif c == 6 and len(rows) < 40:
            out.append(f'rows = .append({v}.append({lit(w)}))')
            rows = rows + [vs[v] + [w]]
        elif c == 7:
            out.append(f'groups[{k}] = {v}')
            groups[k] = vs[v]
        elif c == 8:
            out.append(f'groups[{k}] = groups.get({k}).unwrap_or([]).append({lit(w)})')
            groups[k] = groups.get(k, []) + [w]
        elif c == 9:
            out.append(f'{v} = groups.get({k}).unwrap_or({x})')
            vs[v] = groups.get(k, vs[x])
        elif c == 10:
            out.append(f'recs[0] = .{{ xs: put({v}, {i}, {lit(w)}), tag: {step} }}')
            rec = updated(vs[v])
        elif c == 11:
            out.append(f'{v} = recs[0].xs')
            vs[v] = rec
        elif c == 12:
            out.append(f'held = {r.choice([f".One({v})", f".Two({x}, {v})"])}')
            held = vs[v]
        elif c == 13:
            out.append(f'{v} = case held {{ .Nothing => {x}, .One(p) => p, .Two(_, p) => p }}')
            vs[v] = vs[x] if held is None else held
        elif c == 14:
            out.append(f'f{step} := fn(q: Vector<{ty}>) Vector<{ty}> {{ put({x}, {i}, {lit(w)}).concat(q) }}')
            before = updated(vs[x])
            if len(before) + len(vs[y]) < 8000:
                out.append(f'{v} = f{step}({y})')
                vs[v] = before + vs[y]
        elif c == 15:
            out.append(f'{v} = twice(fn(q) {{ put(q, {i}, {lit(w)}) }}, {x})')
            vs[v] = updated(vs[x])
        elif c == 16:
            out.append(f'{v} = last_of(rows)')
            vs[v] = rows[-1]
        elif c == 17:
            out.append(f'(p{step}, q{step}) := (same({x}), {y})')
            out.append(f'{v} = p{step}')
            out.append(f'println("${{{dg}(q{step})}}")')
            want.append(str(digest(vs[y])))
            vs[v] = vs[x]
        elif c == 18:
            out.append(f'println("${{rows[{j}] == {v}}} ${{rows.slice(0, 2) == [{x}, {y}]}} ${{groups.get({k}) == .Some({v})}}")')
            want.append(' '.join(str(b).lower() for b in (
                rows[j] == vs[v], rows[:2] == [vs[x], vs[y]], k in groups and groups[k] == vs[v])))
        elif c == 19:
            out.append(f'{v} = rows.flat_map(fn(q) {{ q.slice(0, q.len().min(40)) }})')
            vs[v] = [e for q in rows for e in q[:40]]
        elif c == 20:
            lo = r.randrange(len(vs[x]) + 1)
            hi = r.randrange(lo, len(vs[x]) + 1)
            out.append(f'{v} = {x}.slice({lo}, {hi})')
            vs[v] = vs[x][lo:hi]
        elif c == 21:
            some = [value() for _ in range(r.choice([0, 1, 5, 33, 70]))]
            out.append(f'{v} = [{", ".join(map(lit, some))}]')
            vs[v] = some
        elif c == 22 and of_int:
            out.append(f'{v} = {x}.sort()')
            vs[v] = sorted(vs[x])
        elif c == 22:
            out.append(f'{v} = {x}.reverse()')
            vs[v] = vs[x][::-1]
        else:
            keys = {}
            for e in vs[x][:50]:
                keys[e] = True
            out.append(f'd{step}: Dict<{ty}, Vector<{ty}>> = Dict.new()')
            out.append(f'for e in {x}.slice(0, {x}.len().min(50)) {{ d{step}[e] = [e] }}')
            out.append(f'{v} = d{step}.keys()')
            vs[v] = list(keys)
    out.append(f'println("${{{dg}(a)}} ${{{dg}(b)}} ${{{dg}(c)}} ${{{dg}(recs[0].xs)}}")')
    want.append(' '.join(str(digest(x)) for x in [vs['a'], vs['b'], vs['c'], rec]))
    out.append(f'for q in rows {{ println("${{{dg}(q)}}") }}')
    want += [str(digest(q)) for q in rows]
    out.append(f'for k in 0..4 {{ println("${{{dg}(groups.get(k).unwrap_or([]))}} ${{groups.get(k).unwrap_or([]).slice(0, 0)}}") }}')
    want += [f'{digest(groups.get(k, []))} []' for k in range(4)]
    return f'fn t{t}() Void {{\n' + ''.join(f'  {l}\n' for l in out) + f'}}\nt{t}()\n', want


def one(seed):
    r = random.Random(seed)
    parts = [function(r, t) for t in range(10)]
    src = HEAD + ''.join(p[0] for p in parts)
    want = '\n'.join(l for p in parts for l in p[1]) + '\n'
    path = f'{OUT}/containers_{seed}.tw'
    with open(path, 'w') as f:
        f.write(src)
    problems = []
    for mode, env in MODES.items():
        code, out, err = run(wasm, path, env)
        if out != want:
            problems.append(f'{seed} {mode} differs, exit {code}: {err}')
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
