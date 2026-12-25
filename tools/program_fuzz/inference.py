"""Types that are written down in one program and must be inferred in another.

Odd seeds: operators and calls on values whose type is told only later. The same program with
annotations must do the same, or both must be rejected.

Even seeds: functions without a result annotation whose result is partly open, as
`fn stack() { [] }`, used at several types. The model says what is printed. The order of
declarations, the names of type parameters and a move to another module must not matter."""
import random
import re

from case import BEGIN, END, Program, Ran, Rejected, Valid

VALUES = {
    'Int': ['7', '3'], 'Byte': ['"a".utf8_bytes()[0]', '"b".utf8_bytes()[0]'], 'Float': ['2.5', '1.25'],
    'Bool': ['true'], 'String': ['"s"'], 'R': ['R.{ x: 1 }'],
}
NUMBER = {'Int': 'whole', 'Byte': 'whole', 'Float': 'float'}


class ToldLater:
    """Four cells hold vectors of some type. Closures and functions calculate with them."""

    def __init__(self, r):
        self.r, self.names = r, 0
        self.wild = r.random() < .3      # may use types that the operators do not have
        self.wrong = False               # has used one
        types = ['Int', 'Byte', 'Byte', 'Float'] + (['Bool', 'String', 'R'] if self.wild else [])
        self.cells = {c: r.choice(types) for c in 'abcd'}
        self.functions = []              # (name, kind of the result)
        self.locals = []                 # (name, kind)

    def new(self):
        self.names += 1
        return f'v{self.names}'

    def leaf(self, kind):
        r = self.r
        if self.wild and r.random() < .08:
            c = r.choice('abcd')
            self.wrong = self.wrong or NUMBER.get(self.cells[c]) != kind
            return f'{c}.get()[0]'
        known = [f'{c}.get()[0]' for c, t in self.cells.items() if NUMBER.get(t) == kind]
        known += [name for name, k in self.locals if k == kind]
        if known and r.random() < .85:
            return r.choice(known)
        return r.choice(['1', '5'] if kind == 'whole' else ['1.5', '0.5'])

    def number(self, kind, depth):
        r = self.r
        inner = lambda: self.number(kind, depth - 1)
        if depth <= 0 or r.random() < .2:
            return self.leaf(kind)
        k = r.random()
        if k < .5:
            return f'({inner()} {r.choice("+-*")} {inner()})'
        if k < .62:
            return f'(-{inner()})'
        if k < .72 and kind == 'whole':
            return r.choice([f'(~{inner()})', f'({inner()} {r.choice("&|^")} {inner()})',
                             f'({inner()} {r.choice(["/", "%", "<<", ">>"])} 3)'])
        if k < .8:
            return f'(if {self.test(depth - 1)} {{ {self.settled(kind, depth - 1)} }} else {{ {self.settled(kind, depth - 1)} }})'
        if k < .86:
            name = self.new()
            self.locals.append((name, kind))
            body = inner()
            self.locals.pop()
            return f'(fn({name}) {{ {body} }})({inner()})'
        if k < .92:
            return f'(collect {self.new()} in 0..2 {{ {inner()} }})[1]'
        fitting = [name for name, k in self.functions if k == kind]
        return f'{r.choice(fitting)}()' if fitting else self.leaf(kind)

    def settled(self, kind, depth):
        """A number that is an `Int`, not a `Byte`, by its operator."""
        text = self.number(kind, depth)
        return text if kind == 'float' else self.r.choice(['({} + 0)', '(0 + {})', '({} | 0)', '(-{})', '(~{})']).format(text)

    def test(self, depth):
        r, kind, k = self.r, self.r.choice(['whole', 'whole', 'float']), self.r.random()
        if depth > 0 and k < .15:
            return f'({self.test(depth - 1)} {r.choice(["and", "or"])} {self.test(depth - 1)})'
        if depth > 0 and k < .2:
            return f'(!{self.test(depth - 1)})'
        return f'({self.number(kind, depth - 1)} {r.choice(["<", "<=", ">", ">=", "==", "!="])} {self.number(kind, depth - 1)})'

    def body(self, result=None, typed=False):
        r, lines, before = self.r, [], len(self.locals)
        for _ in range(r.randrange(1, 5)):
            k, kind, name = r.random(), r.choice(['whole', 'whole', 'float']), self.new()
            if k < .4:
                if r.random() < .25:
                    lines.append(f'{name}: {"Int" if kind == "whole" else "Float"} = {self.settled(kind, 2)}')
                else:
                    lines.append(f'{name} := {self.number(kind, 2)}')
                self.locals.append((name, kind))
            elif k < .5:
                lines.append(f'println("${{{self.test(2)}}}")')
            elif k < .58:
                c = r.choice('abcd')
                lines.append(f'for {name} in {c}.get() {{ if {name} == {c}.get()[0] {{ println("eq") }} }}')
            elif k < .66:
                param = self.new()
                self.locals.append((param, kind))
                text = self.number(kind, 2)
                self.locals.pop()
                lines += [f'{name} := fn({param}) {{ {text} }}', f'println("${{{name}({self.number(kind, 1)})}}")']
            else:
                lines.append(f'println("${{{self.number(kind, 3)}}}")')
        if result:
            lines.append(self.settled(result, 2) if typed else self.number(result, 2))
        del self.locals[before:]
        return '\n'.join(lines)

    def programs(self):
        r, functions, closures, calls = self.r, [], [], []
        for n in range(r.randrange(4)):
            kind, typed = r.choice(['whole', 'whole', 'float']), r.random() < .2
            result = ('Int ' if kind == 'whole' else 'Float ') if typed else ''
            functions.append(f'fn g{n}() {result}{{\n{self.body(kind, typed)}\n}}')
            self.functions.append((f'g{n}', kind))
        for n in range(r.randrange(1, 4)):
            calls.append(f'm{n}()')
            if r.random() < .5:
                functions.append(f'fn m{n}() Void {{\n{self.body()}\n}}')
            else:
                closures.append(f'm{n} := fn() {{\n{self.body()}\n}}')
        tell = '\n'.join(f'{c}.set([{r.choice(VALUES[t])}])' for c, t in self.cells.items())
        if r.random() < .5:
            functions.append(f'fn put() Void {{\n{tell}\n}}')
            tell = 'put()'
        r.shuffle(functions)
        cut = r.randrange(len(functions) + 1)
        for typed in (True, False):
            cells = [f'{c}: Cell<Vector<{t}>> = Cell.new([])' if typed else f'{c} := Cell.new([])'
                     for c, t in self.cells.items()]
            lines = ['type R = .{ x: Int }', f'println("{BEGIN}")'] + cells + functions[:cut] + closures
            yield '\n'.join(lines + [tell] + calls + functions[cut:] + [f'println("{END}")']) + '\n'


