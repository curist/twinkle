#!/usr/bin/env python3
"""Random programs that append, drop, read and write in turns while other names, records,
containers and closures hold earlier versions, checked against a list model.

    growing.py NEW.wasm REFERENCE.wasm FIRST_SEED LAST_SEED

A third of the programs ends with an access after the last element, mostly one that is
still within the array of the vector. It has to stop the program and name index and length.
"""
import os
import random
import re
import sys
from concurrent.futures import ThreadPoolExecutor

sys.dont_write_bytecode = True
from modes import OUT, modes, run

MODES = modes(sys.argv[1], sys.argv[2])
seeds = range(int(sys.argv[3]), int(sys.argv[4]))
ELEMENTS = {
    'Int': ('i', 'x', lambda i: i),
    'Bool': ('i % 3 == 0', 'if x { 1 } else { 0 }', lambda i: int(i % 3 == 0)),
    'Float': ('i.to_float() / 2.0', '(x * 2.0).to_int()', lambda i: i),
    'Byte': ('Byte.from_int(i % 256).unwrap()', 'x.to_int()', lambda i: i % 256),
    # Vectors of these are trees from the start.
    'Int?': ('.Some(i)', 'x.unwrap()', lambda i: i),
    'Vector<Int>': ('[i]', 'x[0]', lambda i: i),
    'String': ('"${i}"', 'Int.from_string(x).unwrap()', lambda i: i),
}
HEAD = """type R = .{ xs: Vector<ELEM>, n: Int }

fn elem(i: Int) ELEM { TO }
fn num(x: ELEM) Int { FROM }
fn mk(n: Int, k: Int) Vector<ELEM> { collect i in 0..n { elem(i + k) } }
fn dg(xs: Vector<ELEM>) Int {
  s := xs.len()
  for x in xs { s = (s * 31 + num(x)) % 1000003 }
  s
}
fn add(xs: Vector<ELEM>, i: Int) Vector<ELEM> { xs.append(elem(i)) }
fn radd(r: R, i: Int) R { r.xs = r.xs.append(elem(i))  r.n = r.n + 1  r }
fn read_all(xs: Vector<ELEM>, n: Int) Int {
  s := 0
  for i in 0..n { s = (s * 31 + num(xs[i])) % 1000003 }
  s
}
fn write_all(xs: Vector<ELEM>, n: Int, k: Int) Vector<ELEM> {
  for i in 0..n { xs[i] = elem(i * k) }
  xs
}
"""


def digest(xs):
    s = len(xs)
    for x in xs:
        s = (s * 31 + x) % 1000003
    return s


