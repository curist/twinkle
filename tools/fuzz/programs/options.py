"""Options and results that move between functions.

Functions take and return options and results of random types, call each other directly, in
tail position and as values, leave early, and keep the values in records, vectors, dicts,
cells and closures. Every value is known from the same program in Python."""
import random

from case import Program, Ran

HEADER = '''type Box<T> = .{ item: T, n: Int }
type Slot<T> = { Free, Held(T), Both(Int, T) }
fn via<A, R>(f: fn(A) R, a: A) R { return f(a) }
fn later<A, R>(f: fn(A) R, a: A) R { r := f(a)
  r }
fn same<T>(x: T) T { x }
'''
SIMPLE = ['Int', 'String', 'Bool', 'Float']


class Leave(Exception):
    def __init__(self, value): self.value = value


def name(t):
    if isinstance(t, str): return t
    if t[0] == 'O': return f'Option<{name(t[1])}>'
    return f'Result<{name(t[1])}, {name(t[2])}>'


def show(t, v):
    if t == 'Bool': return 'true' if v else 'false'
    if t == 'Float': return f'{v}'
    if isinstance(t, str): return f'{v}'
    if v[0] == 'None': return 'N'
    inner = t[2] if v[0] == 'Err' else t[1]
    return f'{v[0][0]}({show(inner, v[1])})'


