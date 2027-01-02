"""Generic functions that assign through `IndexRead` and `IndexWrite`.

One random body is written as a generic function over C (a collection of D) and D (a collection
of E). It is used with vectors, with a type that logs its `at` and `set_at`, and with mixes of
them. A twin with concrete vector types has the same body. Index helpers log too, so the order
and number of evaluations are compared."""
import copy
import random

from case import Program, Ran

HDR = '''type Log<T> = .{ xs: Vector<T>, n: Int }
trace: Cell<Vector<Int>> = Cell.new([])
fn note(n: Int) Int {
  trace.update(fn(l) { l.append(n) })
  n
}
fn len<T>(l: Log<T>) Int { l.xs.len() }
fn at<T>(l: Log<T>, i: Int) T {
  note(100 + i)
  l.xs[i]
}
fn set_at<T>(l: Log<T>, i: Int, v: T) Log<T> {
  note(200 + i)
  .{ xs: l.xs.set_at(i, v), n: l.n + 1 }
}
fn append<T>(l: Log<T>, v: T) Log<T> { .{ xs: l.xs.append(v), n: l.n } }
fn log<T>(xs: Vector<T>) Log<T> { .{ xs, n: 0 } }
type Box<C> = .{ items: C, n: Int }
type Pt = .{ x: Int, s: String }
type Out<C, D> = .{ keep: C, c: C, r: Box<C>, d: D, v: Vector<D>, i: Int, j: Int }
'''

class Log:
    def __init__(s, xs): s.xs, s.n = xs, 0

class M:
    """The state of one run of the body."""
    def __init__(s, env): s.env, s.trace = env, []
    def get(s, coll, i):
        if isinstance(coll, Log):
            s.trace.append(100 + i); return coll.xs[i]
        return coll[i]
    def put(s, coll, i, v):
        new = copy.copy(coll)
        if isinstance(coll, Log):
            s.trace.append(200 + i); new.xs = list(coll.xs); new.xs[i] = v; new.n += 1
        else: new[i] = v
        return new

class Gen:
    """Each method returns (source, function of M)."""
    def __init__(s, seed, elem): s.r, s.elem, s.loop = random.Random(seed), elem, 0
    def idx(s, depth=0, target=False):
        k = s.r.randrange(8 if depth < 2 else 5)
        n = s.r.randrange(3); v = s.r.choice(['i', 'j'] + ['k'] * bool(s.loop))
        if k == 0: return str(n), lambda m: n
        if k <= 2: return v, lambda m: m.env[v]
        if k == 3:
            def f(m): m.trace.append(n); return n
            return f'note({n})', f
        if k == 4: return f'({v} + {n}) % 3', lambda m: (m.env[v] + n) % 3
        w = s.r.choice('ij')
        a, fa = s.idx(depth + 1)
        if target and k == 5:
            st, fst = s.assign(depth + 1)
            def f(m): fst(m); return fa(m)
            return '{\n' + st + '\n' + a + '\n}', f
        def f(m): m.env[w] = n; return fa(m)
        return '{\n' + f'{w} = {n}\n{a}' + '\n}', f
    def C(s):
        return s.r.choice([('c', lambda m: m.env['c']), ('r.items', lambda m: m.env['r']['items']),
                           ('keep', lambda m: m.env['keep'])])
    def read(s, base, depth):
        b, fb = base; i, fi = s.idx(depth + 1)
        def f(m): o = fb(m); return m.get(o, fi(m))
        return f'{b}[{i}]', f
    def D(s, depth=0):
        k = s.r.randrange(4)
        if k == 0: return 'd', lambda m: m.env['d']
        if k == 1: return s.read(('v', lambda m: m.env['v']), depth)
        return s.read(s.C(), depth)
    def E(s, depth=0):
        k = s.r.randrange(4)
        if k < 2:
            v = 'eg'[k]; return v, lambda m: m.env[v]
        return s.read(s.D(depth), depth)
    def assign(s, depth=0):
        root = s.r.choice(['c', 'c', 'r', 'd', 'v', 'whole'])
        if root == 'whole':
            v = s.r.choice('cd'); x, fx = s.C() if v == 'c' else s.D(depth)
            def f(m): m.env[v] = fx(m)
            return f'{v} = {x}', f
        full = 1 if root == 'd' else 2
        n = s.r.randint(1, full)
        ix = [s.idx(depth + 1, target=depth == 0) for _ in range(n)]
        src = {'r': 'r.items'}.get(root, root) + ''.join(f'[{a}]' for a, _ in ix)
        leaf_is_elem = n == full
        short = s.r.randrange(3) == 0
        if short and not leaf_is_elem:
            i, fi = s.idx(depth + 1); e, fe = s.E(depth + 1)
            rhs = f'.set_at({i}, {e})'
            def value(m, old): a = fi(m); b = fe(m); return m.put(old, a, b)
        elif short and s.elem == 'Int':
            rhs = '.inc()'
            def value(m, old): return old + 1
        else:
            short = False
            rhs, fr = s.E(depth) if leaf_is_elem else s.D(depth)
            def value(m, old): return fr(m)
        def f(m):
            top = m.env[root]
            part = top['items'] if root == 'r' else top
            parts, at = [part], []
            for k, (_, fi) in enumerate(ix):
                at.append(fi(m))
                if k + 1 < n or short: parts.append(m.get(parts[-1], at[-1]))
            new = value(m, parts[-1] if short else None)
            for k in reversed(range(n)): new = m.put(parts[k], at[k], new)
            m.env[root] = {**top, 'items': new} if root == 'r' else new
        return f'{src} = {rhs}', f
    def stmt(s, depth=0):
        k = s.r.randrange(8)
        if depth < 2 and k == 0 and not s.loop:
            s.loop += 1; b, fb = s.block(depth + 1); s.loop -= 1
            def f(m):
                for k in range(3): m.env['k'] = k; fb(m)
            return 'for k in 0..3 {\n' + b + '\n}', f
        if depth < 2 and k == 1:
            a, fa = s.block(depth + 1); b, fb = s.block(depth + 1)
            def f(m): (fa if m.env['i'] <= m.env['j'] else fb)(m)
            return 'if i <= j {\n' + a + '\n} else {\n' + b + '\n}', f
        if k == 2:
            v = s.r.choice('ij'); a, fa = s.idx()
            def f(m): m.env[v] = fa(m)
            return f'{v} = {a}', f
        return s.assign()
    def block(s, depth=0):
        ss = [s.stmt(depth) for _ in range(s.r.randint(1, 3) if depth else s.r.randint(3, 7))]
        def f(m):
            for _, g in ss: g(m)
        return '\n'.join(a for a, _ in ss), f

