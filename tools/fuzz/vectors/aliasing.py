#!/usr/bin/env python3
"""Random programs that alias and update vectors.

They must print what they print when REFERENCE.wasm, another version of the compiler, has
compiled them, and the same when every update copies. Usage, from the repository root:

    python3 tools/fuzz/vectors/aliasing.py boot.wasm REFERENCE.wasm FIRST_SEED LAST_SEED

A program that shows a difference stays in target/fuzz.
"""
import os
import random
import re
import sys
from concurrent.futures import ThreadPoolExecutor

sys.dont_write_bytecode = True
from modes import OUT, modes, run

MODES = modes(sys.argv[1], sys.argv[2])
seeds = range(int(sys.argv[3]), int(sys.argv[4]))
HEAD='''use @std.view
ELEMENTS
type G = .{ a: Vector<Int>, b: Vector<Int>, w: Int }
type H = .{ g: G, t: Int, c: Vector<Int> }
type O = .{ d: Vector<Int>, h: H, g: G }
type E = { No, Vv(Vector<Int>), Gg(G) }
fn mk(n: Int, s: Int) Vector<Int> { collect i in 0..n { «i * 3 + s» } }
fn mkg(n: Int, s: Int) G { .{ a: mk(n, s), b: mk(3, s), w: s } }
fn dg(xs: Vector<Int>) Int { s := xs.len()  for x in xs { s = (s * 31 + ⟦x⟧) % 1000003 }  s }
fn dgg(g: G) Int { dg(g.a) * 7 + dg(g.b) * 3 + g.w }
fn dgh(h: H) Int { dgg(h.g) * 5 + dg(h.c) + h.t }
fn dgo(o: O) Int { dg(o.d) + dgh(o.h) * 3 + dgg(o.g) * 5 }
fn oswap(o: O) O { .{ d: o.h.c, h: .{ g: o.g, t: o.h.t, c: o.d }, g: o.h.g } }
fn oput(o: O, i: Int, v: ELEM) O { o.h.g.b[i % o.h.g.b.len()] = v  o.g.a[i % o.g.a.len()] = v  o }
fn hput(h: H, i: Int, v: ELEM) H { h.g.a[i % h.g.a.len()] = v  h.c[i % h.c.len()] = v  h }
fn wr(xs: Vector<Int>, i: Int, v: ELEM) Vector<Int> { xs[i % xs.len()] = v  xs }
fn wr2(xs: Vector<Int>, i: Int, v: Int) Vector<Int> { ys := xs  ys[i % ys.len()] = «v»  if v % 2 == 0 { xs } else { ys } }
fn idv(xs: Vector<Int>) Vector<Int> { xs }
fn less(xs: Vector<Int>) Vector<Int> { if xs.len() > 2 { xs.drop_last() } else { xs } }
fn grow(xs: Vector<Int>, k: Int) Vector<Int> { for i in 0..3 { xs = .append(«i + k»)  xs[i] = xs[k % xs.len()] }  xs }
fn pick(a: Vector<Int>, b: Vector<Int>, k: Int) Vector<Int> { if k % 2 == 0 { a } else { b } }
fn rd(xs: Vector<Int>, i: Int) Int { ⟦xs[i % xs.len()]⟧ + xs.len() }
fn mix(a: Vector<Int>, b: Vector<Int>, i: Int) Int { a[i % a.len()] = «7777»  ⟦a[i % a.len()]⟧ + ⟦b[i % b.len()]⟧ }
fn mixg(a: Vector<Int>, g: G, i: Int) Int { g.a[i % g.a.len()] = «5555»  ⟦a[i % a.len()]⟧ + ⟦g.a[0]⟧ }
fn gput(g: G, i: Int, v: ELEM) G { g.a[i % g.a.len()] = v  g }
fn gswap(g: G) G { .{ a: g.b, b: g.a, w: g.w } }
fn gdup(g: G) G { .{ a: g.a, b: g.a, w: g.w } }
fn ga(g: G) Vector<Int> { g.a }
fn deep(xs: Vector<Int>, k: Int) Int { if k <= 0 { return ⟦xs[0]⟧ }  a := xs  a[k % a.len()] = «k»  deep(a, k - 1) + deep(xs, k - 2) + ⟦xs[k % xs.len()]⟧ }
fn two(xs: Vector<Int>, v: Int) (Vector<Int>, Vector<Int>) { ys := xs  ys[0] = «v»
  (xs, ys) }
'''
# In the generated text, «n» makes an element of a number and ⟦e⟧ is the number of an
# element. The numbers of `Float`s are their bits, so that no two differ in silence.
ELEMENTS = {
    'Int': '',
    'Bool': """fn elem(i: Int) Bool { i % 3 == 0 }
fn num(x: Bool) Int { if x { 3 } else { 1 } }""",
    'Float': """nan := 0.0 / 0.0
fn elem(i: Int) Float { if i % 11 == 0 { nan } else if i % 13 == 0 { -0.0 } else { i.to_float() / 4.0 } }
fn num(x: Float) Int { b := x.bits() % 1000003  if b < 0 { 0 - b } else { b } }""",
    'Byte': """fn elem(i: Int) Byte { Byte.from_int((i % 256 + 256) % 256).unwrap() }
fn num(x: Byte) Int { x.to_int() }""",
    'String': """fn elem(i: Int) String { "${i}" }
fn num(x: String) Int { Int.from_string(x).unwrap() }""",
}


