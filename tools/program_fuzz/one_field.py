"""Records with one field, which the compiler replaces by the field, in types of every kind.

A program has some random types, most of them records with one field: around numbers, text, nothing, functions,
other such records, vectors, options and enums, and some that contain themselves. Each is in a module of its own, and
many have the same name and methods of the same names. Some say themselves how they are compared, ordered or
written. The statements update values under several names, send them through helpers, recursion, closures, cells and
tasks, and compare them. The model has values that cannot change, and knows no difference between a record with one
field and any other."""
import json
import random

from case import Program, Ran

NAN = float('nan')


class Type:
    # Whether the type has the property that all its parts have.
    def parts(self):
        return []

    def equal(self, a, b):
        return a == b

    # A value of it for places without a variable: (text, value).
    def literal(self, g, depth):
        raise NotImplementedError

    def name(self, module):
        raise NotImplementedError


class Plain(Type):
    def __init__(self, text, values, write):
        self.text, self.values, self.write = text, values, write

    def name(self, module):
        return self.text

    def literal(self, g, depth):
        v = g.r.choice(self.values)
        return self.write(v), v


INT = Plain('Int', range(-3, 9), lambda v: str(v))
STRING = Plain('String', ['', 'a', 'bc', 'a longer text'], lambda v: f'"{v}"')
FLOAT = Plain('Float', [0.5, 1.5, -2.5], str)
NOT_A_NUMBER = Plain('Float', [0.5, NAN], lambda v: '(0.0 / 0.0)' if v != v else str(v))
BOOL = Plain('Bool', [True, False], lambda v: str(v).lower())
BYTE = Plain('Byte', [0, 7, 255], str)
VOID = Plain('Void', [None], lambda v: '{}')


class Function(Type):
    def __init__(self, result):
        self.result = result

    def parts(self):
        return [self.result]

    def name(self, module):
        return f'fn() {self.result.name(module)}'

    def literal(self, g, depth):
        text, v = g.fixed(self.result, depth)
        return f'fn() {{ {text} }}', v


class Vector(Type):
    def __init__(self, of):
        self.of = of

    def parts(self):
        return [self.of]

    def name(self, module):
        return f'Vector<{self.of.name(module)}>'

    def literal(self, g, depth):
        n = g.r.choice([0, 1, 2, 3, 3, 40 if depth > 2 else 2]) if depth > 0 else 0
        items = [g.value(self.of, depth - 1) for _ in range(min(n, 3))]
        if n > 3:
            items = [items[g.r.randrange(3)] for _ in range(n)]
        return f'[{", ".join(t for t, _ in items)}]', tuple(v for _, v in items)

    def equal(self, a, b):
        return len(a) == len(b) and all(map(self.of.equal, a, b))


class Option(Type):
    def __init__(self, of):
        self.of = of

    def parts(self):
        return [self.of]

    def name(self, module):
        return f'Option<{self.of.name(module)}>'

    def literal(self, g, depth):
        if depth <= 0 or g.r.random() < .3:
            return '.None', ()
        text, v = g.value(self.of, depth - 1)
        return f'.Some({text})', (v,)

    def equal(self, a, b):
        return len(a) == len(b) and all(map(self.of.equal, a, b))


class Result(Type):
    def __init__(self, ok, err):
        self.of = ok, err

    def parts(self):
        return list(self.of)

    def name(self, module):
        return f'Result<{self.of[0].name(module)}, {self.of[1].name(module)}>'

    def literal(self, g, depth):
        k = g.r.randrange(2)
        text, v = g.value(self.of[k], depth - 1)
        return f'.{["Ok", "Err"][k]}({text})', (k, v)

    def equal(self, a, b):
        return a[0] == b[0] and self.of[a[0]].equal(a[1], b[1])


class Pair(Type):
    def __init__(self, a, b):
        self.of = a, b

    def parts(self):
        return list(self.of)

    def name(self, module):
        return f'({self.of[0].name(module)}, {self.of[1].name(module)})'

    def literal(self, g, depth):
        parts = [g.value(t, depth - 1) for t in self.of]
        return f'({parts[0][0]}, {parts[1][0]})', tuple(v for _, v in parts)

    def equal(self, a, b):
        return all(t.equal(x, y) for t, x, y in zip(self.of, a, b))


