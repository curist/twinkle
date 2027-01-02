#!/usr/bin/env python3
"""Random programs that take bytes between vectors, strings and buffers, checked against Python.

    conversions.py NEW.wasm REFERENCE.wasm FIRST_SEED LAST_SEED

A string can have the array of the vector it was made from, and a longer string can continue the
array of a shorter one. So after each conversion both sides go on: vectors are written, resized,
cut and joined, strings get more appended, and leftovers that look like the mark of a string stay
behind the end of a vector. Values are kept in lists and records, go through functions, and are
made in loops. All of them are printed at the end, so that a change to one that is in use
elsewhere shows.
"""
import os
import random
import sys
from concurrent.futures import ThreadPoolExecutor

sys.dont_write_bytecode = True
from modes import OUT, modes, run

MODES = modes(sys.argv[1], sys.argv[2])
seeds = range(int(sys.argv[3]), int(sys.argv[4]))
CHUNKS = ['', 'a', 'xyz', '01234567', 'é漢🙂', 'sixteen letters!', 'some words and é ' * 3, 'long ' * 60]
HEAD = """use @std.buffer
type Held = .{ bytes: Vector<Byte>, text: String }
fn byte(n: Int) Byte { Byte.from_int(n % 256).unwrap() }
fn dg(v: Vector<Byte>) String {
  n := v.len()
  for b in v { n = (n * 31 + b.to_int()) % 1000003 }
  "${v.len()}:${n}"
}
fn ds(s: String) String {
  n := s.len()
  for i in 0..s.len() { n = (n * 31 + s[i].to_int()) % 1000003 }
  "${s.len()}:${n}"
}
fn put(v: Vector<Byte>, i: Int, b: Byte) Vector<Byte> {
  if v.len() > 0 { v[i % v.len()] = b }
  v.append(b)
}
fn text(v: Vector<Byte>) String { String.from_utf8(v).unwrap_or("invalid") }
fn both(v: Vector<Byte>) Held { .{ bytes: v, text: text(v) } }
fn through_buffer(v: Vector<Byte>, at: Int, b: Int) Vector<Byte> {
  buf := buffer.from_bytes(v)
  if v.len() > 0 { buf.set_byte(at % v.len(), b) }
  out := buf.to_bytes()
  buf.free()
  out
}
fn part_of_buffer(v: Vector<Byte>, from: Int, to: Int) String {
  buf := buffer.from_bytes(v)
  out := buf.to_string(from, to - from)
  buf.free()
  out
}
"""


def digest(data):
    n = len(data)
    for b in data:
        n = (n * 31 + b) % 1000003
    return f'{len(data)}:{n}'


def text(data):
    try:
        data.decode()
        return data
    except UnicodeDecodeError:
        return b'invalid'


