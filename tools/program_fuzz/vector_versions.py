"""Vectors of references whose versions go apart in one function, one or more elements at a time.

Two variables or fields of a record have the same version, and either is made longer or shorter
afterwards. The versions pass through tuples, helpers, closures, a list and loops on the way. The
program prints checksums of versions in between, and at the end those of all that are left."""
import random

from case import Program, Ran

# type -> (the element for the Int n, the Int for the element x)
ELEMENTS = {
    'String': ('"${n}"', 'Int.from_string(x).unwrap()'),
    'Item': ('Item.{ n }', 'x.n'),
    'Int?': ('.Some(n)', 'x.unwrap()'),
    'Vector<Int>': ('[n, 1]', 'x[0]'),
}
HEAD = '''type Item = .{ n: Int }
type X = TYPE
type R = .{ p: Vector<X>, q: Vector<X> }
fn make(n: Int) X { MAKE }
fn read(x: X) Int { READ }
fn sum(v: Vector<X>) Int {
h := v.len()
for x in v { h = (h * 31 + read(x)) % 1000003 }
h
}
fn grow(v: Vector<X>, n: Int) Vector<X> { v.append(make(n)) }
fn shrink(v: Vector<X>) Vector<X> { v.drop_last() }
fn with_longer(v: Vector<X>, n: Int) (Vector<X>, Vector<X>) {
w := v.append(make(n))
(v, w)
}
fn with_shorter(v: Vector<X>) (Vector<X>, Vector<X>) {
w := v.drop_last()
(v, w)
}
'''
# How a vector of `size` elements begins. Each way makes another kind of tree.
STARTS = [
    '{v} := collect i in 0..{size} {{ make(i) }}',
    '{v}: Vector<X> = []\nfor i in 0..{size} {{ {v} = .append(make(i)) }}',
    '{v}: Vector<X> = []\nfor i in 0..{size} {{ {v} = grow({v}, i) }}',
    '{v}: Vector<X> = []\nfor i in 0..{size} {{\n{v} = .append(make(i))\nif read({v}[i]) != i {{ error("lost") }}\n}}',
]
# On both sides of the lengths at which the tail is full or the tree gets another level.
SIZES = [0, 1, 3, 31, 32, 33, 34, 64, 65, 1024, 1055, 1056, 1057, 1058, 1090]
VARIABLES = ['a', 'b', 'c']
PLACES = VARIABLES + ['r.p', 'r.q']


def checksum(v):
    h = len(v)
    for n in v:
        h = (h * 31 + n) % 1000003
    return h


