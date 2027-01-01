"""Programs of several modules.

Even seeds: functions without result annotations in modules that import each other. The same
functions in one module must do the same, for every way to distribute them, order of imports
and first module reached. Only some modules import the module of the type `Ou`; the others
get its values through results and use their methods and contracts.

Odd seeds: modules with functions, values and types of the same names. Each prints where its
names lead, which the model works out from the rules of docs/spec.md, 8.2 and 9."""
import collections
import random
import re

from case import BEGIN, END, Program, Ran, Rejected, Valid

SHARED = 'type Pt = .{ a: Int, b: String }\ntype Box<T> = .{ v: T, n: Int }\n'
OUTER = '''type Ou = .{ k: Int, t: Int }
fn mk_ou(n: Int) { Ou.{ k: n, t: 0 } }
fn get(o: Ou) { o.k * 2 }
fn twice(o: Ou) { Ou.{ k: o.k + o.k, t: 1 } }
fn wrap(o: Ou) { mk_gu(o) }
fn to_string(o: Ou) { "Ou${o.get()}" }
fn eq(a: Ou, b: Ou) Bool { a.k == b.k }
fn compare(a: Ou, b: Ou) Order { b.k.compare(a.k) }
fn iter(o: Ou) Iterator<Int> { Iterator.unfold(0, fn(i) { if i < o.k { .Yield(i, i + 1) } else { .Done } }) }
type Gu<T> = .{ v: T, w: Int }
fn mk_gu<T>(x: T) { Gu.{ v: x, w: 5 } }
fn first<T>(g: Gu<T>) { g.v }
fn many<T>(g: Gu<T>) { [g.v, g.v] }
'''
# Each is in one module of the cycle. Those for `ou`, `gu` and `Hold` import the module of `Ou`.
HELPERS = {
    'ou': 'fn ou(n: Int) { mk_ou(n) }',
    'gu': 'fn gu<T>(x: T) { mk_gu(x) }',
    'id': 'fn id<T>(x: T) T { x }',
    'walk': 'fn walk<C: IntoIterator<Int>>(c: C) Int { s := 0\nfor x in c { s = s + x }\ns }',
    'Hold': 'type Hold = .{ o: Ou }',
    'hold': 'fn hold(n: Int) @Hold { .{ o: mk_ou(n) } }',
    'held': 'fn held(h: @Hold) Int { h.o.get() + h.o.twice().k }',
}
LEAVES = ['Int', 'String', 'Bool', 'Pt', 'Ou']


def shown(t, x):
    """An interpolation that prints something of a value of the type."""
    if isinstance(t, str):
        return {'Pt': f'${{{x}.b}}', 'Ou': f'${{{x}}} ${{{x}.get()}}'}.get(t, f'${{{x}}}')
    return {'Vector': f'${{{x}.len()}}', 'Option': f'${{{x}.is_none()}}', 'Box': f'${{{x}.n}}',
            'Pair': '' + shown(t[1], f'{x}._0'), 'Dict': f'${{{x}.len()}}', 'Gu': f'${{{x}.w}}'}[t[0]]


