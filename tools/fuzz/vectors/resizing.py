#!/usr/bin/env python3
"""Random concat, slice, drop_last, append and update chains, checked against a list model.

Usage, from the repository root:

    python3 tools/fuzz/vectors/resizing.py boot.wasm REFERENCE.wasm FIRST_SEED LAST_SEED

REFERENCE.wasm is another version of the compiler, to compare with.
"""
import os
import random
import sys
from concurrent.futures import ThreadPoolExecutor

sys.dont_write_bytecode = True
from modes import OUT, modes, run

MODES = modes(sys.argv[1], sys.argv[2])
seeds = range(int(sys.argv[3]), int(sys.argv[4]))
NAMES = 'abcd'
HEAD = """fn dg(xs: Vector<TYPE>) Int {
  s := xs.len()
  for x in xs { s = (s * 31 + num(x)) % 1000003 }
  s
}
"""
# An element made of a number, and the number of an element.
ELEMENTS = {
    'Int': ('fn elem(i: Int) Int { i }\nfn num(x: Int) Int { x }\n', lambda i: i),
    'Bool': ('fn elem(i: Int) Bool { i % 3 == 0 }\nfn num(x: Bool) Int { if x { 1 } else { 0 } }\n',
             lambda i: int(i % 3 == 0)),
    'Float': ('fn elem(i: Int) Float { i.to_float() / 2.0 }\nfn num(x: Float) Int { (x * 2.0).to_int() }\n',
              lambda i: i),
    'Byte': ('fn elem(i: Int) Byte { Byte.from_int(i % 256).unwrap() }\nfn num(x: Byte) Int { x.to_int() }\n',
             lambda i: i % 256),
    'String': ('fn elem(i: Int) String { "${i}" }\nfn num(x: String) Int { Int.from_string(x).unwrap() }\n', lambda i: i),
    'Int?': ('fn elem(i: Int) Int? { .Some(i) }\nfn num(x: Int?) Int { x.unwrap() }\n', lambda i: i),
}


def digest(xs):
    s = len(xs)
    for x in xs:
        s = (s * 31 + x) % 1000003
    return s


def program(r, ty):
    helpers, elem = ELEMENTS[ty]
    src, want = HEAD.replace('TYPE', ty) + helpers, []
    for t in range(12):
        src += f'fn t{t}() Void {{\n'
        vs = {}
        for v in NAMES:
            n, k = r.choice([3, 31, 33, 64, 70, 100, 1000, 1060, 2500]), r.randrange(1000)
            src += f'  {v} := collect i in 0..{n} {{ elem(i + {k}) }}\n'
            vs[v] = [elem(i + k) for i in range(n)]
        for _ in range(r.randrange(15, 40)):
            v, x, y = r.choice(NAMES), r.choice(NAMES), r.choice(NAMES)
            c = r.randrange(13)
            if c < 5:
                for _ in range(r.randrange(1, 4)):
                    i = r.choice([0, len(vs[v]) - 1, r.randrange(len(vs[v]))])
                    w = r.randrange(9999)
                    src += f'  {v}[{i}] = elem({w})\n'
                    vs[v] = vs[v][:]
                    vs[v][i] = elem(w)
            elif c == 5 and len(vs[x]) + len(vs[y]) < 40000:
                src += f'  {v} = {x}.concat({y})\n'
                vs[v] = vs[x] + vs[y]
            elif c == 6 and len(vs[x]) > 1:
                a = r.randrange(len(vs[x]))
                b = r.randrange(a + 1, len(vs[x]) + 1)
                src += f'  {v} = {x}.slice({a}, {b})\n'
                vs[v] = vs[x][a:b]
            elif c == 7:
                src += f'  {v} = {x}\n'
                vs[v] = vs[x]
            elif c == 8 and len(vs[x]) > 1:
                src += f'  {v} = {x}.drop_last()\n'
                vs[v] = vs[x][:-1]
            elif c > 9:
                # Used as a stack: goes down and up again a few times.
                for _ in range(r.randrange(1, 5)):
                    down, up = min(len(vs[v]) - 1, r.choice([1, 2, 31, 32, 33, 70])), r.choice([1, 2, 31, 33, 70])
                    w = r.randrange(9999)
                    src += f'  for _ in 0..{down} {{ {v} = .drop_last() }}\n'
                    vs[v] = vs[v][:len(vs[v]) - down]
                    if r.random() < .3:
                        src += f'  {x} = {v}\n'
                        vs[x] = vs[v]
                    src += f'  for i in 0..{up} {{ if {v}.len() > 0 {{ {v} = .append(elem(i + {w})) }} }}\n'
                    vs[v] = vs[v] + [elem(i + w) for i in range(up)]
            else:
                src += f'  for i in 0..40 {{ {v} = .append(elem(i)) }}\n'
                vs[v] = vs[v] + [elem(i) for i in range(40)]
        src += '  println("${dg(a)} ${dg(b)} ${dg(c)} ${dg(d)}")\n}\n' + f't{t}()\n'
        want.append(' '.join(str(digest(vs[v])) for v in NAMES))
    return src, '\n'.join(want) + '\n'


def one(seed):
    src, want = program(random.Random(seed), list(ELEMENTS)[seed % len(ELEMENTS)])
    path = f'{OUT}/resizing_{seed}.tw'
    with open(path, 'w') as f:
        f.write(src)
    problems = []
    for mode, how in MODES.items():
        code, out, err = run(path, *how)
        if out != want:
            problems.append(f'{seed} {mode} differs, exit {code}: {err}')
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
