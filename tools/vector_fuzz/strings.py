#!/usr/bin/env python3
"""Random programs that build strings in loops, checked against Python strings.

    strings.py NEW.wasm REFERENCE.wasm FIRST_SEED LAST_SEED

A program is a tree of statements that is printed as Twinkle and run here. Strings are declared
in every kind of body, start empty or from another string, and get other strings appended in
one or more places of a loop: with `concat`, several at once, by interpolation or by a helper.
Rounds are skipped and loops left at any place, also inside an append. Now and then a loop also
reads, captures, keeps or resets what it builds. All strings are kept and printed at the end,
so that a change to one that is in use elsewhere shows.
"""
import os
import random
import sys
from concurrent.futures import ThreadPoolExecutor

sys.dont_write_bytecode = True
from modes import OUT, modes, run

MODES = modes(sys.argv[1], sys.argv[2])
seeds = range(int(sys.argv[3]), int(sys.argv[4]))
CHUNKS = ['', 'a', 'xyz', '0123456', '01234567', 'é漢🙂', 'fifteen letters', 'sixteen letters!', 'long ' * 13,
          'longer than most ' * 40]
HEAD = """fn add(s: String, x: String) String { s.concat(x) }
fn below(i: Int, n: Int) Int? { if i < n { .Some(i) } else { .None } }
fn dg(s: String) String {
  n := s.len()
  for b in s.utf8_bytes() { n = (n * 31 + b.to_int()) % 1000003 }
  "${s.len()}:${n}"
}
"""


def dg(s):
    data = s.encode()
    n = len(data)
    for b in data:
        n = (n * 31 + b) % 1000003
    return f'{len(data)}:{n}'


class Break(Exception):
    pass


class Continue(Exception):
    pass


class Return(Exception):
    pass


