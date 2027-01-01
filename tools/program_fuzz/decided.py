"""Conditions that the compiler can decide, one from the other in long chains, through variables and
fields of a record that it keeps in variables. Branches, loops and matches hang on them, with ways
that return or leave, so that whole parts of a function are never reached."""
import random

from case import Program, Ran


class Return(Exception):
    pass


class Break(Exception):
    pass


def wrapped(n):
    return (n + 2**63) % 2**64 - 2**63


class Function:
    """Makes the text and, as nested tuples, what the text does."""

    def __init__(self, r, name):
        self.r, self.name = r, name
        self.known = [1]
        self.chain = []
        for i in range(1, r.choice([1, 3, 9, 12, 20, 30]) + 1):
            self.chain += self.link(i)
        self.body = [s for _ in range(r.randint(1, 3)) for s in self.tail(r.randint(0, 2))]

    def link(self, i):
        r = self.r
        j = i - 1 if r.random() < .8 else r.randrange(i)
        c, a, b = (r.randint(0, 3) for _ in range(3))
        way = r.random()
        if way < .25:
            self.known.append(self.known[j] + a)
            out = [('text', f'o.x = k{j} + {a}\nk{i} := o.x')]
        else:
            self.known.append(a if self.known[j] == c else b)
            out = [('text', f'k{i} := if k{j} == {c} {{ {a} }} else {{ {b} }}' if way < .65 else
                    f'k{i} := case k{j} {{\n{c} => {a},\n_ => {b},\n}}')]
        if r.random() < .15:
            out.append(('if', (i, self.known[i] + r.choice([1, 1, 1, 0])), [('return', 'p.x', i)], []))
        return out

    def change(self):
        r = self.r
        return ('set', r.choice('xy'), r.choice('xy'), r.randint(2, 5))

    def tail(self, depth):
        r = self.r
        i = r.randrange(len(self.known))
        decided = (i, self.known[i] + r.choice([0, 0, 1]))
        if depth == 0:
            return [('if', decided, [('return', 'p.y', 0)], []), self.change()]
        inner = self.tail(depth - 1)
        way = r.random()
        if way < .35:
            return [('if', ('n', r.randint(0, 6)), [('return', 'n', depth)], inner)]
        if way < .6:
            return [('loop', [self.change(), ('if', ('p.x', r.randint(5, 90)), [('return', 'p.x', 0)], []),
                              ('if', decided, inner + [('break',)], [])])]
        if way < .8:
            return [('if', decided, inner, self.tail(depth - 1))]
        return [('case', [('return', 'p.y', 0)], inner, [self.change()])]

    def text(self):
        return (f'fn {self.name}(n: Int) Int {{\np := P.{{ x: n, y: n }}\no := P.{{ x: 1, y: n }}\nleft := 30\nk0 := o.x\n'
                + lines(self.chain + self.body) + 'p.x.wrapping_mul(2).wrapping_add(p.y)\n}\n')

    def value(self, n):
        self.n, self.p, self.left = n, {'x': n, 'y': n}, 30
        try:
            self.run(self.chain + self.body)
        except Return as e:
            return e.args[0]
        return wrapped(self.p['x'] * 2 + self.p['y'])

    def read(self, what):
        return self.n if what == 'n' else self.p[what[-1]]

    def run(self, steps):
        for s in steps:
            if s[0] == 'set':
                self.p[s[1]] = wrapped(self.p[s[2]] * s[3] + self.n)
            elif s[0] == 'return':
                raise Return(wrapped(self.read(s[1]) + s[2]))
            elif s[0] == 'break':
                raise Break
            elif s[0] == 'if':
                a, b = s[1]
                self.run(s[2] if (self.known[a] == b if isinstance(a, int) else self.read(a) > b) else s[3])
            elif s[0] == 'case':
                self.run(s[1 + self.n % 3])
            elif s[0] == 'loop':
                try:
                    while True:
                        self.left -= 1
                        if self.left < 0:
                            raise Return(self.p['y'])
                        self.run(s[1])
                except Break:
                    pass


def lines(steps):
    out = ''
    for s in steps:
        if s[0] == 'text':
            out += s[1]
        elif s[0] == 'set':
            out += f'p.{s[1]} = p.{s[2]}.wrapping_mul({s[3]}).wrapping_add(n)'
        elif s[0] == 'return':
            out += f'return {s[1]}.wrapping_add({s[2]})'
        elif s[0] == 'break':
            out += 'break'
        elif s[0] == 'if':
            a, b = s[1]
            out += f'if {f"k{a} == {b}" if isinstance(a, int) else f"{a} > {b}"} {{\n{lines(s[2])}}}'
            out += f' else {{\n{lines(s[3])}}}' if s[3] else ''
        elif s[0] == 'case':
            out += 'case n % 3 {\n' + ''.join(f'{p} => {{\n{lines(b)}}},\n' for p, b in zip('01_', s[1:])) + '}'
        elif s[0] == 'loop':
            out += f'for true {{\nleft = left - 1\nif left < 0 {{ return p.y }}\n{lines(s[1])}}}'
        out += '\n'
    return out


def generate(seed):
    r = random.Random(seed)
    functions = [Function(r, f'f{i}') for i in range(4)]
    text = 'type P = .{ x: Int, y: Int }\n' + ''.join(f.text() for f in functions)
    out = ''
    for f in functions:
        text += f'for n in 0..9 {{ println({f.name}(n)) }}\n'
        out += ''.join(f'{f.value(n)}\n' for n in range(9))
    return [Program({'main': text}, Ran(out))]
