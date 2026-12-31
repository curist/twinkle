"""Dicts that several names, containers, closures and tasks lead to, while each of them is
updated.

An expression and a statement are made together with a Python function that does the same with
dicts that are never changed. Sizes go from empty to some thousand entries, and statements are
repeated in loops, so that a dict goes through every form that the runtime has for it."""
import random

from case import Program, Ran

# (type of the keys, the key for an Int, the Int for a key, the model of the first)
KEYS = [
    ('Int', 'n * 1000003 - 500', '(k + 500) / 1000003', lambda n: n),
    ('Int', '20 - n', '20 - k', lambda n: n),
    # From where on a number does not fit in 31 bits, and keys that only differ in their high half.
    ('Int', '1073741800 + n', 'k - 1073741800', lambda n: n),
    ('Int', '(n << 32) + 7', '(k - 7) >> 32', lambda n: n),
    ('String', '"k${n + 1000}"', 'k.utf8_bytes().fold(0, fn(h, b) { if b == 107 { h } else { h * 10 + b.to_int() - 48 } }) - 1000',
               lambda n: n),
    ('Byte', 'Byte.from_int((n % 256 + 256) % 256).unwrap_or(0)', 'k.to_int()', lambda n: n % 256),
]
HEAD = '''type D = Dict<KEY, Int>
type R = .{ a: D, b: D, n: Int }
type N = .{ r: R, d: D }
type E = { No, One(D), Two(D, R) }
fn key(n: Int) KEY { MAKE }
fn num(k: KEY) Int { READ }
fn mk(n: Int, s: Int) D {
d: D = Dict.new()
for i in 0..n { d[key(i * 3 + s)] = i + s }
d
}
fn sum(d: D) Int {
h := d.len()
for k, v in d { h = (h * 31 + num(k) * 7 + v) % 1000003 }
for k in d.keys() { h = (h * 31 + num(k) + d[k].unwrap_or(-1)) % 1000003 }
h
}
fn sum_r(r: R) Int { (sum(r.a) * 3 + sum(r.b) * 5 + r.n) % 1000003 }
fn sum_n(n: N) Int { (sum_r(n.r) * 3 + sum(n.d)) % 1000003 }
fn put(d: D, k: Int, v: Int) D {
d[key(k)] = v
d
}
fn fill(d: D, k: Int, c: Int) D {
for i in 0..c { d[key(k + i)] = i }
d
}
fn cut(d: D, k: Int, c: Int) D {
for i in 0..c { d = .remove(key(k + i)) }
d
}
fn queue(d: D, k: Int, c: Int) D {
for i in 0..c {
d[key(k + i)] = i
d = .remove(key(k + i - 5))
}
d
}
fn same(d: D) D { d }
fn either(d: D, k: Int, v: Int) D {
e := d
e[key(k)] = v
if v % 2 == 0 { d } else { e }
}
fn both(d: D, k: Int, v: Int) (D, D) {
e := d.set(key(k), v)
d[key(k + 1)] = v
(d, e)
}
fn by_value(d: D, k: Int, v: Int) D {
f: fn(D, KEY, Int) D = Dict.set
g: fn(D, KEY) D = Dict.remove
if v % 2 == 0 { f(d, key(k), v) } else { g(d, key(k)) }
}
fn add<K>(d: Dict<K, Int>, k: K, v: Int) Dict<K, Int> {
if d.has(k) { d[k] = d.get(k).unwrap_or(0) + v } else { d[k] = v }
d
}
fn mixed(a: D, b: D, k: Int) D {
a[key(k)] = 77
if b.has(key(k)) { b.set(key(k), a.len()) } else { a }
}
fn through(d: D, c: Int) D {
for k, v in d {
if v % 3 == 0 { d[key(num(k) + c)] = v + 1 }
if v % 5 == 0 { d = .remove(k) }
}
d
}
fn across(d: D, c: Int) D {
seen: D = Dict.new()
left := Set.from_vector(d.keys())
for k in d {
seen[k] = (num(k) % 9 + 9) % 9
d = .remove(key(num(k) + c))
steps := 0
for j, v in d {
if steps == 3 { break }
steps = steps + 1
if v % 7 == 1 { d[j] = v + 1 }
}
}
for k, v in seen { d[k] = d[k].unwrap_or(v) + 1 }
h := 0
for k, i in left {
h = (h * 3 + i * seen[k].unwrap_or(-1)) % 1000
left = .remove(k).remove(key(num(k) + 1)).insert(key(num(k) + 2))
}
d[key(h % 40)] = h + left.len()
d
}
fn rec(d: D, k: Int) Int {
if k <= 0 { return d.len() }
e := d
e[key(k)] = k
(rec(e, k - 1) + rec(d, k - 2) * 3 + d[key(k)].unwrap_or(1)) % 1000003
}
fn put_r(r: R, k: Int, v: Int) R {
r.a[key(k)] = v
r.n = r.n + 1
r
}
fn with_r(r: R, d: D) R {
r.b = d
r
}
fn swap_r(r: R) R { .{ a: r.b, b: r.a, n: r.n } }
fn twice_r(r: R) R { .{ a: r.a, b: r.a, n: r.n } }
fn put_n(n: N, k: Int, v: Int) N {
n.r.b[key(k)] = v
n.d = .remove(key(k + 1))
n
}
fn turn_n(n: N) N { .{ r: .{ a: n.d, b: n.r.a, n: n.r.n }, d: n.r.b } }
fn of(e: E) D { case e { .No => Dict.new(), .One(d) => d, .Two(d, r) => if r.n % 2 == 0 { d } else { r.b } } }
fn pick<T>(c: Bool, a: T, b: T) T { if c { a } else { b } }
fn call(f: fn(D) D, d: D) D { f(d) }
fn sent(d: D) D {
c: Channel<D> = Channel.bounded(1)
_ := c.send(d)
c.recv().unwrap_or(Dict.new())
}
'''


