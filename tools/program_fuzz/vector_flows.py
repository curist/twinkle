"""Vectors of Int, Float, Bool, Byte and String that move between functions and modules.

They pass through generic functions, records, enums, closures, cells, dicts and tasks of another
module, and keep old versions beside updated ones. The same statements are emitted in Python
and run there."""
import random
import re

from case import Program, Ran

# type -> (the element for an Int, the Int for an element, the model of the first)
EL = {
    'Int': ('n', 'x', lambda n: n),
    'Float': ('Int.to_float(n)', 'Float.to_int(x)', lambda n: n),
    'Bool': ('n % 2 == 1', 'if x { 1 } else { 0 }', lambda n: n % 2),
    'Byte': ('case Byte.from_int(n % 256) { .Some(b) => b, .None => error("b") }', 'x.to_int()', lambda n: n % 256),
    'String': ('"${n}"', 'Int.from_string(x).unwrap()', lambda n: n),
}
LIB = '''pub type X = %s
pub fn e(n: Int) %s { %s }
pub fn n(x: %s) Int { %s }
pub type R = .{ vs: Vector<%s>, k: Int }
pub type N = .{ r: R, t: Int }
pub type G<A> = .{ g: A, j: Int }
pub type E = { A(Vector<%s>), B(Vector<%s>, Int), C, D(R) }
pub type M = { Nil, Rec(M, Vector<%s>) }
pub gv: Vector<%s> = collect i in 0..5 { e(i) }
pub gr: R = R.{ vs: collect i in 0..4 { e(i + 1) }, k: 2 }
pub gs: R = R.{ vs: gv, k: 3 }
pub fn mkr(n: Int) R { R.{ vs: collect i in 0..n { e(i) }, k: n } }
pub fn rr(r: R) Int { n(r.vs[1]) + r.vs.len() }
pub fn h(v: Vector<%s>) Int {
  s := v.len()
  for x in v { s = (s * 31 + n(x)) %% 1000003 }
  s
}
pub fn rep<T>(x: T, c: Int) Vector<T> { collect i in 0..c { x } }
pub fn pick<T>(c: Bool, a: T, b: T) T { if c { a } else { b } }
pub fn grow<T>(v: Vector<T>, x: T, c: Int) Vector<T> {
  for i in 0..c { v = .append(x) }
  v
}
pub fn stack<T>(v: Vector<T>, x: T, c: Int) Vector<T> {
  for i in 0..c { v = if i %% 3 < 2 { v.append(x) } else { v.drop_last() } }
  v
}
pub fn fill<T>(v: Vector<T>, x: T) Vector<T> {
  for i in 0..v.len() { v[i] = x }
  v
}
pub fn rcur(v: Vector<%s>, d: Int) Vector<%s> {
  if d == 0 { return v }
  w := v.append(e(d))
  w[0] = v[1]
  rcur(w, d - 1)
}
pub fn two(v: Vector<%s>, x: Int) (Vector<%s>, Vector<%s>) {
  w := v.append(e(x))
  v[0] = e(x + 1)
  (v, w)
}
pub fn setg(r: R) R {
  r.vs = gv
  r
}
'''
USE = '''use .lib.{e, n, h, rep, pick, grow, stack, fill, rcur, two, setg, mkr, rr, gv, gr, gs, X, R, N, G, E, M}
'''
PY = '''
def e(n): return I(n)
def n(x): return x
def st(v,i,x): v=list(v); v[i]=x; return v
def ap(v,x): return list(v)+[x]
gv=[e(i) for i in range(5)]
gr=dict(vs=[e(i+1) for i in range(4)],k=2)
gs=dict(vs=gv,k=3)
def mkr(n): return dict(vs=[e(i) for i in range(n)],k=n)
def rr(r): return r['vs'][1]+len(r['vs'])
def h(v):
  s=len(v)
  for x in v: s=(s*31+x)%1000003
  return s
def rep(x,c): return [x]*c
def pick(c,a,b): return a if c else b
def grow(v,x,c): return list(v)+[x]*c
def stack(v,x,c):
  v=list(v)
  for i in range(c):
    if i%3<2: v.append(x)
    else: v.pop()
  return v
def fill(v,x): return [x]*len(v)
def rcur(v,d):
  if d==0: return v
  w=ap(v,e(d)); w=st(w,0,v[1]); return rcur(w,d-1)
def two(v,x): return (st(v,0,e(x+1)),ap(v,e(x)))
def setg(r): return dict(r,vs=gv)
'''