class Unannotated:
    """Functions f0, f1, .. that take a number and call each other with a smaller one."""

    def __init__(self, r):
        self.r = r
        count = r.randrange(3, 8)
        self.careless = r.random() < .2    # may put a value of another type somewhere
        self.wrong = False                 # has done so
        self.types = ['never' if r.random() < .1 else self.type(2) for _ in range(count)]
        self.functions = [self.function(i) for i in range(count)]
        used = r.sample(range(count), min(count, 4))
        used.sort(key=lambda i: self.types[i] == 'never')      # nothing runs after those
        uses = [self.use(i, n) for n, i in enumerate(used)]
        self.main = '\n'.join([f'println("{BEGIN}")'] + uses + [f'println("{END}")'])

    def type(self, depth):
        r = self.r
        if depth == 0 or r.random() < .5:
            return r.choice(LEAVES)
        kind = r.choice(['Vector', 'Option', 'Box', 'Dict', 'Gu', 'Pair'])
        return (kind, self.type(depth - 1)) + ((self.type(depth - 1),) if kind == 'Pair' else ())

    def expr(self, t, depth=2, receiver=False):
        """With `receiver`, a method or a contract of the value is needed. `Never` has none
        but those for printing and comparing, so no call that never returns may decide it."""
        r = self.r
        if self.careless and r.random() < .05:
            other = self.type(1)
            self.wrong = self.wrong or other != t
            t = other
        known = [i for i, have in enumerate(self.types) if have == t]
        # Not often, because nothing is printed after such a call.
        if t == 'never' or not receiver and r.random() < .1:
            known += [i for i, have in enumerate(self.types) if have == 'never']
        if t == 'never':
            return r.choice([f'@f{i}(n - 1)' for i in known] + ['error("end")'])
        k = r.random()
        if known and depth and k < .5:
            i = r.choice(known)
            call = f'@f{i}(n - 1)'
            return r.choice([call, call, call, f'@id({call})', f'{{ g := @f{i}\ng(n - 1) }}', f'{{ x := {call}\nx }}',
                             f'[{call}][0]', f'if n > 2 {{ {call} }} else {{ {self.expr(t, 0, receiver)} }}'])
        inner = lambda t, needed=receiver: self.expr(t, max(depth - 1, 0), needed)
        if depth and k < .75 and t in LEAVES and t != 'Pt':
            ou = inner('Ou', True)
            return r.choice({
                'Int': [f'{ou}.get()', f'{ou}.k', f'@walk({ou})', '@held(@hold(n))', f'{ou}.wrap().v.get()',
                        f'{inner(("Gu", "Int"), True)}.first()'],
                'String': [f'"${{{ou}}}"', f'"${{[{ou}]}}"', f'"${{{ou}.wrap().first()}}"',
                           f'{inner(("Gu", "String"), True)}.many()[1]'],
                'Bool': [f'{ou} == {ou}', f'{ou} < {inner("Ou")}', f'[{ou}] == [{inner("Ou")}]'],
                'Ou': [f'{ou}.twice()', f'{ou}.wrap().many()[0]', f'{inner(("Gu", "Ou"), True)}.first()'],
            }[t])
        if isinstance(t, str):
            return {'Int': r.choice(['1', 'n', 'n + 1']), 'String': r.choice(['"a"', '"n${n}"']), 'Bool': 'n > 1',
                    'Pt': 'Pt.{ a: n, b: "p" }', 'Ou': '@ou(n)'}[t]
        part, empty = inner(t[1]), r.random() < .15
        return {
            'Vector': '[]' if empty else r.choice([f'[{part}, {part}]', f'[{part}].append({inner(t[1])})']),
            'Option': 'Option.None' if empty else f'Option.Some({part})',
            'Box': f'Box.{{ v: {part}, n: n }}',
            'Dict': 'Dict.new()' if empty else f'{{ d := Dict.new()\nd["k"] = {part}\nd }}',
            'Gu': f'@gu({part})',
            'Pair': f'({part}, {inner(t[-1])})',
        }[t[0]]

    def function(self, i):
        r, t = self.r, self.types[i]
        value, end = self.expr(t), self.expr(t, 0)
        if t == 'never':
            body = r.choice([value, f'if n < 0 {{ error("end") }} else {{ {value} }}'])
        else:
            body = r.choice([value, f'if n < 0 {{ {end} }} else {{ {value} }}', f'if n < 0 {{ return {end} }}\n{value}',
                             f'if n < 0 {{ error("end") }} else {{ {value} }}',
                             f'case n < 0 {{ true => {end}, false => {value} }}'])
            # A call of a method on its own result does not tell the type; this does.
            body = f'if n < -8 {{ return {end} }}\n{body}'
        return f'fn f{i}(n: Int) {{\nif n < -9 {{ error("deep") }}\n{body}\n}}'

    def use(self, i, n):
        t, call = self.types[i], f'@f{i}({self.r.randrange(4)})'
        if t == 'never':
            return f'x{n}: Int = {call}\nprintln("${{x{n}}}")'
        if self.r.random() < .5:
            return f'fn go{n}() {{ y := {call}\nprintln("{n} {shown(t, "y")}") }}\ngo{n}()'
        return f'x{n} := {call}\nprintln("{n} {shown(t, f"x{n}")}")'

    def in_one(self):
        text = '\n'.join(list(HELPERS.values()) + self.functions + [self.main])
        return Program({'main': SHARED + OUTER + text.replace('@', '') + '\n'},
                       Valid(('end', 'deep'), rejectable=self.wrong))

    def spread(self):
        """The functions in modules m0, m1, .. of an import cycle."""
        r = self.r
        modules = [f'm{i}' for i in range(r.randrange(2, 5))]
        parts = {f'f{i}': text for i, text in enumerate(self.functions)} | HELPERS
        where = {name: r.choice(modules) for name in parts}
        home = r.choice(modules + ['outer'])          # of the type Ou
        bare = r.random() < .5                        # import names, not modules

        def linked(text, me):
            """Turns `@name` into a name of this module or of an imported one."""
            used = collections.defaultdict(set)

            def name(m):
                at = where[m[1]]
                if at == me:
                    return m[1]
                used[at].add(m[1])
                return m[1] if bare else f'{at}.{m[1]}'
            return re.sub(r'@(\w+)', name, text), used

        def assembled(uses, text):
            uses.append('use .shared.{Box, Pt}')
            r.shuffle(uses)
            return '\n'.join(uses) + '\n' + text + '\n'

        def use(module, names):
            return f'use .{module}.{{{", ".join(sorted(names))}}}' if bare and names else f'use .{module}'
        files = {'shared': SHARED.replace('type ', 'pub type ')}
        public = re.sub(r'^(type|fn) ', r'pub \1 ', OUTER, flags=re.M)
        for n, me in enumerate(modules):
            text, used = linked('\n'.join('pub ' + parts[p] for p in parts if where[p] == me), me)
            after = modules[(n + 1) % len(modules)]
            uses = [use(m, used[m]) for m in sorted({*used, after})]
            if me == home:
                text += '\n' + public
            elif me in (where['ou'], where['gu'], where['Hold'], where['hold']):
                text = re.sub(r'\b(mk_|Ou\b)', home + r'.\1', text)
                if f'use .{home}' not in uses:
                    uses.append(f'use .{home}')
            files[me] = assembled(uses, text)
        if home == 'outer':
            files['outer'] = public
        text, used = linked(self.main, 'main')
        uses = [use(m, used[m]) for m in sorted(used)]
        # The first import that leads into the cycle decides on the order of its modules.
        uses += [f'use .{m}' for m in modules if m not in used and r.random() < .5]
        files['main'] = assembled(uses, text)
        return Program(files)