def ty_name(shape, elem):
    for k in reversed(shape): elem = {'V': 'Vector', 'L': 'Log'}[k] + f'<{elem}>'
    return elem

def make(shape, elem, r):
    """(source, model value) of a value."""
    if not shape:
        n = r.randrange(50)
        return {'Int': (str(n), n), 'String': (f'"s{n}"', f's{n}'), 'Float': (f'{n}.5', n + .5),
                'Pt': (f'Pt.{{ x: {n}, s: "p" }}', {'x': n, 's': 'p'})}[elem]
    xs = [make(shape[1:], elem, r) for _ in range(3)]
    src, val = '[' + ', '.join(x for x, _ in xs) + ']', [v for _, v in xs]
    return (f'log({src})', Log(val)) if shape[0] == 'L' else (src, val)

def show_src(shape, elem, e, d=0):
    if not shape: return f'{e}.x.to_string()' if elem == 'Pt' else f'{e}.to_string()'
    x = f'x{d}'
    inner = f'.map(fn({x}) {{ {show_src(shape[1:], elem, x, d + 1)} }}).join(",")'
    if shape[0] == 'L': return f'"<".concat({e}.xs{inner}).concat(":").concat({e}.n.to_string()).concat(">")'
    return f'"[".concat({e}{inner}).concat("]")'
def show(v):
    if isinstance(v, Log): return '<' + ','.join(map(show, v.xs)) + f':{v.n}>'
    if isinstance(v, list): return '[' + ','.join(map(show, v)) + ']'
    return str(v['x']) if isinstance(v, dict) else str(v)

def program(seed):
    r = random.Random(seed)
    elem = r.choice(['Int', None, None])     # None: the element type is a parameter as well
    g = Gen(seed * 7 + 1, elem); body, run = g.block()
    E = elem or 'E'
    ret = '.{ keep, c, r, d, v, i, j }'
    def fn(name, params, C, D, E):
        return (f'fn {name}{params}(c: {C}, r: Box<{C}>, d: {D}, v: Vector<{D}>, e: {E}, g: {E}, i: Int, j: Int) '
                f'Out<{C}, {D}> {{\nkeep := c\n{body}\n{ret}\n}}\n')
    src, want = HDR, []
    src += fn('gen', f'<C: IndexRead<D> + IndexWrite<D>, D: IndexRead<{E}> + IndexWrite<{E}>' + (', E>' if not elem else '>'), 'C', 'D', E)
    elems = [elem] if elem else r.sample(['Int', 'String', 'Float', 'Pt'], 2)
    main = ''
    for n, (shape, el) in enumerate((sh, el) for el in elems for sh in ('VV', 'LL', 'VL', 'LV')):
        names = ['gen']
        if shape == 'VV':
            src += fn(f'twin{n}', '', ty_name('VV', el), ty_name('V', el), el); names.append(f'twin{n}')
        for f in names:
            vals = {}; srcs = {}
            for v, sh in (('c', shape), ('r', shape), ('d', shape[1]), ('v', 'V' + shape[1]), ('e', ''), ('g', '')):
                srcs[v], vals[v] = make(sh, el, r)
            vals['r'] = {'items': vals['r'], 'n': 1}; srcs['r'] = f'.{{ items: {srcs["r"]}, n: 1 }}'
            i, j = r.randrange(3), r.randrange(3)
            m = M({**vals, 'keep': vals['c'], 'i': i, 'j': j}); run(m)
            k = len(want); D = shape[1]
            main += f'c{k}: {ty_name(shape, el)} = {srcs["c"]}\n'
            main += f'o{k} := {f}(c{k}, {srcs["r"]}, {srcs["d"]}, {srcs["v"]}, {srcs["e"]}, {srcs["g"]}, {i}, {j})\n'
            outs = [(shape, f'o{k}.keep'), (shape, f'o{k}.c'), (shape, f'o{k}.r.items'), (D, f'o{k}.d'), ('V' + D, f'o{k}.v'), (shape, f'c{k}')]
            main += ''.join(f'println({show_src(sh, el, x)})\n' for sh, x in outs)
            main += f'println("${{o{k}.i}} ${{o{k}.j}} ${{trace.get()}}")\ntrace.set([])\n'
            q = m.env
            want.append('\n'.join(map(show, [q['keep'], q['c'], q['r']['items'], q['d'], q['v'], vals['c']]))
                        + f'\n{q["i"]} {q["j"]} [{", ".join(map(str, m.trace))}]')
    return src + main, '\n'.join(want)


def generate(seed):
    text, printed = program(seed)
    return [Program({'main': text}, Ran(printed + '\n'))]
