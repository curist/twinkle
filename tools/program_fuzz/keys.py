"""Generic functions that use their type parameters as keys.

The functions call each other, in circles too, from several modules, and pass on their parameter or a type made from it. The model follows every function with every type
it is used at. A program must be rejected if one of them uses a wrong type as a key. The
functions of the entry module count as used whether they are called or not, but a generic one
has no types then: only the functions without type parameters that it can reach count."""
import random
import re

from case import BEGIN, END, Program, Rejected, Valid

# `to_string` and `eq` of `Many` use the elements as keys.
TYPES = '''type R = .{ x: Int }
type E = { A, B }
type Box<T> = .{ v: T }
type Tree<T> = { Leaf, Node(T, Vector<Tree<T>>) }
type Many<T> = .{ items: Vector<T> }
type Rs = R
type Id = Int
fn to_string<T>(m: Many<T>) String { Set.from_vector(m.items).len().to_string() }
fn eq<T>(a: Many<T>, b: Many<T>) Bool { Set.from_vector(a.items).len() == Set.from_vector(b.items).len() }
fn size<T>(m: Many<T>) Int { d: Dict<T, Int> = Dict.new()
for i in m.items { d[i] = 1 }
d.len() }
fn mk_r() R { R.{ x: 1 } }
fn many<T>(x: T) Many<T> { Many.{ items: [x] } }
fn tree<T>(x: T) Tree<T> { .Node(x, [.Leaf]) }
fn box<T>(x: T) Box<T> { Box.{ v: x } }
fn show<S: Stringify>(s: S) Int { s.to_string().len() }
fn same<S: Eq>(s: S) Int { if s == s { 1 } else { 0 } }
fn apply<A>(a: A, f: fn(A) Int) Int { f(a) }
fn distinct<C: IndexRead<I>, I>(xs: C) Int { s := Set.new()
for x in xs { s = s.insert(x) }
s.len() }
'''
TYPE_NAMES = 'R E Box Tree Many Rs Id'.split()
HELPERS = 'to_string eq size mk_r many tree box show same apply distinct'.split()
VALUES = {'Int': '1', 'String': '"a"', 'Byte': "\"a\".utf8_bytes()[0]", 'Bool': 'true', 'Float': '1.5', 'R': 'mk_r()',
          'E': 'E.A'}
KEYS = ('Int', 'String', 'Byte')


def value(t):
    return VALUES[t] if isinstance(t, str) else made(t[0], value(t[1]))


def made(shape, x):
    return f'[{x}]' if shape == 'Vector' else f'{shape.lower()}({x})'


def filled(t, at):
    """The type `t` with `at` for its variable `T`."""
    return at if t == 'T' else t if t is None or isinstance(t, str) else (t[0], filled(t[1], at))


def depth(t):
    return 0 if isinstance(t, str) else 1 + depth(t[1])


