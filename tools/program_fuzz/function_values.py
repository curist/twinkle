"""Functions as values.

Each sample names a function (declared, imported, built-in, extern, generic, a constructor, a
bound method or a closure), sends it through a few places that a value can take, calls it, and
prints the result and the arguments, which must be unchanged."""
import copy
import random

from case import Program, Ran

LIB = '''pub fn tri(n: Int) Int { n * 3 }
pub fn shout(s: String) String { s.concat("!") }
pub fn keep<T>(x: T) T { x }
'''
HEADER = '''use lib
extern Math { fn imul(a: Float, b: Float) Float }
type R = .{ v: Vector<Int>, n: Int }
type Hold<T> = .{ f: T, n: Int }
type Pick<T> = { Nothing, One(T), Pair(Int, T) }
type Shape = { Dot, Rect(Int, Int) }
type Color = { Red, Green, Blue }
fn inc(n: Int) Int { n + 1 }
fn dbl(n: Int) Int { n * 2 }
fn text(n: Int) String { "t${n}" }
fn size(s: String) Int { s.len() * 10 }
fn same<T>(x: T) T { x }
fn show<T: Stringify>(x: T) String { "<${x}>" }
fn first<C: IndexRead<E>, E>(c: C) E { c[0] }
fn bump(v: Vector<Int>) Vector<Int> { v[0] = v[0] + 100
  v }
fn bump_r(r: R) R { r.v[1] = 77
  r.n = r.n + 1
  r }
fn stamp(d: Dict<String, Int>) Dict<String, Int> { out := d
  for k in d.keys() { out[k] = 100 }
  out }
fn numbered(n: Int) Dict<String, Int> { d: Dict<String, Int> = Dict.new()
  for i in 0..n { d["k${i}"] = i }
  d }
fn sum(v: Vector<Int>) Int { t := 0
  for x in v { t = t + x }
  t }
fn half(n: Int) Int? { if n % 2 == 0 { .Some(n / 2) } else { .None } }
fn check(n: Int) Result<Int, String> { if n > 3 { .Ok(n) } else { .Err("small") } }
fn area(a: Int, b: Int) Shape { .Rect(b, a) }
fn plus(a: Float, b: Float) Float { a + b }
fn push2(v: Vector<Int>, n: Int) Vector<Int> { v[0] = n
  v.append(n) }
fn expect_k(d: Dict<String, Int>) Void { if d["k1"].unwrap() != 100 { println("BAD") } }
fn twice_of(n: Int) fn(Int) Int { fn(x: Int) { x * 2 + n } }
fn adder(f: fn(Int) Int) fn(Int) Int { fn(x: Int) { f(x) + 1 } }
fn on_two(f: fn(Int) Int, n: Int) Int { f(n) + f(2) }
fn with_five(n: Int, f: fn(Int) Int) Int { f(n) + 5 }
fn color(n: Int) Color? { if n == 0 { .Some(.Blue) } else { .None } }
fn sh_int(x: Int) String { "${x}" }
fn sh_str(x: String) String { x }
fn sh_flt(x: Float) String { if x == x.floor() { "${x.to_int()}.0" } else { "${x}" } }
fn sh_vec(x: Vector<Int>) String { "${x}" }
fn sh_rec(x: R) String { "${x.v}/${x.n}" }
fn sh_opt(x: Int?) String { case x { .Some(n) => "S${n}", .None => "N" } }
fn sh_res(x: Result<Int, String>) String { case x { .Ok(n) => "O${n}", .Err(e) => "E${e}" } }
fn sh_shape(x: Shape) String { case x { .Dot => "D", .Rect(a, b) => "R${a},${b}" } }
fn sh_color(x: Color?) String { case x { .Some(.Red) => "r", .Some(.Green) => "g", .Some(.Blue) => "b", .None => "n" } }
fn sh_dict(x: Dict<String, Int>) String { t := ""
  for k, v in x { t = "${t}${k}=${v};" }
  t }
fn sh_fn(x: fn(Int) Int) String { "${x(4)}" }
'''

