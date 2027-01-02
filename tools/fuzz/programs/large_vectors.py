"""Vectors of up to some ten thousand elements, cut, joined, grown and overwritten in random order.

Every result becomes a new version beside older ones, which later operations start from too.
Such vectors are trees whose shape depends on their history. After each step the program prints
a checksum of the new version, and at the end those of all versions, read in three ways."""
import random

from case import Program, Ran

# type -> (the element for an Int, the Int for an element, the model of the first)
ELEMENTS = {
    'Int': ('n', 'x', lambda n: n),
    'Float': ('n.to_float()', 'x.to_int()', lambda n: n),
    'Bool': ('n % 3 == 0', 'if x { 1 } else { 0 }', lambda n: int(n % 3 == 0)),
    'Byte': ('Byte.from_int(n % 256).unwrap_or(0)', 'x.to_int()', lambda n: n % 256),
    'String': ('"${n}"', 'x.len()', lambda n: len(str(n))),
    'Item': ('Item.{ n }', 'x.n', lambda n: n),
}
HEAD = '''type Item = .{ n: Int }
type X = TYPE
fn make(n: Int) X { MAKE }
fn read(x: X) Int { READ }
fn sum(v: Vector<X>) Int {
h := v.len()
for x in v { h = (h * 31 + read(x)) % 1000003 }
h
}
fn sum_by_index(v: Vector<X>) Int {
h := v.len()
for i in 0..v.len() { h = (h * 31 + read(v[i])) % 1000003 }
h
}
fn fresh(from: Int, n: Int) Vector<X> { collect i in 0..n { make(from + i) } }
fn grow(v: Vector<X>, from: Int, n: Int) Vector<X> {
for i in 0..n { v = .append(make(from + i)) }
v
}
fn shrink(v: Vector<X>, n: Int) Vector<X> {
for i in 0..n { v = .drop_last() }
v
}
fn stack(v: Vector<X>, from: Int, n: Int, up: Int, down: Int) Vector<X> {
old := v
for i in 0..n {
if i % (up + down) < up { v = .append(make(from + i)) } else { v = .drop_last() }
if i % 50 == 20 {
println("${sum(old)}")
old = v
}
}
println("${sum(old)}")
v
}
fn fill(v: Vector<X>, a: Int, b: Int, from: Int) Vector<X> {
for i in a..b { v[i] = make(from + i) }
v
}
fn swap(v: Vector<X>, i: Int, j: Int) Vector<X> {
x := v[i]
v[i] = v[j]
v[j] = x
v
}
'''


def checksum(v):
    h = len(v)
    for x in v:
        h = (h * 31 + x) % 1000003
    return h