class Case:
    def __init__(self, r):
        self.r = r
        self.count = r.randrange(2, 8)
        self.modules = ['main', 'a', 'b'][:r.randrange(1, 4)]
        self.home = [r.choice(self.modules) for _ in range(self.count)]
        # Some functions have no type parameter.
        self.generic = [r.random() < .8 for _ in range(self.count)]
        # How likely a type is one that cannot be a key.
        self.bad = r.choice([0, .05, .3])
        self.bodies = [self.body(i) for i in range(self.count)]
        # Modules in a circle cannot have top-level statements, so none imports `main`.
        self.tops = {m: self.top(m) if m == 'main' or len(self.modules) == 2 else [] for m in self.modules}

    def known(self):
        return self.r.choice(['Bool', 'Float', 'R', 'E'] if self.r.random() < self.bad else KEYS)

    def argument(self, i, grows, passes=True):
        """A value for a call in function `i`, or at top level: its text and type."""
        inside = passes and i is not None and self.generic[i] and self.r.random() < .8
        t = 'T' if inside else self.known()
        x = 'x' if inside else value(t)
        for _ in range(6 if grows else 0):
            if self.r.random() >= .25:
                break
            shape = self.r.choice(['Vector', 'Box', 'Tree', 'Many'])
            t, x = (shape, t), made(shape, x)
        return x, t

    def within_reach(self, module):
        return [j for j in range(self.count) if module == 'main' or self.home[j] != 'main']

    def body(self, i):
        return [self.item(i) for _ in range(self.r.randrange(1, 4))]

    def item(self, i, at='main'):
        """An expression of type `Int` in function `i`, or at the top level of `at`, and what it uses: pairs of a function and a type."""
        r = self.r
        reach = self.within_reach(self.home[i] if i is not None else at)
        kind = r.choice(['call'] * 5 * bool(reach) + ['hash', 'same', 'show', 'size', 'distinct', 'eq'])
        if kind == 'call':
            j = r.choice(reach)
            # A type that grew in a circle would have no end. The circles are inside of layers of
            # functions. A type grows only on the way to a higher layer, and none goes back down.
            step = 1 if i is None else j // 3 - i // 3
            x, t = self.argument(i, step > 0, step >= 0)
            n = '2' if i is None else 'n - 1'
            if not self.generic[j]:
                return f'f{j}({n})', [(j, None)]
            text = r.choice([f'f{j}({x}, {n})', f'[{x}].map(fn(y) {{ f{j}(y, {n}) }}).len()',
                             f'apply({x}, fn(y) {{ f{j}(y, {n}) }})', f'apply({x}, h{j})'])
            return text, [(j, t)]
        x, t = self.argument(i, r.random() < .3)
        if kind == 'hash':
            text = r.choice([f'Set.new().insert({x}).len()', f'Dict.new().set({x}, 1).len()',
                             f'Set.from_vector([{x}]).len()', f'apply({x}, fn(y) {{ Set.new().insert(y).len() }})'])
            return text, [('own key', t)]
        if kind == 'eq':
            return f'(if {x} == {x} {{ 1 }} else {{ 0 }})', [('same', t)]
        if kind == 'show':
            t, x = ('Many', t), made('Many', x)
            return r.choice([f'show({x})', f'{x}.to_string().len()', f'"${{{x}}}".len()']), [('show', t)]
        if kind == 'size':
            return f'{made("Many", x)}.size()', [('key', t)]
        if kind == 'distinct':
            return f'distinct([{x}])', [('key', t)]
        return f'same({x})', [('same', t)]

    def top(self, module):
        return [self.item(None, module) for _ in range(self.r.randrange(3))]

    def text(self, module):
        out = [f'println("{BEGIN}")'] if module == 'main' else []
        for i in range(self.count):
            if self.home[i] != module:
                continue
            uses = ' + '.join(text for text, _ in self.bodies[i])
            params, x = ('<T: Eq>', 'x: T, ') if self.generic[i] else ('', '')
            params = '<T>' if self.generic[i] and not self.compares(i) else params
            out.append(f'fn f{i}{params}({x}n: Int) Int {{ if n <= 0 {{ return 0 }}\n{uses} }}')
            if self.generic[i]:
                out.append(f'fn h{i}{params}(x: T) Int {{ f{i}(x, 0) }}')
        out += [f'v{module}{k} := {text}' for k, (text, _) in enumerate(self.tops[module])]
        return '\n'.join(out + ([f'println("{END}")'] if module == 'main' else [])) + '\n'

    def compares(self, i):
        """Whether the type parameter needs the bound `Eq`, here or for a function used here."""
        seen, todo = set(), [i]
        while todo:
            j = todo.pop()
            if j in seen or not self.generic[j]:
                continue
            seen.add(j)
            for _, uses in self.bodies[j]:
                for what, t in uses:
                    if 'T' in str(t).replace('Tree', ''):
                        if what == 'same':
                            return True
                        if isinstance(what, int):
                            todo.append(what)
        return False

    def is_wrong(self):
        # The checker sees the type of a key in the function itself, whether that is used or not.
        items = [item for items in self.bodies + list(self.tops.values()) for item in items]
        if any(what == 'own key' and t not in KEYS + ('T',) for _, uses in items for what, t in uses):
            return True
        roots = [use for m in self.modules for _, uses in self.tops[m] for use in uses]
        # So do the functions without type parameters that a generic one of the entry module can reach.
        reached, todo = set(), [i for i in range(self.count) if self.home[i] == 'main']
        while todo:
            i = todo.pop()
            if i not in reached:
                reached.add(i)
                todo += [w for _, uses in self.bodies[i] for w, _ in uses if isinstance(w, int)]
        roots += [(i, None) for i in reached if not self.generic[i]]
        # Closures are such functions too if they have no types with a type parameter.
        roots += [use for i in reached for text, uses in self.bodies[i] if 'fn(y)' in text
                  for use in uses if 'T' not in str(use[1]).replace('Tree', '')]
        seen, todo = set(), roots
        while todo:
            what, t = use = todo.pop()
            if use in seen:
                continue
            seen.add(use)
            if what in ('key', 'own key'):
                if t not in KEYS:
                    return True
            elif what in ('same', 'show'):
                # Only `Many` has methods of its own. Both use the elements as keys.
                if not isinstance(t, str):
                    todo.append(('key' if t[0] == 'Many' else what, t[1]))
            else:
                todo += [(w, filled(u, t)) for _, uses in self.bodies[what] for w, u in uses]
        return False

    def programs(self):
        want = Rejected() if self.is_wrong() else Valid()
        names = [f'f{i}' for i in range(self.count)] + [f'h{i}' for i in range(self.count) if self.generic[i]]
        files = {}
        for m in self.modules:
            text = public(self.text(m))
            words = set(re.findall(r'\w+', text))
            used = [name for name in TYPE_NAMES + HELPERS if name in words]
            lines = [f'use t.{{{", ".join(used)}}}'] if used else []
            for other in self.modules:
                if other == 'main':
                    continue
                own = [n for n in names if n in words and self.home[int(n[1:])] == other]
                if other != m and own:
                    lines.append(f'use {other}.{{{", ".join(own)}}}')
                elif other != m and m == 'main':
                    lines.append(f'use {other}')
            files[m] = '\n'.join(lines) + '\n' + text
        files['t'] = public(TYPES)
        return [Program(files, want)]


def public(text):
    return '\n'.join('pub ' + line if line.startswith(('fn ', 'type ')) else line for line in text.split('\n'))


def generate(seed):
    return Case(random.Random(seed)).programs()
