"""`==`, `!=` and `x.eq(y)` on values of random nested types, against a model.

Some types have their own `eq`, which looks at a part of the value only. Cells, channels and
tasks are equal only to themselves. The last row of a program has types whose values can
differ from themselves (NaN, and an own `eq` that says so), and compares values that share a
part with 2^60 paths through it: that ends only if a shared part is not looked into."""
import random
from typing import Callable, NamedTuple

from case import Program, Ran

MODULES = {
    'ranks': '''pub type Rank = .{ n: Int }
pub fn eq(x: Rank, y: Rank) Bool { x.n / 2 == y.n / 2 }
''',
    'lone': '''pub type Lone = .{ n: Int }
pub fn eq(x: Lone, y: Lone) Bool { x.n == y.n and x.n != 1 }
''',
    'hues': '''pub type Hue2 = { Red, Pink, Blue }
fn group(h: Hue2) Int { case h { .Blue => 1, _ => 0 } }
pub fn eq(x: Hue2, y: Hue2) Bool { group(x) == group(y) }
''',
    'odds': '''pub type Odd = .{ a: Int, b: Int }
pub fn eq(x: Odd, y: Odd) Bool { x.a == y.a and x.a != 1 }
''',
    'first': '''pub type First<A, B> = .{ l: A, r: B }
pub fn eq<A: Eq, B>(x: First<A, B>, y: First<A, B>) Bool { x.l == y.l }
''',
}
HEAD = '''use hues
use ranks
use lone
use odds
use first
type Own = .{ a: Int, b: Int }
fn eq(x: Own, y: Own) Bool { x.a == y.a }
type Same = .{ a: Int, b: Int }
type Only<T> = .{ v: T }
type Around<T> = .{ held: Vector<T?> }
type Tag = { Low(Int), High(Int, String), Off }
type Box<T> = .{ v: T, n: Int }
type Tree<T> = { Leaf, Node(Tree<T>, T, Tree<T>) }
type Big<A, B> = .{ a: A, b: B, c: Int, d: A, e: B, f: String, g: A }
type Wide<A, B> = { W0, W1(A, B, Int, A, B, String, A), W2(B, A), W3(A, B, A), W4(Int, String), W5(B, B, B), W6(A) }
type Phantom<T> = .{ n: Int }
type Grow<T> = .{ v: T, kids: Vector<Grow<T>> }
type Twice<T> = { Once(T), Two(Twice<T>, Twice<T>) }
fn g_eq<T: Eq>(x: T, y: T) Bool { x == y }
fn g_ne<T: Eq>(x: T, y: T) Bool { x != y }
fn g_call<T: Eq>(x: T, y: T) Bool { x.eq(y) }
fn g_value<T: Eq>(x: T, y: T) Bool {
f := x.eq
f(y)
}
fn g_vec<T: Eq>(x: T, y: T) Bool { [x, x] == [x, y] }
fn g_opt<T: Eq>(x: T, y: T) Bool {
a: T? = .Some(x)
b: T? = .Some(y)
a == b
}
fn g_box<T: Eq>(x: T, y: T) Bool { Box.{ v: x, n: 1 } == Box.{ v: y, n: 1 } }
fn g_has<T: Eq>(x: T, y: T) Bool { [x].contains(y) }
fn g_grow<T: Eq>(x: T, y: T) Bool {
g: Grow<T> = .{ v: x, kids: [] }
for _ in 0..60 { g = .{ v: x, kids: [g, g] } }
h: Grow<T> = .{ v: y, kids: g.kids }
g == g and !(g != g) and h == g
}
fn g_twice<T: Eq>(x: T, y: T) Bool {
t: Twice<T> = .Once(x)
for _ in 0..60 { t = .Two(t, t) }
l: Twice<T> = .Two(t, .Once(x))
r: Twice<T> = .Two(t, .Once(y))
t == t and !(t != t) and l == r
}
fn dict_of<K, V>(entries: Vector<(K, V)>) Dict<K, V> {
d: Dict<K, V> = Dict.new()
for e in entries { d[e._0] = e._1 }
d
}
'''


