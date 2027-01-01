"""Small records that are made, read field by field, updated, compared, kept and dropped.

A compiler may leave out a record that is only ever read field by field, and keep its fields in
variables. The programs have what such a compiler can get wrong: a variable that changes after a
field was made from it, records that are needed whole on some paths only, two branches that leave
different records in one variable, records that go from round to round or through a recursion, and
fields that take each other's place. Some recursive functions only use the fields of the records
that they are given, and call themselves with new ones, with those they have, or with one in the
place of another.

The same statements are emitted in Python and run there, with records that cannot change. The model
also knows which records are one and the same object (docs/contracts.md, "The same reference on
both sides"): a record with a NaN in it equals itself, and does not equal another one with the same
fields. So a record that is made a second time shows. A record with one field is its field, also in that.

`record_mistakes.py` puts mistakes into the model and checks that the programs notice them."""
import functools
import math
import random

from case import Program, Ran
from language import Stop, exact, quotient

NUMBERS = ['Int', 'Float', 'Bool', 'String']
LETTERS = 'abcdefgh'


# ── The model ───────────────────────────────────────────────────────

class TooLong(Exception):
    """The program would run for too long or print too much."""


class Rec:
    def __init__(self, type, fields):
        self.type = type
        self.__dict__.update(fields)


class Some:
    def __init__(self, v):
        self.v = v


class Vec(tuple):
    """A class of its own, since Python shares equal constant tuples."""


class Cell:
    def __init__(self, v):
        self.v = v

    def set(self, v):
        self.v = v


def remainder(x, y):
    return abs(x) % y * (-1 if x < 0 else 1)


def bounded(x):
    if abs(x) > 1e12:
        raise TooLong
    return x


def show_float(x):
    return 'NaN' if x != x else str(int(x)) if x == int(x) else repr(x)