def vec(v): return '[' + ', '.join(map(str, v)) + ']'
def flt(x): return f'{int(x)}.0' if x == int(x) else repr(x)
SHOW = {
    'Int': ('sh_int', str), 'String': ('sh_str', str), 'Float': ('sh_flt', flt),
    'Vector<Int>': ('sh_vec', vec), 'R': ('sh_rec', lambda r: f'{vec(r[0])}/{r[1]}'),
    'Int?': ('sh_opt', lambda o: 'N' if o is None else f'S{o}'),
    'Result<Int, String>': ('sh_res', lambda r: r[0] + str(r[1])),
    'Shape': ('sh_shape', lambda s: f'R{s[0]},{s[1]}'),
    'Color?': ('sh_color', lambda c: c),
    'Dict<String, Int>': ('sh_dict', lambda d: ''.join(f'{k}={v};' for k, v in d.items())),
    'fn(Int) Int': ('sh_fn', lambda f: str(f(4))),
}
FI = 'fn(Int) Int'
# signature -> (Twinkle expression, model)
FUNCS = {
    (('Int',), 'Int'): [('inc', lambda n: n + 1), ('dbl', lambda n: n * 2),
        ('lib.tri', lambda n: n * 3), ('same', lambda n: n),
        ('lib.keep', lambda n: n), ('fn(n: Int) { n - K }', None),
        ('twice_of(3)', lambda n: n * 2 + 3)],
    (('Int',), 'String'): [('text', lambda n: f't{n}'), ('Int.to_string', str),
        ('show', lambda n: f'<{n}>')],
    (('String',), 'Int'): [('size', lambda s: len(s) * 10), ('String.len', len)],
    (('String',), 'String'): [('lib.shout', lambda s: s + '!'), ('same', lambda s: s),
        ('"q".concat', lambda s: 'q' + s), ('show', lambda s: f'<{s}>')],
    (('Vector<Int>',), 'Vector<Int>'): [('bump', lambda v: [v[0] + 100] + v[1:]),
        ('same', lambda v: v)],
    (('Vector<Int>',), 'Int'): [('sum', sum), ('Vector.len', len),
        ('first', lambda v: v[0])],
    (('R',), 'R'): [('bump_r', lambda r: ([r[0][0], 77] + r[0][2:], r[1] + 1)), ('same', lambda r: r)],
    (('Int',), 'Int?'): [('half', lambda n: n // 2 if n % 2 == 0 else None),
        ('Option.Some', lambda n: n)],
    (('Int',), 'Result<Int, String>'): [('check', lambda n: ('O', n) if n > 3 else ('E', 'small')),
        ('Result.Ok', lambda n: ('O', n))],
    (('Int', 'Int'), 'Shape'): [('area', lambda a, b: (b, a)), ('Shape.Rect', lambda a, b: (a, b))],
    (('Int',), 'Color?'): [('color', lambda n: 'b' if n == 0 else 'n'),
        ('Color.from_tag', lambda n: 'rgb'[n] if 0 <= n < 3 else 'n')],
    (('Float', 'Float'), 'Float'): [('plus', lambda a, b: a + b),
        ('Math.imul', lambda a, b: float(int(a) * int(b)))],
    (('Vector<Int>', 'Int'), 'Vector<Int>'): [('push2', lambda v, n: [n] + v[1:] + [n]),
        ('Vector.append', lambda v, n: v + [n])],
    (('Dict<String, Int>',), 'Dict<String, Int>'): [('stamp', lambda d: {k: 100 for k in d}),
        ('same', lambda d: d)],
    ((FI,), FI): [('adder', lambda f: lambda x: f(x) + 1), ('same', lambda f: f)],
    ((FI, 'Int'), 'Int'): [('on_two', lambda f, n: f(n) + f(2))],
    (('Int', FI), 'Int'): [('with_five', lambda n, f: f(n) + 5)],
    (('Int',), FI): [('twice_of', lambda n: lambda x: x * 2 + n)],
}

class Gen:
    def __init__(self, seed):
        self.r = random.Random(seed); self.n = 0; self.top = []
    def name(self, p='x'):
        self.n += 1; return f'{p}{self.n}'
    def func(self, sig):
        text, model = self.r.choice(FUNCS[sig])
        if model is None:
            k = self.r.randint(1, 9); return text.replace('K', str(k)), lambda n, k=k: n - k
        return text, model
    def value(self, ty):
        r = self.r
        if ty == 'Int': n = r.randint(0, 9); return str(n), n
        if ty == 'String': s = 'abcdef'[:r.randint(0, 6)]; return f'"{s}"', s
        if ty == 'Float': a = r.choice([3.0, 6.0, 1.5]); return repr(a), a
        if ty == 'Vector<Int>':
            v = [r.randint(0, 9) for _ in range(r.randint(2, 40))]; return vec(v), v
        if ty == 'Dict<String, Int>':
            n = r.randint(1, 40); return f'numbered({n})', {f'k{i}': i for i in range(n)}
        if ty == 'R':
            t, v = self.value('Vector<Int>'); return f'R.{{ v: {t}, n: 4 }}', (v, 4)
        return self.func((('Int',), 'Int'))
    # Sends the value `f` through one position; `g` is another function of type `t`.
    def through(self, pos, t, f, g, out):
        (fx, fm), (gx, gm) = f, g; a, b = self.name(), self.name()
        def st(*lines): out.extend(lines)
        if pos == 'let': st(f'{a}: {t} = {fx}')
        elif pos == 'rebind': st(f'{a}: {t} = {gx}', f'{a} = {fx}')
        elif pos == 'cell_new': st(f'{b}: Cell<{t}> = Cell.new({fx})', f'{a} := {b}.get()')
        elif pos == 'cell_set': st(f'{b}: Cell<{t}> = Cell.new({gx})', f'{b}.set({fx})', f'{a} := {b}.get()')
        elif pos == 'cell_update': st(f'{b}: Cell<{t}> = Cell.new({gx})', f'{b}.update(fn(_) {{ {fx} }})', f'{a} := {b}.get()')
        elif pos == 'literal': st(f'{b}: Vector<{t}> = [{gx}, {fx}]', f'{a} := {b}[1]')
        elif pos == 'append': st(f'{b}: Vector<{t}> = []', f'{b} = {b}.append({gx}).append({fx})', f'{a} := {b}[1]')
        elif pos == 'make': st(f'{b}: Vector<{t}> = Vector.make(3, {fx})', f'{a} := {b}[2]')
        elif pos == 'set_at': st(f'{b}: Vector<{t}> = Vector.make(3, {gx})', f'{b} = {b}.set_at(1, {fx})', f'{a} := {b}[1]')
        elif pos == 'index_set': st(f'{b}: Vector<{t}> = Vector.make(3, {gx})', f'{b}[1] = {fx}', f'{a} := {b}[1]')
        elif pos == 'dict_set': st(f'{b}: Dict<Int, {t}> = Dict.new()', f'{b} = {b}.set(1, {fx})', f'{a} := {b}.get(1).unwrap()')
        elif pos == 'dict_index': st(f'{b}: Dict<String, {t}> = Dict.new()', f'{b}["k"] = {fx}', f'{a} := {b}["k"].unwrap_or({gx})')
        elif pos == 'unwrap_or': st(f'{b}: Option<{t}> = .None', f'{a} := {b}.unwrap_or({fx})')
        elif pos == 'some': st(f'{b}: Option<{t}> = .Some({fx})', f'{a} := {b}.unwrap_or({gx})')
        elif pos == 'result': st(f'{b}: Result<{t}, String> = .Ok({fx})', f'{a} := {b}.unwrap_or({gx})')
        elif pos == 'record': st(f'{b}: Hold<{t}> = .{{ f: {fx}, n: 1 }}', f'{a} := {b}.f')
        elif pos == 'field_set': st(f'{b}: Hold<{t}> = .{{ f: {gx}, n: 1 }}', f'{b}.f = {fx}', f'{a} := {b}.f')
        elif pos == 'variant':
            st(f'{b}: Pick<{t}> = .Pair(1, {fx})', f'{a}: {t} = case {b} {{ .Pair(_, q) => q, .One(q) => q, .Nothing => {gx} }}')
        elif pos == 'tuple': st(f'{b}: (Int, {t}) = (1, {fx})', f'(_, {a}) := {b}')
        elif pos == 'if':
            c = self.r.random() < .5
            st(f'{b} := {str(c).lower()}', f'{a}: {t} = if {b} {{ {fx} }} else {{ {gx} }}')
            return a, fm if c else gm
        elif pos == 'case':
            k = self.r.randint(0, 2); st(f'{b} := {k}', f'{a}: {t} = case {b} {{ 0 => {gx}, _ => {fx} }}')
            return a, gm if k == 0 else fm
        elif pos == 'cond': st(f'{a}: {t} = cond {{ {self.r.randint(5,9)} < 3 => {gx}, _ => {fx} }}')
        elif pos == 'generic': st(f'{b}: {t} = {fx}', f'{a} := same({b})')
        elif pos == 'generic_arg': st(f'{a}: {t} = same({fx})')
        elif pos == 'channel': st(f'{b}: Channel<{t}> = Channel.bounded(1)', f'_ := {b}.send({fx})', f'{a}: {t} = {b}.recv().unwrap_or({gx})')
        elif pos == 'task': st(f'{b}: Task<{t}> = Task.spawn(fn() {{ {fx} }})', f'{a} := {b}.await()')
        elif pos == 'capture': st(f'{b}: fn() {t} = fn() {{ {fx} }}', f'{a} := {b}()')
        elif pos == 'collect': st(f'{b}: Vector<{t}> = collect i in 0..3 {{ if i == 1 {{ {fx} }} else {{ {gx} }} }}', f'{a} := {b}[1]')
        elif pos == 'return' and not fx.startswith('x'):
            self.top.append(f'fn get_{a}(early: Bool) {t} {{\n  if early {{ return {fx} }}\n  {gx}\n}}')
            c = self.r.random() < .5; st(f'{a} := get_{a}({str(c).lower()})')
            return a, fm if c else gm
        elif pos == 'param':
            self.top.append(f'fn pass_{a}(k: Int, f: {t}) {t} {{ if k == 0 {{ pass_{a}(1, f) }} else {{ f }} }}')
            st(f'{a} := pass_{a}(0, {fx})')
        elif pos == 'loop': st(f'{a}: {t} = {gx}', f'for i in 0..2 {{ {a} = {fx} }}')
        else: st(f'{a}: {t} = {fx}')
        return a, fm
    def sample(self):
        r = self.r; sig = r.choice(list(FUNCS)); params, ret = sig
        t = f'fn({", ".join(params)}) {ret}'; out = []
        f, g = self.func(sig), self.func(sig)
        for _ in range(r.randint(1, 3)): f = self.through(r.choice(POSITIONS), t, f, g, out); g = self.func(sig)
        args = [self.value(p) for p in params]; names = []
        for p, (tx, _) in zip(params, args):
            n = self.name('a'); out.append(f'{n}: {p} = {tx}'); names.append(n)
        call = r.choice(['plain', 'plain', 'branch', 'direct']); m = f[1]; res = self.name('r')
        if call == 'branch':
            c = r.random() < .5
            out.append(f'{res} := (if {str(c).lower()} {{ {f[0]} }} else {{ {g[0]} }})({", ".join(names)})') if g[0][0] != 'f' and g[1] and not self.poly(g[0]) else out.append(f'{res} := {f[0]}({", ".join(names)})') or None
            if g[0][0] != 'f' and not self.poly(g[0]) and not c: m = g[1]
        else: out.append(f'{res} := {f[0]}({", ".join(names)})')
        want = m(*[copy.deepcopy(v) for _, v in args])
        if params == ('Dict<String, Int>',): out.append(f'expect_k(stamp(numbered(3)))')
        fn, model = SHOW[ret]; out.append(f'println({fn}({res}))'); exp = [model(want)]
        for p, n, (_, v) in zip(params, names, args):
            fn, model = SHOW[p]; out.append(f'println({fn}({n}))'); exp.append(model(v))
        return out, exp
    def poly(self, x): return x in ('same', 'lib.keep', 'show', 'first', 'Option.Some', 'Result.Ok', 'Vector.append', 'Vector.len')
    def program(self, count=5):
        body, exp = [], []
        for i in range(count):
            s, e = self.sample(); exp += e
            if self.r.random() < .5: body += s
            else:
                self.top.append(f'fn run{i}() Void {{\n  ' + '\n  '.join(s) + '\n}'); body.append(f'run{i}()')
        return HEADER + '\n'.join(self.top) + '\n' + '\n'.join(body) + '\n', exp

POSITIONS = ('let rebind cell_new cell_set cell_update literal append make set_at index_set dict_set dict_index '
    'unwrap_or some result record field_set variant tuple if case cond generic generic_arg channel task capture '
    'collect return param loop').split()


def generate(seed):
    text, printed = Gen(seed).program()
    return [Program({'main': text, 'lib': LIB}, Ran(''.join(f'{line}\n' for line in printed)))]
