#!/usr/bin/env python3
"""Random programs that build vectors with `collect` and with loops that append, checked
against a list model.

    collecting.py NEW.wasm REFERENCE.wasm FIRST_SEED LAST_SEED

Bodies skip elements, stop, return, wait in a task, build other vectors and capture
variables. The result is then written, resized and shared.
"""
import os
import random
import sys
from concurrent.futures import ThreadPoolExecutor

sys.dont_write_bytecode = True
from modes import OUT, modes, run

MODES = modes(sys.argv[1], sys.argv[2])
seeds = range(int(sys.argv[3]), int(sys.argv[4]))
ELEMENTS = {
    'Int': ('i', 'x', lambda i: i),
    'Bool': ('i % 3 == 0', 'if x { 1 } else { 0 }', lambda i: int(i % 3 == 0)),
    'Float': ('i.to_float() / 2.0', '(x * 2.0).to_int()', lambda i: i),
    'Byte': ('Byte.from_int(i % 256).unwrap()', 'x.to_int()', lambda i: i % 256),
    'String': ('"${i}"', 'Int.from_string(x).unwrap()', lambda i: i),
}
HEAD = """fn elem(i: Int) ELEM { TO }
fn num(x: ELEM) Int { FROM }
fn dg(xs: Vector<ELEM>) Int {
  s := xs.len()
  for x in xs { s = (s * 31 + num(x)) % 1000003 }
  s
}
fn add(xs: Vector<ELEM>, x: ELEM) Vector<ELEM> { xs.append(x) }
fn below(i: Int, n: Int) Int? { if i < n { .Some(i) } else { .None } }
"""


def digest(xs):
    s = len(xs)
    for x in xs:
        s = (s * 31 + x) % 1000003
    return s


class Leave(Exception):
    """What the function returns early."""


class Function:
    """One function that returns a vector, as text and as a model."""

    def __init__(self, r, elem):
        self.r, self.elem, self.names, self.optional = r, elem, 0, r.random() < .5

    def name(self):
        self.names += 1
        return f'v{self.names}'

    def loop(self, depth, outer):
        """A loop that builds a vector: its lines, and a function from the outer index."""
        r = self.r
        v, i, j = self.name(), self.name(), self.name()
        n, k = r.choice([0, 1, 2, 7, 8, 9, 31, 32, 33, 40, 64, 65, 130] if depth == 0 else [0, 1, 3, 9, 33]), r.randrange(200)
        start = f'{outer} + {k}' if outer else f'{k}'
        appends = r.random() < .4
        lines, steps = [], []
        for _ in range(r.randrange(4)):
            c, m, at = r.randrange(8), r.randrange(2, 9), r.randrange(60)
            if c == 0:
                lines.append(f'if ({i} + {start}) % {m} == 0 {{ continue }}')
                steps.append(lambda a, x, w, m=m: 'continue' if x % m == 0 else None)
            elif c == 1:
                lines.append(f'if {i} == {at} {{ break }}')
                steps.append(lambda a, x, w, at=at: 'break' if a == at else None)
            elif c == 2 and r.random() < .5:
                early = f'[elem({i}), elem({at})]'
                lines.append(f'if {i} == {at} {{ return {f".Some({early})" if self.optional else early} }}')

                def leave(a, x, w, at=at):
                    if a == at:
                        raise Leave([self.elem(a), self.elem(at)])
                steps.append(leave)
            elif c == 3 and self.optional:
                lines.append(f'_ := try below({i}, {at + 30})')

                def stop(a, x, w, at=at):
                    if a >= at + 30:
                        raise Leave(None)
                steps.append(stop)
            elif c == 4 and depth < 2:
                inner, name, model = self.loop(depth + 1, i)
                lines += inner + [f'{j} = ({j} + dg({name})) % 1000']
                steps.append(lambda a, x, w, model=model: w.append(digest(model(a))))
            elif c == 5:
                lines.append(f'if {i} % 8 == {m} {{ Task.yield() }}')
            elif c == 6:
                f = self.name()
                lines.append(f'{f} := fn() Int {{ {i} * {m} }}\n    {j} = ({j} + {f}()) % 1000')
                steps.append(lambda a, x, w, m=m: w.append(a * m))
        value = f'elem({i} + {start} + {j})'
        if appends:
            head = [f'{v}: Vector<ELEM> = []', f'for {i} in 0..{n} {{']
            tail = [f'{v} = {v}.append({value})' if r.random() < .6 else f'{v} = add({v}, {value})']
        else:
            head, tail = [f'{v} := collect {i} in 0..{n} {{'], [value]

        def model(o):
            out = []
            for a in range(n):
                x, w, end = a + (o or 0) + k, [], None
                j = 0
                for s in steps:
                    end = s(a, x, w)
                    while w:
                        j = (j + w.pop(0)) % 1000
                    if end in ('continue', 'break'):
                        break
                if end == 'break':
                    break
                if end != 'continue':
                    out.append(self.elem(x + j))
            return out
        return head + [f'  {t}' for t in [f'{j} := 0'] + lines + tail] + ['}'], v, model

    def text(self, name):
        lines, v, model = self.loop(0, None)
        result = 'Vector<ELEM>?' if self.optional else 'Vector<ELEM>'
        end = f'.Some({v})' if self.optional else v
        try:
            want = model(None)
        except Leave as e:
            want = e.args[0]
        return f'fn {name}() {result} {{\n  ' + '\n  '.join(lines + [end]) + '\n}\n', want