class Function:
    def __init__(self, r):
        self.r, self.names, self.work = r, 0, 0

    def name(self, kind):
        self.names += 1
        return f'{kind}{self.names}'

    def cond(self, ints):
        """A condition on the loop variables: its text, and a function from the variables."""
        i, m, k = self.r.choice(ints), self.r.choice([1, 2, 3, 5, 30]), self.r.randrange(4)
        return f'({i} + {k}) % {m} == 0', lambda v: (v[i] + k) % m == 0

    def chunk(self, acc, strs, ints):
        """A string to append, seldom `acc` itself."""
        c, others = self.r.randrange(10), [s for s in strs if s != acc or self.r.random() < .1]
        if c < 4 and others:
            s = self.r.choice(others)
            return s, lambda v: v[s]
        if c < 6 and ints:
            i = self.r.choice(ints)
            return f'"${{{i}}}"', lambda v: str(v[i])
        n = self.r.randrange(len(CHUNKS) - (self.r.random() < .8))
        return f'chunks[{n}]', lambda v: CHUNKS[n]

    def append(self, strs, ints, looping):
        r, acc = self.r, self.r.choice(strs)
        parts = [self.chunk(acc, strs, ints) for _ in range(r.choice([1, 1, 1, 2, 3]))]
        leave = None
        if looping and r.random() < .1:
            # The loop goes on or is left when part of the append has been made.
            at, (text, holds) = r.randrange(len(parts)), self.cond(ints)
            how = r.choice(['break', 'continue'])
            leave, was = (holds, Break if how == 'break' else Continue), parts[at][0]
            parts[at] = (f'if {text} {{ {how} }} else {{ {was} }}', parts[at][1])
        elif ints and r.random() < .15:
            # An argument appends too, often to the same string, and that append is then lost.
            at, (text, holds) = r.randrange(len(parts)), self.cond(ints)
            inner, go = self.append(r.choice([[acc], strs]), ints, False)
            other, value = parts[at]

            def within(v):
                if holds(v):
                    go(v)
                    return 'in'
                return value(v)
            parts[at] = (f'if {text} {{ {inner[0]}  "in" }} else {{ {other} }}', within)
        texts, dashes, style = [t for t, _ in parts], [''] * len(parts), r.randrange(4)
        if style == 0 and not any('"' in t for t in texts):
            dashes = [r.choice(['', '', '-']) for _ in parts]
            text = f'"${{{acc}}}' + ''.join(f'{d}${{{t}}}' for d, t in zip(dashes, texts)) + '"'
        elif style == 1:
            text = acc
            for t in texts:
                text = f'add({text}, {t})'
        else:
            text = acc + ''.join(f'.concat({t})' for t in texts)

        def step(v):
            new = v[acc]
            for (_, value), dash in zip(parts, dashes):
                new += dash + value(v)
            if leave and leave[0](v):
                raise leave[1]
            if len(new) > 30000:
                raise OverflowError
            v[acc] = new
        return [f'{acc} = {text}'], step

    def body(self, strs, ints, depth, looping):
        """Statements in a body of their own: lines and steps."""
        lines, steps, strs = [], [], list(strs)
        for _ in range(self.r.choice([1, 2, 2, 3, 4]) + (depth == 0) * 3):
            text, step = self.statement(strs, ints, depth, looping)
            lines += text
            steps.append(step)

        def go(v):
            for s in steps:
                s(v)
        return lines, go

    def branch(self, strs, ints, depth, looping):
        lines, go = self.body(strs, ints, depth + 1, looping)
        return ['  ' + t for t in lines], go

    def statement(self, strs, ints, depth, looping):
        r, c = self.r, self.r.randrange(24)
        if not strs or c < 3 and (depth == 0 or r.random() < .7):
            s = self.name('s')
            source = r.choice(strs) if strs and r.random() < .4 else None
            n = r.choice([0, 0, 0, 1, 3, 7, 8])
            strs.append(s)

            def declare(v):
                v[s] = v[source] if source else CHUNKS[n]
            return [f'{s} := {source or f"chunks[{n}]" if n or source else chr(34) * 2}'], declare
        if c < 11 and looping or c < 5:
            return self.append(strs, ints, looping)
        if c < 14 and depth < 5 and ints:
            text, holds = self.cond(ints)
            then, go = self.branch(strs, ints, depth, looping)
            other, els = self.branch(strs, ints, depth, looping) if r.random() < .5 else ([], lambda v: None)

            def choose(v):
                (go if holds(v) else els)(v)
            if r.random() < .3:
                return [f'case {text} {{', '  true => {', *then, '  },', '  false => {', *other, '  },', '}'], choose
            return [f'if {text} {{', *then, *(['} else {', *other] if other else []), '}'], choose
        if c == 14 and looping:
            text, holds = self.cond(ints)
            how = r.choice(['continue', 'break', 'break', 'return', 'try'])
            at = r.randrange(1, 40)
            i = r.choice(ints)

            def leave(v):
                if how == 'try' and v[i] >= at or how != 'try' and holds(v):
                    raise {'continue': Continue, 'break': Break}.get(how, Return)
            if how == 'try':
                return [f'_ := try below({i}, {at})'], leave
            return [f'if {text} {{ {"return .None" if how == "return" else how} }}'], leave
        if c == 15 and looping:
            s, form = r.choice(strs), r.randrange(4)
            text, holds = self.cond(ints)
            if form == 0:
                return [f'kept = .append({s})'], lambda v: v['kept'].append(v[s])
            if form == 1:
                return [f'if {text} {{ println("${{{s}.len()}}") }}'], lambda v: holds(v) and v['out'].append(str(len(v[s].encode())))
            if form == 2:
                f = self.name('f')
                return [f'{f} := fn() String {{ {s} }}', f'kept = .append({f}())'], lambda v: v['kept'].append(v[s])

            def reset(v):
                v[s] = ''
            return [f'{s} = ""'], reset
        if c == 16 and looping:
            return ['Task.yield()'], lambda v: None
        if c == 17:
            s = r.choice(strs)
            return [f'kept = .append({s})'], lambda v: v['kept'].append(v[s])
        if depth >= 4:
            return self.append(strs, ints, looping)
        return self.loop(strs, ints, depth)

    def loop(self, strs, ints, depth):
        r, i = self.r, self.name('i')
        n = r.choice([0, 1, 2, 3, 4, 5, 9, 30, 90] if depth == 0 else [0, 1, 2, 3, 4, 7, 12])
        lines, go = self.body(strs, ints + [i], depth + 1, True)
        lines = ['  ' + t for t in lines]
        if r.random() < .3:
            # The test for the end is somewhere in the body. Rounds that skip it are counted too.
            early, before = self.branch(strs, ints + [i], depth, True)
            lines = [f'{i} := -1', 'for true {', f'  {i} = {i} + 1', *early, f'  if {i} >= {n} {{ break }}', *lines, '}']
        else:
            before = None
            lines = [f'for {i} in 0..{n} {{', *lines, '}']

        def rounds(v):
            v[i] = -1
            while True:
                v[i] += 1
                self.work += 1
                if self.work > 60000 or before and v[i] > 200:
                    raise OverflowError
                if not before and v[i] >= n:
                    return
                try:
                    if before:
                        before(v)
                        if v[i] >= n:
                            return
                    go(v)
                except Continue:
                    pass
                except Break:
                    return
        return lines, rounds

    def make(self, name):
        strs = ['p']
        lines, go = self.body(strs, [], 0, False)
        s = self.r.choice(['p'] + [t.split(' := ')[0] for t in lines if t.startswith('s') and ' := ' in t])
        text = '\n  '.join(['kept: Vector<String> = []', *lines, 'for k in kept { println(dg(k)) }', 'println(dg(p))', f'.Some({s})'])
        v = {'kept': [], 'out': [], 'p': 'from outside'}
        try:
            go(v)
        except Return:
            return f'fn {name}(p: String) String? {{\n  {text}\n}}\n', v['out'] + ['none']
        return f'fn {name}(p: String) String? {{\n  {text}\n}}\n', v['out'] + [dg(k) for k in v['kept']] + [dg(v['p']), dg(v[s])]


def one(seed):
    r = random.Random(seed)
    src, calls, want = HEAD, [], []
    while len(calls) < 10:
        name = f'f{len(calls)}'
        try:
            text, out = Function(r).make(name)
        except OverflowError:
            continue
        src += text
        # The argument and the chunks must be the same after each call.
        calls.append(f'case {name}(given) {{ .Some(s) => println(dg(s)), .None => println("none") }}')
        want += out
    every = [dg('from outside')] + [dg(c) for c in CHUNKS]
    src = 'chunks := [' + ', '.join(f'"{c}"' for c in CHUNKS) + ']\n' + src
    src += 'fn main() Void {\n  given := "from ".concat("outside")\n  ' + '\n  '.join(calls)
    src += '\n  println(dg(given))\n  for c in chunks { println(dg(c)) }\n}\n'
    twice = r.random() < .3
    src += 'other := Task.spawn(main)\nmain()\nother.await()\n' if twice else 'main()\n'
    want += every
    path = f'{OUT}/strings_{seed}.tw'
    with open(path, 'w') as f:
        f.write(src)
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
