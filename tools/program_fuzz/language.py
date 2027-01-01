"""Random code of a part of Twinkle, together with what it means.

Every piece of code is a pair: its text, and a Python function that does what the text should
do in an environment. The model cannot disagree with the text about the shape of a program.
Values of the model cannot be changed: vectors and records are tuples, so that a copy that
the compiler forgot to make shows as a difference.

A generator is a subclass of `Code` that sets how often each form occurs and adds its own.
"""
import contextlib
import functools
import random
import re
import sys

# A call in a program takes many calls here.
sys.setrecursionlimit(50000)


class Return(Exception):
    pass


class Break(Exception):
    pass


class Continue(Exception):
    pass


class Stop(Exception):
    """The program ends with `error(message)`."""


class TooLong(Exception):
    """The program would run for too long or print too much."""


# The types: name in Twinkle and the places inside a value. A place is a list of steps, where
# a number is a field and 'i' an index, and the type found there.
TYPES = {
    'Int': ('Int', []),
    'Bool': ('Bool', []),
    'Str': ('String', []),
    'Opt': ('Option<Int>', []),
    'Fun': ('fn(Int) Int', []),
    'Vec': ('Vector<Int>', [(['i'], 'Int')]),
    'Rec': ('Rec', [([0], 'Int'), ([1], 'Vec'), ([2], 'Vec')]),
    'Pair': ('(Vector<Int>, Int)', [([0], 'Vec'), ([1], 'Int')]),
    'Out': ('Out', [([0], 'Rec'), ([1], 'Vec'), ([2], 'Recs')]),
    'Nest': ('Vector<Vector<Int>>', [(['i'], 'Vec')]),
    'Recs': ('Vector<Rec>', [(['i'], 'Rec')]),
    'Map': ('Dict<Int, Vector<Int>>', []),
}
FIELDS = {'Rec': ['n', 'v', 'w'], 'Out': ['p', 'v', 'r'], 'Pair': ['_0', '_1']}
HEAD = '''type Rec = .{ n: Int, v: Vector<Int>, w: Vector<Int> }
type Out = .{ p: Rec, v: Vector<Int>, r: Vector<Rec> }
fn at(n: Int) Int { (n % 3 + 3) % 3 }
fn note(k: Int, n: Int) Int {
println("n${k} ${n}")
n
}
fn three(a: Int, b: Int, c: Int) Int { a * 100 + b * 10 + c }
fn mix(a: Vector<Int>, b: Vector<Int>) Int { a[0] * 7 + b[1] * 3 + b.len() }
fn sum(v: Vector<Int>) Int { v.fold(0, fn(a, b) { a + b }) }
fn same<T>(x: T) T { x }
fn pick<T>(first: Bool, a: T, b: T) T { if first { a } else { b } }
fn make(n: Int, k: Int) Vector<Int> { collect i in 0..n { i * k } }
fn rec(n: Int) Rec { Rec.{ n, v: make(3 + n % 3, n), w: make(33 + n, 1) } }
fn out(n: Int) Out { Out.{ p: rec(n), v: make(4, n), r: recs(n) } }
fn nest(n: Int) Vector<Vector<Int>> { [make(3, n), make(40, 2), make(3, 1)] }
fn recs(n: Int) Vector<Rec> { [rec(n), rec(2), rec(n + 1)] }
fn dict(n: Int) Dict<Int, Vector<Int>> { Dict.new().set(1, make(3, n)).set(0, make(33, 1)) }
fn shorter(v: Vector<Int>) Vector<Int> { if v.len() > 3 { v.drop_last() } else { v } }
fn put(v: Vector<Int>, i: Int, n: Int) Vector<Int> {
v[i] = n
v
}
fn str_rec(r: Rec) String { "<${r.n} ${r.v} ${r.w}>" }
fn str_out(o: Out) String { "<${str_rec(o.p)} ${o.v} ${o.r.map(str_rec).join(" ")}>" }
fn str_map(m: Dict<Int, Vector<Int>>) String {
s := ""
for k, v in m { s = "${s}${k}=${v};" }
s
}
fn str_opt(o: Option<Int>) String {
case o {
.Some(n) => "some${n}",
.None => "none",
}
}
'''


LEAVES = re.compile(r'\b(return|break|continue|error\(|stop\()')


def int64(n):
    return (n + 2**63) % 2**64 - 2**63


def exact(op, x, y):
    """`+`, `-` or `*`, which stops the program if the result does not fit."""
    n = {'+': int.__add__, '-': int.__sub__, '*': int.__mul__}[op](x, y)
    if n != int64(n):
        raise Stop(f'{x} {op} {y} does not fit an `Int`')
    return n


def quotient(x, y):
    """Rounds toward zero, unlike Python."""
    if y == 0:
        raise Stop('divide by zero')
    if (x, y) == (-2**63, -1):
        raise Stop(f'{x} / {y} does not fit an `Int`')
    return abs(x) // abs(y) * (1 if (x < 0) == (y < 0) else -1)


def remainder(x, y):
    """Has the sign of `x`."""
    if y == 0:
        raise Stop('remainder by zero')
    return abs(x) % abs(y) * (-1 if x < 0 else 1)


OPERATORS = {
    **{op: functools.partial(exact, op) for op in '+-*'}, '/': quotient, '%': remainder,
    '&': int.__and__, '|': int.__or__, '^': int.__xor__,
    # Only the low six bits of the count matter, also of a negative one.
    '<<': lambda x, y: int64(x << (y & 63)), '>>': lambda x, y: x >> (y & 63),
}


# The methods that wrap around.
WRAPPING = {'wrapping_add': int.__add__, 'wrapping_sub': int.__sub__, 'wrapping_mul': int.__mul__}


def replaced(v, i, x):
    return v[:i] + (x,) + v[i + 1:]


def str_int(v):
    return ('true' if v else 'false') if isinstance(v, bool) else str(v)


def str_vec(v):
    return '[' + ', '.join(map(str, v)) + ']'


