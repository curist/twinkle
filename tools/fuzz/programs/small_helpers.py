"""Many small functions with branches, `return` and `try`, called in loops.

A compiler may put the code of such a function where it is called. The programs have what it can get
wrong then: a `return` in the helper must not leave the function around it, the rest of the helper
must not run after it, variables of the helper must not touch those of the caller, `x = f(x)` has to
leave the right value in `x` on every way, and a vector that the caller keeps must not change with one
that the helper updates. Helpers print, so that the order of what they do shows, call each other, stop
the program, defer something, and lead back to the function that calls them.

The same statements are emitted in Python and run there. Records with a NaN show if a record is made
once more, see `records.py`."""
import random

import records
from case import Program, Ran
from language import Stop

HEAD = '''type P = .{ a: Int, b: Int, x: Float }
fn to_string(p: P) String { "P(${p.a} ${p.b} ${p.x})" }
fn nan() Float { 0.0 / 0.0 }
fn at(n: Int, len: Int) Int {
  if n < 0 { return (n % len + len) % len }
  n % len
}
fn total(d: Dict<Int, Int>) Int {
  sum := 0
  for k, v in d { sum = sum + k * 3 + v }
  sum
}
fn say(text: String, n: Int) Int {
  println("${text} ${n}")
  n
}
'''
OPTIONS = {'Option<Int>': 'Int', 'Option<P>': 'P'}
RESULTS = {'Result<Int, String>': 'Int', 'Result<P, String>': 'P'}
PLAIN = ['Int', 'P', 'Vector<Int>', 'Dict<Int, Int>', 'Bool']


class Err:
    def __init__(self, e):
        self.e = e


class Model(records.Model):
    def __init__(self):
        super().__init__({'P': ['a', 'b', 'x']}, {})
        self.env.update(P=lambda **f: records.Rec('P', f), Err=Err, fail=self.fail,
                        total=self.total, at=lambda n, size: n % size, say=self.say)

    def fail(self, text):
        self.error = text
        raise Stop(text)

    def total(self, d):
        t = 0
        for k, v in d.items():
            t = self.exact('+', self.exact('+', t, self.exact('*', k, 3)), v)
        return t

    def say(self, text, n):
        self.out(text, str(n))
        return n

    def show(self, x):
        return f'Err({x.e})' if isinstance(x, Err) else super().show(x)


class Scope(dict):
    """Name -> (type, whether it can be assigned). `result` is the type for `return`."""
    result, loop, depth, small = None, False, 0, True

    def inner(self, **changes):
        new = Scope(self)
        new.__dict__.update({**self.__dict__, 'depth': self.depth + 1, **changes})
        return new

    def of(self, t, assigned=False):
        return [n for n, (have, can) in self.items() if have == t and (can or not assigned)]