# `print`, `error` and `range` are functions of the prelude, the last two known to the compiler.
NAMES = ['get', 'size', 'len', 'print', 'value', 'error', 'range']

# Ways to give a value of the type `T` of the module `@` the name of that module.
HIDDEN = [
    '{ @ := @.mk()\n@.n = 4\nprintln("ME ${@.n} ${@.name()}") }',
    'for @ in [@.mk().with(4)] { println("ME ${@.n} ${@.name()}") }',
    'println([@.mk().with(4)].map(fn(@) { "ME ${@.n} ${@.name()}" })[0])',
    'println(case Option.Some(@.mk().with(4)) { .Some(@) => "ME ${@.n} ${@.name()}", .None => "" })',
    'println({ f := fn(@: @.T) { "ME ${@.n} ${@.name()}" }\nf(@.mk().with(4)) })',
]


class SameNames:
    """Modules a, b, c, .. that declare some of NAMES and a type, and import from each other."""

    def __init__(self, r):
        self.r = r
        self.modules = 'abcd'[:r.randrange(2, 5)]
        self.values = {}       # module -> name -> (is a function, public)
        self.cyclic = r.random() < .6
        for m in self.modules:
            names = r.sample(NAMES, r.randrange(1, 5))
            # A value cannot be read in an import cycle before its module has run.
            self.values[m] = {n: (self.cyclic or r.random() < .6, r.random() < .8) for n in names}
        self.wrong = False
        self.uses, self.shows, self.lines = {}, {}, {}
        for m in self.modules:
            self.connect(m)

    def connect(self, me):
        r = self.r
        others = [m for m in self.modules if m != me and (self.cyclic or m > me)]
        whole = [m for m in others if r.random() < .7]
        taken, uses = {}, [f'use {m}' for m in whole]
        for m in others:
            public = [n for n, (_, public) in self.values[m].items() if public]
            names = [n for n in public if r.random() < .4]
            entries = []
            for n in names:
                name = n
                if n in taken:
                    if r.random() < .97:
                        name = f'{m}_{n}'
                    else:
                        self.wrong = True      # one name from two modules
                taken[name] = (m, n)
                entries.append(n if name == n else f'{n} as {name}')
            if entries:
                uses.append(f'use {m}.{{{", ".join(entries)}}}')
        self.uses[me] = uses
        call = lambda text, m, n: text + ('()' if self.values[m][n][0] else '')
        shows, lines = [], []

        def show(text, m, n):
            shows.append(f'println("{me} ${{{text}}}")')
            lines.append(f'{me} {m}.{n}')
        for n in self.values[me]:
            show(call(n, me, n), me, n)
        for name, (m, n) in taken.items():
            if name not in self.values[me]:      # an own name hides an imported one
                show(call(name, m, n), m, n)
        for m in whole:
            for n, (_, public) in self.values[m].items():
                if public:
                    show(call(f'{m}.{n}', m, n), m, n)
            # A type of the same name in every module. Its methods come with the value.
            shows.append(f'println("{me} ${{{m}.mk().name()}} ${{{m}.mk()}} ${{{m}.mk() == {m}.mk()}} ${{[{m}.mk()].map(fn(t) {{ t.name() }})}}")')
            lines.append(f'{me} T{m} text{m} {"false" if m == "b" else "true"} ["T{m}"]')
            if r.random() < .5:
                shows.append(r.choice(HIDDEN).replace('@', m).replace('ME', me))
                lines.append(f'{me} 4 T{m}')
            if r.random() < .03:
                shows.append(f'println({m}.mk().secret())')
                self.wrong = True
        self.shows[me], self.lines[me] = shows, lines

    def text(self, me):
        parts = []
        for n, (function, public) in self.values[me].items():
            word = 'pub ' if public else ''
            parts.append(f'{word}fn {n}() String {{ "{me}.{n}" }}' if function else f'{word}{n} := "{me}.{n}"')
        parts += ['pub type T = .{ n: Int }', 'pub fn mk() T { .{ n: 1 } }', 'pub fn n() Int { 0 }',
                  'pub fn with(t: T, n: Int) T { .{ n } }', f'pub fn name(t: T) String {{ "T{me}" }}',
                  f'fn secret(t: T) String {{ "secret{me}" }}', f'fn to_string(t: T) String {{ "text{me}" }}',
                  f'fn eq(x: T, y: T) Bool {{ {"false" if me == "b" else "true"} }}']
        shows = '\n'.join(self.shows[me])
        parts.append(f'pub fn show() Void {{\n{shows}\n}}')
        self.r.shuffle(parts)
        uses = self.uses[me][:]
        self.r.shuffle(uses)
        return '\n'.join(uses + parts) + '\n'

    def program(self):
        """Other orders of imports and declarations, and another first module."""
        order = list(self.modules)
        self.r.shuffle(order)
        files = {m: self.text(m) for m in self.modules}
        files['main'] = '\n'.join([f'use {m}' for m in order] + [f'{m}.show()' for m in order]) + '\n'
        printed = ''.join(line + '\n' for m in order for line in self.lines[m])
        if self.r.random() < .5:
            m = self.r.choice(order)
            files['main'] += f'{m} := {m}.mk().with(4)\nfn last() {{ println("${{{m}.n}} ${{{m}.name()}}") }}\nlast()\n'
            printed += f'4 T{m}\n'
        return Program(files, Rejected() if self.wrong else Ran(printed))


def generate(seed):
    r = random.Random(f'modules {seed}')
    if seed % 2:
        names = SameNames(r)
        return [names.program() for _ in range(3)]
    functions = Unannotated(r)
    return [functions.in_one()] + [functions.spread() for _ in range(3)]