class Type(NamedTuple):
    name: str
    make: Callable             # () -> a value of the model
    text: Callable             # value -> its text
    equal: Callable            # (value, value) -> Bool
    # Whether a value equals itself. Only a type that calls an own `eq` first can say no, and an
    # option, result, step of an iterator or record with one field, which are compared by what they hold.
    itself: Callable = lambda v: True


def same(a, b):
    return a == b


def pairwise(types, a, b):
    return len(a) == len(b) and all(t.equal(x, y) for t, x, y in zip(types, a, b))


class Values:
    def __init__(self, r):
        self.r, self.names, self.before = r, 0, []

    def named(self, name, text):
        """Writes the value as a variable with a type, so that nothing is left to infer."""
        self.names += 1
        self.before.append(f't{self.names}: {name} = {text}')
        return f't{self.names}'

    def small(self):
        return self.r.randrange(3)

    def type(self, depth, odd=False):
        plain = ['int', 'string', 'byte', 'own', 'own', 'hue', 'hue', 'same', 'tag', 'float', 'rank']
        kinds = plain + ['odd', 'nan', 'lone'] * 2 if odd else plain
        if depth:
            kinds = kinds + ['vector', 'vector', 'option', 'result', 'dict', 'box', 'first', 'tree', 'big', 'wide',
                             'pair', 'step', 'phantom', 'identity', 'identity', 'set', 'only', 'only', 'around']
        t = getattr(self, self.r.choice(kinds))(*([lambda: self.inner(depth - 1, odd)] if depth else [None]))
        return t

    def inner(self, depth, odd):
        t = self.type(depth, odd)
        if '<' not in t.name and '(' not in t.name:
            return t
        return t._replace(text=lambda v: self.named(t.name, t.text(v)))

    # Types without parts

    def int(self, _):
        return Type('Int', self.small, str, same)

    def float(self, _):
        return Type('Float', self.small, lambda v: f'{v}.5', same)

    def string(self, _):
        return Type('String', self.small, lambda v: f'"s{v}"', same)

    def byte(self, _):
        return Type('Byte', self.small, lambda v: f'"abc".utf8_bytes()[{v}]', same)

    def nan(self, _):
        equal = lambda a, b: a == b != 1
        return Type('Float', self.small, lambda v: '(0.0 / 0.0)' if v == 1 else f'{v}.5', equal, lambda v: v != 1)

    def two(self, name, equal, itself=lambda v: True):
        return Type(name, lambda: (self.small(), self.small()), lambda v: f'{name}.{{ a: {v[0]}, b: {v[1]} }}', equal, itself)

    def own(self, _):
        return self.two('Own', lambda a, b: a[0] == b[0])

    def same(self, _):
        return self.two('Same', same)

    def odd(self, _):
        return self.two('odds.Odd', lambda a, b: a[0] == b[0] != 1, lambda v: v[0] != 1)

    def rank(self, _):
        return Type('ranks.Rank', self.small, lambda v: f'ranks.Rank.{{ n: {v} }}', lambda a, b: a // 2 == b // 2)

    def lone(self, _):
        return Type('lone.Lone', self.small, lambda v: f'lone.Lone.{{ n: {v} }}', lambda a, b: a == b != 1, lambda v: v != 1)

    def hue(self, _):
        return Type('hues.Hue2', self.small, lambda v: 'hues.Hue2.' + ['Red', 'Pink', 'Blue'][v],
                    lambda a, b: (a == 2) == (b == 2))

    def tag(self, _):
        make = lambda: self.r.choice([(0, self.small()), (1, self.small(), self.small()), (2,)])
        text = lambda v: ['Tag.Low({1})', 'Tag.High({1}, "s{2}")', 'Tag.Off'][v[0]].format(*v)
        return Type('Tag', make, text, same)

    # Types with parts

    def many(self, t, most=2):
        return [t.make() for _ in range(self.r.randrange(most + 1))]

    def vector(self, part):
        t = part()
        most = self.r.choice([2, 2, 2, 40])
        return Type(f'Vector<{t.name}>', lambda: self.many(t, most), lambda v: f'[{", ".join(map(t.text, v))}]',
                    lambda a, b: len(a) == len(b) and all(map(t.equal, a, b)))

    def option(self, part):
        t = part()
        return Type(f'Option<{t.name}>', lambda: self.many(t, 1), lambda v: f'.Some({t.text(v[0])})' if v else '.None',
                    lambda a, b: pairwise([t], a, b), lambda v: all(map(t.itself, v)))

    def result(self, part):
        ts = part(), part()
        make = lambda: (lambda k: (k, ts[k].make()))(self.r.randrange(2))
        return Type(f'Result<{ts[0].name}, {ts[1].name}>', make,
                    lambda v: f'.{["Ok", "Err"][v[0]]}({ts[v[0]].text(v[1])})',
                    lambda a, b: a[0] == b[0] and ts[a[0]].equal(a[1], b[1]), lambda v: ts[v[0]].itself(v[1]))

    def step(self, part):
        ts = part(), part()
        return Type(f'UnfoldStep<{ts[0].name}, {ts[1].name}>',
                    lambda: [t.make() for t in ts] if self.r.random() < .8 else [],
                    lambda v: f'UnfoldStep.Yield({ts[0].text(v[0])}, {ts[1].text(v[1])})' if v else 'UnfoldStep.Done',
                    lambda a, b: len(a) == len(b) and pairwise(ts[:len(a)], a, b),
                    lambda v: all(t.itself(x) for t, x in zip(ts, v)))

    def dict(self, part):
        t, strings = part(), self.r.random() < .5
        key = (lambda k: f'"k{k}"') if strings else str

        def text(v):
            return 'dict_of([' + ', '.join(f'({key(k)}, {t.text(x)})' for k, x in v) + '])'

        def equal(a, b):
            a, b = dict(a), dict(b)
            return a.keys() == b.keys() and all(t.equal(a[k], b[k]) for k in a)
        # The order in which keys were added does not matter.
        return Type(f'Dict<{"String" if strings else "Int"}, {t.name}>',
                    lambda: [(k, t.make()) for k in self.r.sample(range(3), self.small())], text, equal)

    def set(self, _):
        return Type('Set<Int>', lambda: self.r.sample(range(3), self.small()),
                    lambda v: f'Set.from_vector({v})' if v else 'Set.new()', lambda a, b: set(a) == set(b))

    def box(self, part):
        t = part()
        return Type(f'Box<{t.name}>', lambda: (t.make(), self.small()), lambda v: f'Box.{{ v: {t.text(v[0])}, n: {v[1]} }}',
                    lambda a, b: t.equal(a[0], b[0]) and a[1] == b[1])

    def only(self, part):
        t = part()
        return Type(f'Only<{t.name}>', t.make, lambda v: f'Only.{{ v: {t.text(v)} }}', t.equal, t.itself)

    def around(self, part):
        t = self.option(part)
        return Type(f'Around<{t.name[7:-1]}>', lambda: self.many(t), lambda v: f'.{{ held: [{", ".join(map(t.text, v))}] }}',
                    lambda a, b: len(a) == len(b) and all(map(t.equal, a, b)))

    def phantom(self, part):
        return Type(f'Phantom<{part().name}>', self.small, lambda v: f'.{{ n: {v} }}', same)

    def first(self, part):
        t, u = part(), part()
        return Type(f'first.First<{t.name}, {u.name}>', lambda: (t.make(), u.make()),
                    lambda v: f'first.First.{{ l: {t.text(v[0])}, r: {u.text(v[1])} }}',
                    lambda a, b: t.equal(a[0], b[0]), lambda v: t.itself(v[0]))

    def pair(self, part):
        ts = part(), part()
        return Type(f'({ts[0].name}, {ts[1].name})', lambda: [t.make() for t in ts],
                    lambda v: f'({ts[0].text(v[0])}, {ts[1].text(v[1])})', lambda a, b: pairwise(ts, a, b))

    def tree(self, part):
        t = part()

        def make(depth=2):
            return (make(depth - 1), t.make(), make(depth - 1)) if depth and self.r.random() < .7 else None

        def text(v):
            return f'.Node({text(v[0])}, {t.text(v[1])}, {text(v[2])})' if v else '.Leaf'

        def equal(a, b):
            return a is b if a is None or b is None else equal(a[0], b[0]) and t.equal(a[1], b[1]) and equal(a[2], b[2])
        return Type(f'Tree<{t.name}>', make, text, equal)

    def shapes(self, name, a, b, shapes, text):
        """Two values often differ in one part only."""
        last = []

        def make():
            if last and self.r.random() < .6:
                k, parts = last[-1][0], list(last[-1][1])
                if parts:
                    n = self.r.randrange(len(parts))
                    parts[n] = shapes[k][n].make()
            else:
                k = self.r.randrange(len(shapes))
                parts = [t.make() for t in shapes[k]]
            last.append((k, parts))
            return k, parts
        return Type(f'{name}<{a.name}, {b.name}>', make,
                    lambda v: text(v[0], [t.text(x) for t, x in zip(shapes[v[0]], v[1])]),
                    lambda x, y: x[0] == y[0] and pairwise(shapes[x[0]], x[1], y[1]))

    def big(self, part):
        a, b = part(), part()
        shape = [a, b, self.int(None), a, b, self.string(None), a]
        return self.shapes('Big', a, b, [shape], lambda k, parts: '.{ ' + ', '.join(map('{}: {}'.format, 'abcdefg', parts)) + ' }')

    def wide(self, part):
        a, b, n, s = part(), part(), self.int(None), self.string(None)
        shapes = [[], [a, b, n, a, b, s, a], [b, a], [a, b, a], [n, s], [b, b, b], [a]]
        return self.shapes('Wide', a, b, shapes, lambda k, parts: f'.W{k}' + (f'({", ".join(parts)})' if parts else ''))

    def identity(self, part):
        """Values that are equal only to themselves. A few are shared by all of the type."""
        t, kind = part(), self.r.choice(['Cell', 'Channel', 'Task', 'Iterator'])
        name = f'{kind}<{t.name}>'
        pool = [[None], [None]]

        def text(v):
            if v[0] is None:
                x = t.text(t.make())
                v[0] = self.named(name, {'Cell': f'Cell.new({x})', 'Channel': 'Channel.new()',
                                         'Task': f'Task.spawn(fn() {{ {x} }})',
                                         'Iterator': f'Iterator.unfold({x}, fn(s) {{ .Yield(s, s) }})'}[kind])
            return v[0]
        return Type(name, lambda: self.r.choice(pool), text, lambda a, b: a is b)


def generate(seed):
    r = random.Random(f'equality {seed}')
    values, lines, printed = Values(r), [], []

    def compared(t, n, reuse):
        a = t.make()
        b = a if reuse else t.make()
        texts = t.text(a), t.text(b)
        lines.extend(values.before + [f'a{n}: {t.name} = {texts[0]}', f'b{n}: {t.name} = {texts[1]}'])
        values.before.clear()
        return a, b

    def row(label, calls, results):
        lines.append(f'println("{label} ' + ' '.join(f'${{{c}}}' for c in calls) + '")')
        printed.append(label + ''.join(' true' if x else ' false' for x in results))

    def direct(x, y):
        return [f'{x} == {y}', f'!({x} != {y})', f'g_eq({x}, {y})', f'!g_ne({x}, {y})', f'g_call({x}, {y})', f'g_value({x}, {y})']
    for n in range(4):
        t = values.type(r.randrange(4))
        a, b = compared(t, n, r.random() < .3)
        calls = direct(f'a{n}', f'b{n}') + [f'g_{f}(a{n}, b{n})' for f in ('vec', 'opt', 'box', 'has')]
        row(t.name, calls, [t.equal(a, b)] * len(calls))
    t = values.type(r.randrange(4), odd=True)
    a, b = compared(t, 4, r.random() < .3)
    row('apart', direct('a4', 'b4'), [t.equal(a, b)] * 6)
    row('itself', direct('a4', 'a4'), [t.itself(a)] * 6)
    row('shared', ['g_grow(a4, b4)', 'g_twice(a4, b4)'], [t.equal(b, a), t.equal(a, b)])
    body = '\n'.join(lines)
    if r.random() < .5:
        body = f'fn run() Void {{\n{body}\n}}\nrun()'
    return [Program({'main': HEAD + body + '\n', **MODULES}, Ran('\n'.join(printed) + '\n'))]
