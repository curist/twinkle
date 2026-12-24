#!/usr/bin/env python3
"""Checks that keeping a vector somewhere does not change the code of other functions.

A program works on vectors of one constructor. Unrelated code is then added that keeps a
vector of the same constructor in a container, a closure and so on. The functions of the
first program must compile to the same code. Usage, from the repository root:

    python3 tools/vector_fuzz/independence.py boot.wasm [MODE ...]

MODE is a name of modes.MODES and defaults to 'flat'.
"""
import re
import subprocess
import sys

sys.dont_write_bytecode = True
from modes import MODES, OUT
import os

BASE = '''
type G = .{ cells: Vector<ELEM>, w: Int }
type H = .{ g: G, tag: Int }
fn mk(n: Int) Vector<ELEM> { collect i in 0..n { MAKE } }
fn work(n: Int, v: ELEM) Vector<ELEM> {
  xs := mk(n)
  for i in 0..n { xs[i] = v }
  xs.append(v)
}
fn put(g: G, i: Int, v: ELEM) G { g.cells[i] = v  g }
fn nested(h: H, i: Int) H { h.g.cells[i] = h.g.cells[i + 1]  h }
fn count(xs: Vector<ELEM>, v: ELEM) Int { n := 0  for x in xs { if x == v { n = n + 1 } }  n }
g := put(.{ cells: mk(9), w: 1 }, 2, VALUE)
h := nested(.{ g, tag: 1 }, 3)
println("${count(work(5, VALUE), VALUE)} ${count(h.g.cells, VALUE)}")
'''
# The same without updates, which a compiler may store differently.
READ_ONLY = '''
type G = .{ cells: Vector<ELEM>, w: Int }
fn mk(n: Int) Vector<ELEM> { collect i in 0..n { MAKE } }
fn count(xs: Vector<ELEM>, v: ELEM) Int { n := 0  for x in xs { if x == v { n = n + 1 } }  n }
fn at(g: G, i: Int) ELEM { g.cells[i + g.w] }
println("${count(mk(9), at(.{ cells: mk(9), w: 1 }, 2))}")
'''
PROGRAMS = [(BASE, ['mk', 'work', 'put', 'nested', 'count']), (READ_ONLY, ['mk', 'count', 'at'])]
UNRELATED = {
    'vector': 'fn other() Int { rows := [mk(3), mk(4)]  rows[0][1] = VALUE  rows[0].len() + rows.len() }',
    'dict': 'fn other() Int { d: Dict<Int, Vector<ELEM>> = Dict.new()  d[1] = mk(3)  d.get(1).unwrap_or([]).len() }',
    'option': 'fn other() Int { o: Vector<ELEM>? = .Some(mk(3))  case o { .Some(xs) => xs.len(), .None => 0 } }',
    'result': 'fn made() Result<Vector<ELEM>, String> { .Ok(mk(3)) }\nfn other() Int { made().unwrap_or([]).len() }',
    'tuple': 'fn two() (Vector<ELEM>, Int) { (mk(3), 1) }\nfn other() Int { (a, b) := two()  a.len() + b }',
    'record in a vector': 'fn other() Int { gs := [G.{ cells: mk(3), w: 1 }]  gs[0].cells[0] = VALUE  gs[0].cells.len() }',
    'cell': 'fn other() Int { c := Cell.new(mk(3))  c.update(fn(xs) { xs[0] = VALUE  xs })  c.get().len() }',
    'closure': 'fn other() Int { xs := mk(3)  f := fn(i: Int) ELEM { xs[i] }  if f(0) == VALUE { 1 } else { 2 } }',
    'function value': 'fn other() Int { fs: Vector<fn(Int) Vector<ELEM>> = [mk]  fs[0](3).len() }',
    'argument of a function value': 'fn other() Int { fs: Vector<fn(Vector<ELEM>, ELEM) Int> = [count]  fs[0](mk(3), VALUE) }',
    'channel': 'fn other() Int { ch: Channel<Vector<ELEM>> = Channel.bounded(1)  t := Task.spawn(fn() { ch.send(mk(3))  ch.close() })  n := 0  for xs in ch { n = n + xs.len() }  t.await()  n }',
    'task': 'fn other() Int { t := Task.spawn(fn() { mk(3) })  t.await().len() }',
    'generic code': 'fn same<A>(a: A) A { a }\nfn other() Int { same(mk(3)).slice(1, 3).concat(mk(2)).map(fn(x) { same(x) }).len() }',
    'global': 'kept := mk(3)\nfn other() Int { kept.len() }',
    'printing': 'fn other() Int { mk(3).to_string().len() }',
}
# How to make an element, an element, and the struct of an unboxed vector of them.
KINDS = {
    'Int': ('i', '5', 'PVecI64'),
    'Bool': ('i % 2 == 0', 'true', 'PVecBool'),
    'Float': ('i.to_float()', '0.5', 'PVecF64'),
    'Byte': ('Byte.from_int(i % 256).unwrap()', 'Byte.from_int(98).unwrap()', 'PVecByte'),
}


def functions(wasm, source, env):
    path = f'{OUT}/independence.tw'
    with open(path, 'w') as f:
        f.write(source)
    p = subprocess.run(['deno', 'run', '--allow-read', '--allow-write', '--allow-env',
                        'tools/js_runtime/deno_main.mjs', 'wat', path],
                       env={**os.environ, 'BOOT_WASM': wasm, **env}, capture_output=True, text=True)
    if p.returncode:
        sys.exit(f'{path} does not compile: {p.stdout[-400:]}{p.stderr[-400:]}')
    found = {}
    for part in re.split(r'\n(?=  \(func )', p.stdout):
        # Functions, types and locals are numbered over the whole program.
        name = re.match(r'  \(func \$user__\$f\d+_(\w+?)(?:_v\d+)? ', part)
        if name:
            found[name[1]] = re.sub(r'(?<=\$)(f)\d+(?=_)|(functype_|str_|_v|\$t)\d+', 'N', part)
    return found


def check(wasm, mode, elem, base, checked):
    """What of `base` depends on unrelated code, or is boxed although the mode is a flat one."""
    make, value, unboxed = KINDS[elem]
    fill = lambda s: s.replace('ELEM', elem).replace('MAKE', make).replace('VALUE', value)
    alone = functions(wasm, fill(base), MODES[mode])
    missing = [f for f in checked if f not in alone]
    if missing:
        sys.exit(f'not in the output: {missing} of {sorted(alone)[:40]}')
    problems = []
    if mode.startswith('flat'):
        problems += [f'{f} has no {unboxed}' for f in checked if unboxed not in alone[f]]
    for what, code in UNRELATED.items():
        if base is READ_ONLY and what == 'record in a vector':
            code = code.replace('gs[0].cells[0] = VALUE  ', '')
        got = functions(wasm, fill(base + code + '\nprintln("${other()}")\n'), MODES[mode])
        differ = [f for f in checked if got.get(f) != alone[f]]
        if differ:
            problems.append(f'{what}: other code for {", ".join(differ)}')
    return problems


bad = 0
for mode in sys.argv[2:] or ['flat']:
    for elem in KINDS:
        for base, checked in PROGRAMS:
            for p in check(sys.argv[1], mode, elem, base, checked):
                bad += 1
                print(f'{mode}, {elem}, {p}')
print('dependent or boxed:', bad)
sys.exit(bad > 0)