class Model:
    """What the emitted Python uses. `types` maps a record type to its fields, `own_eq` a type to
    what its own `eq` compares: a field, and a number that this field must not be, or None."""

    def __init__(self, types, own_eq):
        self.types, self.own_eq = types, own_eq
        self.printed, self.steps, self.error = [], 0, None
        self.env = dict(
            Some=Some, Vec=Vec, Cell=Cell, exact=self.exact, rem=remainder, bounded=bounded, nan=math.nan,
            quot=self.divide, S=self.show, eq=self.equal, out=self.out, upd=self.update, tick=self.tick, get=self.get,
            put=lambda v, i, x: Vec(v[:i] + (x,) + v[i + 1:]), push=lambda v, x: Vec(v + (x,)),
            entry=lambda d, k: Some(d[k]) if k in d else None, enter=lambda d, k, x: {**d, k: x})
        for name in types:
            self.env[name] = lambda name=name, **fields: Rec(name, fields)
            self.env[f'make{name[1:]}'] = lambda n, name=name: self.make(name, n)
            self.env[f'next{name[1:]}'] = lambda r, n: self.next(r, n)

    def tick(self, n=1):
        self.steps += n
        if self.steps > 4000:
            raise TooLong
        return True

    def divide(self, x, y):
        try:
            return quotient(x, y)
        except Stop as stop:
            self.error = stop.args[0]
            raise

    def exact(self, op, x, y):
        try:
            return exact(op, x, y)
        except Stop as stop:
            self.error = stop.args[0]
            raise

    def out(self, *parts):
        if self.error:
            return                                             # an error runs no `defer`
        text = ' '.join(parts)
        self.tick(1 + len(text) // 40)
        self.printed.append(text)

    def get(self, v, i):
        return Some(v[i]) if i < len(v) else None

    def update(self, r, field, value):
        return Rec(r.type, {**self.fields(r), field: value})

    def fields(self, r):
        return {f: getattr(r, f) for f in self.types[r.type]}

    def show(self, x):
        if isinstance(x, bool):
            return 'true' if x else 'false'
        if isinstance(x, float):
            return show_float(x)
        if x is None:
            return 'None'
        if isinstance(x, Some):
            return f'Some({self.show(x.v)})'
        if isinstance(x, Vec):
            return '[' + ', '.join(map(self.show, x)) + ']'
        if isinstance(x, Rec):
            return f'{x.type}({" ".join(map(self.show, self.fields(x).values()))})'
        text = str(x)
        self.tick(len(text) // 40)
        return text

    def equal(self, a, b):
        if isinstance(a, Rec):
            if a.type in self.own_eq:
                field, never = self.own_eq[a.type]
                return self.equal(getattr(a, field), getattr(b, field)) and (never is None or getattr(a, field) != never)
            fields = self.types[a.type]
            return a is b and len(fields) > 1 or all(self.equal(getattr(a, f), getattr(b, f)) for f in fields)
        if isinstance(a, Some) and isinstance(b, Some):
            return self.equal(a.v, b.v)
        if isinstance(a, Vec):
            return a is b or len(a) == len(b) and all(map(self.equal, a, b))
        return a == b

    # The functions that each type has, written in Twinkle by `Types.module`.

    def make(self, name, n):
        def value(t):
            if t[0] == 'R':
                return self.make(t, n)
            if t.startswith('Option'):
                return None if n % 2 else Some(value(t[7:-1]))
            if t.startswith('Vector'):
                return Vec([value(t[7:-1])])
            return {'Int': n, 'Float': n + .5, 'Bool': n % 2 == 0, 'String': f's{n}'}[t]
        return Rec(name, {f: value(t) for f, t in self.types[name].items()})

    def next(self, r, n):
        if remainder(n, 3) == 0:
            return r
        field, t = next(iter(self.types[r.type].items()))
        if remainder(n, 3) == 1:
            return self.update(r, field, getattr(self.make(r.type, 4), field))
        return Rec(r.type, {**self.fields(self.make(r.type, 7)), field: getattr(r, field)})


class Types:
    def __init__(self, r):
        self.fields, self.own_eq = {}, {}
        for n in range(r.randrange(2, 5)):
            name, fields = f'R{n}', {}
            for letter in LETTERS[:r.choice([1, 2, 2, 3, 3, 4, 5, 8])]:
                t = r.choice(NUMBERS + ['Int', 'Int', 'Float', 'Float'])
                if r.random() < .35:
                    held = r.choice(['Int'] + list(self.fields) * 2)
                    t = r.choice(['{}', '{}', 'Option<{}>', 'Vector<{}>']).format(held)
                elif fields and r.random() < .6:
                    t = r.choice(list(fields.values()))        # two fields that can take each other's place
                fields[letter] = t
            self.fields[name] = fields
            if r.random() < .25:
                field = r.choice(list(fields))
                self.own_eq[name] = field, 1 if fields[field] == 'Int' and r.random() < .5 else None

    def module(self, name):
        fields = self.fields[name]
        n = name[1:]
        first = next(iter(fields))
        used = [m for m in self.fields if any(m in t for t in fields.values())]

        def value(t):
            if t[0] == 'R':
                return f'make{t[1:]}(n)'
            if t.startswith('Option'):
                return f'if n % 2 == 0 {{ .Some({value(t[7:-1])}) }} else {{ .None }}'
            if t.startswith('Vector'):
                return f'[{value(t[7:-1])}]'
            return {'Int': 'n', 'Float': 'n.to_float() + 0.5', 'Bool': 'n % 2 == 0', 'String': '"s${n}"'}[t]

        lines = [f'use t{m[1:]}.{{{m}, make{m[1:]}}}' for m in used]
        lines += [f'pub type {name} = .{{ ' + ', '.join(map('{}: {}'.format, fields, fields.values())) + ' }',
                  f'pub fn to_string(r: {name}) String {{ "{name}({" ".join(f"${{r.{f}}}" for f in fields)})" }}',
                  f'pub fn make{n}(n: Int) {name} {{ {name}.{{ '
                  + ', '.join(f'{f}: {value(t)}' for f, t in fields.items()) + ' } }',
                  f'pub fn next{n}(r: {name}, n: Int) {name} {{',
                  'if n % 3 == 0 { return r }',
                  f'case n % 3 {{\n1 => {{\nr.{first} = make{n}(4).{first}\nr\n}},\n_ => {{\nq := make{n}(7)\nq.{first} = r.{first}\nq\n}},\n}}',
                  '}']
        if name in self.own_eq:
            field, never = self.own_eq[name]
            more = '' if never is None else f' and x.{field} != {never}'
            lines.append(f'pub fn eq(x: {name}, y: {name}) Bool {{ x.{field} == y.{field}{more} }}')
        return '\n'.join(lines) + '\n'


# ── The programs ────────────────────────────────────────────────────

class Var:
    def __init__(self, type, whole=True, assigned=True):
        # Without `whole`, no code uses the record but for its fields.
        self.type, self.whole, self.assigned = type, whole, assigned


class Scope(dict):
    """Name -> Var. `returns` is the type for `return`, or None at the top level."""
    returns, loop, blocks, itself, depth = None, False, True, None, 0
    makes = False                                              # whether every way out returns a new record
    partner = None                                             # a function that calls back, as its last step
    fields_only = ()                                           # record parameters that only `itself` uses whole

    def inner(self, **changes):
        new = Scope(self)
        new.__dict__.update({**self.__dict__, 'depth': self.depth + 1, **changes})
        return new

    def closure(self, returns):
        """What a function inside captures cannot be assigned there."""
        new = self.inner(returns=returns, loop=False, blocks=True, itself=None, makes=False)
        for name, v in new.items():
            new[name] = Var(v.type, v.whole, False)
        return new


class Code:
    """Each piece of code is a pair, in Twinkle and in Python. Statements are lists of lines."""

    def __init__(self, r):
        self.r, self.types, self.names = r, Types(r), 0
        self.records = list(self.types.fields)
        self.functions = []                                    # (name, types of the parameters, result)
        self.makers = []                                       # those that always return a new record

    def new(self, prefix):
        self.names += 1
        return f'{prefix}{self.names}'

    def chance(self, p):
        return self.r.random() < p

    def any_type(self):
        return self.r.choice(self.records * 3 + ['Int', 'Int', 'Float', 'Bool', 'String']
                             + [f'Option<{self.r.choice(self.records)}>', f'Vector<{self.r.choice(self.records)}>'])

    # Expressions

    def places(self, t, s):
        """Variables of the type and fields of variables, also of fields that are records."""
        found = []

        def look(path, have, whole, depth):
            if have == t and whole:
                found.append(path)
            if have in self.types.fields and depth < 3:
                for f, inner in self.types.fields[have].items():
                    look(f'{path}.{f}', inner, True, depth + 1)
        for name, v in s.items():
            look(name, v.type, v.whole, 0)
        return found

    def place(self, t, s):
        if found := self.places(t, s):
            text = self.r.choice(found + found[-3:])
            return text, text

    def variable(self, t, s):
        names = [n for n, v in s.items() if v.type == t and v.whole]
        if names:
            return (self.r.choice(names[-4:]),) * 2

    def expr(self, t, s, d=0):
        if d > 2 or self.chance(.45):
            if (d > 2 or self.chance(.8)) and (found := self.place(t, s)):
                return found
            if d > 1:
                return self.literal(t)
        k = self.r.randrange(16)
        if k == 0:
            c, a, b = self.expr('Bool', s, d + 1), self.expr(t, s, d + 1), self.expr(t, s, d + 1)
            return f'(if {c[0]} {{ {a[0]} }} else {{ {b[0]} }})', f'({a[1]} if {c[1]} else {b[1]})'
        if k == 1 and (o := self.optional(s, d)):
            # A lambda of Python cannot assign variables outside of it.
            held, text, model = o
            x = self.new('r')
            inside = s.inner(blocks=False)
            inside[x] = Var(held, True, False)
            a, b = self.expr(t, inside, d + 1), self.expr(t, s.inner(blocks=False), d + 1)
            return (f'(case {text} {{ .Some({x}) => {a[0]}, .None => {b[0]} }})',
                    f'(lambda _o: (lambda {x}: {a[1]})(_o.v) if _o else {b[1]})({model})')
        if k < 5 and (c := self.call(t, s, d)):
            return c
        if k == 5 and s.blocks and (names := [n for n, v in s.items() if v.type == t and v.whole and v.assigned]):
            # What was read before in the same expression keeps its value.
            x = self.r.choice(names)
            a = self.expr(t, s.inner(blocks=False), d + 1)
            return f'({{\n{x} = {a[0]}\n{x}\n}})', f'({x} := {a[1]})'
        return self.operation(t, s, d)

    def optional(self, s, d):
        """An option of a record: the record type and the two texts."""
        t = self.r.choice(self.records)
        if found := self.place(f'Option<{t}>', s):
            return t, *found
        for name, v in s.items():
            if v.type == f'Dict<Int, {t}>':
                n = self.r.randrange(4)
                return t, f'{name}.get({n})', f'entry({name}, {n})'
        if found := self.place(f'Vector<{t}>', s):
            n = self.r.randrange(3)
            return t, f'{found[0]}.get({n})', f'get({found[1]}, {n})'

    def call(self, t, s, d):
        ways = [f for f in self.functions if f[2] == t]
        ways += [(n, *v.type) for n, v in s.items() if isinstance(v.type, tuple) and v.type[1] == t] * 2
        cells = [n for n, v in s.items() if v.type == f'Cell<{t}>']
        if cells and self.chance(.5):
            name = self.r.choice(cells)
            return f'{name}.get()', f'{name}.v'
        if t in self.records and (not ways or self.chance(.3)):
            r, n = self.expr(t, s, d + 1), self.expr('Int', s, d + 2)
            f = f'next{t[1:]}'
            return self.r.choice([f'{f}({r[0]}, {n[0]})', f'{r[0]}.{f}({n[0]})' if r[0][0] == 'r' else f'{f}({r[0]}, {n[0]})']), \
                f'{f}({r[1]}, {n[1]})'
        if ways:
            name, params, _ = self.r.choice(ways)
            return self.applied(name, [self.expr(p, s, d + 1) for p in params])

    def applied(self, name, args):
        return tuple(f'{name}({", ".join(a[k] for a in args)})' for k in (0, 1))

    def itself(self, s):
        """A recursive call: with new records, or with some handed on as they are."""
        name, params, result = s.itself
        args = [('n - 1', 'n - 1')]
        for p in params[1:]:
            handed_on = [n for n in s.fields_only if s[n].type == p]
            if handed_on and self.chance(.35):
                args.append((self.r.choice(handed_on),) * 2)
            elif handed_on:
                nested = {f: self.record(t, s, 2) for f, t in self.types.fields[p].items() if t in self.records and self.chance(.6)}
                args.append(self.record(p, s, 1, nested))
            elif p in self.records and self.chance(.6):
                args.append(self.record(p, s, 1))
            else:
                args.append(self.variable(p, s) or self.expr(p, s, 1))
        return self.applied(s.partner if s.partner and self.chance(.5) else name, args)

    def made(self, t, s):
        """A record of the type that no one else has: a new one, or that of a function which made it."""
        makers = [m for m in self.makers if m[2] == t]
        if s.itself and s.makes and self.chance(.4):
            return self.itself(s)
        if makers and self.chance(.5):
            return self.asked(self.r.choice(makers), s)
        return self.record(t, s)

    def asked(self, function, s):
        """A call with a small depth."""
        name, params, _ = function
        return self.applied(name, [(str(n := self.r.randrange(4)),) * 2 if p == 'Int' and not k else self.expr(p, s, 1)
                                   for k, p in enumerate(params)])

    def literal(self, t):
        r, n = self.r, self.r.randrange(5)
        if t in self.records:
            return (f'make{t[1:]}({n})',) * 2
        if t.startswith('Option'):
            a = self.literal(t[7:-1])
            return f'Option.Some({a[0]})', f'Some({a[1]})'
        if t.startswith('Vector'):
            a = self.literal(t[7:-1])
            return f'[{a[0]}]', f'Vec([{a[1]}])'
        if t == 'Float':
            return ('nan()', 'nan') if r.random() < .4 else (f'{n}.5',) * 2
        return {'Int': (str(n), str(n)), 'Bool': (('true', 'True'), ('false', 'False'))[n % 2],
                'String': (f'"t{n}"', f"'t{n}'")}[t]

    def record(self, t, s, d=0, given={}):
        """A record literal. Many fields are plain variables, which may change later."""
        fields = list(self.types.fields[t].items())
        if self.chance(.2):
            self.r.shuffle(fields)
        for f, ft in fields:
            if ft == 'Float' and self.chance(.35):
                given = {f: ('nan()', 'nan'), **given}
        parts = [(f, given.get(f) or self.chance(.4) and self.variable(ft, s) or self.expr(ft, s, d + 1)) for f, ft in fields]
        return (f'{t}.{{ ' + ', '.join(f'{f}: {a[0]}' for f, a in parts) + ' }',
                f'{t}(' + ', '.join(f'{f}={a[1]}' for f, a in parts) + ')')

    def operation(self, t, s, d):
        r = self.r
        if t in self.records:
            return self.record(t, s, d)
        if t.startswith('Option'):
            a = self.expr(t[7:-1], s, d + 1)
            return f'Option.Some({a[0]})', f'Some({a[1]})'
        if t.startswith('Vector'):
            v, a = self.expr(t, s, d + 1), self.expr(t[7:-1], s, d + 1)
            if v[0][0] in 'rv' and self.chance(.6):
                return f'{v[0]}.append({a[0]})', f'push({v[1]}, {a[1]})'
            n = r.randrange(1, 4)
            x = self.new('i')
            inside = s.inner(blocks=False)
            inside[x] = Var('Int', True, False)
            b = self.expr(t[7:-1], inside, d + 1)
            return (f'[{a[0]}]', f'Vec([{a[1]}])') if self.chance(.5) else \
                (f'(collect {x} in 0..{n} {{ {b[0]} }})', f'Vec([{b[1]} for {x} in range({n})])')
        if t == 'Bool':
            return self.compared(s, d)
        a, b = self.expr(t, s, d + 1), self.expr(t, s, d + 1)
        if t == 'String':
            u = self.expr(r.choice(['Int', 'Float', 'Bool']), s, d + 1)
            return f'"${{{a[0]}}}-${{{u[0]}}}"', f"(S({a[1]}) + '-' + S({u[1]}))"
        if t == 'Float' and self.chance(.2):
            n = self.expr('Int', s, d + 1)
            return f'({n[0]} % 8).to_float()', f'float(rem({n[1]}, 8))'
        if t == 'Int' and self.chance(.04):
            return f'({a[0]} / {b[0]})', f'quot({a[1]}, {b[1]})'
        op = r.choice('+-*' if t == 'Int' else '+-')
        if t == 'Int' and self.chance(.2):
            return f'({a[0]} % 5)', f'rem({a[1]}, 5)'
        return f'({a[0]} {op} {b[0]})', f'exact("{op}", {a[1]}, {b[1]})' if t == 'Int' else f'bounded({a[1]} {op} {b[1]})'

    def compared(self, s, d):
        k = self.r.randrange(8)
        if k < 2:
            a, b = self.expr('Int', s, d + 1), self.expr('Int', s, d + 1)
            op = self.r.choice(['<', '>='])
            return f'({a[0]} {op} {b[0]})', f'({a[1]} {op} {b[1]})'
        if k == 2:
            a, b = self.expr('Bool', s, d + 1), self.expr('Bool', s, d + 1)
            op = self.r.choice(['and', 'or'])
            return f'({a[0]} {op} {b[0]})', f'({a[1]} {op} {b[1]})'
        t = self.any_type() if k > 3 else self.r.choice(self.records)
        # Values from variables, so that both sides are often the same object.
        a, b = ((self.chance(.7) and self.place(t, s)) or self.expr(t, s, d + 1) for _ in range(2))
        if self.chance(.3):
            return f'({a[0]} != {b[0]})', f'(not eq({a[1]}, {b[1]}))'
        return f'({a[0]} == {b[0]})', f'eq({a[1]}, {b[1]})'

    # Statements

    def value(self, t, s, ind, put, d=0, makes=False):
        """A block that ends in a value, which may come from branches. `put` makes the statement of
        Python that takes the value."""
        k = self.r.randrange(10) if d < 2 else 9
        inside = s.inner()

        def branch(scope):
            T, P = self.statements(scope, ind + ' ', self.r.randrange(2))
            a, b = self.value(t, scope, ind + ' ', put, d + 1, makes)
            return T + a, P + b
        if k < 3:
            c = self.expr('Bool', s, 1)
            (a, p), (b, q) = branch(inside), branch(s.inner())
            return [f'if {c[0]} {{', *a, '} else {', *b, '}'], [f'{ind}if {c[1]}:', *p, f'{ind}else:', *q]
        if k == 3:
            c = self.expr('Int', s, 1)
            arms = [branch(s.inner()) for _ in range(3)]
            x = self.new('i')
            T, P = [f'case {c[0]} % 3 {{'], [f'{ind}{x} = rem({c[1]}, 3)']
            for n, (a, p) in enumerate(arms):
                T += [f'{n if n < 2 else "_"} => {{', *a, '},']
                P += [f'{ind}{["if", "elif"][n > 0]} {x} == {n}:' if n < 2 else f'{ind}else:', *p]
            return T + ['}'], P
        if k == 4 and (o := self.optional(s, 1)):
            held, text, model = o
            x, y = self.new('r'), self.new('o')
            inside[x] = Var(held, self.chance(.6), False)
            (a, p), (b, q) = branch(inside), branch(s.inner())
            return ([f'case {text} {{', f'.Some({x}) => {{', *a, '},', '.None => {', *b, '},', '}'],
                    [f'{ind}{y} = {model}', f'{ind}if {y}:', f'{ind} {x} = {y}.v', *p, f'{ind}else:', *q])
        if makes:
            a = self.made(t, s)
            if self.chance(.35):
                # It has a name first, and is looked at or changed.
                r, inside = self.new('r'), s.inner()
                inside[r] = Var(t, self.chance(.3))
                T, P = self.statements(inside, ind, self.r.randrange(3))
                return [f'{r}: {t} = {a[0]}', *T, r], [f'{ind}{r} = {a[1]}', *P, ind + put(r)]
        elif s.itself and t == s.itself[2] and self.chance(.5):
            a = self.itself(s)
        else:
            a = self.variable(t, s) if self.chance(.4) else None
            a = a or (self.record(t, s) if t in self.records and self.chance(.5) else self.expr(t, s))
        return [a[0]], [ind + put(a[1])]

    def declare(self, name, t, value, s, whole=None):
        s[name] = Var(t, self.chance(.55) if whole is None else whole)
        plain = value[0].startswith(f'{t}.{{') and self.chance(.5)
        return f'{name} := {value[0]}' if plain else f'{name}: {t} = {value[0]}'

    def statements(self, s, ind, n):
        T, P = [], []
        for _ in range(n):
            a, b = self.statement(s, ind)
            T, P = T + a, P + b
        return T, P

    def deferring(self, s, ind, rest):
        """A `defer`, which sees the variables as they are now, and the rest of the block."""
        a, b = self.shown(s, .4)
        d, seen = self.new('g'), self.snapshot(s)
        T, P = rest(ind + ' ')
        return ([f'defer println("d {a}")', *T],
                [f'{ind}def {d}({seen}): out("d", {b})', f'{ind}try:', *P, f'{ind}finally: {d}()'])

    def snapshot(self, s):
        return ', '.join(f'{x}={x}' for x in s)

    def shown(self, s, whole=.4, some=None):
        """Text to print: fields of some variables, or whole values."""
        names = some or self.r.sample(list(s), min(len(s), self.r.randrange(1, 4)))
        parts = []
        for name in names:
            v = s[name]
            if v.type in self.records:
                if v.whole and self.chance(whole):
                    parts.append((name, name))
                else:
                    parts += [(f'{name}.{f}',) * 2 for f in self.types.fields[v.type] if self.chance(.7)]
            elif not isinstance(v.type, tuple) and not v.type.startswith(('Cell', 'Dict')):
                parts.append((name, name))
        parts = parts or [('0', '0')]
        return ' '.join(f'${{{a}}}' for a, _ in parts), ', '.join(f'S({b})' for _, b in parts)

    def assignable(self, s, kind):
        return [n for n, v in s.items() if v.assigned and kind(v.type)]

    def record_variable(self, s):
        names = self.assignable(s, lambda t: t in self.records)
        return self.r.choice(names + names[-2:]) if names else None

    def statement(self, s, ind):
        forms = dict(let=5, scalar=2, update=5, deep=2, swap=3, assign=3, branch=4, loop=4 if s.depth < 3 else 0,
                     show=2, stale=3, alias=2, twice=1, itself=3, same=2, keep=3, closure=2, leave=2, result=5 if self.makers else 0, recursion=2 if s.itself else 0)
        for _ in range(20):
            form = self.r.choices(list(forms), list(forms.values()))[0]
            if done := getattr(self, f'do_{form}')(s, ind):
                return done
        return self.do_let(s, ind)

    def do_let(self, s, ind):
        t = self.r.choice(self.records)
        r = self.new('r')
        if self.chance(.35):
            T, P = self.value(t, s, ind, lambda x: f'{r} = {x}')
            s[r] = Var(t, self.chance(.55))
            if len(T) == 1:
                return [f'{r}: {t} = {T[0]}'], P
            return [f'{r}: {t} = {T[0]}', *T[1:]], P
        a = self.record(t, s)
        return [self.declare(r, t, a, s)], [f'{ind}{r} = {a[1]}']

    def do_scalar(self, s, ind):
        t = self.r.choice(NUMBERS + ['Int', 'Float'])
        x = self.new(t[0].lower())
        a = self.expr(t, s)
        return [self.declare(x, t, a, s, True)], [f'{ind}{x} = {a[1]}']

    def do_update(self, s, ind):
        if r := self.record_variable(s):
            f, t = self.r.choice(list(self.types.fields[s[r].type].items()))
            a = self.expr(t, s, 1)
            return [f'{r}.{f} = {a[0]}'], [f'{ind}{r} = upd({r}, "{f}", {a[1]})']

    def do_deep(self, s, ind):
        """`r.a.b = v`, and `v[0].a = x`."""
        found = []
        for r in self.assignable(s, lambda t: t in self.records):
            for f, t in self.types.fields[s[r].type].items():
                if t in self.records:
                    found.append((r, f, t))
        vectors = self.assignable(s, lambda t: t in [f'Vector<{x}>' for x in self.records])
        if vectors and (not found or self.chance(.4)):
            v = self.r.choice(vectors)
            t = s[v].type[7:-1]
            f, inner = self.r.choice(list(self.types.fields[t].items()))
            a = self.expr(inner, s.inner(blocks=False), 1)
            return ([f'if {v}.len() > 0 {{ {v}[0].{f} = {a[0]} }}'],
                    [f'{ind}if len({v}) > 0: {v} = put({v}, 0, upd({v}[0], "{f}", {a[1]}))'])
        if found:
            r, f, t = self.r.choice(found)
            g, inner = self.r.choice(list(self.types.fields[t].items()))
            a = self.expr(inner, s.inner(blocks=False), 1)
            return [f'{r}.{f}.{g} = {a[0]}'], [f'{ind}{r} = upd({r}, "{f}", upd({r}.{f}, "{g}", {a[1]}))']

    def do_swap(self, s, ind):
        """`p = P.{ x: p.y, y: p.x }`: every field from the record that is replaced."""
        if r := self.record_variable(s):
            t = s[r].type
            given = {}
            for f, ft in self.types.fields[t].items():
                same = [g for g, gt in self.types.fields[t].items() if gt == ft and g != f]
                if same and self.chance(.8):
                    given[f] = (f'{r}.{self.r.choice(same)}',) * 2
            a = self.record(t, s, 1, given)
            return [f'{r} = {a[0]}'], [f'{ind}{r} = {a[1]}']

    def do_assign(self, s, ind):
        if names := self.assignable(s, lambda t: not isinstance(t, tuple) and not t.startswith(('Cell', 'Dict'))):
            x = self.r.choice(names)
            T, P = self.value(s[x].type, s, ind, lambda v: f'{x} = {v}')
            return [f'{x} = {T[0]}', *T[1:]], P

    def block(self, s, ind, last=None):
        """The body of a branch or a loop. `last` adds statements at the end."""
        def rest(ind):
            T, P = self.statements(s, ind, self.r.randrange(1, 4))
            a, b = last(ind) if last else ([], [])
            return T + a, P + b
        return self.deferring(s, ind + ' ', rest) if s and self.chance(.08) else rest(ind + ' ')

    def do_branch(self, s, ind):
        if self.chance(.3) and (o := self.optional(s, 1)):
            held, text, model = o
            x, y, inside = self.new('r'), self.new('o'), s.inner()
            inside[x] = Var(held, self.chance(.5), False)
            (a, p), (b, q) = self.block(inside, ind), self.block(s.inner(), ind)
            return ([f'case {text} {{', f'.Some({x}) => {{', *a, '},', '.None => {', *b, '},', '}'],
                    [f'{ind}{y} = {model}', f'{ind}if {y}:', f'{ind} {x} = {y}.v', *p, f'{ind}else:', *q])
        # Often both branches give one record another value, or only one does.
        c, r = self.expr('Bool', s, 1), self.record_variable(s)
        T, P = [f'if {c[0]} {{'], [f'{ind}if {c[1]}:']
        for n in range(2):
            inside = s.inner()

            def last(ind):
                v = self.record(s[r].type, inside, 1) if self.chance(.6) else self.expr(s[r].type, inside, 1)
                return [f'{r} = {v[0]}'], [f'{ind}{r} = {v[1]}']
            a, p = self.block(inside, ind, last if r and self.chance(.7) else None)
            T, P = T + a, P + p
            if n or self.chance(.4):
                return T + ['}'], P
            T, P = T + ['} else {'], P + [f'{ind}else:']

    def do_loop(self, s, ind):
        k, n = self.r.randrange(4), self.r.randrange(1, 5)
        inside = s.inner(loop=True)
        x = self.new('i')
        before_t, before_p = [], []
        if k == 3 and (found := [p for t in self.records if (p := self.place(f'Vector<{t}>', s))]):
            text = self.r.choice(found)[0]
            t = next(t for t in self.records if text in self.places(f'Vector<{t}>', s))
            r = self.new('r')
            inside[r] = Var(t, self.chance(.4))
            if self.chance(.5):
                inside[x] = Var('Int', True, False)
                T, P = [f'for {r}, {x} in {text} {{'], [f'{ind}for {x}, {r} in enumerate({text}):']
            else:
                T, P = [f'for {r} in {text} {{'], [f'{ind}for {r} in {text}:']
        elif k == 2:
            s[x] = inside[x] = Var('Int', True, False)
            before_t, before_p = [f'{x} := 0'], [f'{ind}{x} = 0']
            c = self.expr('Bool', s, 2) if self.chance(.4) else ('true', 'True')
            T = [f'for {x} < {n} and {c[0]} {{', f'{x} = {x} + 1']
            P = [f'{ind}while {x} < {n} and {c[1]}:', f'{ind} {x} = {x} + 1']
        else:
            inside[x] = Var('Int', True, False)
            T, P = [f'for {x} in 0..{n} {{'], [f'{ind}for {x} in range({n}):']
        P.append(f'{ind} tick()')
        carried = self.record_variable(s)

        def last(ind):
            a, b = [], []
            if carried and self.chance(.6):
                a, b = self.r.choice([self.do_swap, self.do_update])(inside, ind)
            t, p = self.shown(inside, .15)
            return a + [f'println("l {t}")'], b + [f'{ind}out("l", {p})']
        a, b = self.block(inside, ind, last)
        return before_t + T + a + ['}'], before_p + P + b

    def do_show(self, s, ind):
        a, b = self.shown(s)
        return [f'println("{self.names} {a}")'], [f'{ind}out("{self.names}", {b})']

    def do_stale(self, s, ind):
        """A field from a variable, and then another value for the variable."""
        t = self.r.choice(self.records)
        f, ft = self.r.choice(list(self.types.fields[t].items()))
        names = self.assignable(s, lambda have: have == ft)
        names = [n for n in names if s[n].whole]
        T, P = [], []
        if names:
            x = self.r.choice(names)
        else:
            x = self.new('r' if ft in self.records else 'v' if '<' in ft else ft[0].lower())
            a = self.expr(ft, s, 1)
            T, P = [self.declare(x, ft, a, s, True)], [f'{ind}{x} = {a[1]}']
        r = self.new('r')
        a = self.record(t, s, 1, {f: (x, x)})
        T, P = T + [self.declare(r, t, a, s)], P + [f'{ind}{r} = {a[1]}']
        b = self.expr(ft, s.inner(blocks=False), 1)
        shown = r if s[r].whole and self.chance(.6) else f'{r}.{f}'
        return (T + [f'{x} = {b[0]}', f'println("s ${{{shown}}} ${{{x}}}")'],
                P + [f'{ind}{x} = {b[1]}', f'{ind}out("s", S({shown}), S({x}))'])

    def do_alias(self, s, ind):
        """A second name, and an update under one of the names."""
        if r := self.record_variable(s):
            q = self.new('r')
            s[q] = Var(s[r].type, s[r].whole)
            f, t = self.r.choice(list(self.types.fields[s[r].type].items()))
            a, x = self.expr(t, s.inner(blocks=False), 1), self.r.choice([q, r])
            return ([f'{q} := {r}', f'{x}.{f} = {a[0]}', f'println("a ${{{q}.{f}}} ${{{r}.{f}}}")'],
                    [f'{ind}{q} = {r}', f'{ind}{x} = upd({x}, "{f}", {a[1]})', f'{ind}out("a", S({q}.{f}), S({r}.{f}))'])

    def do_twice(self, s, ind):
        """One record in two fields of another."""
        for t in self.r.sample(self.records, len(self.records)):
            for held in self.records:
                fields = [f for f, ft in self.types.fields[t].items() if ft == held]
                if len(fields) > 1:
                    x, r = self.new('r'), self.new('r')
                    a = self.record(held, s, 1)
                    s[x] = Var(held)
                    b = self.record(t, s, 1, {f: (x, x) for f in fields})
                    f, g = fields[:2]
                    s[r] = Var(t, self.chance(.5))
                    return ([f'{x} := {a[0]}', f'{r} := {b[0]}', f'println("t ${{{r}.{f} == {r}.{g}}} ${{{x} == {r}.{g}}}")'],
                            [f'{ind}{x} = {a[1]}', f'{ind}{r} = {b[1]}',
                             f'{ind}out("t", S(eq({r}.{f}, {r}.{g})), S(eq({x}, {r}.{g})))'])

    def do_itself(self, s, ind):
        """A record and what became of it after it went through a vector, an option, a function
        or a branch: still the same one."""
        t = self.r.choice(self.records)
        if found := self.variable(t, s):
            x, q = found[0], self.new('r')
            T, P = [], []
            for f, ft in self.types.fields[t].items():
                if ft == 'Float' and s[x].assigned and self.chance(.6):
                    T, P = [f'{x}.{f} = nan()'], [f'{ind}{x} = upd({x}, "{f}", nan)']
            n = self.r.randrange(4)
            c = self.expr('Bool', s.inner(blocks=False), 1)
            text, model = self.r.choice([
                (f'[{x}][0]', x), (f'same({x})', x), (f'Cell.new({x}).get()', x), (f'next{t[1:]}({x}, {n})',) * 2,
                (f'(if {c[0]} {{ {x} }} else {{ make{t[1:]}({n}) }})', f'({x} if {c[1]} else make{t[1:]}({n}))')])
            functions = [f for f in self.functions if f[2] == t and t in f[1]]
            if functions and self.chance(.5):
                name, params, _ = self.r.choice(functions)
                text, model = self.applied(name, [(x, x) if p == t else self.literal(p) for p in params])
            s[q] = Var(t)
            return (T + [f'{q} := {text}', f'println("i ${{{q} == {x}}} ${{{x} != {q}}} ${{same({x}) == {x}}}")'],
                    P + [f'{ind}{q} = {model}', f'{ind}out("i", S(eq({q}, {x})), S(not eq({x}, {q})), S(eq({x}, {x})))'])

    def references(self, t, s):
        """Where the program has records of the type: in variables, fields, cells, vectors, dicts."""
        found = [(p, p) for p in self.places(t, s)]
        found += [(f'{n}.get()', f'{n}.v') for n, v in s.items() if v.type == f'Cell<{t}>']
        found = [(f'Option.Some({a})', f'Some({b})') for a, b in found]
        found += [(f'{p}.get({n})', f'get({p}, {n})') for p in self.places(f'Vector<{t}>', s) for n in (0, 1)]
        return found + [(f'{x}.get({n})', f'entry({x}, {n})') for x, v in s.items() if v.type == f'Dict<Int, {t}>'
                        for n in (0, 1, 2)]

    def same_ones(self, s, most):
        """Compares records, preferably of types whose values can differ from themselves."""
        T, P = [], []
        for t in self.r.sample(self.records, len(self.records)):
            found = self.references(t, s)
            if len(found) > 1 and ('Float' in self.types.fields[t].values() or self.chance(.4)):
                self.r.shuffle(found)
                for a, b in list(zip(found, found[1:]))[:most]:
                    T.append(f'${{{a[0]} == {b[0]}}}')
                    P.append(f'S(eq({a[1]}, {b[1]}))')
        if T:
            return [f'println("= {" ".join(T)}")'], [f'out("=", {", ".join(P)})']

    def do_same(self, s, ind):
        if found := self.same_ones(s, 3):
            return found[0], [ind + found[1][0]]

    def do_keep(self, s, ind):
        """Puts a record into a vector, a dict or a cell, often on one path only."""
        t = self.r.choice(self.records)
        value = self.variable(t, s) or self.record(t, s, 1)
        k = self.r.randrange(3)
        kind, prefix = [(f'Vector<{t}>', 'v'), (f'Dict<Int, {t}>', 'd'), (f'Cell<{t}>', 'k')][k]
        names = self.assignable(s, lambda have: have == kind)
        if not names:
            x = self.new(prefix)
            s[x] = Var(kind)
            return ([f'{x}: {kind} = ' + ['[]', 'Dict.new()', f'Cell.new({value[0]})'][k]],
                    [f'{ind}{x} = ' + ['Vec()', '{}', f'Cell({value[1]})'][k]])
        x = self.r.choice(names)
        n = self.r.randrange(4)
        text = [f'{x} = {x}.append({value[0]})', f'{x}[{n}] = {value[0]}', f'{x}.set({value[0]})'][k]
        model = [f'{x} = push({x}, {value[1]})', f'{x} = enter({x}, {n}, {value[1]})', f'{x}.set({value[1]})'][k]
        if self.chance(.6):
            c = self.expr('Bool', s.inner(blocks=False), 1)
            return [f'if {c[0]} {{ {text} }}'], [f'{ind}if {c[1]}: {model}']
        return [text], [ind + model]

    def do_closure(self, s, ind):
        t = self.r.choice(self.records + ['Int', 'Float'])
        c, p = self.new('c'), self.new('i')
        inside = s.closure(t)
        inside[p] = Var('Int')
        T, P = self.body(inside, t, ind + ' ', self.r.randrange(2))
        head = f'{ind}def {c}({p}{", " if s else ""}{self.snapshot(s)}):'
        s[c] = Var((('Int',), t), True, False)
        return [f'{c} := fn({p}: Int) {t} {{', *T, '}'], [head, f'{ind} tick()', *P]

    def do_leave(self, s, ind):
        ways = ['break', 'continue'] * s.loop + ['return'] * bool(s.returns)
        if ways:
            way, c = self.r.choice(ways), self.expr('Bool', s, 1)
            if way != 'return':
                return [f'if {c[0]} {{ {way} }}'], [f'{ind}if {c[1]}: {way}']
            inside = s.inner(blocks=False)
            a = self.made(s.returns, inside) if s.makes else self.variable(s.returns, s) if self.chance(.5) else None
            a = a or self.expr(s.returns, inside, 1)
            return [f'if {c[0]} {{ return {a[0]} }}'], [f'{ind}if {c[1]}: return {a[1]}']

    def do_result(self, s, ind):
        """A new record from a function, of which often only the fields are used, or nothing."""
        maker = self.r.choice(self.makers)
        t, a = maker[2], self.asked(maker, s.inner(blocks=False))
        names = [r for r in self.assignable(s, lambda have: have == t)]
        if names and self.chance(.4):
            r = self.r.choice(names)
            return [f'{r} = {a[0]}'], [f'{ind}{r} = {a[1]}']
        if self.chance(.1):
            return [f'_ := {a[0]}'], [ind + a[1]]
        r = self.new('r')
        T, P = [self.declare(r, t, a, s, self.chance(.35))], [f'{ind}{r} = {a[1]}']
        b, c = self.shown(s, .3, [r])
        return T + [f'println("r {b}")'], P + [f'{ind}out("r", {c})']

    def do_recursion(self, s, ind):
        t = s.itself[2]
        x = self.new('r' if t in self.records else 'v' if '<' in t else t[0].lower())
        a = self.itself(s)
        return [self.declare(x, t, a, s)], [f'{ind}{x} = {a[1]}']

    # Functions

    def body(self, s, t, ind, n):
        """Statements and a last value. A `defer` runs after that value is known."""
        def rest(ind):
            T, P = self.statements(s, ind, n)
            a, b = self.value(t, s, ind, 'return {}'.format, makes=s.makes)
            return T + a, P + b
        return self.deferring(s, ind, rest) if s and self.chance(.15) else rest(ind)

    def function(self):
        name, result = self.new('f'), self.any_type()
        params = {self.new('r'): self.r.choice(self.records)}
        for _ in range(self.r.randrange(3)):
            t = self.any_type()
            params[self.new('r' if t in self.records else 'v' if '<' in t else t[0].lower())] = t
        s = Scope()
        types = list(params.values())
        makes = self.chance(.6)
        if makes:
            # A type of more values than travel as results is here now and then.
            result = min(self.r.sample(self.records, 2), key=lambda t: len(self.types.fields[t]))
        recursive = self.chance(.6)
        fields_only = recursive and self.chance(.6)
        if recursive:
            params = {'n': 'Int', **params}
            types = ['Int'] + types
            result = result if makes else self.r.choice([result, types[1]])
        for p, t in params.items():
            s[p] = Var(t, not fields_only and self.chance(.6) or t not in self.records, p != 'n')
        s.fields_only = [p for p, t in params.items() if fields_only and t in self.records]
        s.returns, s.makes = result, makes
        T = [f'fn {name}({", ".join(f"{p}: {t}" for p, t in params.items())}) {result} {{']
        P = [f'def {name}({", ".join(params)}):', ' tick(5)']
        if recursive:
            last, t, p = s, [], []
            if fields_only and self.chance(.25):
                # The end of the recursion uses the records whole, so they have to be made.
                last = s.inner()
                for x in s.fields_only:
                    last[x] = Var(s[x].type, True, s[x].assigned)
                t, p = self.statements(last, '  ', self.r.randrange(3))
                if found := self.same_ones(last, 6):
                    t, p = t + found[0], p + [f'  {found[1][0]}']
            a = self.record(result, last, 1) if makes else self.variable(result, last) or self.expr(result, last, 1)
            T += ['if n <= 0 {', *t, f'return {a[0]}', '}']
            P += [' if n <= 0:', *p, f'  return {a[1]}']
            s.itself = name, types, result
            if makes and self.chance(.4):
                s.partner = self.new('f')
            given = s.inner()
        t, p = self.body(s, result, ' ', self.r.choice([0, 1, 2, 3, 5]))
        T, P = T + t + ['}'], P + p
        self.functions.append((name, types, result))
        if makes:
            self.makers.append((name, types, result))
        if s.partner:
            a, b = (self.record(result, given, 1) for _ in range(2))
            c = self.expr('Bool', given.inner(blocks=False), 1)
            back = self.applied(name, [('n - 1',) * 2] + [(x, x) for x in list(params)[1:]])
            T += [T[0].replace(name, s.partner, 1), f'if n <= 0 {{ return {a[0]} }}', f'if {c[0]} {{ return {b[0]} }}',
                  self.r.choice(['', 'return ']) + back[0], '}']
            P += [P[0].replace(name, s.partner, 1), ' tick(5)', f' if n <= 0: return {a[1]}', f' if {c[1]}: return {b[1]}',
                  f' return {back[1]}']
            self.functions.append((s.partner, types, result))
            self.makers.append((s.partner, types, result))
        return T, P

    def program(self):
        """The texts of the files, and the model."""
        T = [f'use t{t[1:]}.{{{t}, make{t[1:]}, next{t[1:]}}}' for t in self.records]
        T += ['fn nan() Float { 0.0 / 0.0 }', 'fn same<T>(x: T) T { x }']
        P = ['def same(x): return x']
        for _ in range(self.r.randrange(1, 5)):
            t, p = self.function()
            T, P = T + t, P + p
        # Calls with a small depth: other calls only pass what they happen to have.
        s = Scope()
        for name, types, result in self.functions:
            for _ in range(3):
                args = [(str(n := self.r.randrange(4)),) * 2 if t == 'Int'
                        else self.record(t, Scope(), 1) if t in self.records and self.chance(.5) else self.literal(t) for t in types]
                a = self.applied(name, args)
                T.append(f'println("{name} ${{{a[0]}}}")')
                P.append(f'out("{name}", S({a[1]}))')
        in_function = self.chance(.5)
        ind = ' ' if in_function else ''
        body_t, body_p = [], []
        for _ in range(self.r.randrange(4, 12)):
            t, p = self.statement(s, ind)
            body_t, body_p = body_t + t, body_p + p
        a, b = self.shown(s, .5, list(s))
        body_t.append(f'println("end {a}")')
        body_p.append(f'{ind}out("end", {b})')
        if found := self.same_ones(s, 12):
            body_t, body_p = body_t + found[0], body_p + [ind + found[1][0]]
        if in_function:
            T, P = T + ['fn run() Void {', *body_t, '}', 'run()'], P + ['def run():', *body_p, 'run()']
        else:
            T, P = T + body_t, P + body_p
        files = {f't{t[1:]}': self.types.module(t) for t in self.records}
        return {'main': '\n'.join(T) + '\n', **files}, '\n'.join(P) + '\n'


def run_model(code, model, **mistakes):
    """What the model prints. `mistakes` are more functions that it may use, called with the Model."""
    m = Model(code.types.fields, code.types.own_eq)
    for name, f in mistakes.items():
        m.env[name] = functools.partial(f, m)
    try:
        exec(model, m.env)
    except Stop:
        pass
    return Ran(''.join(f'{line}\n' for line in m.printed), m.error)


def program(seed):
    """The generator, the files, the model and what it prints."""
    for attempt in range(1000):
        code = Code(random.Random(f'records {seed} {attempt}'))
        try:
            files, model = code.program()
            if len(files['main']) < 20000:
                return code, files, model, run_model(code, model)
        except (TooLong, RecursionError):
            pass
    raise Exception('every program takes too long')


def generate(seed):
    _, files, _, printed = program(seed)
    return [Program(files, printed)]