class Case:
    def __init__(self, seed):
        self.r = random.Random(seed)
        self.type = self.r.choice(list(ELEMENTS))
        self.make = ELEMENTS[self.type][2]
        # Most sizes are near those at which the tree gets another level.
        self.most = self.r.choice([70, 90, 1500, 5000, 40000])
        # Such a program mostly appends to old versions.
        self.branches = self.r.random() < .4
        self.lines, self.printed, self.versions = [], [], []

    def number(self):
        return self.r.randrange(1000)

    def size(self, most):
        near = [n for full in (32, 64, 1024, 1056, 32768, 32800) for n in (full - 1, full, full + 1) if n <= most]
        return self.r.choice(near) if near and self.r.random() < .5 else self.r.randint(0, most)

    def fresh(self, most):
        a, n = self.number(), self.size(most)
        return f'fresh({a}, {n})', [self.make(a + i) for i in range(n)]

    def result(self, name, v):
        """An operation on the version `name`: its text and the new value."""
        r, n = self.r, len(v)
        if self.branches and r.random() < .7:
            m, a = r.choice([1, 1, 1, 2, 5]), self.number()
            if n + m <= self.most:
                texts = ''.join(f'.append(make({a + i}))' for i in range(m))
                return name + texts, v + [self.make(a + i) for i in range(m)]
        if self.branches and n > 34 and r.random() < .4:
            # Cuts the tree and keeps the last elements where they are.
            i = r.randint(1, n - 33)
            return f'{name}.slice({i}, {n})', v[i:]
        k = r.choice(['slice', 'slice', 'concat', 'concat', 'grow', 'shrink', 'stack', 'stack', 'fill', 'set', 'swap', 'same'])
        a = self.number()
        if k == 'concat':
            other, w = r.choice(self.versions) if r.random() < .7 else self.fresh(self.most // 3)
            if n + len(w) <= self.most:
                return f'{name}.concat({other})', v + w
        if k == 'grow' or n == 0:
            m = min(self.size(70), self.most)
            return f'grow({name}, {a}, {m})', v + [self.make(a + i) for i in range(m)]
        if k == 'shrink':
            m = r.randint(0, min(n, 70))
            return f'shrink({name}, {m})', v[:n - m]
        if k == 'stack' and n <= 5000:
            m, up, down = self.size(150), r.choice([1, 2, 40, 70]), r.choice([1, 2, 40, 70])
            w, old = list(v), list(v)
            for i in range(m):
                if i % (up + down) < up:
                    w.append(self.make(a + i))
                else:
                    w = w[:-1]
                if i % 50 == 20:
                    self.printed.append(f'{checksum(old)}\n')
                    old = list(w)
            self.printed.append(f'{checksum(old)}\n')
            return f'stack({name}, {a}, {m}, {up}, {down})', w
        i, j = sorted((r.randint(0, n), r.randint(0, n)))
        if k == 'fill':
            return f'fill({name}, {i}, {j}, {a})', v[:i] + [self.make(a + q) for q in range(i, j)] + v[j:]
        i, j = min(i, n - 1), min(j, n - 1)
        if k == 'set':
            return f'{name}.set_at({i}, make({a}))', v[:i] + [self.make(a)] + v[i + 1:]
        if k == 'swap':
            w = list(v)
            w[i], w[j] = v[j], v[i]
            return f'swap({name}, {i}, {j})', w
        if k == 'same':
            return name, v
        # Long pieces, so that versions do not all become short.
        i = r.choice([0, i, i // 8])
        j = r.choice([n, j, n - (n - j) // 8])
        return f'{name}.slice({i}, {max(i, j)})', v[i:max(i, j)]

    def step(self):
        old, v = self.r.choice(self.versions[-3:] if self.r.random() < (.2 if self.branches else .6) else self.versions)
        text, new = self.result(old, v)
        name = f'v{len(self.versions)}'
        self.lines.append(f'{name} := {text}')
        # An update of the new name must leave the old one alone.
        if new and self.r.random() < .4:
            i, a = self.r.randrange(len(new)), self.number()
            self.lines.append(f'{name}[{i}] = make({a})')
            new = new[:i] + [self.make(a)] + new[i + 1:]
        self.versions.append((name, new))
        self.show(f'sum({name})', checksum(new))

    def show(self, text, value):
        self.lines.append(f'println("${{{text}}}")')
        self.printed.append(f'{value}\n')

    def program(self):
        for _ in range(2):
            text, v = self.fresh(self.most if self.branches else self.most // 2)
            name = f'v{len(self.versions)}'
            self.lines.append(f'{name} := {text}')
            self.versions.append((name, v))
        for _ in range(self.r.randint(8, 60 if self.branches else 24)):
            self.step()
        for name, v in self.versions:
            self.show(f'sum({name}) + sum_by_index({name})', 2 * checksum(v))
            self.show(f'{name} == (collect x in {name} {{ x }})', 'true')
        make, read, _ = ELEMENTS[self.type]
        head = HEAD.replace('TYPE', self.type).replace('MAKE', make).replace('READ', read)
        body = '\n'.join(self.lines)
        # In a function or at the top level.
        text = f'fn run() Void {{\n{body}\n}}\nrun()' if self.r.random() < .7 else body
        return Program({'main': f'{head}{text}\n'}, Ran(''.join(self.printed)))


def generate(seed):
    return [Case(seed).program()]
