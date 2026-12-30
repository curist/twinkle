"""Values that are dropped: at the end of functions and closures that return `Void`, in arms and
branches of statements, in the bodies of loops and in `defer`. The parts of what is dropped write
into the output, so it shows if one is left out, runs twice or runs too late."""
from case import Program, Ran
from language import Code, Env, Return, Scope, TYPES, program

TESTS = '''fn run_it(f: fn() Void) Void { f() }
fn each<T>(xs: Vector<T>, f: fn(T) Void) Void { for x in xs { f(x) } }
type Hook = .{ run: fn(Int) Void }
'''


class Dropped(Code):
    LEAVE = .03
    SHADOW = .2
    DEPTH = 4
    BUDGET = 130
    EXPRESSIONS = dict(Code.EXPRESSIONS, make=6)
    STATEMENTS = dict(Code.STATEMENTS, arms=6, closure=5, nothing=4, rounds=2, later=1, show=1, value=2)

    def leave(self, s):
        # `return` in a function that returns `Void` has no value.
        if s.returns != 'Void':
            return super().leave(s)
        if self.r.random() < .5 or not (s.loop or s.stops):
            def give(e):
                raise Return(None)
            return '{ return }', give
        return super().leave(s.but(returns=None))

    def make_int(self, s):
        """More of the calls that print."""
        if self.r.random() < .4:
            n = self.new('')
            a, value = self.expr('Int', s)

            def note(e):
                v = value(e)
                self.print(f'n{n} {v}')
                return v
            return f'note({n}, {a})', note
        return super().make_int(s)

    # Places where a value is dropped

    def end(self, s):
        """The last expression of a block whose value is dropped."""
        k = self.r.random()
        if k < .4 and s.depth <= self.DEPTH and self.budget > 0:
            return self.arms(s)
        if k < .45:
            return '{}', lambda e: None
        if k < .55 and s.depth <= self.DEPTH and self.budget > 0:
            return self.dropping(s)
        if k < .65:
            if piece := self.do_nothing(s):
                return piece[0], lambda e: piece[1](e, [])
        if k < .7:
            # The program ends or the block is left instead of having a value.
            if self.leaves(s, .5):
                return self.leave(s)
        t = self.r.choice(self.LET + ['Int'] * 6 + ['Opt'] * 2)
        # With `make`, the value is seldom just a variable.
        return self.make(t, s.but(depth=s.depth + 1)) or self.expr(t, s)

    def dropping(self, s):
        """A block in braces that ends in a dropped value."""
        s = s.inner()
        text, run = self.statements(s, self.r.choice([0, 0, 1, 2]))
        last, end = self.end(s)
        return f'{{\n{text}\n{last}\n}}', self.scoped(run, end)

    def arms(self, s):
        """`if`, `case` or `cond` with arms of different types, some without a last arm."""
        k = self.r.randrange(4)
        if k == 0:
            return self.case_of(s, lambda inner: self.arm(inner))
        tests = [self.test(s) for _ in range(self.r.randrange(1, 4))]
        last = self.r.random() < .7
        arms = [self.arm(s.inner(), k != 1) for _ in range(len(tests) + last)]

        def run(e):
            for (_, test), (_, arm) in zip(tests, arms):
                if test(e):
                    arm(e.inner())
                    return
            if last:
                arms[-1][1](e.inner())
        if k == 1:
            return ('cond {\n' + ''.join(f'{c} => {a},\n' for (c, _), (a, _) in zip(tests, arms))
                    + (f'_ => {arms[-1][0]},\n' if last else '') + '}'), run
        text = ' else if '.join(f'{c} {a}' for (c, _), (a, _) in zip(tests, arms))
        return f'if {text}' + (f' else {arms[-1][0]}' if last else ''), run

    def arm(self, s, braces=False):
        if braces or self.r.random() < .5:
            return self.dropping(s)
        return self.end(s)

    def do_arms(self, s):
        text, run = self.arms(s)
        return text, lambda e, deferred: run(e)

    def do_value(self, s):
        """A statement with a value."""
        t = self.r.choice(self.LET)
        if not (piece := self.make(t, s)):
            return None
        text, run = piece
        return text, lambda e, deferred: run(e)

    def do_rounds(self, s):
        q, n = self.new('q'), self.r.randrange(1, 4)
        text, body = self.dropping(s.inner({q: 'Int'}, loop=True))
        return f'for {q} in 0..{n} {text}', \
            lambda e, deferred: self.repeat(body, (e.inner(**{q: x}) for x in range(n)))

    def do_later(self, s):
        if not s.defers:
            return None
        text, run = self.dropping(s.captured().but(returns=None, loop=False, defers=False, stops=False))

        def do(e, deferred):
            then = e.captured()
            deferred.append(lambda: run(then))
        return f'defer {text}', do

    def do_closure(self, s):
        """A closure that returns `Void`, which its place or the closure itself says."""
        q, f = self.new('q'), self.new('u')
        k = self.r.randrange(5)
        t = 'Int' if k == 0 else self.r.choice(['Int', 'Vec', 'Rec'])
        body, run = self.dropping(s.closure({q: t}, returns='Void'))
        a, value = self.typed({'Int': 'Vec', 'Vec': 'Nest', 'Rec': 'Recs'}[t], s) if k == 1 else self.typed(t, s)
        n = self.r.randrange(1, 3)
        typed = TYPES[t][0]
        call = '\n'.join([f'{f}({a})'] * n)
        text = {
            0: f'{f} := Hook.{{ run: fn({q}) {body} }}.run\n{call}',
            1: f'each({a}, fn({q}) {body})',
            2: f'{f} := fn({q}: {typed}) Void {body}\n{call}',
            3: f'{f}: fn({typed}) Void = fn({q}) {body}\n{call}',
            4: f'{q} := {a}\nrun_it(fn() {body})',
        }[k]

        def do(e, deferred):
            # What the value changes on its way is seen by a closure that is made after it.
            before = [value(e)] if k in (1, 4) else None
            inside = e.captured()

            def once(x):
                with self.called():
                    run(inside.inner(**{q: x}))
            if k == 1:
                for x in before[0]:
                    once(x)
            elif k == 4:
                once(before[0])
            else:
                for _ in range(n):
                    once(value(e))
        return text, do

    # Functions that return `Void`

    def do_nothing(self, s):
        """A call of a function that returns `Void`."""
        if not s.calls or not self.nothing:
            return None
        name, types, body = self.r.choice(self.nothing)
        inside = 'n' in s.visible()
        n = self.r.randrange(1, 3)
        args, run = self.exprs(types, s)
        return f'{name}({", ".join(["n - 1" if inside else str(n)] + args)})', \
            lambda e, deferred: body[0]([e['n'] - 1 if inside else n] + run(e))

    def __init__(self, seed):
        super().__init__(seed)
        self.nothing = []

    def procedure(self):
        name = self.new('d')
        types = [self.r.choice(self.LET) for _ in range(self.r.randrange(0, 3))]
        params = [self.new('v') for _ in types]
        own = {'n': ('Int', False), **{p: (t, True) for p, t in zip(params, types)}}
        s = Scope([{n: (t, False) for n, (t, _) in self.globals.items()}, own], returns='Void')
        self.budget = self.BUDGET
        run = [None]
        self.nothing.append((name, types, run))
        text, do = self.statements(s, self.r.randrange(0, 4))
        last, end = self.end(s)
        body = self.scoped(do, end)

        def call(values):
            with self.called():
                if values[0] > 0:
                    body(Env([self.live, dict(zip(['n'] + params, values))], in_function=True))
        run[0] = call
        head = ', '.join(f'{p}: {TYPES[t][0]}' for p, t in zip(['n'] + params, ['Int'] + types))
        self.texts.append(f'fn {name}({head}) Void {{\nif n <= 0 {{ return }}\n{text}\n{last}\n}}')


def make(seed):
    code = Dropped(seed)
    code.texts.append(TESTS)
    for _ in range(code.r.randrange(2, 5)):
        code.r.choice([code.procedure, code.procedure, code.function])()
    code.LEAVE = code.r.choice([0, .03])
    return code, code.main(code.r.randrange(3, 8))


def generate(seed):
    text, printed, error = program(make, seed)
    return [Program({'main': text}, Ran(printed, error))]