class Case:
    def __init__(self, seed):
        self.r = random.Random(seed)
        self.type = self.r.choice(list(ELEMENTS))
        self.names = 0
        # The value of each place is a list that is never changed, only replaced.
        self.now = dict.fromkeys(PLACES, [])
        self.kept, self.printed = [], []

    def number(self):
        return self.r.randrange(1000)

    def name(self):
        self.names += 1
        return f'x{self.names}'

    def show(self, place):
        self.printed.append(checksum(self.now[place]))
        return f'println("${{sum({place})}}")'

    def update(self):
        """Makes the version of a place from its own or from that of another."""
        r, now, n = self.r, self.now, self.number()
        x = r.choice(PLACES)
        y = x if r.random() < .6 else r.choice(PLACES)
        v = now[y]
        k = r.choice(['append', 'append', 'drop', 'drop', 'grow', 'shrink', 'same', 'set'])
        if k == 'set' and now[x]:
            i = r.choice([0, len(now[x]) - 1, r.randrange(len(now[x]))])
            now[x] = now[x][:i] + [n] + now[x][i + 1:]
            return f'{x}[{i}] = make({n})'
        text, now[x] = {
            'append': (f'{y}.append(make({n}))', v + [n]),
            'grow': (f'grow({y}, {n})', v + [n]),
            'drop': (f'{y}.drop_last()', v[:-1]),
            'shrink': (f'shrink({y})', v[:-1]),
        }.get(k, (y, v))
        return f'{x} = {text}'

    def keep(self):
        """Puts a version into the list, or takes one out that has been there."""
        x = self.r.choice(PLACES)
        if self.kept and self.r.random() < .5:
            i = self.r.randrange(len(self.kept))
            self.now[x] = self.kept[i]
            return f'{x} = kept[{i}]'
        self.kept.append(self.now[x])
        return f'kept = .append({x})'

    def pair(self):
        """A helper gives back its argument and the next version of it."""
        x, y = self.r.sample(PLACES, 2)
        z, n, one, two = self.r.choice(PLACES), self.number(), self.name(), self.name()
        v = self.now[z]
        call, w = self.r.choice([(f'with_longer({z}, {n})', v + [n]), (f'with_shorter({z})', v[:-1])])
        self.now[x], self.now[y] = v, w
        return f'({one}, {two}) := {call}\n{x} = {one}\n{y} = {two}'

    def closure(self):
        """A closure keeps the version that a variable has when it is made."""
        x, f = self.r.choice(VARIABLES), self.name()
        v, n = self.now[x], self.number()
        text, self.now[x] = self.r.choice([(f'append(make({n}))', v + [n]), ('drop_last()', v[:-1])])
        self.printed.append(checksum(v))
        return f'{f} := fn() {{ sum({x}) }}\n{x} = .{text}\nprintln("${{{f}()}}")'

    def loop(self):
        """A stack that goes up and down, and gives its version to another place now and then."""
        r, now, n = self.r, self.now, self.number()
        x, y = r.sample(PLACES, 2)
        rounds, every, drops = r.randint(1, 80), r.choice([1, 5, 33]), r.choice([1, 2, 3])
        shorter = r.choice([f'shrink({x})', f'{x}.drop_last()'])
        for i in range(rounds):
            now[x] = now[x] + [n + i]
            if i % every == 0:
                now[y] = now[x]
            if i % drops == 0:
                now[x] = now[x][:-1]
        return (f'for i in 0..{rounds} {{\n{x} = {x}.append(make({n} + i))\nif i % {every} == 0 {{ {y} = {x} }}\n'
                f'if i % {drops} == 0 {{ {x} = {shorter} }}\n}}')

    def shorten(self):
        x, n = self.r.choice(PLACES), self.r.randint(1, 80)
        self.now[x] = self.now[x][:max(0, len(self.now[x]) - n)]
        return f'for _ in 0..{n} {{ {x} = {x}.drop_last() }}'

    def over_itself(self):
        """A loop goes over the elements that the vector had when the loop began."""
        x, n = self.r.choice(PLACES), self.number()
        v = w = self.now[x]
        most = len(v) + self.r.randint(0, 40)
        for e in v:
            w = w + [e]
            if len(w) > most:
                break
            w = w[:-1] + [n]
        self.now[x] = w
        return (f'for e in {x} {{\n{x} = {x}.append(e)\nif {x}.len() > {most} {{ break }}\n'
                f'{x} = {x}.drop_last().append(make({n}))\n}}')

    def program(self):
        r = self.r
        size, start = r.choice(SIZES), r.choice(STARTS)
        make, read = ELEMENTS[self.type]
        lines = ['fn run() {']
        for v in VARIABLES:
            lines.append(start.format(v=v, size=size))
            self.now[v] = list(range(size))
        lines.append('r := R.{ p: [], q: [] }\nkept: Vector<Vector<X>> = []')
        steps = [self.update] * 9 + [self.keep, self.keep, self.pair, self.pair, self.closure, self.loop,
                                     self.shorten, self.over_itself]
        for _ in range(r.randint(30, 70)):
            lines.append(r.choice(steps)())
            if r.random() < .5:
                lines.append(self.show(r.choice(PLACES)))
        lines += [self.show(place) for place in PLACES]
        lines.append('for v in kept { println("${sum(v)}") }\n}\nrun()')
        self.printed += [checksum(v) for v in self.kept]
        head = HEAD.replace('TYPE', self.type).replace('MAKE', make).replace('READ', read)
        return Program({'main': head + '\n'.join(lines) + '\n'}, Ran(''.join(f'{n}\n' for n in self.printed)))


def generate(seed):
    return [Case(seed).program()]