def function(r, elem, name, last):
    """The text of one function, the lines it prints, and the error it ends with."""
    out, want = [f'fn {name}() Void {{'], []
    vs = {}
    for v in 'abc':
        n, k = r.choice([0, 1, 2, 4, 30, 32, 33, 63, 64, 65, 90, 500, 1056, 1057]), r.randrange(500)
        vs[v] = [elem(i + k) for i in range(n)]
        out.append(f'  {v} := mk({n}, {k})')
    rs = {'r': vs['a'], 'q': [elem(i) for i in range(5)]}
    out += ['  r := R.{ xs: a, n: 0 }', '  q := R.{ xs: mk(5, 0), n: 0 }', '  cell := Cell.new(b)',
            '  kept: Vector<Vector<ELEM>> = []', '  d: Dict<Int, Vector<ELEM>> = Dict.new()',
            '  fs: Vector<fn() Int> = []']
    cell, kept, d, fs = [vs['b']], [], {}, []

    def place():
        return r.choice(['a', 'a', 'b', 'c', 'r.xs', 'q.xs'])

    def get(p):
        return rs[p[0]] if '.' in p else vs[p]

    def put(p, xs):
        if '.' in p:
            rs[p[0]] = xs
        else:
            vs[p] = xs

    def index(xs):
        return r.choice([0, len(xs) - 1, r.randrange(len(xs))])

    # One statement as text; the model changes with it.
    def step(p):
        c = r.randrange(26)
        i, k = p, r.randrange(1000)
        xs = get(i)
        if c < 7:
            put(p, xs + [elem(k)])
            if '.' in p:
                return f'{p[0]} = radd({p[0]}, {k})' if r.random() < .5 else f'{p} = {p}.append(elem({k}))'
            return r.choice([f'{p} = .append(elem({k}))', f'{p} = add({p}, {k})'])
        if c < 11 and xs:
            put(p, xs[:-1])
            return f'{p} = {p}.drop_last()'
        if c < 15 and xs:
            j = index(xs)
            put(p, xs[:j] + [elem(k)] + xs[j + 1:])
            return f'{p}[{j}] = elem({k})'
        o = place()
        other = get(o)
        if c == 15:
            put(p, other)
            return f'{p} = {o}'
        if c == 16:
            kept.append(xs)
            return f'kept = .append({p})'
        if c == 17:
            j = r.randrange(3)
            d[j] = xs
            return f'd[{j}] = {p}'
        if c == 18 and d:
            j = r.choice(list(d))
            put(p, d[j])
            return f'{p} = d[{j}].unwrap()'
        if c == 19:
            cell[0] = cell[0] + [elem(k)]
            return f'cell.update(fn(v) {{ v.append(elem({k})) }})'
        if c == 20:
            put(p, cell[0])
            return f'{p} = cell.get()'
        if c == 21:
            fs.append(xs + [elem(k)])
            f = f'f{len(fs)}'
            return f'{f} := {p}\n  fs = .append(fn() {{ dg({f}.append(elem({k}))) }})'
        if c == 22 and xs:
            j = r.randrange(len(xs) + 1)
            put(p, xs[:j])
            return f'{p} = {p}.slice(0, {j})'
        if c == 23 and len(xs) + len(other) < 3000:
            put(p, xs + other)
            return f'{p} = {p}.concat({o})'
        if c == 24 and kept:
            j = r.randrange(len(kept))
            put(p, kept[j])
            return f'{p} = kept[{j}]'
        longer = digest(other + [elem(k)])
        if r.random() < .7:
            want.append(f'{digest(xs)} {longer}')
            appended = r.choice([f'{o}.append(elem({k}))', f'add({o}, {k})'])
            return f'println("${{dg({p})}} ${{dg({appended})}}")'
        if other and r.random() < .5:
            want.append(f'{len(other) - 1} {digest(xs)}')
            return f'println("${{{o}.drop_last().len()}} ${{dg({p})}}")'
        want.append(f'{longer} {str(xs == other).lower()}')
        return f'println("${{dg({o}.append(elem({k})))}} ${{{p} == {o}}}")'

    # A loop that goes on from `p` and does not read it. Others may be read, change or grow in it.
    def grow(p):
        n, k, every = r.choice([1, 2, 3, 8, 33, 40, 100]), r.randrange(100), r.choice([1, 2, 5, 40])
        name = p if '.' not in p else 'g'
        xs, body = list(get(p)), []
        lines = [] if name == p else [f'  g := {p}']
        q = r.choice([v for v in 'abc' if v != name])
        ys, how = list(vs[q]), r.randrange(6)
        stop = r.choice([None, None, n // 2])
        for i in range(n):
            if i == stop:
                break
            if i % every == 0:
                xs.append(elem(i + k))
            elif how == 0:
                xs.append(elem(i))
            if how == 1:
                xs += [elem(j) for j in range(i % 3)]
            elif how == 2:
                ys.append(elem(i))
            elif how == 3 and ys:
                ys[i % len(ys)] = elem(k)
            elif how == 4:
                kept.append(ys) if i % 9 == 0 else None
        if stop is not None:
            body.append(f'if i == {stop} {{ break }}')
        other = f' else {{ {name} = .append(elem(i)) }}' if how == 0 else ''
        body.append(f'if i % {every} == 0 {{ {name} = .append(elem(i + {k})) }}{other}')
        if how == 1:
            body.append(f'for j in 0..i % 3 {{ {name} = .append(elem(j)) }}')
        elif how == 2:
            body.append(f'{q} = .append(elem(i))')
        elif how == 3 and ys:
            body.append(f'{q}[i % {q}.len()] = elem({k})')
        elif how == 4:
            body.append(f'if i % 9 == 0 {{ kept = .append({q}) }}')
        lines.append(f'  for i in 0..{n} {{\n    ' + '\n    '.join(body) + '\n  }')
        put(p, xs)
        vs[q] = ys
        if name != p:
            lines.append(f'  {p} = g')
        return '\n'.join(lines)

    # Used as a stack that goes over the end of a leaf and back. Other names, records and
    # containers get the version of some rounds.
    def stack(p):
        n, up, down = r.choice([3, 20, 70, 150]), r.choice([1, 2, 3, 40]), r.choice([1, 2, 3, 40])
        first, every, write = r.random() < .5, r.choice([2, 9, 40]), r.random() < .5
        xs, k = list(get(p)), r.randrange(100)
        q = r.choice([v for v in 'abc' if v != p])
        keep = r.choice(['', f'kept = .append({p})', f'{q} = {p}', f'fs = .append(fn() {{ dg(s) }})'])
        body = [f'if (i % {up + down} < {up}) == {str(first).lower()} {{ {p} = {p}.append(elem(i + {k})) }} '
                f'else if {p}.len() > 0 {{ {p} = {p}.drop_last() }}']
        if write:
            body.append(f'if {p}.len() > 0 {{ {p}[{p}.len() - 1] = elem(i) }}')
        if keep:
            body.append(f'if i % {every} == 0 {{ ' + ('s := ' + p + '\n' if 'dg(s)' in keep else '') + keep + ' }')
        for i in range(n):
            if (i % (up + down) < up) == first:
                xs.append(elem(i + k))
            elif xs:
                xs.pop()
            if write and xs:
                xs[-1] = elem(i)
            if keep and i % every == 0:
                if 'dg(s)' in keep:
                    fs.append(list(xs))
                elif keep.startswith('kept'):
                    kept.append(list(xs))
                else:
                    vs[q] = list(xs)
        put(p, xs)
        return f'  for i in 0..{n} {{\n    ' + '\n    '.join(body) + '\n  }'

    for _ in range(r.randrange(20, 45)):
        p = place()
        c = r.randrange(10)
        if c == 0:
            # A loop that also reads, so that it does not become a builder.
            n, k = r.choice([1, 3, 8, 40, 100]), r.randrange(100)
            xs = list(get(p))
            drops = r.random() < .5
            for i in range(n):
                xs.append(elem(i + k))
                xs[(i * 7) % len(xs)] = elem(k)
                if drops and i % 3 == 0:
                    xs.pop()
            put(p, xs)
            out.append(f'  for i in 0..{n} {{\n    {p} = {p}.append(elem(i + {k}))\n    {p}[(i * 7) % {p}.len()] = elem({k})'
                       + (f'\n    if i % 3 == 0 {{ {p} = {p}.drop_last() }}' if drops else '') + '\n  }')
        elif c == 1:
            xs, k = get(p), r.randrange(1, 50)
            n = r.choice([len(xs), len(xs) // 2])
            put(p, [elem(i * k) for i in range(n)] + xs[n:])
            out.append(f'  {p} = write_all({p}, {n}, {k})')
        elif c <= 3:
            out.append(grow(p))
        elif c >= 8:
            out.append(stack(p))
        else:
            out.append('  ' + step(p))
    want.append(' '.join(str(digest(x)) for x in [vs['a'], vs['b'], vs['c'], rs['r'], rs['q'], cell[0]]))
    out.append('  println("${dg(a)} ${dg(b)} ${dg(c)} ${dg(r.xs)} ${dg(q.xs)} ${dg(cell.get())}")')
    out += ['  for x in kept { println("${dg(x)}") }', '  for f in fs { println("${f()}") }']
    want += [str(digest(x)) for x in kept] + [str(digest(x)) for x in fs]
    for j in sorted(d):
        out.append(f'  println("${{dg(d[{j}].unwrap())}}")')
        want.append(str(digest(d[j])))
    error = None
    if last:
        p = place()
        n = len(get(p)) + 1
        at = n + r.choice([0, 0, 0, 1, 30])
        out.append(f'  {p} = {p}.append(elem(1))')
        if at == n and r.random() < .5:
            out.append('  ' + r.choice([f'println("${{read_all({p}, {n + 1})}}")', f'{p} = write_all({p}, {n + 1}, 3)']))
        else:
            out.append('  ' + r.choice([f'println("${{num({p}[{at}])}}")', f'{p}[{at}] = elem(3)']))
        out.append(f'  println("not reached ${{dg({p})}}")')
        error = f'index {at} out of bounds for length {n}'
    return '\n'.join(out) + '\n}\n', want, error


def one(seed):
    r = random.Random(seed)
    ty = list(ELEMENTS)[seed % len(ELEMENTS)]
    to, back, elem = ELEMENTS[ty]
    src, want, error = HEAD.replace('{ TO }', '{ ' + to + ' }').replace('FROM', back), [], None
    for t in range(12):
        text, lines, error = function(r, elem, f't{t}', t == 11 and seed // 4 % 3 == 0)
        src += text + f't{t}()\n'
        want += lines
    src = src.replace('ELEM', ty)
    path = f'{OUT}/growing_{seed}.tw'
    with open(path, 'w') as f:
        f.write(src)
    problems = []
    for mode, how in MODES.items():
        code, out, err = run(path, *how)
        got = out.splitlines()
        if got != want:
            differ = [(i, a, b) for i, (a, b) in enumerate(zip(want, got)) if a != b][:2]
            problems.append(f'{seed} {mode} differs, exit {code}: {differ} {err[-300:]}')
        elif (code != 0) != (error is not None):
            problems.append(f'{seed} {mode} exit {code}, want {error}: {err[-300:]}')
        elif error and error not in re.sub('\x1b\\[[0-9;]*m', '', err):
            problems.append(f'{seed} {mode} does not say "{error}": {err[-300:]}')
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