class Gen:
    def __init__(self, seed):
        self.r = random.Random(seed)
        self.helpers, self.known, self.held, self.funcs, self.names = [], {}, [], [], 0
        self.pool = [self.type(2, wrap=True) for _ in range(4)] + [self.type(1)]

    def fresh(self, prefix):
        self.names += 1
        return f'{prefix}{self.names}'

    def type(self, depth=2, wrap=False):
        r = self.r
        if not wrap and (depth == 0 or r.random() < .35): return r.choice(SIMPLE)
        if r.random() < .55: return ('O', self.type(depth - 1))
        return ('R', self.type(depth - 1), self.type(depth - 1))

    # The types of variables, parameters and results come from a few, so that values meet.
    def common(self):
        return self.r.choice(self.pool)

    # Functions that show a value of a type, and that make one without a type from outside.
    def helper(self, t):
        if t in self.known: return self.known[t]
        n = self.known[t] = len(self.known)
        ty = name(t)
        if isinstance(t, str):
            body = f'fn show{n}(x: {ty}) String {{ "${{x}}" }}'
        elif t[0] == 'O':
            body = (f'fn show{n}(x: {ty}) String {{ case x {{ .Some(v) => "S(${{show{self.helper(t[1])}(v)}})", .None => "N" }} }}\n'
                    f'fn none{n}() {ty} {{ .None }}')
        else:
            a, b = self.helper(t[1]), self.helper(t[2])
            body = (f'fn show{n}(x: {ty}) String {{ case x {{ .Ok(v) => "O(${{show{a}(v)}})", .Err(e) => "E(${{show{b}(e)}})" }} }}\n'
                    f'fn ok{n}(x: {name(t[1])}) {ty} {{ .Ok(x) }}\n'
                    f'fn err{n}(x: {name(t[2])}) {ty} {{ .Err(x) }}')
        self.helpers.append(body)
        return n

    def literal(self, t):
        r = self.r
        if t == 'Int': v = r.randint(0, 9); return f'{v}', lambda e: v
        if t == 'Bool': v = r.random() < .5; return ('true' if v else 'false'), lambda e: v
        if t == 'String': s = r.choice(['', 'a', 'bc']); return f'"{s}"', lambda e: s
        f = r.choice([0.5, 1.5, 2.25]); return f'{f}', lambda e: f

    # `expected` tells whether the place gives the type.
    def expr(self, t, env, depth, expected=False):
        r = self.r
        names = [x for x, u in env if u == t]
        if names and r.random() < (.4 if depth else .8):
            x = r.choice(names)
            return x, lambda e: e[x]
        ways = [self.make]
        if depth > 0:
            ways = [self.make, self.make, self.call, self.call, self.stored, self.taken, self.choice]
        return r.choice(ways)(t, env, depth - 1, expected)

    def make(self, t, env, depth, expected):
        r = self.r
        if isinstance(t, str):
            if t == 'Int' and depth > 0 and r.random() < .5:
                a, f = self.expr('Int', env, depth); b, g = self.expr('Int', env, depth)
                return f'({a} + {b})', lambda e: f(e) + g(e)
            if t == 'Bool' and depth > 0 and r.random() < .7:
                u = r.choice(self.pool[:4])
                a, f = self.expr(u, env, depth)
                if r.random() < .5:
                    b, g = self.expr(u, env, depth)
                    return f'({a} == {b})', lambda e: f(e) == g(e)
                test, tag = r.choice([('is_some', 'Some'), ('is_none', 'None')] if u[0] == 'O' else [('is_ok', 'Ok'), ('is_err', 'Err')])
                return f'{a}.{test}()', lambda e: f(e)[0] == tag
            return self.literal(t)
        n, depth = self.helper(t), max(depth, 0)
        if t[0] == 'O':
            if r.random() < .3: return ('.None' if expected else f'none{n}()'), lambda e: ('None',)
            a, f = self.expr(t[1], env, depth)
            return f'Option.Some({a})', lambda e: ('Some', f(e))
        good = r.random() < .6
        a, f = self.expr(t[1] if good else t[2], env, depth)
        tag = 'Ok' if good else 'Err'
        return (f'.{tag}({a})' if expected else f'{tag.lower()}{n}({a})'), lambda e: (tag, f(e))

    def call(self, t, env, depth, expected):
        fit = [f for f in self.funcs if f[2] == t]
        if not fit: return self.make(t, env, depth, expected)
        fn, params, _, run = self.r.choice(fit)
        args = [self.expr(p, env, depth) for p in params]
        text = ', '.join(a for a, _ in args)
        go = lambda e: run([f(e) for _, f in args])
        way = self.r.random()
        if len(params) == 1 and way < .4: return f'{self.r.choice(["via", "later"])}({fn}, {text})', go
        if way < .5: return f'same({fn})({text})', go
        if way < .7:
            # A call of a variable of the program passes objects.
            held = f'held_{fn}'
            line = f"{held}: fn({', '.join(name(p) for p in params)}) {name(t)} = {fn}"
            if line not in self.held: self.held.append(line)
            return f'{held}({text})', go
        return f'{fn}({text})', go

    # Out of a container.
    def stored(self, t, env, depth, expected):
        r = self.r
        a, f = self.expr(t, env, depth)
        b, g = self.expr(t, env, depth)
        self.helper(t)
        way = r.randrange(6)
        if way == 0: return f'Box.{{ item: {a}, n: 1 }}.item', f
        if way == 1: return f'[{a}, {b}][1]', lambda e: (f(e), g(e))[1]
        if way == 2: return f'[{a}, {b}].get({(k := r.randrange(3))}).unwrap_or({a})', lambda e: (f(e), g(e), f(e))[k]
        if way == 3: return f'Cell.new({a}).get()', f
        if way == 4: return f'(fn() {{ {a} }})()', f
        return f'(case Slot.Held({a}) {{ .Held(v) => v, .Both(_, v) => v, .Free => {b} }})', lambda e: (f(e), g(e))[0]

    # Out of another option or result.
    def taken(self, t, env, depth, expected):
        r = self.r
        if r.random() < .5:
            u, tag = ('O', t), 'Some'
            a, f = self.expr(u, env, depth)
        else:
            u, tag = ('R', t, self.type(1)), 'Ok'
            a, f = self.expr(u, env, depth)
        b, g = self.expr(t, env, depth)
        def go(e):
            v, other = f(e), g(e)
            return v[1] if v[0] == tag else other
        if r.random() < .5: return f'{a}.unwrap_or({b})', go
        v = self.fresh('v')
        c, h = self.expr(t, env + [(v, t)], depth)
        other = '.None' if tag == 'Some' else '.Err(_)'
        def match(e):
            got = f(e)
            return h({**e, v: got[1]}) if got[0] == tag else g(e)
        return f'(case {a} {{ .{tag}({v}) => {c}, {other} => {b} }})', match

    def choice(self, t, env, depth, expected):
        c, h = self.expr('Bool', env, depth)
        a, f = self.expr(t, env, depth)
        b, g = self.expr(t, env, depth)
        return f'(if {c} {{ {a} }} else {{ {b} }})', lambda e: f(e) if h(e) else g(e)

    # ── Statements ──
    def block(self, ret, env, size):
        out, runs = [], []
        for _ in range(size):
            text, run, env = self.statement(ret, env)
            out.append(text); runs.append(run)
        def go(e):
            for run in runs: run(e)
        return out, go, env

    def statement(self, ret, env):
        r = self.r
        way = r.choice(['let', 'let', 'try', 'return', 'assign', 'loop', 'loop'])
        if way == 'assign' and (mine := [(x, t) for x, t in env if x[0] == 'x']):
            x, t = r.choice(mine)
            c, h = self.expr('Bool', env, 1); a, f = self.expr(t, env, 2, True)
            def assign(e):
                if h(e): e[x] = f(e)
            return f'if {c} {{ {x} = {a} }}', assign, env
        if way == 'try' and not isinstance(ret, str):
            t = self.type(1)
            u = ('O', t) if ret[0] == 'O' else ('R', t, ret[2])
            a, f = self.expr(u, env, 2); x = self.fresh('x')
            def attempt(e):
                v = f(e)
                if v[0] == 'None' or v[0] == 'Err': raise Leave(v)
                e[x] = v[1]
            return f'{x} := try {a}', attempt, env + [(x, t)]
        if way == 'return':
            c, h = self.expr('Bool', env, 2); a, f = self.expr(ret, env, 2, True)
            def leave(e):
                if h(e): raise Leave(f(e))
            return f'if {c} {{ return {a} }}', leave, env
        t = self.common()
        a, f = self.expr(t, env, 2, True); x = self.fresh('x')
        if way != 'loop':
            def bind(e): e[x] = f(e)
            return f'{x}: {name(t)} = {a}', bind, env + [(x, t)]
        # The variable changes in each round, and every value of it is kept.
        i, kept, rounds, at = self.fresh('i'), self.fresh('k'), r.randint(1, 4), r.randrange(8)
        inner = env + [(x, t), (i, 'Int')]
        b, g = self.expr(t, inner, 2, True)
        o, p = self.make(t, inner, 2, False)
        c, h = self.expr('Bool', inner, 1)
        d, k = self.expr(ret, inner, 1, True)
        def loop(e):
            e[x] = f(e); all = []
            for n in range(rounds):
                e[i] = n; all.append(e[x]); e[x] = g(e); all += [e[x], p(e)]
                if n == 2 and h(e): raise Leave(k(e))
            del e[i]
            e[x] = all[at] if at < len(all) else e[x]
        return (f'{x}: {name(t)} = {a}\n  {kept}: Vector<{name(t)}> = []\n  for {i} in 0..{rounds} {{\n'
                f'    {kept} = {kept}.append({x})\n    {x} = {b}\n    {kept} = {kept}.append({x}).append({o})\n'
                f'    if {i} == 2 and {c} {{ return {d} }}\n  }}\n  {x} = {kept}.get({at}).unwrap_or({x})'), loop, env + [(x, t)]

    def func(self):
        r = self.r
        params = [self.common() for _ in range(r.choice([1, 1, 2, 3]))]
        ret = self.common()
        env = [(self.fresh('p'), t) for t in params]
        start = [x for x, _ in env]
        lines, go, env = self.block(ret, env, r.randint(1, 4))
        a, f = self.expr(ret, env, 2, True)
        # An expression in parentheses would be the arguments of the line above.
        last = 'return ' if a[0] in '([' or r.random() < .5 else ''
        fn = self.fresh('f')
        head = ', '.join(f'{x}: {name(t)}' for x, t in zip(start, params))
        text = f'fn {fn}({head}) {name(ret)} {{\n  ' + '\n  '.join(lines + [last + a]) + '\n}'
        def run(args):
            e = dict(zip(start, args))
            try:
                go(e)
                return f(e)
            except Leave as l:
                return l.value
        self.funcs.append((fn, params, ret, run))
        return text

    def program(self):
        texts = [self.func() for _ in range(self.r.randint(3, 7))]
        body, printed = [], []
        for fn, params, ret, run in self.funcs:
            for _ in range(3):
                args = [self.expr(p, [], 2) for p in params]
                body.append(f'println(show{self.helper(ret)}({fn}({", ".join(a for a, _ in args)})))')
                printed.append(show(ret, run([f({}) for _, f in args])))
        return HEADER + '\n'.join(self.helpers + texts + self.held + body) + '\n', printed


def generate(seed):
    text, printed = Gen(seed).program()
    return [Program({'main': text}, Ran(''.join(f'{line}\n' for line in printed)))]