def put(d, k, v):
    d = dict(d)
    d[k] = v
    return d


def cut(d, k):
    d = dict(d)
    d.pop(k, None)
    return d


def total(d):
    h = len(d)
    for k, v in d.items():
        h = (h * 31 + k * 7 + v) % 1000003
    for k, v in d.items():
        h = (h * 31 + k + v) % 1000003
    return h


def total_r(r):
    return (total(r['a']) * 3 + total(r['b']) * 5 + r['n']) % 1000003


def total_n(n):
    return (total_r(n['r']) * 3 + total(n['d'])) % 1000003


class Case:
    def __init__(self, seed):
        self.r = random.Random(seed)
        self.type, self.make, self.read, self.key = self.r.choice(KEYS)
        self.most = self.r.choice([10, 20, 60, 400, 3000])
        self.names = 0

    # ── The helpers of HEAD ──────────────────────────────────────────
    def mk(self, n, s):
        d = {}
        for i in range(n):
            d[self.key(i * 3 + s)] = i + s
        return d

    def fill(self, d, k, c):
        d = dict(d)
        for i in range(c):
            d[self.key(k + i)] = i
        return d

    def queue(self, d, k, c):
        d = dict(d)
        for i in range(c):
            d[self.key(k + i)] = i
            d.pop(self.key(k + i - 5), None)
        return d

    def cuts(self, d, k, c):
        d = dict(d)
        for i in range(c):
            d.pop(self.key(k + i), None)
        return d

    def through(self, d, c):
        e = dict(d)
        for k, v in d.items():
            if v % 3 == 0:
                e[self.key(k + c)] = v + 1
            if v % 5 == 0:
                e.pop(k, None)
        return e

    def across(self, d, c):
        now, left = dict(d), dict(d)
        for k in d:
            now.pop(self.key(k + c), None)
            for j, v in list(now.items())[:3]:
                if v % 7 == 1:
                    now[j] = v + 1
        for k in d:
            now[k] = now.get(k, k % 9) + 1
        h = 0
        for i, k in enumerate(d):
            h = (h * 3 + i * (k % 9)) % 1000
            left.pop(k, None)
            left.pop(self.key(k + 1), None)
            left[self.key(k + 2)] = None
        now[self.key(h % 40)] = h + len(left)
        return now

    def rec(self, d, k):
        if k <= 0:
            return len(d)
        return (self.rec(put(d, self.key(k), k), k - 1) + self.rec(d, k - 2) * 3 + d.get(self.key(k), 1)) % 1000003

    # ── Expressions: the text, and what gives the value of it ────────
    def small(self):
        return self.r.randrange(40)

    def number(self):
        """A number for a key, mostly another one in each round of a loop."""
        n, m = self.small(), self.r.choice([0, 1, 1, 7])
        return (f'(q * {m} + {n})', lambda s: s['q'] * m + n) if m else (str(n), lambda s: n)

    def size(self):
        near = [n for n in (0, 1, 7, 8, 9, 15, 16, 17, 32, 33, 64, 65, 256, 257, 1024) if n <= self.most]
        return self.r.choice(near) if self.r.random() < .6 else self.r.randint(0, self.most)

    def dict(self, depth=2):
        r, key = self.r, self.key
        k, v, c = self.number(), self.small(), r.choice([1, 3, 12, 60])
        forms = ['var'] * 6 + ['ra', 'rb', 'nd', 'nra', 'cell', 'vec', 'enum', 'nest', 'fn', 'top']
        if depth:
            forms += ['put', 'set', 'remove', 'fill', 'cut', 'queue', 'same', 'either', 'both', 'mixed', 'through', 'across',
                      'value', 'add', 'if', 'pick', 'call', 'closure', 'task', 'sent', 'tuple', 'enumnew', 'mk']
        f = r.choice(forms)
        if f == 'var':
            x = r.choice('abc')
            return x, lambda s: s[x]
        if f in ('ra', 'rb'):
            x, y = r.choice('rs'), f[1]
            return f'{x}.{y}', lambda s: s[x][y]
        if f == 'nd':
            return 'n.d', lambda s: s['n']['d']
        if f == 'nra':
            return 'n.r.a', lambda s: s['n']['r']['a']
        if f == 'cell':
            return 'cell.get()', lambda s: s['cell']
        if f == 'vec':
            i = r.randrange(3)
            return f'vs[{i}]', lambda s: s['vs'][i]
        if f == 'enum':
            return 'of(e)', lambda s: s['e'][0]
        if f == 'nest':
            i = r.randrange(4)
            return f'dd[{i}].unwrap_or(Dict.new())', lambda s: s['dd'].get(i, {})
        if f == 'fn':
            return 'held()', lambda s: s['held']
        if f == 'top':
            return 'top', lambda s: s['top']
        if f == 'mk':
            n = self.size()
            return f'mk({n}, {v})', lambda s: self.mk(n, v)
        t, d = self.dict(depth - 1)
        kt, kf = k
        if f == 'put':
            return f'put({t}, {kt}, {v})', lambda s: put(d(s), key(kf(s)), v)
        if f == 'set':
            return f'({t}).set(key({kt}), {v})', lambda s: put(d(s), key(kf(s)), v)
        if f == 'remove':
            return f'({t}).remove(key({kt}))', lambda s: cut(d(s), key(kf(s)))
        if f == 'fill':
            return f'fill({t}, {kt}, {c})', lambda s: self.fill(d(s), kf(s), c)
        if f == 'cut':
            return f'cut({t}, {kt}, {c})', lambda s: self.cuts(d(s), kf(s), c)
        if f == 'queue':
            return f'queue({t}, {kt}, {c})', lambda s: self.queue(d(s), kf(s), c)
        if f == 'same':
            return f'same({t})', d
        if f == 'either':
            return f'either({t}, {kt}, {v})', lambda s: d(s) if v % 2 == 0 else put(d(s), key(kf(s)), v)
        if f == 'both':
            if v % 2:
                return f'both({t}, {kt}, {v})._0', lambda s: put(d(s), key(kf(s) + 1), v)
            return f'both({t}, {kt}, {v})._1', lambda s: put(d(s), key(kf(s)), v)
        if f == 'value':
            return (f'by_value({t}, {kt}, {v})',
                    lambda s: put(d(s), key(kf(s)), v) if v % 2 == 0 else cut(d(s), key(kf(s))))
        if f == 'add':
            def add(s):
                e, k = d(s), key(kf(s))
                return put(e, k, e.get(k, 0) + v)
            return f'add({t}, key({kt}), {v})', add
        if f == 'through':
            return f'through({t}, {v})', lambda s: self.through(d(s), v)
        if f == 'across':
            return f'across({t}, {v})', lambda s: self.across(d(s), v)
        if f == 'call':
            return (f'call(fn(x) {{ x.set(key({v}), x.len()) }}, {t})',
                    lambda s: put(d(s), key(v), len(d(s))))
        if f == 'task':
            return f'Task.spawn(fn() {{ {t} }}).await()', d
        if f == 'sent':
            return f'sent({t})', d
        if f == 'enumnew':
            return f'of(.One({t}))', d
        u, e = self.dict(0)
        if f == 'mixed':
            def mixed(s):
                a, b, k = put(d(s), key(kf(s)), 77), e(s), key(kf(s))
                return put(b, k, len(a)) if k in b else a
            return f'mixed({t}, {u}, {kt})', mixed
        if f == 'if':
            return (f'if {u}.len() % 2 == {v % 2} {{ {t} }} else {{ {u} }}',
                    lambda s: d(s) if len(e(s)) % 2 == v % 2 else e(s))
        if f == 'pick':
            return f'pick({kt} % 2 == 0, {t}, {u})', lambda s: d(s) if kf(s) % 2 == 0 else e(s)
        if f == 'closure':
            x = self.fresh()
            return (f'(fn() {{\n{x} := {t}\n{x}[key({kt})] = {v}\n{x}\n}})()',
                    lambda s: put(d(s), key(kf(s)), v))
        return f'({t}, {u})._{v % 2}', (e if v % 2 else d)

    def fresh(self):
        self.names += 1
        return f't{self.names}'

    def record(self):
        k, v, x = self.number(), self.small(), self.r.choice('rs')
        kt, kf = k
        f = self.r.choice(['var', 'inner', 'new', 'with', 'put', 'swap', 'twice'])
        if f == 'var':
            return x, lambda s: s[x]
        if f == 'inner':
            return 'n.r', lambda s: s['n']['r']
        if f == 'put':
            return (f'put_r({x}, {kt}, {v})',
                    lambda s: {**s[x], 'a': put(s[x]['a'], self.key(kf(s)), v), 'n': s[x]['n'] + 1})
        if f == 'swap':
            return f'swap_r({x})', lambda s: {**s[x], 'a': s[x]['b'], 'b': s[x]['a']}
        if f == 'twice':
            return f'twice_r({x})', lambda s: {**s[x], 'b': s[x]['a']}
        (t, d), (u, e) = self.dict(1), self.dict(1)
        if f == 'with':
            return f'with_r({x}, {t})', lambda s: {**s[x], 'b': d(s)}
        return f'R.{{ a: {t}, b: {u}, n: {v} }}', lambda s: {'a': d(s), 'b': e(s), 'n': v}

    # ── Statements: the text, and what does the same ─────────────────
    def statement(self, depth):
        r, key = self.r, self.key
        (kt, kf), v = self.number(), self.small()
        f = r.choice(['let', 'let', 'let', 'set', 'set', 'set', 'remove', 'field', 'fieldset', 'fieldset', 'record', 'nested',
                      'turn', 'nput', 'nr', 'store', 'store', 'store', 'cell', 'update', 'vec', 'vecset', 'enum', 'nest', 'held', 'keep', 'show', 'show',
                      'rec', 'over'] + ['loop', 'if'] * (2 if depth else 0))
        x, y = r.choice('abc'), r.choice('rs')

        def assign(target, text, value):
            """`target = text`; `value` gives the new value."""
            def do(s, out):
                s[target] = value(s)
            return f'{target} = {text}', do
        if f == 'let':
            t, d = self.dict()
            return assign(x, t, d)
        if f == 'set':
            return f'{x}[key({kt})] = {v}', assign(x, '', lambda s: put(s[x], key(kf(s)), v))[1]
        if f == 'remove':
            return assign(x, f'.remove(key({kt}))', lambda s: cut(s[x], key(kf(s))))
        if f == 'field':
            t, d = self.dict()
            z = r.choice('ab')
            return f'{y}.{z} = {t}', assign(y, '', lambda s: {**s[y], z: d(s)})[1]
        if f == 'fieldset':
            z = r.choice('ab')
            return (f'{y}.{z}[key({kt})] = {v}',
                    assign(y, '', lambda s: {**s[y], z: put(s[y][z], key(kf(s)), v)})[1])
        if f == 'record':
            t, d = self.record()
            return assign(y, t, d)
        if f == 'nested':
            return (f'n.r.a[key({kt})] = {v}',
                    assign('n', '', lambda s: {**s['n'], 'r': {**s['n']['r'], 'a': put(s['n']['r']['a'], key(kf(s)), v)}})[1])
        if f == 'turn':
            return assign('n', 'turn_n(n)', lambda s: {
                'r': {'a': s['n']['d'], 'b': s['n']['r']['a'], 'n': s['n']['r']['n']}, 'd': s['n']['r']['b']})
        if f == 'nput':
            return assign('n', f'put_n(n, {kt}, {v})', lambda s: {
                'r': {**s['n']['r'], 'b': put(s['n']['r']['b'], key(kf(s)), v)}, 'd': cut(s['n']['d'], key(kf(s) + 1))})
        if f == 'nr':
            t, d = self.record()
            return f'n.r = {t}', assign('n', '', lambda s: {**s['n'], 'r': d(s)})[1]
        if f == 'cell':
            t, d = self.dict()
            return f'cell.set({t})', assign('cell', '', d)[1]
        if f == 'update':
            return (f'cell.update(fn(x) {{ x.set(key({v}), x.len()) }})',
                    assign('cell', '', lambda s: put(s['cell'], key(v), len(s['cell'])))[1])
        if f in ('vec', 'vecset'):
            i = r.randrange(3)
            t, d = self.dict() if f == 'vec' else (f'vs[{i}].set(key({kt}), {v})', lambda s: put(s['vs'][i], key(kf(s)), v))
            return f'vs[{i}] = {t}', assign('vs', '', lambda s: s['vs'][:i] + [d(s)] + s['vs'][i + 1:])[1]
        if f == 'enum':
            t, d = self.dict(1)
            if r.random() < .5:
                return assign('e', f'.One({t})', lambda s: (d(s),))
            return assign('e', f'.Two({t}, {y})', lambda s: (d(s) if s[y]['n'] % 2 == 0 else s[y]['b'],))
        if f == 'nest':
            i = r.randrange(4)
            t, d = self.dict()
            return f'dd[{i}] = {t}', assign('dd', '', lambda s: put(s['dd'], i, d(s)))[1]
        if f == 'held':
            t, d = self.dict(1)
            z = self.fresh()
            return f'{z} := {t}\nheld = fn() {{ {z} }}', assign('held', '', d)[1]
        if f == 'keep':
            return f'kept = .append({x})', assign('kept', '', lambda s: s['kept'] + [s[x]])[1]
        if f == 'store':
            # What was stored is seen again after the dict got another entry in place.
            z = self.fresh()
            place, text, value = r.choice([
                ('cell', f'cell.set({z})', lambda s, d: d),
                ('e', f'e = .One({z})', lambda s, d: (d,)),
                ('e', f'e = .Two({z}, r)', lambda s, d: (d if s['r']['n'] % 2 == 0 else s['r']['b'],)),
                ('vs', f'vs = [{z}, {x}, {z}]', lambda s, d: [d, s[x], d]),
                ('dd', f'dd[1] = {z}', lambda s, d: put(s['dd'], 1, d)),
                ('held', f'held = fn() {{ {z} }}', lambda s, d: d),
                ('kept', f'kept = .append({z})', lambda s, d: s['kept'] + [d]),
                ('r', f'r.b = {z}', lambda s, d: {**s['r'], 'b': d}),
                ('n', f'n = .{{ r: .{{ a: {z}, b: {x}, n: 0 }}, d: {z} }}',
                 lambda s, d: {'r': {'a': d, 'b': s[x], 'n': 0}, 'd': d}),
                (x, f'{x} = {z}', lambda s, d: d),
            ])
            n, by_name = self.size(), r.random() < .5
            look, shown = self.show(place)

            def store(s, out):
                d = put(self.mk(n, 1), key(500), 1)
                s[place] = value(s, d)
                shown(s, out)
                e = put(d, key(600), 2)
                out.append(f'{total(e)}\n')
                if by_name:
                    s[x] = e
            # A closure keeps the value, so another name is updated.
            name, copy = (f'{z}u', f'{z}u := {z}\n') if place == 'held' else (z, '')
            end = f'println("${{sum({name})}}")' + (f'\n{x} = {name}' if by_name else '')
            return (f'{z} := mk({n}, 1)\n{z}[key(500)] = 1\n{copy}{text}\n{name}[key(600)] = 2\n{look}\n{end}', store)
        if f == 'over':
            # The loop goes on over the dict from before.
            def over(s, out):
                for k, w in s[x].items():
                    if w % 4 == 0:
                        s[x] = cut(put(s[x], key(k + v), w), k)
            return f'for k, w in {x} {{ if w % 4 == 0 {{\n{x}[key(num(k) + {v})] = w\n{x} = .remove(k)\n}} }}', over
        if f == 'show':
            return self.show(r.choice(['a', 'b', 'c', 'r', 's', 'n', 'cell', 'kept']))
        if f == 'rec':
            m = r.randrange(9)
            return f'println("${{rec({x}, {m})}}")', lambda s, out: out.append(f'{self.rec(s[x], m)}\n')
        if f == 'if':
            (t, one), (u, two) = self.block(depth - 1, 3), self.block(depth - 1, 2)

            def branch(s, out):
                (one if len(s[x]) % 2 == 0 else two)(s, out)
            return f'if {x}.len() % 2 == 0 {{\n{t}\n}} else {{\n{u}\n}}', branch
        t, body = self.block(depth - 1, 4)
        rounds = r.choice([2, 3, 3, 20])

        def loop(s, out):
            before = s['q']
            for i in range(rounds):
                s['q'] = i
                body(s, out)
            s['q'] = before
        return f'for q in 0..{rounds} {{\n{t}\n}}', loop

    def block(self, depth, most):
        parts = [self.statement(depth) for _ in range(self.r.randint(1, most))]

        def do(s, out):
            for _, part in parts:
                part(s, out)
        return '\n'.join(t for t, _ in parts), do

    def show(self, x):
        texts = {'r': 'sum_r(r)', 's': 'sum_r(s)', 'n': 'sum_n(n)', 'cell': 'sum(cell.get())',
                 'kept': 'kept.fold(0, fn(h, d) { (h * 31 + sum(d)) % 1000003 })', 'held': 'sum(held())',
                 'e': 'sum(of(e))', 'vs': 'vs.fold(0, fn(h, d) { (h * 31 + sum(d)) % 1000003 })',
                 'dd': 'dd.values().fold(0, fn(h, d) { (h * 31 + sum(d)) % 1000003 })'}

        def all_of(ds):
            h = 0
            for d in ds:
                h = (h * 31 + total(d)) % 1000003
            return h
        values = {'r': total_r, 's': total_r, 'n': total_n, 'kept': all_of, 'vs': all_of,
                  'e': lambda e: total(e[0]), 'dd': lambda d: all_of(d.values())}
        text, value = texts.get(x, f'sum({x})'), values.get(x, total)
        return f'println("{x} ${{{text}}}")', lambda s, out: out.append(f'{x} {value(s[x])}\n')

    def program(self):
        n = [self.size() for _ in range(5)]
        s = {'q': 0, 'top': self.mk(n[0], 2), 'a': self.mk(n[1], 1), 'c': self.mk(n[2], 3), 'kept': []}
        s['b'] = s['a']
        s['r'] = {'a': s['a'], 'b': s['c'], 'n': 1}
        s['s'] = {'a': self.mk(n[3], 5), 'b': {}, 'n': 0}
        s['n'] = {'r': s['r'], 'd': self.mk(n[4], 0)}
        s.update(cell=s['b'], vs=[s['a'], s['c'], {}], e=(s['c'],), dd={0: s['a'], 1: {}}, held=s['top'])
        start = f'''a := mk({n[1]}, 1)
b := a
c := mk({n[2]}, 3)
r := R.{{ a, b: c, n: 1 }}
s := R.{{ a: mk({n[3]}, 5), b: Dict.new(), n: 0 }}
n := N.{{ r, d: mk({n[4]}, 0) }}
cell: Cell<D> = Cell.new(b)
vs: Vector<D> = [a, c, Dict.new()]
e: E = .One(c)
dd: Dict<Int, D> = Dict.new()
dd[0] = a
dd[1] = Dict.new()
held := fn() {{ top }}
kept: Vector<D> = []
q := 0'''
        out, lines = [], []
        for _ in range(self.r.randint(8, 22)):
            text, do = self.statement(2)
            lines.append(text)
            do(s, out)
        for x in ('a', 'b', 'c', 'r', 's', 'n', 'cell', 'kept', 'held', 'e', 'vs', 'dd', 'top'):
            text, do = self.show(x)
            lines.append(text)
            do(s, out)
        head = HEAD.replace('KEY', self.type).replace('MAKE', self.make).replace('READ', self.read)
        body = start + '\n' + '\n'.join(lines)
        # In a function or at the top level.
        text = f'fn run() Void {{\n{body}\n}}\nrun()' if self.r.random() < .7 else body
        return Program({'main': f'{head}top: D = mk({n[0]}, 2)\n{text}\n'}, Ran(''.join(out)))


def generate(seed):
    return [Case(seed).program()]