class S:
    def __init__(self, seed, ty):
        self.r = random.Random(seed)
        self.top = False
        self.c = 0
        self.ty = ty
        self.noise = self.r.choice([0, 0, 0.05, 0.05, 0.15, 0.4])

    def nm(self, p):
        self.c += 1
        return f'{p}{self.c}'

    def of(self, sc, t):
        return [k for k, v in sc.items() if v == t]

    def i(self, sc, d=0):
        r = self.r
        k = r.randrange(5 if d < 2 else 2)
        iv = self.of(sc, 'i')
        vv = self.of(sc, 'v')
        if k == 0 or (k == 1 and (not iv)) or (k > 1 and (not vv)):
            c = str(r.randrange(20))
            return (c, c)
        if k == 1:
            q = r.choice(iv)
            return (q, q)
        v = r.choice(vv)
        if k == 2:
            return (f'{v}.len()', f'len({v})')
        if k == 3:
            c = r.randrange(2)
            return (f'n({v}[{c}])', f'{v}[{c}]')
        a, b = self.i(sc, d + 1)
        return (f'(({a} + {v}.len()) % 50)', f'(({b}+len({v}))%50)')

    def c_(self, sc):
        a, b = self.i(sc)
        c, d = self.i(sc)
        o = self.r.choice(['<', '==', '>'])
        return (f'{a} {o} {c}', f'{b}{o}{d}')

    def v(self, sc, d=0):
        r = self.r
        vv = self.of(sc, 'v')
        if vv and r.random() < (0.45 if d == 0 else 0.7):
            q = r.choice(vv)
            return (q, q)
        noisy = r.random() < self.noise
        ks = ['coll', 'app', 'set', 'fld', 'clo', 'clo2', 'if', 'tup', 'rep', 'enum'] if not noisy else ['slice', 'cat', 'get', 'cell', 'dict', 'vv', 'task', 'pick', 'grow', 'fill', 'rcur', 'g', 'gfld', 'opt', 'dl', 'map', 'two', 'lit']
        k = r.choice(ks)
        if d > 2:
            k = 'coll'
        if k == 'coll':
            c = r.choice([2, 3, 5, 33])
            o = r.randrange(5)
            q = self.nm('z')
            return (f'(collect {q} in 0..{c} {{ e({q} + {o}) }})', f'[e({q}+{o}) for {q} in range({c})]')
        if k == 'lit':
            a, b = self.i(sc, 1)
            return (f'[e({a}), e(1)]', f'[e({b}),e(1)]')
        if k == 'rep':
            a, b = self.i(sc, 1)
            return (f'rep(e({a}), 3)', f'rep(e({b}),3)')
        if k == 'g':
            return ('gv', 'gv')
        if k == 'gfld':
            q = r.choice(['gr', 'gs'])
            return (f'{q}.vs', f"{q}['vs']")
        if k == 'fld':
            o = self.of(sc, 'r')
            if o:
                q = r.choice(o)
                return (f'{q}.vs', f"{q}['vs']")
            o = self.of(sc, 'n')
            if o:
                q = r.choice(o)
                return (f'{q}.r.vs', f"{q}['r']['vs']")
            a, b = self.v(sc, d + 1)
            return (f'R.{{ vs: {a}, k: 1 }}.vs', b)
        a, b = self.v(sc, d + 1)
        if k == 'app':
            x, y = self.i(sc, 1)
            return (f'{a}.append(e({x}))', f'ap({b},e({y}))')
        if k == 'set':
            x, y = self.i(sc, 1)
            c = r.randrange(2)
            return (f'{a}.set_at({c}, e({x}))', f'st({b},{c},e({y}))')
        if k in ('clo', 'clo2'):
            o = self.of(sc, 'f')
            if o:
                q = r.choice(o)
                return (f'{q}({a})', f'{q}({b})')
            return (a, b)
        if k == 'if':
            x, y = self.v(sc, d + 1)
            c, w = self.c_(sc)
            return (f'(if {c} {{ {a} }} else {{ {x} }})', f'({b} if {w} else {y})')
        if k == 'tup':
            o = self.of(sc, 't')
            if o:
                q = r.choice(o)
                return (f'{q}._0', f'{q}[0]')
            return (f'(case ({a}, 1) {{ (q, _) => q }})', b) if r.random() < 0.5 else (f'({a}, 1)._0', b)
        if k == 'enum':
            q = self.nm('q')
            w = self.nm('q')
            x, y = self.i(sc, 1)
            if r.random() < 0.5:
                return (f'(case E.B({a}, {x}) {{ .A({q}) => {q}, .B({q}, {w}) => {q}.append(e({w})), .C => gv, .D({q}) => {q}.vs }})', f'ap({b},e({y}))')
            return (f'(case E.A({a}) {{ .A({q}) => {q}, .B({q}, _) => {q}, .C => rep(e(0), 2), .D({q}) => {q}.vs }})', b)
        if k == 'slice':
            return (f'{a}.slice(0, 2)', f'{b}[0:2]')
        if k == 'dl':
            return (f'{a}.append(e(1)).drop_last()', b)
        if k == 'cat':
            x, y = self.v(sc, d + 1)
            return (f'{a}.concat({x}.slice(0, 2))', f'({b}+{y}[0:2])')
        if k == 'get':
            return (f'{a}.append({a}.get(1).unwrap_or(e(0)))', f'ap({b},{b}[1])')
        if k == 'cell':
            return (f'Cell.new({a}).get()', b)
        if k == 'opt':
            return (f'Option.Some({a}).unwrap_or(gv)', b)
        if k == 'dict':
            return (f'{{ d: Dict<Int, Vector<X>> = Dict.new()\n d[1] = {a}\n d.get(1).unwrap_or(gv) }}', b)
        if k == 'vv':
            x, y = self.v(sc, d + 1)
            return (f'[{a}, {x}][1]', f'[{b},{y}][1]')
        if k == 'task':
            return (f'Task.spawn(fn() {{ {a} }}).await()', b)
        if k == 'pick':
            x, y = self.v(sc, d + 1)
            c, w = self.c_(sc)
            return (f'pick({c}, {a}, {x})', f'pick({w},{b},{y})')
        if k == 'grow':
            x, y = self.i(sc, 1)
            return (f'grow({a}, e({x}), 2)', f'grow({b},e({y}),2)')
        if k == 'fill':
            x, y = self.i(sc, 1)
            return (f'fill({a}, e({x}))', f'fill({b},e({y}))')
        if k == 'rcur':
            return (f'rcur({a}, 2)', f'rcur({b},2)')
        if k == 'map':
            q = self.nm('m')
            return (f'{a}.map(fn({q}: X) X {{ e(n({q}) + 1) }})', f'[e({q}+1) for {q} in {b}]')
        if k == 'two':
            c = r.randrange(2)
            return (f'two({a}, 3)._{c}', f'two({b},3)[{c}]')

    def block(self, sc, d, m, ind):
        sc = dict(sc)
        T = []
        P = []
        for _ in range(m):
            t, p = self.s(sc, d, ind)
            T += t
            P += p
        return (T or ['{}'], P or [ind + 'pass'])

    def s(self, sc, d, ind):
        r = self.r
        vv = self.of(sc, 'v')
        mv = [x for x in vv if not x.startswith('q')]
        k = r.choice(['new', 'new', 'asg', 'set', 'set', 'app', 'app', 'stk', 'dep', 'rec', 'rup', 'rset', 'rapp', 'nest', 'nset', 'clo', 'iclo', 'tup', 'dtup', 'for', 'for', 'if', 'if', 'caseo', 'enum', 'itr', 'cell', 'dict', 'vv', 'task', 'ret', 'chain', 'swap', 'pr', 'gen', 'brk', 'vvset', 'optst'])
        if not mv and k in ('asg', 'set', 'app', 'stk', 'dep', 'chain', 'swap', 'itr'):
            k = 'new'
        J = lambda t, p: ([t], [ind + p])
        if k == 'new':
            a, b = self.v(sc)
            q = self.nm('v')
            sc[q] = 'v'
            return J(f'{q} := {a}', f'{q}={b}')
        if k == 'asg':
            a, b = self.v(sc)
            q = r.choice(mv)
            return J(f'{q} = {a}', f'{q}={b}')
        if k == 'set':
            q = r.choice(mv)
            x, y = self.i(sc)
            c = r.randrange(2)
            return J(f'{q}[{c}] = e({x})', f'{q}=st({q},{c},e({y}))')
        if k == 'app':
            q = r.choice(mv)
            x, y = self.i(sc)
            return J(f'{q} = .append(e({x}))', f'{q}=ap({q},e({y}))')
        if k == 'stk':
            q = r.choice(mv)
            x, y = self.i(sc)
            m = r.choice([2, 5, 34])
            if r.random() < .3:
                return J(f'{q} = stack({q}, e({x}), {m})', f'{q}=stack({q},e({y}),{m})')
            i = self.nm('i')
            w = self.nm('v')
            sc[w] = 'v'
            return ([f'{w} := {q}', f'for {i} in 0..{m} {{', f'{q} = .append(e({i} + {x})).append(e({i}))', f'if {i} == 1 {{ {w} = {q} }}', '}',
                     f'for {q}.len() > {w}.len() {{ {q} = .drop_last() }}'],
                    [ind + f'{w}={q}', ind + f'for {i} in range({m}):', ind + f' {q}=ap(ap({q},e({i}+{y})),e({i}))', ind + f' if {i}==1: {w}={q}',
                     ind + f'{q}={q}[:len({w})]'])
        if k == 'dep':
            q = r.choice(mv)
            w = self.nm('v')
            x, y = self.i(sc)
            sc[w] = 'v'
            return ([f'{w} := {q}.append(e({x}))', f'{q}[0] = {w}[1]'], [ind + f'{w}=ap({q},e({y}))', ind + f'{q}=st({q},0,{w}[1])'])
        if k == 'chain':
            q = r.choice(mv)
            return J(f'{q} = {q}.append(e(1)).append(e(2)).set_at(1, {q}[0])', f'{q}=st(ap(ap({q},e(1)),e(2)),1,{q}[0])')
        if k == 'swap':
            q = r.choice(mv)
            t = self.nm('t')
            return ([f'{t} := {q}[0]', f'{q}[0] = {q}[1]', f'{q}[1] = {t}'], [ind + f'{t}={q}[0]', ind + f'{q}=st({q},0,{q}[1])', ind + f'{q}=st({q},1,{t})'])
        if k == 'itr':
            q = r.choice(mv)
            o = r.choice(mv)
            x = self.nm('x')
            i = self.nm('i')
            return ([f'for {i} in 0..2 {{ {o}[{i}] = {q}[1 - {i}] }}'], [ind + f'for {i} in range(2): {o}=st({o},{i},{q}[1-{i}])'])
        if k == 'rec':
            a, b = self.v(sc)
            q = self.nm('r')
            sc[q] = 'r'
            return J(f'{q} := R.{{ vs: {a}, k: 1 }}', f'{q}=dict(vs={b},k=1)')
        o = self.of(sc, 'r')
        if k in ('rup', 'rset', 'rapp', 'nest'):
            if not o:
                q = self.nm('r')
                sc[q] = 'r'
                return J(f'{q} := mkr(3)', f'{q}=mkr(3)')
            q = r.choice(o)
            if k == 'rup':
                a, b = self.v(sc)
                return J(f'{q}.vs = {a}', f'{q}=dict({q},vs={b})')
            x, y = self.i(sc)
            if k == 'rset':
                return J(f'{q}.vs[1] = e({x})', f"{q}=dict({q},vs=st({q}['vs'],1,e({y})))")
            if k == 'rapp':
                return J(f'{q}.vs = .append(e({x}))', f"{q}=dict({q},vs=ap({q}['vs'],e({y})))")
            w = self.nm('n')
            sc[w] = 'n'
            return J(f'{w} := N.{{ r: {q}, t: 0 }}', f'{w}=dict(r={q},t=0)')
        if k == 'nset':
            o = self.of(sc, 'n')
            if not o:
                return J('{}', 'pass')
            q = r.choice(o)
            x, y = self.i(sc)
            return J(f'{q}.r.vs[0] = e({x})', f"{q}=dict({q},r=dict({q}['r'],vs=st({q}['r']['vs'],0,e({y}))))")
        if k in ('clo', 'iclo'):
            q = self.nm('f')
            p = self.nm('p')
            sub = {a: b for a, b in sc.items()}
            dflt = ''.join((f',{a}={a}' for a in sub))
            sub[p] = 'v' if k == 'clo' else 'i'
            if k == 'clo':
                b1, p1 = self.block(sub, 2, r.randrange(0, 3), ind + ' ')
                a, b = self.v(sub)
                sc[q] = 'f'
                # A closure can only rebind its own variables.
                own = [f'{x} := {x}' for x in sc
                       if any(re.search(rf'(^|{{ ){x}(\.\w+)*(\[[^\]]*\])? = ', line) for line in b1)]
                return ([f'{q} := fn({p}: Vector<X>) Vector<X> {{'] + own + (b1 if b1 != ['{}'] else []) + [a, '}'], [ind + f'def {q}({p}{dflt}):'] + p1 + [ind + f' return {b}'])
            a, b = self.i(sub)
            sc[q] = 'g'
            return ([f'{q} := fn({p}: Int) Int {{ {a} }}', f'println("${{{q}(2)}}")'], [ind + f'def {q}({p}{dflt}): return {b}', ind + f'print({q}(2))'])
        if k == 'tup':
            a, b = self.v(sc)
            c, w = self.v(sc)
            q = self.nm('t')
            sc[q] = 't'
            return J(f'{q} := ({a}, {c})', f'{q}=({b},{w})')
        if k == 'dtup':
            a, b = self.v(sc)
            x, y = self.i(sc)
            q = self.nm('v')
            w = self.nm('v')
            sc[q] = 'v'
            sc[w] = 'v'
            return J(f'({q}, {w}) := two({a}, {x})', f'{q},{w}=two({b},{y})')
        if k == 'for' and d < 2:
            i = self.nm('i')
            sub = dict(sc)
            sub[i] = 'i'
            T, P = self.block(sub, d + 1, r.randrange(1, 5), ind + ' ')
            m = r.randrange(1, 4)
            return ([f'for {i} in 0..{m} {{'] + T + ['}'], [ind + f'for {i} in range({m}):'] + P)
        if k == 'brk' and d < 2:
            i = self.nm('i')
            sub = dict(sc)
            sub[i] = 'i'
            T, P = self.block(sub, d + 1, r.randrange(1, 3), ind + ' ')
            T2, P2 = self.block(sub, d + 1, 1, ind + ' ')
            c, w = self.c_(sub)
            z = r.choice(['break', 'continue'])
            return ([f'for {i} in 0..4 {{'] + T + [f'if {c} {{ {z} }}'] + T2 + ['}'], [ind + f'for {i} in range(4):'] + P + [ind + f' if {w}: {z}'] + P2)
        if k == 'if' and d < 2:
            c, w = self.c_(sc)
            T, P = self.block(sc, d + 1, r.randrange(1, 4), ind + ' ')
            T2, P2 = self.block(sc, d + 1, r.randrange(1, 3), ind + ' ')
            return ([f'if {c} {{'] + T + ['} else {'] + T2 + ['}'], [ind + f'if {w}:'] + P + [ind + 'else:'] + P2)
        if k == 'caseo' and d < 2:
            a, b = self.v(sc)
            c, w = self.c_(sc)
            q = self.nm('q')
            sub = dict(sc)
            sub[q] = 'v'
            T, P = self.block(sub, d + 1, 2, ind + ' ')
            T2, P2 = self.block(sc, d + 1, 1, ind + ' ')
            o = self.nm('o')
            return ([f'{o}: Vector<X>? = if {c} {{ .Some({a}) }} else {{ .None }}', f'case {o} {{', f'.Some({q}) => {{'] + T + ['},', '.None => {'] + T2 + ['},', '}'], [ind + f'{o}={b} if {w} else None', ind + f'if {o} is not None:', ind + f' {q}={o}'] + P + [ind + 'else:'] + P2)
        if k == 'enum' and d < 2:
            a, b = self.v(sc)
            x, y = self.i(sc)
            q = self.nm('q')
            w = self.nm('q')
            sub = dict(sc)
            sub[q] = 'v'
            T, P = self.block(sub, d + 1, 2, ind + ' ')
            u = self.nm('u')
            c, cw = self.c_(sc)
            z, zy = self.v(sc)
            return ([f'{u} := if {c} {{ E.B({a}, {x}) }} else {{ E.D(R.{{ vs: {z}, k: 0 }}) }}', f'case {u} {{', f'.B({q}, _) => {{'] + T + ['},', f'.D({w}) => println("${{rr({w})}}"),', '_ => {},', '}'], [ind + f'if {cw}:', ind + f' {q}={b}'] + P + [ind + 'else:', ind + f' {w}={zy}', ind + f' print({w}[1]+len({w}))'])
        if k == 'gen':
            a, b = self.v(sc)
            q = self.nm('v')
            g = self.nm('g')
            sc[q] = 'v'
            return ([f'{g} := G.{{ g: {a}, j: 1 }}', f'{q} := {g}.g'], [ind + f'{q}={b}'])
        if k == 'ret' and d > 0 and (not self.top) and (r.random() < 0.3):
            a, b = self.v(sc)
            c, w = self.c_(sc)
            return J(f'if {c} {{ return {a} }}', f'if {w}: return {b}')
        if r.random() < self.noise * 2:
            a, b = self.v(sc)
            q = self.nm('v')
            if k == 'cell':
                c = self.nm('c')
                x, y = self.v(sc)
                sc[q] = 'v'
                return ([f'{c} := Cell.new({a})', f'{c}.set({x})', f'{q} := {c}.get()'], [ind + f'{b}; {q}={y}'])
            if k == 'dict':
                c = self.nm('d')
                sc[q] = 'v'
                return ([f'{c}: Dict<String, Vector<X>> = Dict.new()', f'{c}["a"] = {a}', f'{q} := {c}["a"].unwrap_or(gv)'], [ind + f'{q}={b}'])
            if k == 'vv':
                c = self.nm('w')
                x, y = self.i(sc)
                sc[q] = 'v'
                return ([f'{c} := collect i in 0..3 {{ {a} }}', f'{c}[1][0] = e({x})', f'{q} := {c}[1].concat({c}[2])'], [ind + f'{c}=[{b} for _ in range(3)]; {q}=st({c}[1],0,e({y}))+{c}[2]'])
            if k == 'task':
                c = self.nm('k')
                sc[q] = 'v'
                return ([f'{c} := Task.spawn(fn() {{ {a} }})', f'{q} := {c}.await()'], [ind + f'{q}={b}'])
            return J(f'println("${{h({a})}}")', f'print(h({b}))')
        if k in ('cell', 'dict', 'vv', 'task'):
            a, b = self.v(sc)
            return J(f'println("${{h({a})}}")' if self.noise else '{}', f'print(h({b}))' if self.noise else 'pass')
        x, y = self.i(sc)
        return J(f'println("${{{x}}}")', f'print({y})')

    def prog(self):
        T = [USE]
        P = []
        for _ in range(self.r.randrange(2, 5)):
            f = self.nm('fn_')
            p = self.nm('p')
            sc = {p: 'v', 'q0': 'i'}
            t, b = ([], [])
            for _ in range(self.r.randrange(4, 12)):
                a, c = self.s(sc, 0, ' ')
                t += a
                b += c
            for q in self.of(sc, 'v'):
                t.append(f'println("${{n({q}[0]) + {q}.len() * 100}}")')
                b.append(f' print({q}[0]+len({q})*100)')
            for q in self.of(sc, 'r'):
                t.append(f'println("${{rr({q})}}")')
                b.append(f' print(rr({q}))')
            a, c = self.v(sc)
            T += [f'fn {f}({p}: Vector<X>, q0: Int) Vector<X> {{'] + t + [a, '}']
            P += [f'def {f}({p},q0):'] + b + [f' return {c}']
            for z in (3, 34):
                T.append(f'println("${{h({f}(rep(e(1), {z}), {z}))}}")')
                P.append(f'print(h({f}(rep(e(1),{z}),{z})))')
        self.top = True
        sc = {}
        for _ in range(self.r.randrange(2, 9)):
            a, c = self.s(sc, 0, '')
            T += a
            P += c
        for q in self.of(sc, 'v'):
            T.append(f'println("${{h({q})}}")')
            P.append(f'print(h({q}))')
        return ('\n'.join(T) + '\n', PY + '\n'.join(P))


def generate(seed):
    ty = list(EL)[seed % len(EL)]
    mk, rd, image = EL[ty]
    text, model = S(seed, ty).prog()
    printed = []
    exec(model, {'I': image, 'print': lambda x: printed.append(f'{int(x)}\n')})
    lib = LIB % (ty, ty, mk, ty, rd, *[ty] * (LIB.count('%s') - 5))
    return [Program({'main': text, 'lib': lib}, Ran(''.join(printed)))]