def with_elements(src, ty):
    marks = {'«': 'elem(', '»': ')', '⟦': 'num(', '⟧': ')'}
    for mark, text in marks.items():
        src = src.replace(mark, '' if ty == 'Int' else text)
    src = src.replace('ELEMENTS', ELEMENTS[ty]).replace('ELEM', ty)
    return src.replace('Vector<Int>', f'Vector<{ty}>')


def gen(r,idx):
    V=['v0','v1','v2','v3']; Gs=['g0','g1']; 
    L=[]; cnt=[0]
    def fresh(p):
        cnt[0]+=1; return f'{p}{cnt[0]}'
    def ve(d=0):
        c=r.randrange(20)
        v=r.choice(V); g=r.choice(Gs)
        if c<4: return v
        if c==4: return f'{g}.a'
        if c==5: return f'{g}.b'
        if c==6: return 'h.g.a'
        if c==7: return 'h.c'
        if c==8: return f'wr({v}, {ie()}, «{ie()}»)'
        if c==9: return f'wr2({v}, {ie()}, {ie()})'
        if c==10: return f'idv({v})'
        if c==11: return f'pick({v}, {r.choice(V)}, {ie()})'
        if c==12: return f'ga({g})'
        if c==13: return f'{v}.append(«{ie()}»)'
        if c==14: return f'fs[{r.randrange(2)}]({v}, {ie()})'
        if c==15: return f'if {ie()} % 2 == 0 {{ {v} }} else {{ {g}.a }}'
        if c==16: return f'less({v})'
        if c==17: return f'grow({v}, {ie()})'
        if c==18: return f'less({v}).append(«{ie()}»)'
        return f'{v}.slice(0, {v}.len())'
    def ie():
        c=r.randrange(6)
        if c<3: return str(r.choice([0,1,2,31,32,33,40,63,64,500,1023,1024,1050]))
        if c==3: return 'k'
        if c==4: return f'rd({r.choice(V)}, {r.randrange(50)})'
        return f'({r.randrange(99)} + k)'
    def st(ind,d):
        p='  '*ind; c=r.randrange(39); v=r.choice(V); g=r.choice(Gs)
        def w(t):
            i=ie(); return f'{t}[({i}) % {t}.len()] = «{ie()}»'
        if c<6: L.append(p+w(v))
        elif c<8: L.append(p+w(f'{g}.{r.choice("ab")}'))
        elif c==8: L.append(p+w(r.choice(['h.g.a','h.g.b','h.c'])))
        elif c<13: L.append(p+f'{v} = {ve()}')
        elif c==13: L.append(p+f'{g} = {r.choice([r.choice(Gs),"h.g",f"gput({g}, {ie()}, «{ie()}»)",f"gswap({g})",f"gdup({g})",f"G.{{ a: {ve()}, b: {ve()}, w: k }}"])}')
        elif c==14: L.append(p+f'{g}.{r.choice("ab")} = {ve()}')
        elif c==15: L.append(p+f'h.g = {g}')
        elif c==16: L.append(p+f'h.c = {ve()}')
        elif c==17: L.append(p+f'h.g.a = {ve()}')
        elif c==18: L.append(p+f'kept = .append({ve()})')
        elif c==19: L.append(p+f'{v} = kept[({ie()}) % kept.len()]')
        elif c==20: L.append(p+f'acc = acc + mix({v}, {r.choice(V)}, {ie()})')
        elif c==21: L.append(p+f'acc = acc + mixg({g}.a, {g}, {ie()})')
        elif c==22:
            f=fresh('f'); L.append(p+f'{f} := fn() {{ own := {v}  own[0] = «⟦own[0]⟧ + 1»  dg(own) }}'); L.append(p+w(v)); L.append(p+f'acc = acc + {f}() + {f}()')
        elif c==23: L.append(p+f'cell.set({ve()})')
        elif c==24: L.append(p+f'{v} = cell.get()')
        elif c==25: L.append(p+f'cell.update(fn(x) {{ x[0] = «⟦x[0]⟧ + 3»  x }})')
        elif c==26:
            a=fresh('p');b=fresh('p'); L.append(p+f'({a}, {b}) := two({v}, {ie()})'); L.append(p+f'{r.choice(V)} = {a}'); L.append(p+w(v)); L.append(p+f'{r.choice(V)} = {b}')
        elif c==27: L.append(p+f'acc = acc + deep({v}, 4)')
        elif c==28:
            o=fresh('e'); L.append(p+f'{o}: E = {r.choice([f".Vv({v})",f".Gg({g})",".No"])}'); L.append(p+w(v)); L.append(p+f'case {o} {{ .Vv(x) => {{ x[0] = «9»  {r.choice(V)} = x }}, .Gg(x) => {{ x.a[0] = «8»  {g} = x }}, .No => {{}} }}')
        elif c==29: L.append(p+f'acc = acc + dg({v}) + dgg({g})')
        elif d<3 and c==30:
            L.append(p+f'if {ie()} % {r.choice([2,3])} == 0 {{'); [st(ind+1,d+1) for _ in range(r.randrange(1,5))]
            if r.random()<.5: L.append(p+'} else {'); [st(ind+1,d+1) for _ in range(r.randrange(1,4))]
            L.append(p+'}')
        elif d<2 and c==31:
            k=fresh('i'); L.append(p+f'for {k} in 0..{r.randrange(2,5)} {{'); [st(ind+1,d+1) for _ in range(r.randrange(2,6))]
            if r.random()<.3: L.append('  '*(ind+1)+f'if {k} == 1 {{ {r.choice(["break","continue"])} }}'); st(ind+1,d+1)
            L.append(p+'}')
        elif d<2 and c==32:
            x=fresh('x'); L.append(p+f'for {x}, i{x} in {v} {{'); L.append(p+f'  if i{x} > 3 {{ break }}'); st(ind+1,d+1); L.append(p+f'  {v}[i{x} % {v}.len()] = «⟦{x}⟧ + 1»'); L.append(p+'}')
        elif c==33: L.append(p+w(r.choice(['o.h.g.a','o.h.g.b','o.h.c','o.g.a','o.g.b','o.d'])))
        elif c==34: L.append(p+r.choice([f'o.h = h',f'o.g = {g}',f'h = o.h',f'{g} = o.h.g',f'{g} = o.g','o.h.g = o.g','o.g = o.h.g',f'{v} = o.h.g.b',f'{v} = o.h.c']))
        elif c==35: L.append(p+f'{r.choice(["o.d","o.h.c","o.h.g.a","o.g.b"])} = {ve()}')
        elif c==36: L.append(p+r.choice([f'o = oswap(o)',f'o = oput(o, {ie()}, «{ie()}»)',f'h = hput(h, {ie()}, «{ie()}»)',f'o.h = hput(o.h, {ie()}, «{ie()}»)',f'acc = acc + dgo(o) + dgh(o.h)',f'o = .{{ d: {v}, h, g: {g} }}']))
        else:
            # Used as a stack, over the end of a leaf and back. Some versions are kept.
            i=fresh('i'); n,m,up=r.choice([5,40,70]),r.randrange(2,9),r.randrange(1,9)
            L.append(p+f'for {i} in 0..{n} {{')
            L.append(p+f'  if {i} % {m} < {up} {{ {v} = .append(«{i}») }} else if {v}.len() > 3 {{ {v} = .drop_last() }}')
            L.append(p+f'  if {i} == {r.randrange(n)} {{ {r.choice([f"kept = .append({v})",f"{g}.a = {v}",f"{r.choice(V)} = {v}",f"cell.set({v})"])} }}')
            L.append(p+f'  if {i} % {r.choice([3,7])} == 1 {{ {v}[{v}.len() - 1] = «{i} + 7» }}')
            L.append(p+'}')
    L.append(f'fn t{idx}(n: Int, k: Int) Int {{')
    for i,v in enumerate(V): L.append(f'  {v} := mk({r.choice(["n","n","n + 5","32","40"])}, {i})')
    L+=['  g0 := mkg(n, 5)','  g1 := mkg(n, 6)','  h := H.{ g: mkg(n, 7), t: 1, c: mk(n, 8) }','  o := O.{ d: mk(n, 11), h, g: g0 }','  cell := Cell.new(mk(n, 9))','  acc := 0',
        '  kept: Vector<Vector<Int>> = [mk(n, 10)]',
        '  fs: Vector<fn(Vector<Int>, Int) Vector<Int>> = [fn(x: Vector<Int>, i: Int) Vector<Int> { x[i % x.len()] = «i»  x }, fn(x: Vector<Int>, i: Int) Vector<Int> { y := x  y[i % y.len()] = «1»  if i % 2 == 0 { x } else { y } }]']
    for _ in range(r.randrange(8,22)): st(1,0)
    L.append('  for x in kept { acc = (acc * 3 + dg(x)) % 1000003 }')
    L.append('  acc * 3 + dg(v0) + dg(v1) * 3 + dg(v2) * 5 + dg(v3) * 7 + dgg(g0) + dgg(g1) * 3 + dgh(h) + dg(cell.get()) + dgo(o)')
    L.append('}')
    return '\n'.join(L)+'\n'

