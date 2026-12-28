#!/usr/bin/env python3
"""Random programs that build vectors with `collect` and with loops that append, checked
against a list model.

    collecting.py NEW.wasm REFERENCE.wasm FIRST_SEED LAST_SEED

Bodies skip elements, stop, return, wait in a task, build other vectors and capture
variables. Loops that append do so in some rounds only, more than once, in inner loops and to a
vector that has elements already, and may fill two vectors. Some are left
from within, before or after they append. Inner loops and their vectors are
in the body of the outer one or in its branches. Vectors built in a loop are kept, and written and read
after it. The result is then written, resized and shared.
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
    'Int?': ('if i % 4 == 0 { .None } else { .Some(i) }', 'x.unwrap_or(0)', lambda i: 0 if i % 4 == 0 else i),
    'Vector<Int>': ('[i, i + 1]', 'x[0]', lambda i: i),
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
        self.printed = []

    def name(self):
        self.names += 1
        return f'v{self.names}'

    def loop(self, depth, outer):
        """A loop that builds a vector: its lines, and a function from the outer index."""
        r = self.r
        v, i, j = self.name(), self.name(), self.name()
        # A finished vector takes over a full array, so the lengths where one is full matter most.
        n, k = r.choice([0, 1, 2, 7, 8, 9, 31, 32, 33, 40, 64, 65, 130] if depth == 0 else [0, 1, 3, 8, 8, 9, 32, 33]), r.randrange(200)
        start = f'{outer} + {k}' if outer else f'{k}'
        appends = r.random() < .6
        inside, before, after = [], [], []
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
                inner.append(f'{j} = ({j} + dg({name})) % 1000')
                rounds = None
                if r.random() < .6:
                    rows, put, at = self.name(), r.randrange(500), r.choice([0, 1, 7])
                    inner.append(f'{rows} = .append({name})')
                    before.append(f'{rows}: Vector<Vector<ELEM>> = []')
                    after += [f'for {rows}_i in 0..{rows}.len() {{',
                              f'  row := {rows}[{rows}_i]',
                              f'  if row.len() > {at} {{ row[{at}] = elem({put} + {rows}_i) }}',
                              f'  println("${{dg(row)}} ${{dg({rows}[{rows}_i])}}")', '}',
                              f'for row in {rows} {{ println("${{dg(row)}}") }}']
                    rounds = []
                    inside.append((rounds, put, at))
                # Where the inner loop and its vector are: in the body itself or in a branch.
                there = r.randrange(4)
                on = f'({i} + {start}) % {m}'
                if there == 1:
                    inner = [f'if {on} != 0 {{'] + inner + ['}']
                elif there == 2:
                    inner = [f'if {on} == 0 {{ {j} = {j} + 1 }} else {{'] + inner + ['}']
                elif there == 3:
                    inner = [f'case {on} {{', f'0 => {{ {j} = {j} + 1 }},', '_ => {'] + inner + ['}', '}']
                lines += inner

                def fill(a, x, w, m=m, model=model, rounds=rounds, there=there):
                    if there and x % m == 0:
                        if there > 1:
                            w.append(1)
                        return
                    made = model(a)
                    if rounds is not None:
                        rounds.append(made)
                    w.append(digest(made))
                steps.append(fill)
            elif c == 5:
                lines.append(f'if {i} % 8 == {m} {{ Task.yield() }}')
            elif c == 6:
                f = self.name()
                lines.append(f'{f} := fn() Int {{ {i} * {m} }}\n    {j} = ({j} + {f}()) % 1000')
                steps.append(lambda a, x, w, m=m: w.append(a * m))
        value = f'elem({i} + {start} + {j})'
        before_exit, leave = None, ''
        base = r.choice([0, 0, 0, 3, 40])
        ways = []
        if appends:
            if base:
                head = [f'{v}_base := collect i in 0..{base} {{ elem(i) }}', f'{v} := {v}_base', f'for {i} in 0..{n} {{']
                if r.random() < .5:
                    after.append(f'println("${{dg({v}_base)}}")')
                    inside.append(([], None, base))
            else:
                head = [f'{v}: Vector<ELEM> = []', f'for {i} in 0..{n} {{']
            tail = []
            # How often a round appends, and what is added to the element each time.
            for _ in range(r.choice([1, 1, 2, 3])):
                m, more, c = r.randrange(1, 9), r.randrange(50), r.randrange(4)
                one = f'elem({i} + {start} + {j} + {more})'
                one = f'{v} = {v}.append({one})' if r.random() < .6 else f'{v} = add({v}, {one})'
                if c == 0:
                    ways.append(lambda x, more=more: [more])
                elif c == 1:
                    one = f'if ({i} + {start}) % {m} == 0 {{ {one} }}'
                    ways.append(lambda x, m=m, more=more: [more] if x % m == 0 else [])
                elif c == 2:
                    one = f'case ({i} + {start}) % {m} {{ 0 => {{}}, _ => {one} }}'
                    ways.append(lambda x, m=m, more=more: [] if x % m == 0 else [more])
                else:
                    one = f'for _ in 0..({i} + {start}) % {m} {{ {one} }}'
                    ways.append(lambda x, m=m, more=more: [more] * (x % m))
                tail.append(one)
            # Some loops are left from within, before, between or after the appends.
            if not any('continue' in t for t in lines) and r.random() < .4:
                head[-1:] = [f'{i} := -1', 'for true {']
                before_exit = r.randrange(len(tail) + 1)
                leave = f'return {f".Some({v})" if self.optional else v}' if depth == 0 and r.random() < .3 else 'break'
                other = ''
                if before_exit < len(tail) and r.random() < .5:
                    other = f' else {{ {tail.pop(before_exit)} }}'
                tail.insert(before_exit, f'if {i} == {n} {{ {leave} }}{other}')
                lines.insert(0, f'{i} = {i} + 1')
        else:
            base = 0
            ways.append(lambda x: [0])
            head, tail = [f'{v} := collect {i} in 0..{n} {{'], [value]

        two, every = [], None
        if appends and r.random() < .4:
            # The loop fills a second vector too.
            every = r.randrange(1, 5)
            before.append(f'{v}_two: Vector<ELEM> = []')
            tail.insert(len(tail) if leave else r.randrange(len(tail) + 1), f'if {i} % {every} == 0 {{ {v}_two = .append(elem({i})) }}')
            after.append(f'println("${{dg({v}_two)}}")')
            inside.append((two, 'two', 0))

        # Now and then the loop also looks at what it builds, or returns it.
        look = r.randrange(6) if appends else None
        if look == 0:
            tail.append(f'{j} = {v}.len()\n    println("${{{j}}}")')
        elif look == 1 and depth == 0:
            at = r.randrange(60)
            tail.append(f'if {i} == {at} {{ return {f".Some({v})" if self.optional else v} }}')
        elif look == 2:
            at = r.randrange(1, 9)
            tail.append(f'if {i} % {at} == 0 {{ println("${{dg({v})}}") }}')

        def model(o):
            out = [self.elem(b) for b in range(base)]
            for rounds, _, _ in inside:
                rounds.clear()
            for a in range(n + 1 if leave else n):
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
                if a == n:
                    out += [self.elem(x + j + more) for way in ways[:before_exit] for more in way(x)]
                    if leave != 'break':
                        raise Leave(out)
                    break
                if end != 'continue':
                    out += [self.elem(x + j + more) for way in ways for more in way(x)]
                    if every and a % every == 0:
                        two.append(self.elem(a))
                    if look == 0:
                        self.printed.append(str(len(out)))
                    elif look == 1 and depth == 0 and a == at:
                        raise Leave(out)
                    elif look == 2 and a % at == 0:
                        self.printed.append(str(digest(out)))
            self.printed += self.lines(inside)
            return out
        return before + head + [f'  {t}' for t in [f'{j} := 0'] + lines + tail] + ['}'] + after, v, model

    def lines(self, inside):
        """What is printed about the vectors that were kept in a loop, after it."""
        out = []
        for rounds, put, at in inside:
            if put is None:
                out.append(str(digest([self.elem(b) for b in range(at)])))
                continue
            if put == 'two':
                out.append(str(digest(rounds)))
                continue
            for i, row in enumerate(rounds):
                changed = list(row)
                if len(row) > at:
                    changed[at] = self.elem(put + i)
                out.append(f'{digest(changed)} {digest(row)}')
            out += [str(digest(row)) for row in rounds]
        return out

    def text(self, name):
        lines, v, model = self.loop(0, None)
        result = 'Vector<ELEM>?' if self.optional else 'Vector<ELEM>'
        end = f'.Some({v})' if self.optional else v
        try:
            want = model(None)
        except Leave as e:
            want = e.args[0]
        return f'fn {name}() {result} {{\n  ' + '\n  '.join(lines + [end]) + '\n}\n', want, self.printed


def used(r, elem, name, optional, want, printed):
    """Lines that use the vector a function returned, and what they print."""
    if want is None:
        return [f'println("${{{name}().is_none()}}")'], printed + ['true']
    a, b = f'{name}_a', f'{name}_b'
    out = [f'{a} := {name}()' + ('.unwrap()' if optional else ''), f'{b} := {a}']
    first, second = list(want), list(want)
    lines = list(printed)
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
        text, result, made = f.text(f'f{t}')
        src += text
        lines, printed = used(r, elem, f'f{t}', f.optional, result, made)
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