def used(r, elem, name, optional, want):
    """Lines that use the vector a function returned, and what they print."""
    if want is None:
        return [f'println("${{{name}().is_none()}}")'], ['true']
    a, b = f'{name}_a', f'{name}_b'
    out = [f'{a} := {name}()' + ('.unwrap()' if optional else ''), f'{b} := {a}']
    first, second = list(want), list(want)
    lines = []
    for _ in range(r.randrange(8)):
        p, xs = r.choice([(a, first), (b, second)])
        k, c = r.randrange(500), r.randrange(4)
        if c == 0 and xs:
            i = r.choice([0, len(xs) - 1])
            xs[i] = elem(k)
            out.append(f'{p}[{i}] = elem({k})')
        elif c == 1 and xs:
            xs.pop()
            out.append(f'{p} = .drop_last()')
        elif c == 2:
            xs.append(elem(k))
            out.append(f'{p} = .append(elem({k}))')
        else:
            out.append(f'println("${{dg({p})}}")')
            lines.append(str(digest(xs)))
    out.append(f'println("${{dg({a})}} ${{dg({b})}} ${{{a} == {b}}}")')
    lines.append(f'{digest(first)} {digest(second)} {str(first == second).lower()}')
    return out, lines


def one(seed):
    r = random.Random(seed)
    ty = list(ELEMENTS)[seed % len(ELEMENTS)]
    to, back, elem = ELEMENTS[ty]
    src, body, want = HEAD.replace('{ TO }', '{ ' + to + ' }').replace('FROM', back), [], []
    for t in range(12):
        f = Function(r, elem)
        text, result = f.text(f'f{t}')
        src += text
        lines, printed = used(r, elem, f'f{t}', f.optional, result)
        body += lines
        want += printed
    # Other tasks build vectors at the same time.
    src += 'fn main() Void {\n  ' + '\n  '.join(body) + '\n}\n'
    src += 'other := Task.spawn(main)\nmain()\nother.await()\n' if r.random() < .3 else 'main()\n'
    twice = 'other.await' in src
    path = f'{OUT}/collecting_{seed}.tw'
    with open(path, 'w') as f:
        f.write(src.replace('ELEM', ty))
    problems = []
    for mode, how in MODES.items():
        code, out, err = run(path, *how)
        got, expected = out.splitlines(), want
        if twice:
            got, expected = sorted(got), sorted(want + want)
        if code != 0 or got != expected:
            differ = [(i, a, b) for i, (a, b) in enumerate(zip(expected, got)) if a != b][:2]
            problems.append(f'{seed} {mode} differs, exit {code}: {differ} {err[-300:]}')
    if not problems:
        os.remove(path)
    return problems


bad = 0
with ThreadPoolExecutor(4) as ex:
    for problems in ex.map(one, seeds):
        for p in problems:
            print(p)
            bad += 1
print('programs', len(seeds), 'problems', bad)
sys.exit(bad > 0)
