"""Nested patterns in `case`.

The arms of a `case` start as one that takes everything. Its parts are split again and again by
the variants of their types, so the arms always take all values. The program tells which arm a
value takes and what it binds, as the same patterns in Python do. In the second program an arm is
gone that is the only one for some value, so the compiler has to reject it.

A payload that is `Void`, also through a type parameter, is often left out, in values and in patterns.
Leaving out one of another type has to be rejected as well."""
import random

from case import Program, Ran, Rejected

ANY = ('any',)
SIMPLE = ['Bool', 'Bool', 'Int', 'String', 'Byte', 'Float', 'Void']


def name(t):
    if isinstance(t, str): return t
    if t[0] == 'Option': return f'Option<{name(t[1])}>'
    if t[0] == 'Result': return f'Result<{name(t[1])}, {name(t[2])}>'
    if t[0] == 'Tuple': return f'({", ".join(map(name, t[1:]))})'
    return t[1] if len(t) == 2 else f'{t[1]}<{name(t[2])}>'


def matches(p, v):
    if p[0] == 'any': return True
    if p[0] == 'literal': return p[1] == v
    return p[0] == v[0] and all(map(matches, p[1:], v[1:]))


class Gen:
    def __init__(self, seed):
        self.r = random.Random(seed)
        self.enums = {}
        for n in range(self.r.randint(1, 3)):
            enum = f'E{n}'
            self.enums[enum] = []
            generic = self.r.random() < .4
            # The first variant has no payload, so that a value of any depth can end.
            for i in range(self.r.randint(1, 4)):
                payloads = [self.type(1, enum, generic) for _ in range(self.r.randint(0, 3) if i else 0)]
                self.enums[enum].append((f'V{n}{i}', payloads))
            self.enums[enum + '?'] = generic

    def type(self, depth, inside=None, generic=False, simple=SIMPLE):
        """A type, which at its outside can be one of `simple`."""
        r = self.r
        way = r.random() if simple else r.uniform(.35, 1)
        if depth == 0 or way < .35:
            return r.choice(simple + ['T'] * 3 * generic)
        if way < .5: return ('Option', self.type(depth - 1, inside, generic))
        if way < .6: return ('Result', self.type(depth - 1, inside, generic), self.type(depth - 1, inside, generic))
        if way < .75: return ('Tuple', *(self.type(depth - 1, inside, generic) for _ in range(r.randint(2, 3))))
        enum = r.choice([e for e in self.enums if e[-1] != '?'] or [inside])
        if enum == inside: return ('Enum', enum, 'T') if generic else ('Enum', enum)
        return ('Enum', enum, self.type(depth - 1, inside, generic)) if self.enums[enum + '?'] else ('Enum', enum)

    def filled(self, t, arg):
        if t == 'T': return arg
        if isinstance(t, str): return t
        if t[0] == 'Enum': return (*t[:2], *(self.filled(u, arg) for u in t[2:]))
        return (t[0], *(self.filled(u, arg) for u in t[1:]))

    # The names of the ways to make a value, with the types of the payloads.
    def ways(self, t):
        if t == 'Bool': return [('true',), ('false',)]
        if t == 'Void': return [('{}',)]
        if isinstance(t, str): return None
        if t[0] == 'Option': return [('Some', t[1]), ('None',)]
        if t[0] == 'Result': return [('Ok', t[1]), ('Err', t[2])]
        if t[0] == 'Tuple': return [('', *t[1:])]
        arg = t[2] if len(t) > 2 else None
        return [(v, *(self.filled(p, arg) for p in payloads)) for v, payloads in self.enums[t[1]]]

    def literal(self, t):
        r = self.r
        return {'Int': lambda: r.randint(-3, 3), 'Byte': lambda: r.randint(0, 3), 'Float': lambda: r.choice([.5, 1.5]),
                'String': lambda: r.choice(['', 'a', 'bc'])}[t]()

    # Arms that together take what `p` takes, split at a random place in it.
    def split(self, p, t):
        r = self.r
        if p == ANY:
            ways = self.ways(t)
            # A Float cannot be matched.
            if t == 'Float': return [p]
            if ways is None: return [('literal', self.literal(t), t), ANY]
            r.shuffle(ways)
            return [(w[0], *(ANY for _ in w[1:])) for w in ways]
        if p[0] == 'literal' or len(p) == 1: return [p]
        types = next(w for w in self.ways(t) if w[0] == p[0])[1:]
        i = r.randrange(len(types))
        return [(*p[:i + 1], q, *p[i + 2:]) for q in self.split(p[i + 1], types[i])]

    # A value that `p` takes. The parts that can be anything are none of the literals.
    def value(self, p, t, depth=3, other=False):
        ways = self.ways(t)
        if ways is None:
            if p != ANY: return p[1]
            return {'Int': 9, 'Byte': 9, 'Float': 9.5, 'String': 'other'}[t] if other else self.literal(t)
        if p == ANY:
            w = ways[0] if depth <= 0 and t[0] == 'Enum' else self.r.choice(ways)
            if depth <= 0 and t[0] == 'Option': w = ways[1]
            p = (w[0], *(ANY for _ in w[1:]))
        types = next(w for w in ways if w[0] == p[0])[1:]
        return (p[0], *(self.value(q, u, depth - 1, other) for q, u in zip(p[1:], types)))

    def show(self, v, t):
        if t == 'Byte': return f'Byte.from_int({v}).unwrap_or(0)'
        if t == 'String': return f'"{v}"'
        if t in ('Bool', 'Void'): return v[0]
        if isinstance(t, str): return f'{v}'
        types = next(w for w in self.ways(t) if w[0] == v[0])[1:]
        parts = ', '.join(map(self.show, v[1:], types))
        if t[0] == 'Tuple': return f'({parts})'
        if self.leaves_out(types): return f'.{v[0]}'
        return f'.{v[0]}({parts})' if parts else f'.{v[0]}'

    # Whether to leave out the payloads.
    def leaves_out(self, types):
        return types == ('Void',) and self.r.random() < .6

    # The text, and what reads the bound integers out of a value.
    def pattern(self, p, t, names):
        r = self.r
        if p == ANY:
            if r.random() < .5: return '_', lambda v: []
            x = f'x{len(names)}'
            names.append((x, t))
            return x, lambda v: [v]
        if p[0] == 'literal': return self.literal_text(p[1], t), lambda v: []
        types = next(w for w in self.ways(t) if w[0] == p[0])[1:]
        parts = [self.pattern(q, u, names) for q, u in zip(p[1:], types)]
        text = ', '.join(x for x, _ in parts)
        def bound(v): return [b for (_, f), w in zip(parts, v[1:]) for b in f(w)]
        if t[0] == 'Tuple': return f'({text})', bound
        if t == 'Bool': return p[0], bound
        if t == 'Void': return '_', bound
        if text == '_' and self.leaves_out(types): parts = []
        qualifier = t[1] if t[0] == 'Enum' and r.random() < .3 else ''
        return f'{qualifier}.{p[0]}' + (f'({text})' if parts else ''), bound

    def literal_text(self, v, t):
        return f'"{v}"' if t == 'String' else f'{v}'

    def case(self, n, wrong):
        r = self.r
        t = 'Bool' if r.random() < .1 else self.type(r.choice([2, 2, 3]), simple=[])
        arms = [ANY]
        for _ in range(r.randint(1, 8)):
            i = r.randrange(len(arms))
            split = self.split(arms[i], t)
            if len(arms) + len(split) < 40: arms[i:i + 1] = split
        # An arm may take more than what is left.
        if r.random() < .3: arms[-1] = ANY
        if wrong:
            only = []
            for i, p in enumerate(arms):
                v = self.value(p, t, other=True)
                if sum(matches(q, v) for q in arms) == 1: only.append(i)
            if not only: return None
            del arms[r.choice(only)]
            if not arms: return None
        texts, reads = [], []
        for i, p in enumerate(arms):
            names = []
            text, bound = self.pattern(p, t, names)
            # Values of other types only show that the binding is accepted.
            shown = [f'${{{x}}}' if u in ('Int', 'String', 'Byte', 'Bool') else '-' for x, u in names]
            texts.append(f'{text} => "{i}:{",".join(shown)}",')
            reads.append((bound, [u for _, u in names]))
        head = f'fn f{n}(x: {name(t)}) String {{\n  case x {{\n    ' + '\n    '.join(texts) + '\n  }\n}\n'
        calls, printed = [], []
        values = [self.value(p, t) for p in arms] + [self.value(ANY, t) for _ in range(6)]
        for v in values if not wrong else []:
            i = next(i for i, p in enumerate(arms) if matches(p, v))
            bound, types = reads[i]
            parts = [self.printed(b, u) for b, u in zip(bound(v), types)]
            calls.append(f'println(f{n}({self.show(v, t)}))')
            printed.append(f'{i}:{",".join(parts)}\n')
        return head + '\n'.join(calls) + '\n', ''.join(printed)

    def printed(self, v, t):
        if t == 'Bool': return v[0]
        return f'{v}' if t in ('Int', 'String', 'Byte') else '-'

    def header(self):
        out = ''
        for enum, variants in self.enums.items():
            if enum[-1] == '?': continue
            params = '<T>' if self.enums[enum + '?'] else ''
            shown = [v + (f'({", ".join(map(name, ps))})' if ps else '') for v, ps in variants]
            out += f'type {enum}{params} = {{ {", ".join(shown)} }}\n'
        return out


def generate(seed):
    g = Gen(seed)
    cases = [g.case(n, False) for n in range(5)]
    text = g.header() + ''.join(c for c, _ in cases)
    programs = [Program({'main': text}, Ran(''.join(p for _, p in cases)))]
    for n in range(4):
        if (wrong := g.case(9, True)):
            programs.append(Program({'main': g.header() + wrong[0]}, Rejected()))
    # A payload that is not `Void` has to be there.
    t = g.type(1, simple=SIMPLE[:-1])
    for kind, tag in (f'Option<{name(t)}>', 'Some'), (f'Result<{name(t)}, Void>', 'Ok'):
        value = f'fn f() {kind} {{ .{tag} }}\n'
        pattern = f'fn f(x: {kind}) Int {{ case x {{ .{tag} => 1, _ => 2 }} }}\n'
        programs.append(Program({'main': g.header() + g.r.choice([value, pattern])}, Rejected()))
    return programs