def str_rec(r):
    return f'<{r[0]} {str_vec(r[1])} {str_vec(r[2])}>'


def make(n, k):
    return tuple(exact('*', i, k) for i in range(n))


def total(v):
    return functools.reduce(functools.partial(exact, '+'), v, 0)


def rec(n):
    return n, make(3 + n % 3, n), make(33 + n, 1)


# Values made from a number by the functions of the same names above.
MADE = {
    'Rec': ('rec', rec),
    'Out': ('out', lambda n: (rec(n), make(4, n), (rec(n), rec(2), rec(n + 1)))),
    'Pair': (None, lambda n: (make(4, n), n)),
    'Nest': ('nest', lambda n: (make(3, n), make(40, 2), make(3, 1))),
    'Recs': ('recs', lambda n: (rec(n), rec(2), rec(n + 1))),
    'Map': ('dict', lambda n: ((1, make(3, n)), (0, make(33, 1)))),
}


# How to print a value of each type: text around the expression, and the same for the model.
SHOWN = {
    'Int': ('{}', str_int), 'Bool': ('{}', str_int), 'Str': ('{}', str), 'Vec': ('{}', str_vec),
    'Rec': ('str_rec({})', str_rec),
    'Pair': ('{}._0.append({}._1)', lambda p: str_vec(p[0] + (p[1],))),
    'Out': ('str_out({})', lambda o: f'<{str_rec(o[0])} {str_vec(o[1])} {" ".join(map(str_rec, o[2]))}>'),
    'Nest': ('{}', lambda w: '[' + ', '.join(map(str_vec, w)) + ']'),
    'Recs': ('{}.map(str_rec).join(" ")', lambda w: ' '.join(map(str_rec, w))),
    'Map': ('str_map({})', lambda m: ''.join(f'{k}={str_vec(v)};' for k, v in m)),
    'Opt': ('str_opt({})', lambda o: 'none' if o is None else f'some{o[0]}'),
    'Fun': ('{}(3)', None),
}


class Env:
    """The variables of the blocks around a place, the innermost last. The first ones are
    those of the top level; functions see their present values, all else is captured."""

    def __init__(self, frames, in_function=False):
        self.frames, self.in_function = frames, in_function

    def frame(self, name):
        return next(f for f in reversed(self.frames) if name in f)

    def __getitem__(self, name):
        return self.frame(name)[name]

    def assign(self, name, value):
        self.frame(name)[name] = value

    def inner(self, **variables):
        return Env(self.frames + [variables], self.in_function)

    def captured(self):
        live = 1 if self.in_function else 0
        return Env(self.frames[:live] + [dict(f) for f in self.frames[live:]], self.in_function)


class Scope:
    """What code at some place may use. `blocks` has a dict per block: name -> (type, may be
    assigned). `returns` is the type for `return`, or None where it is not allowed."""

    def __init__(self, blocks, returns=None, loop=False, depth=0, stops=True, calls=True, defers=True):
        self.blocks, self.returns, self.loop = blocks, returns, loop
        self.depth, self.stops, self.calls, self.defers = depth, stops, calls, defers

    def but(self, **changes):
        new = Scope(**self.__dict__)
        new.__dict__.update(changes)
        return new

    def inner(self, variables=(), **changes):
        """A block inside, with variables that cannot be assigned: name -> type."""
        block = {name: (t, False) for name, t in dict(variables).items()}
        return self.but(blocks=self.blocks + [block], depth=self.depth + 1, **changes)

    def closure(self, variables=(), **changes):
        """The body of a function inside: what it captures cannot be assigned."""
        return self.captured().but(loop=False).inner(variables, **changes)

    def captured(self):
        return self.but(blocks=[{n: (t, False) for n, (t, _) in b.items()} for b in self.blocks])

    def visible(self):
        out = {}
        for block in self.blocks:
            for name, v in block.items():
                out.pop(name, None)
                out[name] = v
        return out

    def of(self, t, assigned=False):
        return [n for n, (have, may) in self.visible().items() if have == t and (may or not assigned)]