class Code:
    """Each piece of code is a pair, in Twinkle and in Python. Statements are lists of lines."""

    def __init__(self, r):
        self.r, self.names, self.helpers = r, 0, []            # helpers: (name, parameter types, result)

    def new(self, prefix):
        self.names += 1
        return f'{prefix}{self.names}'

    def chance(self, p):
        return self.r.random() < p

    # Expressions

    def call(self, t, s, d, first=None):
        """A call of a helper with this result. `first` is what it has to get as its first argument."""
        found = [h for h in self.helpers if h[2] == t and (first is None or h[1][0] == s[first][0])]
        if found:
            name, types, _ = self.r.choice(found[-5:])
            args = [(first, first) if i == 0 and first else self.expr(p, s, d + 1) for i, p in enumerate(types)]
            return tuple(f'{name}({", ".join(a[side] for a in args)})' for side in (0, 1))

    def expr(self, t, s, d=0):
        names = s.of(t)
        if names and self.chance(.55 if d < 2 else .85):
            return (self.r.choice(names[-4:]),) * 2
        if d < 2 and self.chance(.35) and (found := self.call(t, s, d)):
            return found
        return getattr(self, 'a_' + t.split('<')[0].lower())(t, s, d)

    def a_int(self, t, s, d):
        k = self.r.randrange(12)
        if d > 2 or k < 3:
            n = self.r.randrange(-3, 9)
            return (f'({n})' if n < 0 else str(n),) * 2                # at the start of a line, `-` would go on with the last one
        if k < 6 and (names := s.of('P')):
            return (f'{self.r.choice(names)}.{self.r.choice("ab")}',) * 2
        if k == 6 and (names := s.of('Vector<Int>')):
            v, i = self.r.choice(names), self.expr('Int', s, d + 1)
            return f'{v}[at({i[0]}, {v}.len())]', f'{v}[at({i[1]}, len({v}))]'
        if k == 7 and (names := s.of('Dict<Int, Int>')):
            m, i = self.r.choice(names), self.expr('Int', s, d + 1)
            return f'{m}.get({i[0]}).unwrap_or(-1)', f'{m}.get({i[1]}, -1)'
        if k == 8:
            c = self.expr('Bool', s, d + 1)
            a, b = self.expr('Int', s, d + 1), self.expr('Int', s, d + 1)
            return f'(if {c[0]} {{ {a[0]} }} else {{ {b[0]} }})', f'({a[1]} if {c[1]} else {b[1]})'
        op = self.r.choice('+-*' if self.chance(.3) else '+-')
        a, b = self.expr('Int', s, d + 1), self.expr('Int', s, d + 1)
        return f'({a[0]} {op} {b[0]})', f'exact("{op}", {a[1]}, {b[1]})'

    def a_bool(self, t, s, d):
        k = self.r.randrange(8)
        if k == 0 and len(names := s.of('P')) > 1:
            p, q = self.r.sample(names, 2)
            return f'({p} == {q})', f'eq({p}, {q})'
        if k == 1 and d < 2:
            op = self.r.choice(['and', 'or'])
            a, b = self.expr('Bool', s, d + 1), self.expr('Bool', s, d + 1)
            return f'({a[0]} {op} {b[0]})', f'({a[1]} {op} {b[1]})'
        a, b = self.expr('Int', s, d + 1), self.expr('Int', s, d + 1)
        if k < 5:
            n = self.r.randrange(2, 4)
            return f'({a[0]} % {n} == {k % n})', f'(rem({a[1]}, {n}) == {k % n})'
        if a == b:
            b = (str(self.r.randrange(4)),) * 2
        op = self.r.choice(['<', '>', '<=', '!=', '=='])
        return f'({a[0]} {op} {b[0]})', f'({a[1]} {op} {b[1]})'

    def a_p(self, t, s, d):
        a, b = self.expr('Int', s, d + 1), self.expr('Int', s, d + 1)
        x = self.r.choice([('1.5', '1.5'), ('nan()', 'nan')])
        if (names := s.of('P')) and self.chance(.4):
            x = (f'{self.r.choice(names)}.x',) * 2
        return f'P.{{ a: {a[0]}, b: {b[0]}, x: {x[0]} }}', f'P(a={a[1]}, b={b[1]}, x={x[1]})'

    def a_vector(self, t, s, d):
        items = [self.expr('Int', s, d + 1) for _ in range(self.r.randrange(1, 4))]
        return f'[{", ".join(a for a, _ in items)}]', f'Vec(({"".join(b + ", " for _, b in items)}))'

    def a_dict(self, t, s, d):
        return 'Dict.new()', '{}'

    def a_option(self, t, s, d):
        if self.chance(.35):
            return '.None', 'None'
        a = self.expr(OPTIONS[t], s, d + 1)
        return f'.Some({a[0]})', f'Some({a[1]})'

    def a_result(self, t, s, d):
        if self.chance(.35):
            text = f'"e{self.r.randrange(9)}"'
            return f'.Err({text})', f'Err({text})'
        a = self.expr(RESULTS[t], s, d + 1)
        return f'.Ok({a[0]})', f'Some({a[1]})'

    # Statements

    def block(self, s, ind, n, end=None):
        """`n` statements and then the end. What follows a `defer` stands in a `try` in Python."""
        T, P = [], []
        for left in range(n, 0, -1):
            if self.chance(.04) and (names := s.of('Int')):
                x, d = self.r.choice(names), self.new('g')
                t, p = self.block(s, ind + ' ', left - 1, end)
                return (T + [f'defer println("d {x} ${{{x}}}")'] + t,
                        P + [f'{ind}def {d}({x}={x}): out("d {x}", S({x}))', f'{ind}try:', f'{ind} pass', *p, f'{ind}finally: {d}()'])
            t, p = self.statement(s, ind)
            T, P = T + t, P + p
        t, p = end(s, ind) if end else ([], [])
        return T + t, P + (p or [f'{ind}pass'])

    def statement(self, s, ind):
        if s.small:
            forms = dict(let=4, update=6, call=4, leave=5, branch=4, match=3, take=3, attempt=3, chosen=3, say=2, stop=.2)
        else:
            forms = dict(let=5, update=6, call=20, leave=.4, branch=4, match=2, take=3, chosen=.4, say=2, stop=.1,
                         keep=3 if s.loop else 0, loop=3 if s.depth < 2 else 0, jump=1 if s.loop else 0)
        if s.depth > 2:
            del forms['branch'], forms['match'], forms['take']
        while True:
            form = self.r.choices(list(forms), list(forms.values()))[0]
            if done := getattr(self, f'do_{form}')(s, ind):
                return done
            del forms[form]        # `let` is always possible, so this comes to an end

    def named(self, t, s, prefix, a, ind):
        x = self.new(prefix)
        s[x] = t, True
        return [f'{x}: {t} = {a[0]}'], [f'{ind}{x} = {a[1]}']

    def do_let(self, s, ind):
        t = self.r.choice(PLAIN + ['Int', 'P', 'Vector<Int>'])
        return self.named(t, s, t[0].lower(), self.expr(t, s), ind)

    def do_update(self, s, ind):
        t = self.r.choice(['Int', 'P', 'P', 'Vector<Int>', 'Vector<Int>', 'Dict<Int, Int>'])
        if names := s.of(t, True):
            x, a = self.r.choice(names), self.expr('Int', s, 1)
            if t == 'P' and self.chance(.8):
                f = self.r.choice('ab')
                return [f'{x}.{f} = {a[0]}'], [f'{ind}{x} = upd({x}, "{f}", {a[1]})']
            if t[0] == 'V' and self.chance(.9):
                if self.chance(.3):
                    return [f'{x} = {x}.append({a[0]})'], [f'{ind}{x} = push({x}, {a[1]})']
                i = self.expr('Int', s, 2)
                return [f'{x}[at({i[0]}, {x}.len())] = {a[0]}'], [f'{ind}{x} = put({x}, at({i[1]}, len({x})), {a[1]})']
            if t[0] == 'D':
                k = self.expr('Int', s, 2)
                return [f'{x}[{k[0]}] = {a[0]}'], [f'{ind}{x} = enter({x}, {k[1]}, {a[1]})']
            a = self.expr(t, s)
            return [f'{x} = {a[0]}'], [f'{ind}{x} = {a[1]}']

    def do_call(self, s, ind):
        """`x = f(x, ..)`."""
        if names := [n for n, (t, can) in s.items() if can and t in PLAIN]:
            x = self.r.choice(names)
            if a := self.call(s[x][0], s, 0, x):
                return [f'{x} = {a[0]}'], [f'{ind}{x} = {a[1]}']

    def ending(self, s, ind, early=False):
        """The value of the function, given with `return` or as the last expression."""
        if s.result == 'Void':
            return (['return'], [f'{ind}return']) if early else ([], [])
        if not early and self.chance(.35) and s.depth < 3:
            c, T, P = self.expr('Bool', s, 1), [], []
            for word in ('if', 'else'):
                t, p = self.block(s.inner(), ind + ' ', self.r.randrange(2), self.ending)
                T += [f'if {c[0]} {{' if word == 'if' else '} else {', *t]
                P += [f'{ind}if {c[1]}:' if word == 'if' else f'{ind}else:', *p]
            return T + ['}'], P
        a = self.expr(s.result, s)
        return [f'return {a[0]}' if early or self.chance(.3) else a[0]], [f'{ind}return {a[1]}']

    def leaving(self, s, p):
        """With this chance, that a branch returns. A function with a loop should rather go on."""
        return self.early if self.chance(p if s.small else p / 20) else None

    def early(self, s, ind):
        return self.ending(s, ind, True)

    def do_leave(self, s, ind):
        c = self.expr('Bool', s, 1)
        t, p = self.block(s.inner(), ind + ' ', self.r.choice([0, 0, 1, 2]), self.early)
        return [f'if {c[0]} {{', *t, '}'], [f'{ind}if {c[1]}:', *p]

    def do_branch(self, s, ind):
        c = self.expr('Bool', s, 1)
        t, p = self.block(s.inner(), ind + ' ', self.r.randrange(1, 3))
        u, q = self.block(s.inner(), ind + ' ', self.r.randrange(1, 3), self.leaving(s, .2))
        if self.chance(.4):
            return [f'if {c[0]} {{', *t, '}'], [f'{ind}if {c[1]}:', *p]
        return [f'if {c[0]} {{', *t, '} else {', *u, '}'], [f'{ind}if {c[1]}:', *p, f'{ind}else:', *q]

    def do_match(self, s, ind):
        a, x = self.expr('Int', s, 1), self.new('i')
        T, P = [f'case {a[0]} % 3 {{'], [f'{ind}{x} = rem({a[1]}, 3)']
        for n in range(3):
            t, p = self.block(s.inner(), ind + ' ', self.r.randrange(2), self.leaving(s, .4))
            T += [f'{n if n < 2 else "_"} => {{', *t, '},']
            P += [f'{ind}{["if", "elif"][n > 0]} {x} == {n}:' if n < 2 else f'{ind}else:', *p]
        return T + ['}'], P

    def do_take(self, s, ind):
        """`case` with an option or a result."""
        t = self.r.choice([*OPTIONS, *RESULTS])
        a, x, o, inside = self.expr(t, s), self.new('w'), self.new('o'), s.inner()
        inside[x] = (OPTIONS | RESULTS)[t], False
        t1, p1 = self.block(inside, ind + ' ', self.r.randrange(1, 3), self.leaving(s, .3))
        t2, p2 = self.block(s.inner(), ind + ' ', self.r.randrange(2), self.leaving(s, .5))
        o = self.new('o')
        # The type of a literal has to be known.
        return ([f'{o}: {t} = {a[0]}', f'case {o} {{', f'{".Some" if t in OPTIONS else ".Ok"}({x}) => {{', *t1, '},',
                 '.None => {' if t in OPTIONS else '.Err(_) => {', *t2, '},', '}'],
                [f'{ind}{o} = {a[1]}', f'{ind}if isinstance({o}, Some):', f'{ind} {x} = {o}.v', *p1, f'{ind}else:', *p2])

    def do_attempt(self, s, ind):
        """`x := try f(..)`."""
        kinds = OPTIONS if s.result in OPTIONS else RESULTS if s.result in RESULTS else {}
        if kinds and (a := self.call(t := self.r.choice(list(kinds)), s, 0)):
            x, o = self.new('u'), self.new('o')
            s[x] = kinds[t], True
            return [f'{x} := try {a[0]}'], [f'{ind}{o} = {a[1]}', f'{ind}if not isinstance({o}, Some): return {o}', f'{ind}{x} = {o}.v']

    def do_chosen(self, s, ind):
        """`x = if c { a } else { return b }`, and the same the other way round."""
        t = self.r.choice(PLAIN)
        x, c, a = self.new(t[0].lower()), self.expr('Bool', s, 1), self.expr(t, s, 1)
        u, q = self.block(s.inner(), ind + ' ', self.r.randrange(2), self.early)
        s[x] = t, True
        value = f'{x} = {a[1]}'
        if self.chance(.5):
            return [f'{x}: {t} = if {c[0]} {{', a[0], '} else {', *u, '}'], [f'{ind}if {c[1]}: {value}', f'{ind}else:', *q]
        return [f'{x}: {t} = if {c[0]} {{', *u, '} else {', a[0], '}'], [f'{ind}if {c[1]}:', *q, f'{ind}else: {value}']

    def do_say(self, s, ind):
        a = self.expr('Int', s, 1)
        text = self.new('s')
        return [f'println("{text} ${{{a[0]}}}")'], [f'{ind}out("{text}", S({a[1]}))']

    def do_stop(self, s, ind):
        c, text = self.expr('Bool', s, 1), self.new('stopped ')
        return [f'if {c[0]} {{ error("{text}") }}'], [f'{ind}if {c[1]}: fail("{text}")']

    def do_keep(self, s, ind):
        """Keeps a value, which must not change with a later update."""
        if names := s.of('Vector<Int>') + s.of('P'):
            x = self.r.choice(names)
            kept = 'kept_v' if s[x][0][0] == 'V' else 'kept_p'
            return [f'{kept} = {kept}.append({x})'], [f'{ind}{kept} = push({kept}, {x})']

    def do_jump(self, s, ind):
        c, word = self.expr('Bool', s, 1), self.r.choice(['break', 'continue'])
        return [f'if {c[0]} {{ {word} }}'], [f'{ind}if {c[1]}: {word}']

    def do_loop(self, s, ind):
        i, n, inside = self.new('i'), self.r.randrange(2, 7), s.inner(loop=True)
        inside[i] = 'Int', False
        t, p = self.block(inside, ind + ' ', self.r.randrange(3, 8))
        return [f'for {i} in 0..{n} {{', *t, '}'], [f'{ind}for {i} in range({n}):', f'{ind} tick()', *p]

    # Functions

    def parameters(self, types):
        s = Scope()
        for t in types:
            s[self.new(t[0].lower())] = t, True
        return s

    def signature(self, name, s):
        return (f'fn {name}({", ".join(f"{x}: {t}" for x, (t, _) in s.items())}) {s.result} {{',
                f'def {name}({", ".join(s)}):')

    def helper(self):
        result = self.r.choice(PLAIN[:4] * 2 + ['Bool', *OPTIONS, *RESULTS])
        types = [self.r.choice(PLAIN[:4]) for _ in range(self.r.randrange(1, 4))]
        if result in PLAIN and self.chance(.6):
            types[0] = result                                  # for `x = f(x)`
        s = self.parameters(types)
        s.result = result
        name = self.new('h')
        head = self.signature(name, s)
        t, p = self.block(s, ' ', self.r.choice([0, 1, 1, 2, 2, 3]), self.ending)
        self.helpers.append((name, types, result))
        return [head[0], *t, '}'], [head[1], ' tick()', *p]

    def looping(self, name, back=None):
        """A function with a loop that calls the helpers. `back` is a helper that calls it again."""
        s = self.parameters(PLAIN[:4])
        s.result, s.small = 'Int', False
        n, p, v, _ = s
        head = self.signature(name, s)
        t, q = self.block(s, ' ', self.r.randrange(3), lambda s, ind: self.rounds(s, ind, n, p, v, back))
        first = ([f'if {n} <= 0 {{ return {p}.a }}'], [f' if {n} <= 0: return {p}.a']) if back else ([], [])
        return ([head[0], *first[0], 'kept_v: Vector<Vector<Int>> = []', 'kept_p: Vector<P> = []', *t, '}'],
                [head[1], *first[1], ' kept_v = kept_p = Vec()', *q])

    def rounds(self, s, ind, n, p, v, back):
        """The loop, and what follows it."""
        inside = s.inner(loop=True)
        del inside[n]                                          # it bounds the recursion
        i = self.new('i')
        inside[i] = 'Int', False

        def last(inside, ind):
            seen = [i] + self.r.sample([p, v], self.r.randrange(3))
            T = [f'println("round {" ".join(f"${{{x}}}" for x in seen)}")']
            P = [f'{ind}out("round", {", ".join(f"S({x})" for x in seen)})']
            if back:
                c, again = self.expr('Bool', inside, 1), f'{back}({n}, {p}, {v})'
                if self.chance(.5):
                    return T + [f'if {c[0]} {{ return {again} }}'], P + [f'{ind}if {c[1]}: return {again}']
                T, P = T + [f'if {c[0]} {{ {p}.a = {again} }}'], P + [f'{ind}if {c[1]}: {p} = upd({p}, "a", {again})']
            return T, P
        a, b = self.block(inside, f'{ind} ', self.r.randrange(4, 9), last)
        shown = [x for x, (t, _) in s.items() if t != 'Bool']
        texts = [(f'${{total({x})}}', f'S(total({x}))') if s[x][0][0] == 'D' else (f'${{{x}}}', f'S({x})') for x in shown]
        if not back:
            texts += [('${kept_v}', 'S(kept_v)'), ('${kept_p}', 'S(kept_p)')]
        count = self.r.randrange(2, 5) if back else self.r.randrange(3, 12)
        return ([f'for {i} in 0..{count} {{', *a, '}', f'println("end {" ".join(x for x, _ in texts)}")', f'{v}[0] + {p}.b'],
                [f'{ind}for {i} in range({count}):', f'{ind} tick()', *b,
                 f'{ind}out("end", {", ".join(x for _, x in texts)})', f'{ind}return exact("+", {v}[0], {p}.b)'])

    def lead_back(self, name, to):
        """A small function that calls the one that calls it, after one of its ways has returned."""
        s = self.parameters(['Int', 'P', 'Vector<Int>'])
        s.result = 'Int'
        n, p, v = s
        head = self.signature(name, s)
        c = self.expr('Bool', s, 1)
        a = self.expr('P', s, 1)
        word = self.r.choice(['', 'return '])
        return ([head[0], f'if {c[0]} {{ return {p}.b }}', f'{word}{to}({n} - 1, {a[0]}, {v}, Dict.new())', '}'],
                [head[1], ' tick()', f' if {c[1]}: return {p}.b', f' return {to}({n} - 1, {a[1]}, {v}, {{}})'])

    def program(self):
        T, P = [HEAD], []
        for _ in range(self.r.randrange(4, 11)):
            t, p = self.helper()
            T, P = T + t, P + p
        loops = []
        for _ in range(self.r.randrange(1, 4)):
            name = self.new('f')
            pieces = [self.looping(name)]
            if self.chance(.3):
                back = self.new('h')
                pieces = [self.lead_back(back, name), self.looping(name, back)]
            for t, p in pieces:
                T, P = T + t, P + p
            loops.append(name)
        for name in loops:
            for n in range(1, self.r.randrange(3, 5)):
                p = self.a_p('P', Scope(), 3)
                v = self.a_vector('Vector<Int>', Scope(), 3)
                T.append(f'println("{name} ${{{name}({n}, {p[0]}, {v[0]}, Dict.new())}}")')
                P.append(f'out("{name}", S({name}({n}, {p[1]}, {v[1]}, {{}})))')
        return '\n'.join(T) + '\n', '\n'.join(P) + '\n'


def run_model(model):
    """What the model prints."""
    m = Model()
    try:
        exec(model, m.env)
    except Stop:
        pass
    return Ran(''.join(f'{line}\n' for line in m.printed), m.error)


def program(seed):
    """The text, the model and what it prints."""
    for attempt in range(1000):
        code = Code(random.Random(f'small_helpers {seed} {attempt}'))
        text, model = code.program()
        try:
            if len(text) < 20000:
                return text, model, run_model(model)
        except (records.TooLong, RecursionError):
            pass
    raise Exception('every program takes too long')


def generate(seed):
    text, _, printed = program(seed)
    return [Program({'main': text}, printed)]
