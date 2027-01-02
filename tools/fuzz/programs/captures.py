"""Closures that capture vectors, records, other closures and values that change afterwards.

Closures come from functions of another module or are written in place, go through records,
vectors, cells, generic functions and tasks, and update their captured vectors. Some code reads
one vector several times in a row, after a branch that reads others and at the exits of
functions that defer such reads. The same statements are emitted in Python and run there."""
import random
import re
from functools import reduce

from case import Program, Ran

# type -> (the element for an Int, the Int for an element, the model of the first)
EL = {
    'Int': ('i', 'x', lambda i: i),
    'Float': ('Int.to_float(i)', 'Float.to_int(x)', lambda i: i),
    'Bool': ('i % 2 == 1', 'if x { 1 } else { 0 }', lambda i: i % 2),
    'Byte': ('case Byte.from_int(i % 256) { .Some(b) => b, .None => error("b") }', 'x.to_int()', lambda i: i % 256),
}
LIB = '''pub type X = %s
pub type R = .{ id: Int, items: Vector<X> }
pub type O = .{ r: R, k: Int }
pub type H = .{ f: fn(Int) Int, v: Vector<X> }
pub fn e(i: Int) X { %s }
pub fn n(x: X) Int { %s }
pub fn mk(v: Vector<X>, w: Vector<X>) fn(Int) Int { fn(i: Int) Int { n(v[i %% v.len()]) * 3 + n(w[i %% w.len()]) } }
pub fn mk2(r: R) fn(Int) Int { v := r.items
 g := fn(i: Int) Int { h := fn() Int { n(v[i %% v.len()]) }
  h() + v.len() }
 g }
pub fn mk3(v: Vector<X>) fn(Int) Int { fn(i: Int) Int { v := v.append(e(i))
 v[0] = e(i + 1)
 k := fn() Int { n(v[0]) + n(v[v.len() - 1]) + v.len() }
 k() } }
pub fn longer(v: Vector<X>) Int { if v.len() < 5 { return longer(v.append(e(1))) }
 v.len() }
pub fn col(k: Int) Vector<X> { collect i in 0..k { e(i + 1) } }
pub fn mr(k: Int) R { R.{ id: k, items: collect i in 0..k { e(i * 3) } } }
pub fn ap<A, B>(f: fn(A) B, a: A) B { f(a) }
pub fn id<T>(x: T) T { x }
pub fn total(r: R) Int { s := 0
 for i in 0..r.items.len() { s = s * 2 + n(r.items[i]) }
 s }
'''


def py(m):
    def mk3(v):
        def f(i):
            u = v + [m(i)]
            u = [m(i + 1)] + u[1:]
            return u[0] + u[-1] + len(u)
        return f
    return dict(
        E=m,
        mk=lambda v, w: lambda i: v[i % len(v)] * 3 + w[i % len(w)],
        mk2=lambda r: lambda i: r[i % len(r)] + len(r),
        mk3=mk3,
        col=lambda k: [m(i + 1) for i in range(k)],
        mr=lambda k: [m(i * 3) for i in range(k)],
        st=lambda v, i, x: v[:i] + [x] + v[i + 1:],
        total=lambda r: reduce(lambda a, b: a * 2 + b, r, 0))