class Code:
    # How often each form of an expression and of a statement occurs.
    EXPRESSIONS = dict(variable=8, place=5, literal=2, make=4, choose=2, cases=1, block=2, call=3, helper=3)
    STATEMENTS = dict(let=4, show=2, assign=6, update=2, swap=1, branch=2, loop=2, grow=1, scan=1, block=1, stash=1)
    LET = ['Int', 'Int', 'Vec', 'Vec', 'Rec', 'Out', 'Nest', 'Recs', 'Map', 'Pair', 'Opt', 'Bool', 'Str']
    SIZES = [3, 3, 5, 33, 40]
    LEAVE = 0        # share of expressions and branches that leave instead of having a value
    ZERO = .5        # share of divisions that may be by zero, which ends the program
    START = 0        # variables that a function makes first
    DEPTH = 3
    BUDGET = 90      # pieces in one function
    SIMPLE = .4      # share of updated places where every index is a number
    LONG = 0         # preference for places behind several indexes
    SHADOW = .1      # share of `:=` that takes a name that exists

    def __init__(self, seed):
        self.r = random.Random(seed)
        self.names = self.steps = self.calls = 0
        self.functions = []      # (name, parameter types, result type, body)
        self.texts = []
        self.printed = []
        self.stash = (0, 0, 0)
        self.globals = {}
        self.budget = self.BUDGET

    # Helpers

    def new(self, prefix):
        self.names += 1
        return f'{prefix}{self.names}'

    def pick(self, weights):
        return self.r.choices(list(weights), list(weights.values()))[0]

    def step(self, n=1):
        self.steps += n
        if self.steps > 6000:
            raise TooLong

    @contextlib.contextmanager
    def called(self):
        """Around a call of a function. A closure and a function can call each other forever."""
        self.step(5)
        self.calls += 1
        if self.calls > 40:
            raise TooLong
        try:
            yield
        except Return as value:
            self.returned = value.args[0]
        finally:
            self.calls -= 1

    def print(self, text):
        self.step(1 + len(text) // 50)
        self.printed.append(text)

    def sized(self, value):
        if len(value) > 400:
            raise TooLong
        return value

    # Expressions

    def expr(self, t, s):
        self.budget -= 1
        s = s.but(depth=s.depth + 1)
        if s.depth > 1 and self.leaves(s, self.LEAVE):
            text, run = self.leave(s)
            return (f'({text})' if text[0] in '{i' else text), run
        if s.depth > self.DEPTH or self.budget <= 0:
            known = s.of(t)
            return self.variable(t, s) if known and self.r.random() < .9 else self.literal(t, s)
        for _ in range(4):
            if piece := getattr(self, self.pick(self.EXPRESSIONS))(t, s):
                return piece
        return self.literal(t, s)

    def typed(self, t, s):
        """An expression where the code around it does not tell the type. If it never has a
        value, its own type does not tell it either."""
        text, run = self.expr(t, s)
        if self.LEAVE:
            q = self.new('q')
            text = f'({{\n{q}: {TYPES[t][0]} = {text}\n{q}\n}})'
        return text, run

    def exprs(self, types, s):
        """Several expressions, evaluated in order."""
        pieces = [self.expr(t, s) for t in types]
        return [p[0] for p in pieces], lambda e: [p[1](e) for p in pieces]

    def variable(self, t, s):
        if known := s.of(t):
            # The latest ones are more likely to share something.
            name = self.r.choice(known + known[-2:])
            return name, lambda e: e[name]

    def place(self, t, s):
        """A part of a variable: `o.p.v`, `w[1]`."""
        if found := self.find_place(t, s):
            name, steps = found
            text, keys = self.path(name, steps, s, simple=self.r.random() < .7)

            def run(e):
                value = e[name]
                for key in keys:
                    value = value[key(e)]
                return value
            return text, run

    def find_place(self, t, s, assigned=False, only=None):
        found = []
        for name, (have, may) in s.visible().items():
            if (may or not assigned) and name == (only or name):
                todo = [([], have)]
                while todo:
                    steps, have = todo.pop()
                    if have == t and steps:
                        found.append((name, steps))
                    todo += [(steps + more, inner) for more, inner in TYPES[have][1]]
        return self.r.choices(found, [1 + self.LONG * steps.count('i') for _, steps in found])[0] if found else None

    def path(self, name, steps, s, simple):
        """The text of a place, and a function for each step that gives the key."""
        t = next(t for n, (t, _) in s.visible().items() if n == name)
        text, keys, self.root = name, [], name
        for step in steps:
            if step == 'i':
                i, run = self.index(s, simple)
                text += f'[{i}]'
                keys.append(run)
            else:
                text += '.' + FIELDS[t][step]
                keys.append(lambda e, step=step: step)
            t = next(inner for more, inner in TYPES[t][1] if more == [step])
        return text, keys

    def index(self, s, simple=False):
        if simple or s.depth >= self.DEPTH:
            n = self.r.randrange(3)
            return str(n), lambda e: n
        text, run = self.expr('Int', s.but(depth=s.depth + 1))
        return f'at({text})', lambda e: run(e) % 3

    def literal(self, t, s):
        r = self.r
        n = r.randrange(10)
        small = [r.randrange(10) for _ in range(3)]
        if t == 'Int':
            if r.random() < .1:
                text, n = r.choice([('(-1)', -1), ('(-7)', -7), ('64', 64), ('9223372036854775807', 2**63 - 1),
                                    ('(-9223372036854775807 - 1)', -2**63)])
                return text, lambda e: n
            return str(n), lambda e: n
        if t == 'Bool':
            return str_int(n > 4), lambda e: n > 4
        if t == 'Str':
            return f'"s{n}"', lambda e: f's{n}'
        if t == 'Opt':
            return ('none', lambda e: None) if n < 3 else (f'Option.Some({n})', lambda e: (n,))
        if t == 'Fun':
            q = self.new('q')
            return f'fn({q}: Int) Int {{ {q} * {n} }}', lambda e: lambda x: exact('*', x, n)
        if t == 'Vec':
            return str(small), lambda e: tuple(small)
        name, do = MADE[t]
        value = do(n)
        return f'(make(4, {n}), {n})' if t == 'Pair' else f'{name}({n})', lambda e: value

    def written(self, t, parts):
        if t in ('Nest', 'Recs', 'Vec'):
            return f'[{", ".join(parts)}]'
        if t == 'Pair':
            return f'({", ".join(parts)})'
        return f'{t}.{{ ' + ', '.join(map('{}: {}'.format, FIELDS[t], parts)) + ' }'

    def make(self, t, s):
        """The operations that have a value of the type."""
        return getattr(self, 'make_' + t.lower())(s)

    def make_int(self, s):
        k = self.r.randrange(9)
        if k < 2:
            op = self.r.choice(['+', '-', '*'] + list(OPERATORS))
            if op in '/%':
                return self.divided(op, s)
            (a, b), run = self.exprs(['Int', 'Int'], s)
            if op in '+-*' and self.r.random() < .15:
                name, do = self.r.choice(list(WRAPPING.items()))
                return f'{self.receiver(a)}.{name}({b})', lambda e: int64(do(*run(e)))
            do = OPERATORS[op]
            return f'({a} {op} {b})', lambda e: do(*run(e))
        if k == 2:
            n = self.new('')
            (a,), run = self.exprs(['Int'], s)

            def note(e):
                value, = run(e)
                self.print(f'n{n} {value}')
                return value
            return f'note({n}, {a})', note
        if k == 3:
            (a, b, c), run = self.exprs(['Int'] * 3, s)

            def three(e):
                x, y, z = run(e)
                return exact('+', exact('+', exact('*', x, 100), exact('*', y, 10)), z)
            return f'three({a}, {b}, {c})', three
        if k == 4:
            (a, b), run = self.exprs(['Vec', 'Vec'], s)

            def mix(e):
                x, y = run(e)
                return exact('+', exact('+', exact('*', x[0], 7), exact('*', y[1], 3)), len(y))
            return f'mix({a}, {b})', mix
        if k == 5:
            (a,), run = self.exprs(['Vec'], s)
            name, do = self.r.choice([('sum({})', total), ('{}.len()', len)])
            return name.format(self.receiver(a)), lambda e: do(run(e)[0])
        if k == 6:
            (a,), run = self.exprs(['Vec'], s)
            i, key = self.index(s)
            return f'{self.receiver(a)}[{i}]', lambda e: run(e)[0][key(e)]
        if k == 7:
            (a, b), run = self.exprs(['Opt', 'Int'], s)

            def unwrap(e):
                x, y = run(e)
                return y if x is None else x[0]
            return f'{self.receiver(a)}.unwrap_or({b})', unwrap
        if not s.of('Fun') and self.r.random() < .5:
            return None
        f, function = self.expr('Fun', s) if self.r.random() < .3 else self.variable('Fun', s) or self.literal('Fun', s)
        a, value = self.expr('Int', s)

        def call(e):
            g = function(e)
            return g(value(e))
        return f'{self.receiver(f)}({a})', call

    def divided(self, op, s):
        """A division, mostly one that is certain to have a value."""
        a, value = self.expr('Int', s)
        if s.stops and self.r.random() < self.ZERO:
            b, divisor = self.index(s) if self.r.random() < .7 else self.expr('Int', s)
            return f'({a} {op} {b})', lambda e: OPERATORS[op](value(e), divisor(e))
        n = self.r.choice([1, 2, 3, 7, 10, -2, -3, -10])
        if self.r.random() < .5:
            return f'({a} {op} {n})', lambda e: OPERATORS[op](value(e), n)
        b, divisor = self.expr('Int', s)
        # An odd number, and not -1.
        return f'({a} {op} ({b} * 4 + 1))', lambda e: OPERATORS[op](value(e), exact('+', exact('*', divisor(e), 4), 1))

    def receiver(self, text):
        """An expression in front of `.`, `[` or `(`."""
        simple = text.replace('_', '').isalnum() or text[0] == '(' and self.closed(text)
        return text if simple else f'({text})'

    def closed(self, text):
        depth = 0
        for n, c in enumerate(text):
            depth += (c in '({[') - (c in ')}]')
            if depth == 0:
                return n == len(text) - 1

    def make_bool(self, s):
        k = self.r.randrange(4)
        if k < 2:
            op = self.r.choice(['<', '==', '!=', '>='])
            t = self.r.choice(['Int', 'Int', 'Vec', 'Nest']) if op in ('==', '!=') else 'Int'
            (a, b), run = self.exprs([t, t], s)
            do = {'<': lambda x, y: x < y, '==': lambda x, y: x == y,
                  '!=': lambda x, y: x != y, '>=': lambda x, y: x >= y}[op]
            return f'({a} {op} {b})', lambda e: do(*run(e))
        a, first = self.expr('Bool', s)
        if k == 2:
            return f'(!{a})', lambda e: not first(e)
        b, second = self.expr('Bool', s)
        if self.r.random() < .5:
            return f'({a} and {b})', lambda e: first(e) and second(e)
        return f'({a} or {b})', lambda e: first(e) or second(e)

    def test(self, s):
        """A condition, mostly one that depends on variables."""
        return self.make_bool(s) if self.r.random() < .8 else self.expr('Bool', s)

    def make_str(self, s):
        types = [self.r.choice(['Int', 'Vec', 'Str', 'Bool', 'Rec']) for _ in range(2)]
        parts, run = self.exprs(types, s)
        text = ' '.join('${' + SHOWN[t][0].format(p) + '}' for t, p in zip(types, parts))
        return f'"{text}"', lambda e: self.sized(' '.join(SHOWN[t][1](v) for t, v in zip(types, run(e))))

    def make_vec(self, s):
        k = self.r.randrange(11)
        if k == 0:
            n, m = self.r.choice(self.SIZES), self.r.randrange(5)
            return f'make({n}, {m})', lambda e: make(n, m)
        if k == 1:
            parts, run = self.exprs(['Int'] * 3, s)
            return self.written('Vec', parts), lambda e: tuple(run(e))
        if k == 2:
            q = self.new('q')
            a, vector = self.expr('Vec', s)
            b, body = self.expr('Int', s.closure({q: 'Int'}, returns='Int'))

            def mapped(e):
                out = []
                v = vector(e)
                inside = e.captured()
                for x in v:
                    self.returned = None
                    with self.called():
                        self.returned = body(inside.inner(**{q: x}))
                    out.append(self.returned)
                return tuple(out)
            return f'{self.receiver(a)}.map(fn({q}: Int) Int {{ {b} }})', mapped
        if k == 3:
            q, n = self.new('q'), self.r.randrange(3, 6)
            b, body = self.branch_value('Int', s.inner({q: 'Int'}, loop=True))

            def collect(e):
                out = []
                self.repeat(lambda inner: out.append(body(inner)), (e.inner(**{q: x}) for x in range(n)))
                return tuple(out) + (7, 8, 9)
            # Leaving the loop must not make the vector too short for the indexes used elsewhere.
            return f'(collect {q} in 0..{n} {b}).concat([7, 8, 9])', collect
        if k == 4:
            (m, i, d), run = self.exprs(['Map', 'Int', 'Vec'], s)

            def found(e):
                have, key, other = run(e)
                return dict(have).get(key % 3, other)
            return f'{self.receiver(m)}.get(at({i})).unwrap_or({d})', found
        if k == 5:
            (a, b), run = self.exprs(['Vec', 'Vec'], s)
            return f'{self.receiver(a)}.concat({b})', lambda e: self.sized(sum(run(e), ()))
        if k == 6:
            a, vector = self.expr('Vec', s)
            text, do = self.r.choice([(f'shorter({a})', lambda v: v[:-1] if len(v) > 3 else v),
                                      (f'{self.receiver(a)}.slice(0, 3)', lambda v: v[:3])])
            return text, lambda e: do(vector(e))
        if k == 7:
            (a, b), run = self.exprs(['Vec', 'Int'], s)

            def append(e):
                v, x = run(e)
                return self.sized(v + (x,))
            return f'{self.receiver(a)}.append({b})', append
        if k == 8:
            return 'stash.get()', lambda e: self.stash
        a, vector = self.expr('Vec', s)
        i, key = self.index(s)
        b, value = self.expr('Int', s)
        form = self.r.choice(['put({}, {}, {})', '{}.set_at({}, {})'])
        return form.format(a if form[0] == 'p' else self.receiver(a), i, b), \
            lambda e: replaced(vector(e), key(e), value(e))

    def make_parts(self, t, types, s):
        parts, run = self.exprs(types, s)
        return self.written(t, parts), lambda e: tuple(run(e))

    def make_rec(self, s):
        return self.make_parts('Rec', ['Int', 'Vec', 'Vec'], s)

    def make_out(self, s):
        return self.make_parts('Out', ['Rec', 'Vec', 'Recs'], s)

    def make_pair(self, s):
        return self.make_parts('Pair', ['Vec', 'Int'], s)

    def make_nest(self, s):
        return self.make_parts('Nest', ['Vec'] * 3, s)

    def make_recs(self, s):
        return self.make_parts('Recs', ['Rec'] * 3, s)

    def make_opt(self, s):
        if self.r.random() < .5:
            a, value = self.expr('Int', s)
            return f'Option.Some({a})', lambda e: (value(e),)
        a, vector = self.expr('Vec', s)
        n = self.r.choice([0, 1, 35])
        return f'{self.receiver(a)}.get({n})', lambda e: (lambda v: (v[n],) if n < len(v) else None)(vector(e))

    def make_map(self, s):
        (m, k, v), run = self.exprs(['Map', 'Int', 'Vec'], s)

        def set_key(e):
            have, key, value = run(e)
            return tuple({**dict(have), key % 3: value}.items())
        return f'{self.receiver(m)}.set(at({k}), {v})', set_key

    def make_fun(self, s):
        """A closure. It captures the present values, but reads those of the top level live
        when it is made inside a function."""
        q = self.new('q')
        b, body = self.branch_value('Int', s.closure({q: 'Int'}, returns='Int'))

        def closure(e):
            inside = e.captured()

            def call(x):
                with self.called():
                    return body(inside.inner(**{q: x}))
                return self.returned
            return call
        return f'fn({q}: Int) Int {b}', closure

    def helper(self, t, s):
        """A call that hands the value through."""
        a, first = self.typed(t, s)
        if self.r.random() < .5:
            return f'same({a})', first
        c, test = self.test(s)
        b, second = self.expr(t, s)

        def run(e):
            which, x, y = test(e), first(e), second(e)
            return x if which else y
        return f'pick({c}, {a}, {b})', run

    def call(self, t, s):
        """A call of a function of the program. The first argument ends the recursion."""
        fitting = [f for f in self.functions if f[2] == t]
        if fitting and s.calls:
            name, types, _, body = self.r.choice(fitting)
            inside = 'n' in s.visible()
            n = self.r.randrange(1, 3)
            args, run = self.exprs(types, s)

            def call(e):
                values = [e['n'] - 1 if inside else n] + run(e)
                return body[0](values)
            return f'{name}({", ".join(["n - 1" if inside else str(n)] + args)})', call

    def choose(self, t, s):
        """`if` or `cond` with a value."""
        tests = [self.test(s) for _ in range(self.r.randrange(1, 3))]
        arms = [self.branch_value(t, s) for _ in range(len(tests) + 1)]

        def run(e):
            for (_, test), (_, arm) in zip(tests, arms):
                if test(e):
                    return arm(e)
            return arms[-1][1](e)
        if self.r.random() < .6:
            return '(if ' + ' else if '.join(f'{c} {a}' for (c, _), (a, _) in zip(tests, arms)) + f' else {arms[-1][0]})', run
        return '(cond {\n' + ''.join(f'{c} => {a},\n' for (c, _), (a, _) in zip(tests, arms)) + f'_ => {arms[-1][0]},\n}})', run

    def cases(self, t, s):
        return self.case_of(s, lambda inner: self.branch_value(t, inner), '({})')

    def case_of(self, s, branch, around='{}'):
        """`case` of an option, or of a pair."""
        q = self.new('q')
        a, option = self.typed('Opt', s)
        some, first = branch(s.inner({q: 'Int'}))
        none, second = branch(s.inner())

        def run(e):
            value = option(e)
            return second(e.inner()) if value is None else first(e.inner(**{q: value[0]}))
        return around.format(f'case {a} {{\n.Some({q}) => {some},\n.None => {none},\n}}'), run

    def branch_value(self, t, s):
        """A block with a value in braces."""
        if self.leaves(s, self.LEAVE * 2):
            text, run = self.leave(s)
            return (text if text[0] == '{' else f'{{ {text} }}'), run
        if self.budget > 0 and s.depth < self.DEPTH and self.r.random() < .4:
            return self.value_block(t, s)
        text, run = self.expr(t, s)
        return f'{{ {text} }}', run

    def block(self, t, s):
        text, run = self.value_block(t, s)
        return f'({text})', run

    def value_block(self, t, s):
        s = s.inner()
        text, run = self.statements(s, self.r.randrange(1, 3))
        value, last = self.expr(t, s)
        return f'{{\n{text}\n{value}\n}}', self.scoped(run, last)

    def scoped(self, run, last=None):
        """Runs a block: statements, value, then what was deferred, the latest first."""
        def block(e):
            e, deferred = e.inner(), []

            def finish():
                for do in reversed(deferred):
                    do()
            try:
                run(e, deferred)
                value = last(e) if last else None
            except (Return, Break, Continue):
                finish()
                raise
            finish()
            return value
        return block

    # Code that never has a value

    def leaves(self, s, share):
        return (s.loop or s.returns or s.stops) and self.budget > 0 and self.r.random() < share

    def leave(self, s):
        k = self.r.random()
        if s.loop and (k < .35 or not s.returns and not s.stops):
            word, way = self.r.choice([('break', Break), ('continue', Continue)])

            def jump(e):
                raise way
            return f'{{ {word} }}', jump
        if s.returns and (k < .75 or not s.stops):
            text, value = self.expr(s.returns, s.but(depth=s.depth + 1))

            def give(e):
                raise Return(value(e))
            return f'{{ return {text} }}', give
        if k < .95 or s.depth > self.DEPTH:
            n = self.new('x')

            def stop(e):
                raise Stop(n)
            return self.r.choice([f'error("{n}")', f'stop("{n}")']), stop
        c, test = self.test(s)
        (a, first), (b, second) = self.leave(s), self.leave(s)
        a, b = (x if x[0] == '{' else f'{{ {x} }}' for x in (a, b))
        return f'if {c} {a} else {b}', lambda e: first(e) if test(e) else second(e)

    # Statements: the function also gets the list of deferred code.

    def statements(self, s, count, start=0):
        pieces = [self.let(t, s, self.make(t, s) or self.literal(t, s))
                  for t in self.r.choices(self.LET, k=start)] + [self.statement(s) for _ in range(count)]

        def run(e, deferred):
            for _, do in pieces:
                self.step()
                do(e, deferred)
        return '\n'.join(text for text, _ in pieces), run

    def statement(self, s):
        self.budget -= 1
        if s.depth <= self.DEPTH and self.budget > 0:
            for _ in range(4):
                if piece := getattr(self, 'do_' + self.pick(self.STATEMENTS))(s):
                    return piece
        return self.do_show(s)

    def body(self, s, count):
        """A block without a value."""
        s = s.inner()
        text, run = self.statements(s, count)
        return f'{{\n{text}\n}}', self.scoped(run)

    def let(self, t, s, piece):
        """Binds a new name, or one that exists, in the innermost block."""
        value, run = piece
        block = s.blocks[-1]
        old = [n for n, (have, _) in s.visible().items() if (have == t or len(s.blocks) > 1) and n[0] == 'v']
        name = self.r.choice(old) if old and self.r.random() < self.SHADOW else self.new('v')
        # A function would see the later one of two variables of the top level.
        if name in block and block[name][0] != t:
            name = self.new('v')
        block[name] = (t, True)
        # Elements that all leave instead of having a value do not tell the type.
        unclear = t in ('Vec', 'Nest', 'Recs', 'Pair', 'Fun') and LEAVES.search(value)
        typed = f': {TYPES[t][0]} =' if self.r.random() < .3 or t in ('Map', 'Opt') or unclear else ' :='

        def do(e, deferred):
            e.frames[-1][name] = run(e)
        return f'{name}{typed} {value}', do

    def do_let(self, s):
        t = self.r.choice(self.LET)
        return self.let(t, s, self.expr(t, s))

    def do_show(self, s, name=None):
        if name:
            t = s.visible()[name][0]
            text, run = name, lambda e: e[name]
        elif (known := [n for n in s.visible() if n[0] in 'vqw']) and self.r.random() < .5:
            return self.do_show(s, self.r.choice(known))
        else:
            t = self.r.choice(['Int', 'Int', 'Vec', 'Str'])
            text, run = self.expr(t, s)
        tag = self.new('p')
        if t == 'Fun':
            def do(e, deferred):
                self.print(f'{tag} {run(e)(3)}')
        else:
            def do(e, deferred):
                self.print(f'{tag} {SHOWN[t][1](run(e))}')
        shown = SHOWN[t][0].replace('{}', self.receiver(text) if t != 'Vec' else text)
        return f'println("{tag} ${{{shown}}}")', do

    def do_assign(self, s, only=None):
        """Assigns a variable or a place inside one, `=` or `= .method(..)`."""
        t = self.r.choice(['Int'] * 4 + ['Vec'] * 3 + ['Rec', 'Out', 'Nest', 'Recs', 'Map', 'Str'])
        name, steps = None, []
        if only or self.r.random() < .75:
            name, steps = self.find_place(t, s, assigned=True, only=only) or (None, [])
        if only and not name:
            return None
        if not name:
            known = s.of(t, assigned=True)
            if not known:
                return None
            name = self.r.choice(known)
        place, keys = self.path(name, steps, s, simple=self.r.random() < self.SIMPLE)
        value, new = self.new_value(t, s)

        def do(e, deferred):
            # The variable has the value it had when it was reached, the other parts too.
            root = e[name]
            found = [key(e) for key in keys]
            old = root
            for key in found:
                old = old[key]
            result = new(e, old)

            def rebuilt(whole, path):
                return replaced(whole, path[0], rebuilt(whole[path[0]], path[1:])) if path else result
            e.assign(name, rebuilt(root, found))
        return f'{place} = {value}', do

    def new_value(self, t, s):
        """The right side of an assignment, which may start from the old value."""
        if t in ('Int', 'Vec') and self.r.random() < .35:
            a, value = self.expr('Int', s)
            if t == 'Int':
                return f'.max({a})', lambda e, old: max(old, value(e))
            if self.r.random() < .5:
                return f'.append({a})', lambda e, old: self.sized(old + (value(e),))
            n = self.r.randrange(3)
            return f'.set_at({n}, {a})', lambda e, old: replaced(old, n, value(e))
        text, run = self.expr(t, s)
        return text, lambda e, old: run(e)

    def do_update(self, s, only=None):
        """Sets a key of a dict, or removes one."""
        if known := s.of('Map', assigned=True):
            name = only or self.r.choice(known)
            if self.r.random() < .2:
                k = self.r.randrange(3)
                return f'{name} = .remove({k})', lambda e, deferred: \
                    e.assign(name, tuple(x for x in e[name] if x[0] != k))
            i, key = self.index(s, simple=self.r.random() < .5)
            text, value = self.expr('Vec', s)

            def do(e, deferred):
                root, k = e[name], key(e)
                e.assign(name, tuple({**dict(root), k: value(e)}.items()))
            return f'{name}[{i}] = {text}', do

    def do_alias(self, s):
        """A second name for a value or for one made from it, updates through one or both
        names, and a look at them."""
        shared = ['Vec', 'Rec', 'Nest', 'Recs', 'Map', 'Out']
        known = [n for t in shared for n in s.of(t, assigned=True)]
        if not known:
            return None
        name = self.r.choice(known + known[-2:])
        t = s.visible()[name][0]
        near = s.but(depth=self.DEPTH - 1)
        choice = self.r.randrange(4)
        if choice == 0:
            piece = name, lambda e: e[name]
        elif choice == 1:
            c, test = self.test(near)
            b, value = self.expr(t, near)
            piece = f'if {c} {{ {name} }} else {{ {b} }}', lambda e: e[name] if test(e) else value(e)
        elif choice == 2:
            changed, new = self.new_value(t, near)
            piece = (name + changed, lambda e: new(e, e[name])) if changed[0] == '.' else (name, lambda e: e[name])
        else:
            # A value that contains it, or a part of it.
            t = self.r.choice([u for u in shared if t in {x for _, x in TYPES[u][1]} | {x for _, x in TYPES[t][1]} | {t}])
            piece = self.expr(t, near)
        pieces = [self.let(t, s, piece)]
        other = pieces[0][0].split(' ')[0].rstrip(':')
        for _ in range(self.r.randrange(1, 4)):
            only = self.r.choice([name, other])
            for _ in range(6):
                if piece := (self.do_update if only in s.of('Map') else self.do_assign)(s, only=only):
                    pieces.append(piece)
                    break
        pieces += [self.do_show(s, n) for n in self.r.sample([name, other], self.r.randrange(1, 3))]
        return '\n'.join(p[0] for p in pieces), lambda e, deferred: [p[1](e, deferred) for p in pieces]

    def do_swap(self, s):
        """Exchanges two elements through a third name."""
        if known := s.of('Nest', assigned=True) + s.of('Recs', assigned=True):
            name = self.r.choice(known)
            t = 'Vec' if name in s.of('Nest') else 'Rec'
            i, j = self.r.sample(range(3), 2)
            held = self.new('v')
            s.blocks[-1][held] = (t, True)

            def do(e, deferred):
                w = e[name]
                e.frames[-1][held] = w[i]
                e.assign(name, replaced(replaced(w, i, w[j]), j, w[i]))
            return f'{held} := {name}[{i}]\n{name}[{i}] = {name}[{j}]\n{name}[{j}] = {held}', do

    def do_branch(self, s):
        if self.r.random() < .25:
            text, run = self.case_of(s, lambda inner: self.body(inner, self.r.randrange(1, 3)))
            return text, lambda e, deferred: run(e)
        c, test = self.test(s)
        a, first = self.body(s, self.r.randrange(1, 4))
        if self.r.random() < .4:
            return f'if {c} {a}', lambda e, deferred: first(e) if test(e) else None
        b, second = self.body(s, self.r.randrange(1, 3))
        return f'if {c} {a} else {b}', lambda e, deferred: first(e) if test(e) else second(e)

    def repeat(self, body, envs):
        for e in envs:
            self.step()
            try:
                body(e)
            except Break:
                break
            except Continue:
                pass

    def do_loop(self, s):
        q, n = self.new('q'), self.r.randrange(1, 4)
        text, body = self.body(s.inner({q: 'Int'}, loop=True), self.r.randrange(1, 4))
        return f'for {q} in 0..{n} {text}', \
            lambda e, deferred: self.repeat(body, (e.inner(**{q: x}) for x in range(n)))

    def do_grow(self, s):
        """A loop that makes a value piece by piece and is left by an `if` with `break` in one
        arm. The value grows in the other arm, and the rest of the round uses it."""
        t, piece = self.r.choice([('Vec', 'Int'), ('Vec', 'Int'), ('Str', 'Str'), ('Nest', 'Vec'), ('Recs', 'Rec')])
        # A new vector is too short for the indexes used elsewhere, so only the loop knows it.
        hidden = t != 'Str' and self.r.random() < .4
        if hidden:
            name = self.new('g')
            start, first = f'{name}: {TYPES[t][0]} = []', lambda e, deferred: e.frames[-1].update({name: ()})
        else:
            start, first = self.let(t, s, self.expr(t, s))
            name = start.split(' ')[0].rstrip(':')
        q, n = self.new('q'), self.r.randrange(1, 5)
        s.blocks[-1][q] = ('Int', False)
        inner = s.inner(loop=True)
        a, value = self.expr(piece, s.inner())
        join = 'concat' if t == 'Str' else 'append'
        grow = f'{{ {name} = .{join}({a}) }}'
        test = f'if {q} == {n} {{ break }} else {grow}' if self.r.random() < .5 else f'if {q} != {n} {grow} else {{ break }}'
        rest = [self.statements(inner, self.r.randrange(0, 3))]
        if hidden or self.r.random() < .7:
            at = self.r.randrange(2)
            # The statements can bind the name again with another type. Then only the code before
            # them sees the value that grows.
            if inner.visible().get(name, (t,))[0] != t:
                at = 0
            rest.insert(at, self.look(t, name))

        def turn(e, deferred):
            if e[q] == n:
                raise Break
            # The receiver is read first. The new element can change the variable.
            old = e[name]
            x = value(e.inner())
            e.assign(name, self.sized(old + (x if t == 'Str' else (x,))))
            for _, use in rest:
                use(e, deferred)
        turn = self.scoped(turn)

        def rounds(e):
            for x in range(n + 1):
                e.assign(q, x)
                yield e
        tag = self.new('p')

        def do(e, deferred):
            first(e, deferred)
            e.frames[-1][q] = -1
            self.repeat(turn, rounds(e))
            self.print(f'{tag} {SHOWN[t][1](e[name])}')
        shown = SHOWN[t][0].format(name)
        lines = [start, f'{q} := -1', 'for true {', f'{q} = {q} + 1', test] + [text for text, _ in rest if text]
        return '\n'.join(lines) + f'\n}}\nprintln("{tag} ${{{shown}}}")', do

    def look(self, t, name):
        """A use of the value that a loop is making: read, passed on, captured or tested."""
        tag, f = self.new('p'), self.new('u')
        form = self.r.randrange(4)
        if form == 3:
            def skip(e, deferred):
                if len(e[name]) % 2 == 0:
                    raise Continue
            return f'if {name}.len() % 2 == 0 {{ continue }}', skip
        before, x = [('', name), ('', f'same({name})'), (f'{f} := fn() {TYPES[t][0]} {{ {name} }}\n', f'{f}()')][form]
        shown = SHOWN[t][0].format(x)
        return f'{before}println("{tag} ${{{shown}}}")', lambda e, deferred: self.print(f'{tag} {SHOWN[t][1](e[name])}')

    def do_scan(self, s):
        """A loop over the elements of a vector, of three at most."""
        q = self.new('q')
        t, inner = self.r.choice([('Vec', 'Int'), ('Nest', 'Vec'), ('Recs', 'Rec')])
        a, vector = self.expr(t, s)
        text, body = self.body(s.inner({q: inner}, loop=True), self.r.randrange(1, 3))
        return f'for {q} in {self.receiver(a)}.slice(0, 3) {text}', \
            lambda e, deferred: self.repeat(body, (e.inner(**{q: x}) for x in vector(e)[:3]))

    def do_block(self, s):
        text, run = self.body(s, self.r.randrange(1, 3))
        return text, lambda e, deferred: run(e)

    def do_stash(self, s):
        """Keeps a vector in a cell of the top level."""
        text, value = self.expr('Vec', s)

        def do(e, deferred):
            self.stash = value(e)
        return f'stash.set({text})', do

    def do_defer(self, s):
        """Code for the end of the block, with the values the variables have now."""
        if not s.defers:
            return None
        inner = s.captured().but(returns=None, loop=False, defers=False, stops=False)
        text, run = self.body(inner, self.r.randrange(1, 3)) if self.r.random() < .5 else self.do_show(inner)

        def do(e, deferred):
            then = e.captured()
            deferred.append((lambda: run(then)) if text[0] == '{' else lambda: run(then, []))
        return f'defer {text}', do

    def do_leave(self, s):
        if not self.leaves(s, 1):
            return None
        text, run = self.leave(s)
        c, test = self.test(s)
        return f'if {c} ' + (text if text[0] == '{' else f'{{ {text} }}'), \
            lambda e, deferred: run(e) if test(e) else None

    # Functions and programs

    def show_all(self, s, share=1):
        """Prints the variables, so that both names of a shared value are looked at."""
        pieces = [self.do_show(s, name) for name in s.visible() if name != 'none' and self.r.random() < share]
        return '\n'.join(p[0] for p in pieces), lambda e, deferred: [p[1](e, deferred) for p in pieces]

    def function(self, count=4):
        """Adds a function that may update its parameters and call itself or earlier ones."""
        name, result = self.new('f'), self.r.choice(self.LET)
        types = [self.r.choice(self.LET) for _ in range(self.r.randrange(1, 4))]
        params = [self.new('v') for _ in types]
        shared = {n: (t, False) for n, (t, _) in self.globals.items()}
        own = {'n': ('Int', False), **{p: (t, True) for p, t in zip(params, types)}}
        s = Scope([shared, own], returns=result)
        self.budget = self.BUDGET
        run = [None]
        self.functions.append((name, types, result, run))
        ends, end = self.literal(result, s)
        text, do = self.statements(s, self.r.randrange(1, count + 1), start=self.START)
        shown, show = self.show_all(s, .3)
        value, last = self.expr(result, s)
        body = self.scoped(lambda e, d: (do(e, d), show(e, d)), last)

        def call(values):
            e = Env([self.live, dict(zip(['n'] + params, values))], in_function=True)
            with self.called():
                return body(e) if values[0] > 0 else end(e)
            return self.returned
        run[0] = call
        head = ', '.join(f'{p}: {TYPES[t][0]}' for p, t in zip(['n'] + params, ['Int'] + types))
        self.texts.append(f'fn {name}({head}) {TYPES[result][0]} {{\nif n <= 0 {{ return {ends} }}\n{text}\n{shown}\n{value}\n}}')

    def main(self, count, share=.7):
        """Statements of the top level and the printing of its variables."""
        self.budget = self.BUDGET
        s = Scope([self.globals])
        text, run = self.statements(s, count, start=max(self.START, 4))
        shown, show = self.show_all(s, share)
        return f'{text}\n{shown}', lambda e, d: (run(e, d), show(e, d))


HEAD += '''fn stop(m: String) { error(m) }
none: Option<Int> = .None
stash := Cell.new([0, 0, 0])
'''


def program(make, seed, wrap=lambda text: text):
    """The text of a program, what it prints and the error it ends with.

    `make` gets a seed and gives a `Code` and its main part. It is asked again with other
    seeds derived from this one when the program would run for too long."""
    for attempt in range(1000):
        code, (text, run) = make(f'{seed}.{attempt}')
        code.live = {'none': None}
        error, deferred = None, []
        try:
            run(Env([code.live]), deferred)
            for do in reversed(deferred):
                do()
        except Stop as stop:
            error = stop.args[0]
        except TooLong:
            continue
        printed = ''.join(line + '\n' for line in code.printed)
        return HEAD + '\n'.join(code.texts) + '\n' + wrap(text) + '\n', printed, error