class Dict(Type):
    def __init__(self, of):
        self.of = of

    def parts(self):
        return [self.of]

    def name(self, module):
        return f'Dict<String, {self.of.name(module)}>'

    def literal(self, g, depth):
        keys = g.r.sample('xyz', g.r.randrange(4) if depth > 0 else 0)
        items = [(k, *g.value(self.of, depth - 1)) for k in keys]
        # Its type is known only from outside, so it is written as a variable first.
        text = g.named(self, 'dict_of([' + ', '.join(f'("{k}", {t})' for k, t, _ in items) + '])')
        return text, tuple((k, v) for k, _, v in items)

    def equal(self, a, b):
        a, b = dict(a), dict(b)
        return a.keys() == b.keys() and all(self.of.equal(a[k], b[k]) for k in a)


class Record(Type):
    """`own` are its functions: `eq` with what it does, `to_string` with a text in front, and `compare`."""
    def __init__(self, module, title, fields=()):
        self.module, self.title, self.fields, self.own = module, title, list(fields), {}

    def parts(self):
        return [t for _, t in self.fields]

    def name(self, module):
        return self.title if module == self.module else f'{self.module}.{self.title}'

    def literal(self, g, depth):
        parts = [(f, *g.value(t, depth - 1)) for f, t in self.fields]
        return f'{self.name(None)}.{{ ' + ', '.join(f'{f}: {t}' for f, t, _ in parts) + ' }', tuple(v for *_, v in parts)

    def equal(self, a, b):
        rule = self.own.get('eq')
        if rule == 'always':
            return True
        if rule == 'never':
            return False
        if rule == 'parity':
            return a[0] % 2 == b[0] % 2
        same = all(t.equal(x, y) for (_, t), x, y in zip(self.fields, a, b))
        return not same if rule == 'opposite' else same


class Generic(Record):
    """`Only<T>` with a type for T."""
    def __init__(self, module, title, field, argument, of):
        super().__init__(module, title, [(field, of)])
        self.argument = argument

    def name(self, module):
        return f'{super().name(module)}<{self.argument.name(module)}>'

    def literal(self, g, depth):
        text, v = g.value(self.fields[0][1], depth - 1)
        return f'.{{ {self.fields[0][0]}: {text} }}', (v,)


class Enum(Type):
    """The first variant leads nowhere, so a value can always end."""
    def __init__(self, module, title):
        self.module, self.title, self.variants = module, title, []

    def parts(self):
        return [t for _, types in self.variants for t in types]

    def name(self, module):
        return self.title if module == self.module else f'{self.module}.{self.title}'

    def literal(self, g, depth):
        k = g.r.randrange(len(self.variants)) if depth > 0 else 0
        parts = [g.value(t, depth - 1) for t in self.variants[k][1]]
        text = f'({", ".join(t for t, _ in parts)})' if parts else ''
        return f'{self.name(None)}.{self.variants[k][0]}{text}', (k, *(v for _, v in parts))

    def equal(self, a, b):
        return a[0] == b[0] and all(t.equal(x, y) for t, x, y in zip(self.variants[a[0]][1], a[1:], b[1:]))


def reachable(t):
    seen, pending = [], [t]
    while pending:
        t = pending.pop()
        if not any(t is s for s in seen):
            seen.append(t)
            pending += t.parts()
    return seen


def contains_itself(t):
    return any(t is s for part in t.parts() for s in reachable(part))


def differs(t):
    """Whether a value may be unequal to itself because of a rule of its own."""
    return t is NOT_A_NUMBER or isinstance(t, Record) and t.own.get('eq') in ('never', 'opposite')


def comparable(t):
    """Whether the outcome of `==` does not depend on which objects there are. That is always so if each value is
    equal to itself. Otherwise all types on the way have to be compared by what they hold."""
    if any(isinstance(s, Function) for s in reachable(t)):
        return False
    if not any(map(differs, reachable(t))):
        return True
    if isinstance(t, Record) and ('eq' in t.own or len(t.fields) == 1 and not contains_itself(t)):
        return t.own.get('eq') in ('always', 'never') or all(map(comparable, t.parts()))
    return isinstance(t, (Plain, Option, Result)) and all(map(comparable, t.parts()))