class G:
    def __init__(self, seed):
        self.r = random.Random(seed)
        self.c = 0

    def nm(self, p):
        self.c += 1
        return f'{p}{self.c}'

    def pick(self, sc, k):
        a = [x for x, t in sc.items() if t == k]
        return self.r.choice(a) if a else None

    def vec(self, sc, d=0):
        v = self.pick(sc, 'v')
        r = self.pick(sc, 'r')
        k = self.r.randrange(15)
        n = self.r.randrange(3, 6)
        if k < 3 and v:
            return (v, v)
        if k < 7 and r:
            return (f'{r}.items', r)
        if k == 7:
            return (f'(collect i in 0..{n} {{ L.e(i + {n}) }})', f'[E(i+{n}) for i in range({n})]')
        if k == 8:
            return (f'L.col({n})', f'col({n})')
        if k == 9:
            return ('[L.e(1), L.e(4), L.e(6)]', '[E(1),E(4),E(6)]')
        if d < 2:
            a, b = self.vec(sc, d + 1)
            if k == 10:
                return (f'L.id({a})', b)
            if k == 11:
                return (f'{a}.slice(0, 3)', f'({b})[:3]')
            if k == 12:
                return (f'(case ({a}, 1) {{ (q, _) => q }})', b)
            if k == 13:
                c, e = self.vec(sc, d + 1)
                i, j = self.i(sc, 2)
                return (f'(if {i} % 2 == 0 {{ {a} }} else {{ {c} }})', f'(({b}) if ({i})%2==0 else ({e}))'.replace(i, j) if i != j else f'(({b}) if ({j})%2==0 else ({e}))')
            if k == 14:
                return (f'{a}.append(L.e({n}))', f'(({b})+[E({n})])')
        return self.vec(sc, d + 1) if d < 6 else ('L.col(4)', 'col(4)')

    def i(self, sc, d=0):
        v = self.pick(sc, 'v')
        f = self.pick(sc, 'f')
        r = self.pick(sc, 'r')
        i = self.pick(sc, 'i')
        k = self.r.randrange(10)
        if d < 2 and k == 0:
            a, b = self.i(sc, d + 1)
            c, e = self.i(sc, d + 1)
            return (f'({a} + {c})', f'({b}+{e})')
        if k < 5 and v:
            j = self.r.randrange(3)
            return (f'L.n({v}[{j}])', f'{v}[{j}]')
        if k == 5 and v:
            return (f'{v}.len()', f'len({v})')
        if k < 8 and f:
            j = self.r.randrange(4)
            return (f'{f}({j})', f'{f}({j})')
        if k == 8 and r:
            return (f'L.n({r}.items[1])', f'{r}[1]')
        if i:
            return (i, i)
        return ('7', '7')

    def clo(self, sc, d, ind):
        p = self.nm('p')
        fn = self.nm('g')
        inner = dict(sc)
        inner[p] = 'i'
        t, b = self.body(inner, d + 1, ind + ' ')
        sh = [x for x in sc if sc[x] == 'v' and re.search('(^|[ {;])' + x + '(\\[[^\\]]*\\])? = ', t, re.M)]
        t = ''.join((f'{ind} {x} := {x}\n' for x in sh)) + t
        snap = ','.join((f'{x}={x}' for x in sc))
        return (f'fn({p}: Int) Int {{\n{t}\n{ind}}}', [f"{ind}def {fn}({p}{(',' + snap if snap else '')}):"] + b, fn)

    def reads(self, v, m):
        """Several reads of the vector `v`, whose model is `m`."""
        js = [self.r.randrange(3) for _ in range(self.r.randrange(2, 4))]
        return (' + '.join([f'{v}.len()'] + [f'L.n({v}[{j}]) * {k + 2}' for k, j in enumerate(js)]),
                '+'.join([f'len({m})'] + [f'{m}[{j}]*{k + 2}' for k, j in enumerate(js)]))

    def grouped(self, sc, ind):
        """The field of a record, a branch that reads this field of others, one of which has a vector
        that changes afterwards, and then several reads of the first."""
        a, b, v = self.pick(sc, 'r'), self.pick(sc, 'r'), self.pick(sc, 'v')
        l, o, x, y, z = (self.nm(p) for p in 'irvri')
        i, j = self.i(sc)
        text, model = self.reads(x, x)
        n = self.r.randrange(9)
        sc.update({l: 'i', o: 'r', x: 'v', y: 'r', z: 'i'})
        return ([f'{l} := L.longer({a}.items)',
                 f'{o} := R.{{ id: 1, items: {v} }}',
                 f'{x} := {a}.items',
                 f'{y} := R.{{ id: 1, items: (if {i} % 2 == 0 {{ {o}.items }} else {{ {b}.items }}) }}',
                 f'{v} = {v}.append(L.e({n}))',
                 f'{z} := {text}'],
                [f'{ind}{l}=max(len({a}),5)', f'{ind}{o}={v}', f'{ind}{x}={a}',
                 f'{ind}{y}={o} if ({j})%2==0 else {b}', f'{ind}{v}={v}+[E({n})]', f'{ind}{z}={model}'])

    def deferred(self, sc, ind):
        """Reads at the exits of the block from here on, which is a `try` in the model."""
        q = self.nm('q')
        r, v = self.pick(sc, 'r'), self.pick(sc, 'v')
        source, model = (f'{r}.items', r) if self.r.randrange(3) else (v, v)
        text, value = self.reads(source, q)
        return (f'defer println("d ${{{text}}}")', [f'{ind}{q}={model}', f'{ind}try:'],
                [f'{ind}finally: out(f"d {{{value}}}")'])

    def leaving(self, name):
        """A function with several exits and deferred reads."""
        sc = {'a0': 'v', 'r0': 'r', 'd0': 'i'}
        T, P, ends, ind = ([], [], [], ' ')
        for _ in range(self.r.randrange(4, 9)):
            k = self.r.randrange(6)
            if k == 0 and len(ends) < 3 or not ends:
                t, p, end = self.deferred(sc, ind)
                T.append(t)
                P += p
                ends.insert(0, end)
                ind += ' '
            elif k == 1:
                (a, b), (c, e) = self.i(sc), self.i(sc)
                T.append(f'if {a} % 2 == 0 {{ return {c} }}')
                P.append(f'{ind}if ({b})%2==0: return {e}')
            elif k == 2:
                x = self.nm('i')
                (a, b), (c, e) = self.i(sc), self.i(sc)
                t, p, end = self.deferred(sc, ind + ' ')
                T.append(f'for {x} in 0..3 {{ {t}\n if {a} % 3 == {x} {{ {self.r.choice(["continue", "break"])} }}\n if {x} == 1 {{ return {c} }} }}')
                leave = 'continue' if 'continue' in T[-1] else 'break'
                P += [f'{ind}for {x} in range(3):'] + p + [f'{ind}  if ({b})%3=={x}: {leave}',
                                                           f'{ind}  if {x}==1: return {e}'] + end
            else:
                t, p = self.stmt(sc, 1, ind)
                T += t
                P += p
        a, b = self.i(sc)
        P.append(f'{ind}return {b}')
        for end in ends:
            P += end
        return ([f'fn {name}(a0: Vector<X>, r0: R, d0: Int) Int {{'] + T + [a, '}'],
                [f'def {name}(a0,r0,d0):'] + P)

    def stmt(self, sc, d, ind):
        k = self.r.randrange(19)
        if k > 16 and self.pick(sc, 'r') and self.pick(sc, 'v'):
            return self.grouped(sc, ind)
        if k < 3:
            a, b = self.vec(sc)
            x = self.nm('v')
            sc[x] = 'v'
            return ([f'{x} := {a}'], [f'{ind}{x}={b}'])
        if k == 3 and self.pick(sc, 'r'):
            x = self.nm('v')
            r = self.pick(sc, 'r')
            sc[x] = 'v'
            return ([f'{x} := {r}.items'], [f'{ind}{x}={r}'])
        if k == 4 and self.pick(sc, 'v'):
            v = self.pick(sc, 'v')
            i = self.r.randrange(3)
            return ([f'{v}[{i}] = L.e({i} + 5)'], [f'{ind}{v}=st({v},{i},E({i}+5))'])
        if k == 5 and self.pick(sc, 'v'):
            v = self.pick(sc, 'v')
            return ([f'{v} = {v}.append(L.e(3))'], [f'{ind}{v}={v}+[E(3)]'])
        if k == 6:
            a, b = self.vec(sc)
            x = self.nm('r')
            sc[x] = 'r'
            return ([f'{x} := R.{{ id: 1, items: {a} }}'], [f'{ind}{x}={b}'])
        if k == 7:
            x = self.nm('f')
            w = self.r.randrange(3)
            a, b = self.vec(sc)
            if w == 0:
                c, e = self.vec(sc)
                T, P = (f'L.mk({a}, {c})', f'mk({b},{e})')
            elif w == 1:
                r = self.pick(sc, 'r')
                T, P = (f'L.mk2({r})', f'mk2({r})') if r else (f'L.mk3({a})', f'mk3({b})')
            else:
                T, P = (f'L.mk3({a})', f'mk3({b})')
            sc[x] = 'f'
            return ([f'{x} := {T}'], [f'{ind}{x}={P}'])
        if k == 8 and self.pick(sc, 'v'):
            v = self.pick(sc, 'v')
            x = self.nm('i')
            return ([f'for {x} in 0..3 {{ {v}[{x}] = L.e({x} + L.n({v}[0])) }}'], [f'{ind}for {x} in range(3): {v}=st({v},{x},E({x}+{v}[0]))'])
        if k == 9 and self.pick(sc, 'v'):
            v = self.pick(sc, 'v')
            a, b = self.vec(sc)
            c, e = self.i(sc)
            return ([f'if {c} % 2 == 0 {{ {v} = {a} }}'], [f'{ind}if {e}%2==0: {v}={b}'])
        if d < 3:
            c, l, fn = self.clo(sc, d, ind)
            x = self.nm('f')
            w = self.r.randrange(8)
            a, b = self.vec(sc)
            if w < 2:
                t = [f'{x} := {c}']
            elif w == 2:
                t = [f'{x} := L.id({c})']
            elif w == 3:
                h = self.nm('h')
                t = [f'{h} := H.{{ f: {c}, v: {a} }}', f'{x} := {h}.f']
            elif w == 4:
                h = self.nm('h')
                t = [f'{h} := [{c}]', f'{x} := {h}[0]']
            elif w == 5:
                h = self.nm('h')
                t = [f'{h}: Cell<fn(Int) Int> = Cell.new({c})', f'{x} := {h}.get()']
            elif w == 6:
                y = self.nm('i')
                sc[y] = 'i'
                return ([f'{x} := {c}', f'{y} := Task.spawn(fn() {{ L.ap({x}, 2) }}).await()'], l + [f'{ind}{y}={fn}(2)'])
            else:
                y = self.nm('i')
                sc[y] = 'i'
                return ([f'{y} := [0, 1, 2].map({c}).fold(0, fn(a, b) {{ a * 3 + b }})'], l + [f'{ind}{y}=({fn}(0)*3+{fn}(1))*3+{fn}(2)'])
            sc[x] = 'f'
            return (t, l + [f'{ind}{x}={fn}'])
        y = self.nm('i')
        a, b = self.i(sc)
        sc[y] = 'i'
        return ([f'{y} := {a}'], [f'{ind}{y}={b}'])

    def body(self, sc, d, ind):
        T, P = ([], [])
        for _ in range(self.r.randrange(0 if d else 4, 3 if d else 11)):
            t, p = self.stmt(sc, d, ind)
            T += [ind + x for x in t]
            P += p
        rs = [self.i(sc) for _ in range(1 if d > 1 else 3)]
        if d == 0:
            vs = [x for x, t in sc.items() if t == 'v']
            rs += [(f'L.n({v}[0]) + {v}.len()', f'{v}[0]+len({v})') for v in vs]
            rs += [(f'L.total({x})', f'total({x})') for x, t in sc.items() if t == 'r']
            rs += [(f'{x}(1)',) * 2 for x, t in sc.items() if t == 'f']
        T.append(ind + ' + '.join((f'{a} * {j + 1}' if a[0] != 'L' or '+' not in a else f'({a}) * {j + 1}' for j, (a, _) in enumerate(rs))))
        P.append(ind + 'return ' + '+'.join((f'({b})*{j + 1}' for j, (_, b) in enumerate(rs))))
        return ('\n'.join(T), P)

    def prog(self):
        T = ['use lib as l', 'use lib.{R, H, X}'.replace('use lib as l', '')]
        P = []
        for _ in range(self.r.randrange(1, 4)):
            f = self.nm('fun')
            sc = {'a0': 'v', 'r0': 'r', 'd0': 'i'}
            t, b = self.body(sc, 0, ' ')
            T += [f'fn {f}(a0: Vector<X>, r0: R, d0: Int) Int {{\n if d0 == 0 {{ return 1 }}\n rr := {f}(r0.items, R.{{ id: 0, items: a0 }}, d0 - 1)\n res := {{\n{t}\n }}\n res % 1000003 + rr\n}}']
            P += [f'def {f}_b(a0,r0,d0):'] + b + [f'def {f}(a0,r0,d0):', f' if d0==0: return 1', f' return {f}_b(a0,r0,d0)%1000003+{f}(r0,a0,d0-1)']
            for a, b in (('L.col(4)', 'col(4)'), ('[L.e(2), L.e(3), L.e(9)]', '[E(2),E(3),E(9)]')):
                T.append(f'println("${{{f}({a}, L.mr(5), 2)}}")')
                P.append(f'out({f}({b},mr(5),2))')
        if self.r.random() < .5:
            f = self.nm('leave')
            t, p = self.leaving(f)
            T += t
            P += p
            for d in range(2):
                T.append(f'println("${{{f}(L.col(4), L.mr(5), {d})}}")')
                P.append(f'out({f}(col(4),mr(5),{d}))')
        return ('\n'.join(T).replace('L.', 'l.') + '\n', '\n'.join(P))


def generate(seed):
    ty = list(EL)[seed % 4]
    mk, rd, m = EL[ty]
    text, model = G(seed).prog()
    printed = []
    env = py(m)
    env['out'] = lambda x: printed.append(f'{x}\n')
    exec(model, env)
    return [Program({'main': text, 'lib': LIB % (ty, mk, rd)}, Ran(''.join(printed)))]