# Functions whose result is open. `#` is a number, `@A` and `@B` are type parameters. Then the
# call, the type of the result for an element type, what to do with the result `s` and a value
# `x` of the element type, and what that prints.
STACK = 'Vector<{}>', '"${s.len()} ${s.append(x)[s.len()]}"', '0 {}'
NONE = 'Option<{}>', '"${s.is_none()} ${s.unwrap_or(x)}"', 'true {}'
SOME = 'Option<{}>', '"${s.is_none()} ${s.unwrap_or(x)}"', 'false {}'
FUNCTION = 'fn({0}) {0}', '"${s(x)}"', '{}'
OPEN = [
    (['fn h#() { [] }'], 'h#()', STACK),
    (['fn h#<@A>(z: @A) { [] }'], 'h#(ARG)', STACK),
    (['fn h#() { if one.len() > 5 { println("n") }\n[] }'], 'h#()', STACK),
    (['fn h#<@A>(z: @A) { if one.len() > 5 { return [] }\n[] }'], 'h#(ARG)', STACK),
    (['fn h#() { xs := []\nys := xs\nys }'], 'h#()', STACK),
    (['fn h#(n: Int) { if n > 5 { [] } else { h#(n + 3) } }'], 'h#(1)', STACK),
    (['fn h#<@A>(z: @A, n: Int) { if n == 0 { [] } else { i#(z, n - 1) } }',
      'fn i#<@B>(z: @B, n: Int) { if n == 0 { h#(z, 0) } else { h#(z, n - 1) } }'], 'h#(ARG, 3)', STACK),
    (['fn h#() { i#(1) }', 'fn i#<@A>(z: @A) { j#() }', 'fn j#() { [] }'], 'h#()', STACK),
    (['fn h#() { Option.None }'], 'h#()', NONE),
    (['fn h#<@A>(z: @A) { if one.len() > 0 { Option.None } else { .None } }'], 'h#(ARG)', NONE),
    (['fn h#() { v := try i#()\nOption.Some(v) }', 'fn i#() { Option.None }'], 'h#()', NONE),
    (['fn h#<@A>(z: @A) { if one.len() > 0 { Option.Some(z) } else { .None } }'], 'h#(x)', SOME),
    (['fn h#<@A>(z: @A, n: Int) { if n > 5 { Option.Some(z) } else { i#(z, n + 1) } }',
      'fn i#<@B>(y: @B, n: Int) { h#(y, n + 1) }'], 'h#(x, 0)', SOME),
    (['fn h#() { Dict.new() }'], 'h#()',
     ('Dict<String, {}>', '"${s.len()} ${s.set("k", x)["k"].unwrap_or(x)}"', '0 {}')),
    (['fn h#() { Cell.new([]) }'], 'h#()', ('Cell<Vector<{}>>', '{ s.set([x])\n"${s.get()[0]}" }', '{}')),
    (['fn h#() { fn(q) { q } }'], 'h#()', FUNCTION),
    (['fn h#<@A>(z: @A) { r := [z]\nfn(q) { if r.len() > 0 { q } else { error("e") } } }'], 'h#(ARG)', FUNCTION),
    (['fn h#() { Holder.{ v: Option.None, f: fn(q) { q } } }'], 'h#()',
     ('Holder<{}>', '"${s.v.is_none()} ${s.f(x)}"', 'true {}')),
    (['fn h#() { ([], Option.None) }'], 'h#()',
     ('(Vector<{0}>, Option<{0}>)', '"${s._0.append(x)[0]} ${s._1.unwrap_or(x)}"', '{0} {0}')),
]
# Functions that never return. Their calls stand in branches that are not taken.
ENDLESS = [
    (['fn h#(n: Int) { if n == 0 { error("x") } else { h#(n - 1) } }'], 'h#(2)'),
    (['fn h#(n: Int) { h#(n + 1) }'], 'h#(2)'),
    (['fn h#<@A>(z: @A, n: Int) { i#(z, n) }',
      'fn i#<@B>(z: @B, n: Int) { if one.len() > 7 { error("x") } else { h#(z, n) } }'], 'h#(ARG, 2)'),
]
# Programs that must be rejected: functions, use, call.
WRONG = [
    (['fn w0() { .None }'], 'fn v0<@A>(z: @A) @A? { w0() }', 'v0(1).is_none()'),
    (['fn w0<@A>(z: @A) { .Some(z) }'], 'fn v0<@A>(z: @A) @A? { w0(z) }', 'v0(1).is_none()'),
    (['fn w0<@A>(z: @A) { if one.len() > 5 { Option.Some(z) } else { .None } }'],
     'fn v0<@B>(z: @B) @B? { w0(1) }', 'v0("s").is_none()'),
    (['fn w0() { [] }'], 'fn v0() Vector<Int> { w0().append("s") }', 'v0().len()'),
    (['fn w0() { [] }'], 'fn v0<@A>(z: @A) Vector<@A> { w0().append(3) }', 'v0("s").len()'),
    (['fn w0<@A>(z: @A) { fn(q) { if one.len() > 5 { q } else { z } } }'],
     'fn v0<@B>(z: @B) @B { w0(1)(z) }', 'v0("s")'),
]
ELEMENTS = [('Int', '4', '4'), ('String', '"s"', 's'), ('Bool', 'true', 'true'), ('Float', '1.5', '1.5'),
            ('Byte', 'by', '7'), ('Vector<Int>', '[1, 2]', '[1, 2]')]