def written(t):
    """Whether `"${x}"` is allowed. The types in the module of a record have to allow it before."""
    return t in (INT, STRING, BOOL, BYTE) or isinstance(t, Record) and 'to_string' in t.own \
        or isinstance(t, (Vector, Option, Result, Pair)) and all(map(written, t.parts()))


def as_text(t, v):
    if t is BOOL:
        return str(v).lower()
    if isinstance(t, Record):
        return t.own['to_string'] + as_text(t.fields[0][1], v[0])
    if isinstance(t, Vector):
        return f'[{", ".join(as_part(t.of, x) for x in v)}]'
    if isinstance(t, Option):
        return f'Some({as_part(t.of, v[0])})' if v else 'None'
    if isinstance(t, Result):
        return f'{["Ok", "Err"][v[0]]}({as_part(t.of[v[0]], v[1])})'
    if isinstance(t, Pair):
        return f'({as_part(t.of[0], v[0])}, {as_part(t.of[1], v[1])})'
    return str(v)


def as_part(t, v):
    """Its text inside of another value: a string is there as in source code."""
    return json.dumps(v, ensure_ascii=False) if t is STRING else as_text(t, v)


def steps(t, v):
    """The parts of a value that can be read and changed in place: (text, type, value, how to change it)."""
    if isinstance(t, Record):
        for n, (f, of) in enumerate(t.fields):
            yield f'.{f}', of, v[n], lambda x, n=n: v[:n] + (x,) + v[n + 1:]
    elif isinstance(t, Vector):
        for n in {0, len(v) // 2, len(v) - 1} & set(range(len(v))):
            yield f'[{n}]', t.of, v[n], lambda x, n=n: v[:n] + (x,) + v[n + 1:]
    elif isinstance(t, Pair):
        for n, of in enumerate(t.of):
            yield f'._{n}', of, v[n], lambda x, n=n: v[:n] + (x,) + v[n + 1:]


def places(t, v, depth=5):
    """All parts of a value, itself included, as in `steps`."""
    yield '', t, v, lambda x: x
    if depth:
        for text, of, part, change in steps(t, v):
            for more, inner, value, change_part in places(of, part, depth - 1):
                yield text + more, inner, value, lambda x, a=change, b=change_part: a(b(x))


HEAD = '''fn dict_of<V>(entries: Vector<(String, V)>) Dict<String, V> {
d: Dict<String, V> = Dict.new()
for e in entries { d[e._0] = e._1 }
d
}
fn through<T>(x: T) T { x }
fn same<T: Eq>(x: T, y: T) Bool { x == y }
fn in_vectors<T: Eq>(x: T, y: T) Bool { [x] == [y] and [x].contains(y) }
fn held<T>(x: T) T {
c := Cell.new(x)
f := fn() { c.get() }
c.set(f())
f()
}
fn later<T>(x: T) T { Task.spawn(fn() { x }).await() }
'''


class Generator:
    def __init__(self, seed):
        self.r = random.Random(f'one_field {seed}')
        self.modules, self.types, self.shows, self.functions = {}, [], [], []
        self.lines, self.printed, self.vars, self.count = [], [], [], 0

    # Types

    def part(self, depth=2):
        """A type for a field."""
        r = self.r
        kinds = ['known'] * 6 * bool(self.types) + ['plain'] * 3
        if depth:
            kinds += ['vector', 'option', 'result', 'pair', 'dict', 'function']
        kind = r.choice(kinds)
        if kind == 'known':
            return r.choice(self.types)
        if kind == 'plain':
            return r.choice([INT, INT, INT, STRING, STRING, FLOAT, NOT_A_NUMBER, BOOL, BYTE, VOID])
        if kind in ('result', 'pair'):
            return {'result': Result, 'pair': Pair}[kind](self.part(depth - 1), self.part(depth - 1))
        return {'vector': Vector, 'option': Option, 'dict': Dict, 'function': Function}[kind](self.part(depth - 1))

    def declare(self):
        """A module with a type, or with two that contain each other."""
        r = self.r
        module = f'm{len(self.modules)}'
        title, field = r.choice(['Id', 'Id', 'Only']), r.choice(['at', 'at', 'of'])
        kind = r.choice(['one'] * 8 + ['generic', 'generic', 'two', 'enum', 'tree', 'chain', 'circle', 'expr'])
        texts, t = [], Record(module, title)
        if kind == 'one':
            t.fields = [(field, self.part())]
        elif kind == 'generic':
            argument = self.part(1)
            how = r.choice(['{}', '{}', 'Vector<{}>', 'Int'])
            of = argument if how == '{}' else INT if how == 'Int' else Vector(argument)
            t = Generic(module, title, field, argument, of)
            texts = [f'pub type {title}<T> = .{{ {field}: {how.format("T")} }}']
        elif kind == 'two':
            t.fields = [(field, self.part()), ('n', self.part())]
        elif kind == 'enum':
            t = Enum(module, title)
            t.variants = [('Empty', []), ('One', [self.part()]), ('Two', [self.part(), self.part()])]
        elif kind == 'tree':
            t.fields = [(field, Vector(t) if r.random() < .5 else Dict(t))]
        elif kind == 'chain':
            t.fields = [(field, Option(Pair(self.part(1), t)))]
        elif kind == 'circle':
            other = Record(module, 'Other', [('back', Vector(t))])
            t.fields = [(field, Option(other))]
            texts = [self.declaration(other)]
        else:
            kinds = Enum(module, 'Kind')
            kinds.variants = [('Leaf', [self.part(1)]), ('Not', [t]), ('All', [Vector(t)])]
            t.fields = [(field, kinds)]
            texts = [self.declaration(kinds)]
        if kind != 'generic':
            texts.append(self.declaration(t))
        if type(t) is Record:
            texts += self.own_functions(t)
        text = '\n'.join(texts) + '\n'
        uses = ''.join(f'use {m}\n' for m in self.modules if f'{m}.' in text)
        self.modules[module] = uses + text
        self.types.append(t)

    def declaration(self, t):
        m = t.module
        if isinstance(t, Enum):
            variants = [v + (f'({", ".join(p.name(m) for p in types)})' if types else '') for v, types in t.variants]
            return f'pub type {t.title} = {{ {", ".join(variants)} }}'
        return f'pub type {t.title} = .{{ {", ".join(f"{f}: {p.name(m)}" for f, p in t.fields)} }}'

    def own_functions(self, t):
        r, texts = self.r, []
        f, first = t.fields[0]
        two = f'a: {t.title}, b: {t.title}'
        if r.random() < .35:
            rules = {'always': 'true', 'never': 'false'}
            if comparable(first) and len(t.fields) == 1 and not contains_itself(t):
                rules['opposite'] = f'a.{f} != b.{f}'
            if first is INT:
                rules['parity'] = f'(a.{f} - b.{f}) % 2 == 0'
            t.own['eq'] = r.choice(list(rules))
            texts.append(f'pub fn eq({two}) Bool {{ {rules[t.own["eq"]]} }}')
        if r.random() < .6 and written(first):
            t.own['to_string'] = f'{t.module}:'
            texts.append(f'pub fn to_string(x: {t.title}) String {{ "{t.module}:".concat("${{x.{f}}}") }}')
        if first in (INT, STRING):
            t.own['compare'] = True
            texts.append(f'pub fn compare({two}) Order {{ b.{f}.compare(a.{f}) }}')
        return texts

    # Text of a value, from the outside to the last part of it

    def show(self, t):
        for s, name in self.shows:
            if s is t:
                return name
        name = f'show{len(self.shows)}'
        self.shows.append((t, name))
        part = lambda p, x: f'${{{self.show(p)}({x})}}'
        if t is VOID:
            body = '"void"'
        elif isinstance(t, Plain):
            body = '"${x}"'
        elif isinstance(t, Function):
            body = f'"fn {part(t.result, "x()")}"'
        elif isinstance(t, Vector):
            body = f'"[${{x.map(fn(e) {{ {self.show(t.of)}(e) }}).join(",")}}]"'
        elif isinstance(t, Dict):
            body = f'out := ""\nfor k, e in x {{ out = "${{out}}${{k}}={part(t.of, "e")};" }}\n"{{${{out}}}}"'
        elif isinstance(t, Option):
            body = f'case x {{ .Some(e) => "some {part(t.of, "e")}", .None => "none" }}'
        elif isinstance(t, Result):
            body = f'case x {{ .Ok(e) => "ok {part(t.of[0], "e")}", .Err(e) => "err {part(t.of[1], "e")}" }}'
        elif isinstance(t, Pair):
            body = f'"({part(t.of[0], "x._0")} {part(t.of[1], "x._1")})"'
        elif isinstance(t, Record):
            body = '"<' + ' '.join(part(p, f'x.{f}') for f, p in t.fields) + '>"'
        else:
            arms = []
            for k, (v, types) in enumerate(t.variants):
                names = [f'e{n}' for n in range(len(types))]
                binds = f'({", ".join(names)})' if names else ''
                arms.append(f'.{v}{binds} => "{" ".join([f"#{k}"] + [part(p, e) for p, e in zip(types, names)])}"')
            body = f'case x {{ {", ".join(arms)} }}'
        self.functions.append(f'fn {name}(x: {t.name(None)}) String {{\n{body}\n}}')
        return name

    # Values

    def named(self, t, text):
        self.count += 1
        self.lines.append(f't{self.count}: {t.name(None)} = {text}')
        return f't{self.count}'

    def fixed(self, t, depth):
        """A value that no later statement changes, for a function that is called later."""
        text, v = self.value(t, depth - 1)
        return self.named(t, text), v

    def value(self, t, depth=3):
        """(text, value): new, or read from what there is."""
        if self.r.random() < .4:
            found = [(name + path, v) for name, kind, value in self.vars
                     for path, of, v, _ in places(kind, value) if of is t]
            if found:
                text, v = self.r.choice(found)
                return (f'through({text})' if self.r.random() < .2 else text), v
        return t.literal(self, depth)

    # Statements

    def new_variable(self):
        # A function that a name stands for could otherwise get a part of its own type.
        t = self.r.choice(self.types + [self.part(1)])
        text, v = self.value(t)
        self.count += 1
        self.lines.append(f'v{self.count}: {t.name(None)} = {text}')
        self.vars.append([f'v{self.count}', t, v])

    def place(self, wanted=None):
        """A part of a variable that can be changed: the variable, then as in `places`."""
        found = [(var, *p) for var in self.vars for p in places(var[1], var[2]) if wanted is None or p[1] is wanted]
        return self.r.choice(found) if found else None

    def update(self):
        var, path, t, _, change = self.place()
        text, v = self.value(t)
        self.lines.append(f'{var[0]}{path} = {text}')
        var[2] = change(v)

    def loop(self):
        if found := self.place(INT):
            var, path, _, v, change = found
            n = self.r.randrange(1, 40)
            place = var[0] + path
            self.lines.append(f'for i in 0..{n} {{ {place} = {place} + i }}')
            var[2] = change(v + n * (n - 1) // 2)

    def recursion(self):
        if found := self.place(INT):
            var, path, _, v, change = found
            self.count += 1
            f, t, n = f'r{self.count}', var[1].name(None), self.r.randrange(1, 30)
            self.functions.append(f'fn {f}(x: {t}, n: Int) {t} {{\nif n == 0 {{ return x }}\nx{path} = x{path} + n\n{f}(x, n - 1)\n}}')
            self.lines.append(f'{var[0]} = {f}({var[0]}, {n})')
            var[2] = change(v + n * (n + 1) // 2)

    def helper(self):
        """A function that puts one value into another, called directly or as a value."""
        var, path, t, _, change = self.place()
        text, v = self.value(t)
        self.count += 1
        f, whole = f'h{self.count}', var[1].name(None)
        self.functions.append(f'fn {f}(x: {whole}, y: {t.name(None)}) {whole} {{\nx{path} = y\nx\n}}')
        how = self.r.choice([f'{f}({var[0]}, {text})', f'[{f}][0]({var[0]}, {text})', f'later({f}({var[0]}, {text}))'])
        self.lines.append(f'{var[0]} = {how}')
        var[2] = change(v)

    def closures(self):
        """Functions that hold a value and are called after its variable has changed."""
        var = self.r.choice(self.vars)
        self.count += 1
        t, c = var[1], f'c{self.count}'
        kept = self.named(t, var[0])
        self.lines.append(f'{c} := collect i in 0..3 {{ fn() {{ if i == 1 {{ {kept} }} else {{ through({kept}) }} }} }}')
        before = var[2]
        self.update()
        self.lines.append(f'v{self.count}: {t.name(None)} = {c}[{self.r.randrange(3)}]()')
        self.vars.append([f'v{self.count}', t, before])

    def held(self):
        var = self.r.choice(self.vars)
        self.lines.append(f'{var[0]} = {self.r.choice(["held", "later"])}({var[0]})')

    def print(self):
        var, path, t, v, _ = self.place()
        self.lines.append(f'println({self.show(t)}({var[0]}{path}))')
        self.printed.append(self.shown(t, v))

    def shown(self, t, v):
        part = self.shown
        if t is VOID:
            return 'void'
        if isinstance(t, Plain):
            return 'NaN' if v != v else as_text(t, v)
        if isinstance(t, Function):
            return f'fn {part(t.result, v)}'
        if isinstance(t, Vector):
            return f'[{",".join(part(t.of, x) for x in v)}]'
        if isinstance(t, Dict):
            return '{' + ''.join(f'{k}={part(t.of, x)};' for k, x in v) + '}'
        if isinstance(t, Option):
            return f'some {part(t.of, v[0])}' if v else 'none'
        if isinstance(t, Result):
            return f'{["ok", "err"][v[0]]} {part(t.of[v[0]], v[1])}'
        if isinstance(t, Pair):
            return f'({part(t.of[0], v[0])} {part(t.of[1], v[1])})'
        if isinstance(t, Record):
            return f'<{" ".join(part(p, x) for (_, p), x in zip(t.fields, v))}>'
        return ' '.join([f'#{v[0]}'] + [part(p, x) for p, x in zip(t.variants[v[0]][1], v[1:])])

    def compare(self):
        places_here = [(var, *p) for var in self.vars for p in places(var[1], var[2]) if comparable(p[1])]
        if not places_here:
            return
        var, path, t, a, _ = self.r.choice(places_here)
        x = var[0] + path
        y, b = (x, a) if self.r.random() < .2 else self.value(t)
        y = self.named(t, y)
        calls = [f'{x} == {y}', f'!({x} != {y})', f'same({x}, {y})', f'in_vectors({x}, {y})']
        self.lines.append('println("' + ' '.join(f'${{{c}}}' for c in calls) + '")')
        self.printed.append(' '.join([str(t.equal(a, b)).lower()] * len(calls)))

    def write(self):
        found = [(var[0] + path, t, v) for var in self.vars for path, t, v, _ in places(var[1], var[2]) if written(t)]
        if found:
            x, t, v = self.r.choice(found)
            self.lines.append(f'println("${{{x}}} ${{[{x}]}} ${{through({x})}}")')
            text = as_text(t, v)
            self.printed.append(f'{text} [{as_part(t, v)}] {text}')

    def sort(self):
        types = [t for t in self.types if isinstance(t, Record) and 'compare' in t.own and len(t.fields) == 1]
        if types:
            t = self.r.choice(types)
            items = [self.value(t) for _ in range(self.r.randrange(2, 6))]
            xs = self.named(Vector(t), f'[{", ".join(x for x, _ in items)}]')
            self.lines.append(f'println({self.show(Vector(t))}({xs}.sort()))')
            ordered = sorted((v for _, v in items), key=lambda v: v[0], reverse=True)
            self.printed.append(self.shown(Vector(t), ordered))

    def program(self):
        r = self.r
        for _ in range(r.randrange(2, 8)):
            self.declare()
        for _ in range(3):
            self.new_variable()
        for _ in range(r.randrange(10, 30)):
            r.choice([self.new_variable, self.update, self.update, self.loop, self.recursion, self.helper, self.closures,
                      self.held, self.print, self.print, self.compare, self.compare, self.write, self.sort])()
        for name, t, v in self.vars:
            self.lines.append(f'println({self.show(t)}({name}))')
            self.printed.append(self.shown(t, v))
        body = '\n'.join(self.lines)
        if r.random() < .5:
            body = f'fn run() Void {{\n{body}\n}}\nrun()'
        uses = ''.join(f'use {m}\n' for m in self.modules)
        main = uses + HEAD + '\n'.join(self.functions) + '\n' + body + '\n'
        return Program({'main': main, **self.modules}, Ran('\n'.join(self.printed) + '\n'))


def generate(seed):
    return [Generator(seed).program()]