class Function:
    def __init__(self, r):
        self.r, self.work = r, 0
        self.vs, self.ss = ['v0', 'v1', 'v2'], ['s0', 's1', 's2']

    def set(self, name, source, value):
        def step(m):
            new = value(m)
            if len(new) > 20000:
                raise OverflowError
            m[name] = new
        return [f'{name} = {source}'], step

    def statement(self, depth, i):
        """Lines and a step on the model `m`. `i` is a term that changes in each round."""
        r = self.r
        v, w, s, t = r.choice(self.vs), r.choice(self.vs), r.choice(self.ss), r.choice(self.ss)
        # Mostly bytes of a text, sometimes the mark of a string.
        k, c = r.randrange(26), r.randrange(30)
        special = r.choice([255, 255, 200, 0]) if r.random() < .12 else None
        b = f'byte({special})' if special is not None else f'byte(97 + ({i[0]} + {k}) % 26)'

        def value(m):
            return special if special is not None else 97 + (i[1](m) + k) % 26
        at = r.choice([0, 1, 5, 31, 32, 63, 64, 100, 999])
        if c < 5:
            return self.set(v, f'{s}.utf8_bytes()', lambda m: m[s])
        if c < 10:
            source = r.choice([f'text({v})', f'String.from_utf8({v}).unwrap_or("invalid")', f'both({v}).text'])
            return self.set(s, source, lambda m: text(m[v]))
        if c < 13:
            def write(m):
                if m[v]:
                    p = (at + i[1](m)) % len(m[v])
                    m[v] = m[v][:p] + bytes([value(m)]) + m[v][p + 1:]
            return [f'if {v}.len() > 0 {{ {v}[({at} + {i[0]}) % {v}.len()] = {b} }}'], write
        if c < 15:
            return self.set(v, f'{v}.append({b})', lambda m: m[v] + bytes([value(m)]))
        if c == 15:
            # Leaves the byte behind the end where the vector was the only one with its array.
            return self.set(v, f'{v}.append({b}).drop_last()', lambda m: m[v])
        if c == 16:
            def drop(m):
                m[v] = m[v][:-1]
            return [f'if {v}.len() > 0 {{ {v} = .drop_last() }}'], drop
        if c < 20:
            n = r.randrange(len(CHUNKS))
            if r.random() < .3:
                return self.set(s, f'{t}.concat({s})', lambda m: m[t] + m[s])
            return self.set(s, f'{t}.concat(chunks[{n}])', lambda m: m[t] + CHUNKS[n].encode())
        if c == 20:
            return self.set(v, w, lambda m: m[w])
        if c == 21:
            return self.set(s, t, lambda m: m[t])
        if c == 22:
            lo, hi = sorted([r.randrange(5), r.randrange(5)])
            return self.set(v, f'{w}.slice({w}.len() * {lo} / 4, {w}.len() * {hi} / 4)',
                            lambda m: m[w][len(m[w]) * lo // 4:len(m[w]) * hi // 4])
        if c == 23:
            return self.set(v, f'{v}.concat({w})', lambda m: m[v] + m[w])
        if c == 24:
            def put(m):
                old, x = m[w], value(m)
                if old:
                    p = at % len(old)
                    old = old[:p] + bytes([x]) + old[p + 1:]
                return old + bytes([x])
            return self.set(v, f'put({w}, {at}, {b})', put)
        if c == 25:
            def through(m):
                old = m[w]
                p = at % len(old) if old else 0
                return old[:p] + b'?' + old[p + 1:] if old else old
            return self.set(v, f'through_buffer({w}, {at}, 63)', through)
        if c == 26:
            lo, hi = sorted([r.randrange(9), r.randrange(9)])

            # A buffer makes a string of any bytes, so only its digest is taken.
            return ([f'println(ds(part_of_buffer({w}, {w}.len() * {lo} / 8, {w}.len() * {hi} / 8)))'],
                    lambda m: m['out'].append(digest(m[w][len(m[w]) * lo // 8:len(m[w]) * hi // 8])))
        if c == 27:
            def keep(m):
                m['kept'].append((m[v], m[s]))
            return [f'kept = .append(.{{ bytes: {v}, text: {s} }})'], keep
        if c == 28:
            def back(m):
                if m['kept']:
                    m[v], m[s] = m['kept'][at % len(m['kept'])]
            return [f'if kept.len() > 0 {{ {v} = kept[{at} % kept.len()].bytes  {s} = kept[{at} % kept.len()].text }}'], back
        if depth > 1:
            return self.set(s, f'text({v})', lambda m: text(m[v]))
        n, name = r.choice([2, 3, 9, 40, 90] if depth == 0 else [2, 5]), f'i{depth}'
        lines, go = self.body(depth + 1, (name, lambda m: m[name]))

        def loop(m):
            for x in range(n):
                self.work += 1
                if self.work > 3000:
                    raise OverflowError
                m[name] = x
                go(m)
        return [f'for {name} in 0..{n} {{', *['  ' + x for x in lines], '}'], loop

    def body(self, depth, i):
        lines, steps = [], []
        for _ in range(self.r.choice([2, 3, 4, 6]) if depth else self.r.randrange(10, 22)):
            text_, step = self.statement(depth, i)
            lines += text_
            steps.append(step)

        def go(m):
            for s in steps:
                s(m)
        return lines, go

    def make(self, name):
        lines, go = self.body(0, ('n', lambda m: m['n']))
        m = {'n': self.r.randrange(50), 'out': [], 'kept': []}
        starts = []
        for x in self.vs + self.ss:
            c = self.r.choice(CHUNKS)
            m[x] = c.encode()
            starts.append(f'{x} := chunks[{CHUNKS.index(c)}]' + ('.utf8_bytes()' if x in self.vs else ''))
        n = m['n']
        go(m)
        ends = [f'println(dg({v}))' for v in self.vs] + [f'println(ds({s}))' for s in self.ss]
        out = m['out'] + [digest(m[x]) for x in self.vs + self.ss]
        out += [digest(x) for pair in m['kept'] for x in pair]
        body = '\n  '.join(['kept: Vector<Held> = []', *starts, *lines, *ends,
                            'for h in kept { println(dg(h.bytes))  println(ds(h.text)) }'])
        return f'fn {name}(n: Int) Void {{\n  {body}\n}}\n', f'{name}({n})', out


def one(seed):
    r = random.Random(seed)
    src, calls, want = HEAD, [], []
    while len(calls) < 10:
        try:
            text_, call, out = Function(r).make(f'f{len(calls)}')
        except OverflowError:
            continue
        src += text_
        calls.append(call)
        want += out
    want += [digest(c.encode()) for c in CHUNKS]
    src = 'chunks := [' + ', '.join(f'"{c}"' for c in CHUNKS) + ']\n' + src
    src += '\n'.join(calls) + '\nfor c in chunks { println(ds(c)) }\n'
    path = f'{OUT}/conversions_{seed}.tw'
    with open(path, 'w') as f:
        f.write(src)
    problems = []
    for mode, how in MODES.items():
        code, out, err = run(path, *how)
        got = out.splitlines()
        if code != 0 or got != want:
            differ = [(i, a, b) for i, (a, b) in enumerate(zip(want, got)) if a != b][:2]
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