ARGUMENTS = ['1', '"a"', 'Pt.{ a: 1, b: "z" }', '[true]', 'x']
TYPES = 'type Pt = .{ a: Int, b: String }\ntype Holder<V> = .{ v: V?, f: fn(V) V }\n'
# `T` and `_T` were once the compiler's own names for type parameters.
PARAMETERS = ['A', '_T', '_T2', 'B', 'T', 'Key', 'V', 'T1', 'U']


class OpenResults:
    def __init__(self, r):
        self.r = r
        self.helpers, self.uses, self.calls, self.printed = [], [], [], []
        self.wrong = r.random() < .2
        if self.wrong:
            helpers, use, call = r.choice(WRONG)
            self.helpers += helpers
            self.uses.append(use)
            self.calls.append(f'println("${{{call}}}")')
        for n in range(r.randrange(1, 4)):
            (self.add if r.random() < .85 else self.add_endless)(str(n))

    def add_endless(self, n):
        helpers, call = self.r.choice(ENDLESS)
        self.helpers += [h.replace('#', n) for h in helpers]
        for m, (t, value, shown) in enumerate(self.r.sample(ELEMENTS, 2)):
            never = call.replace('#', n).replace('ARG', self.r.choice(ARGUMENTS))
            head = f'u{n}{m}(x: {t}) {t}' if self.r.random() < .4 else f'u{n}{m}<@A>(x: @A) @A'
            self.uses.append(f'fn {head} {{ if one.len() == 0 {{ {never} }} else {{ x }} }}')
            self.show(f'"${{u{n}{m}({value})}}"', shown)

    def show(self, call, shown):
        self.calls.append(f'println({call})')
        self.printed.append(shown)

    def add(self, n):
        r = self.r
        helpers, call, (result, use, shown) = r.choice(OPEN)
        self.helpers += [h.replace('#', n) for h in helpers]
        for m, (t, value, text) in enumerate(r.sample(ELEMENTS, r.randrange(2, 4))):
            c, u, g = call.replace('#', n).replace('ARG', r.choice(ARGUMENTS)), f'fn u{n}{m}(x: {t}) String', f'g{n}{m}'
            full, open_ = result.format(t), result.format('@A')
            forms = [
                f'{u} {{ s: {full} = {c}\n{use} }}',
                f'fn {g}<@A>(x: @A) {open_} {{ {c} }}\n{u} {{ s := {g}(x)\n{use} }}',
                f'fn {g}(s: {full}, x: {t}) String {{ {use} }}\n{u} {{ {g}({c}, x) }}',
                f'fn {g}<@A>(x: @A) {{ s := {c}\n(s, x) }}\n{u.replace("x:", "y:")} {{ p: ({full}, {t}) = {g}(y)\n(s, x) := p\n{use} }}',
                f'fn {g}<@A>(x: @A) {open_} {{ s := {c}\ns }}\n{u} {{ s: {full} = {g}(x)\n{use} }}',
                f'{u} {{ w: Vector<{full}> = [{c}]\ns := w[0]\n{use} }}',
            ]
            self.uses.append(r.choice(forms))
            self.show(f'u{n}{m}({value})', shown.format(text))

    def program(self, k):
        """The program with its parts in some order. The last variant has two more modules."""
        r = random.Random(f'{self.r.random()}')

        def named(text):
            a, b = r.sample(PARAMETERS, 2)
            return re.sub('@A', a, re.sub('@B', b, text))
        helpers, uses = [named(h) for h in self.helpers], [named(u) for u in self.uses]
        top = ['one := [1]', 'by: Byte = 7']
        want = Rejected() if self.wrong else Ran(''.join(p + '\n' for p in self.printed))
        if k == 2:
            r.shuffle(helpers)
            r.shuffle(uses)
            names = ', '.join(sorted(h.split('(')[0].split('<')[0][3:] for h in helpers))
            use = 'use .types.{Holder, Pt}\n'
            return Program({
                'main': use + f'use .lib.{{{names}}}\n' + '\n'.join(uses + top + self.calls) + '\n',
                'lib': use + 'one := [1]\n' + '\n'.join('pub ' + h for h in helpers) + '\n',
                'types': TYPES.replace('type ', 'pub type ')}, want)
        parts = helpers + uses
        if k:
            r.shuffle(parts)
        cut = r.randrange(len(parts) + 1)
        return Program({'main': TYPES + '\n'.join(parts[:cut] + top + parts[cut:] + self.calls) + '\n'}, want)


def generate(seed):
    r = random.Random(f'inference {seed}')
    if seed % 2:
        told = ToldLater(r)
        annotated, later = told.programs()
        return [Program({'main': annotated}, Valid(rejectable=told.wrong)), Program({'main': later})]
    results = OpenResults(r)
    return [results.program(k) for k in range(3)]