def one(seed):
    r = random.Random(seed)
    src = HEAD
    count = 25
    for i in range(count):
        src += gen(r, i)
    for i in range(count):
        src += f'for n in [3, 33, 64, 70, 100, 1100] {{ println("t{i} ${{n}} ${{t{i}(n, 1)}} ${{t{i}(n, 2)}}") }}\n'
    if seed % 3 == 2:
        src = to_generic(src)
    ty = ['Int', 'Float', 'Byte', 'Bool', 'String'][seed // 3 % 5]
    src = with_elements(src.replace('GG<Int>', 'GG<ELEM>'), ty)
    path = f'{OUT}/aliasing_{seed}.tw'
    with open(path, 'w') as f:
        f.write(src)
    results = {m: run(path, *how) for m, how in MODES.items()}
    base = results['reference']
    problems = []
    if base[0]:
        problems.append(f'{seed} does not run: {base[1][:300]} {base[2]}')
    for m, got in results.items():
        if got[:2] != base[:2]:
            lines = [(a, b) for a, b in zip(base[1].splitlines(), got[1].splitlines()) if a != b][:2]
            problems.append(f'{seed} {m} differs, exit {got[0]}: {lines} {got[2]}')
    if not problems:
        os.remove(path)
    return problems


# The same program with its records and vector helpers made generic.
def to_generic(src):
    for name, body in (('G', 'a: Vector<T>, b: Vector<T>, w: Int'),):
        src = src.replace(f'type {name} = .{{ a: Vector<Int>, b: Vector<Int>, w: Int }}', f'type {name}G<T> = .{{ {body} }}')
        src = re.sub(r'\bG\.\{ a: ', '.{ a: ', src)
        src = re.sub(r'\bG\b', 'GG<Int>', src)
    for f in ('wr', 'idv', 'pick', 'gput', 'gswap', 'gdup', 'ga'):
        line = re.search(rf'^fn {f}\(.*$', src, re.M).group(0)
        new = line.replace(f'fn {f}(', f'fn {f}<T>(').replace('Vector<Int>', 'Vector<T>').replace('GG<Int>', 'GG<T>').replace('v: ELEM', 'v: T')
        src = src.replace(line, new)
    return src


bad = 0
with ThreadPoolExecutor(4) as ex:
    for problems in ex.map(one, seeds):
        for p in problems:
            print(p)
            bad += 1
print('programs', len(seeds), 'problems', bad)
sys.exit(bad > 0)
