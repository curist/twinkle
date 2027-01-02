"""Loops over iterators, and chains of them.

The step functions print when they run, so the output also tells which steps a loop asks for
and in which order. Iterators have states and values of several types, sit in variables,
records, vectors and parameters, and are used again during and after a loop. The model is an
iterator of a state that cannot change, in Python."""
import random

from case import Program, Ran

HEADER = '''type Held = .{ it: Iterator<Int>, more: Vector<Iterator<Int>> }
fn say(x: Int) Int { println("f${x}")
  x }
fn count(name: String, n: Int, by: Int) Iterator<Int> {
  Iterator.unfold(0, fn(i) {
    println("${name}${i}")
    if i < n { UnfoldStep.Yield(i * by, i + 1) } else { UnfoldStep.Done }
  })
}
fn fails(name: String, n: Int) Iterator<Int> {
  Iterator.unfold(0, fn(i) {
    println("${name}${i}")
    if i == n { error("no step ${i}") }
    UnfoldStep.Yield(i, i + 1)
  })
}
fn down_step(o: Int?) UnfoldStep<Int, Int?> {
  case o {
    .None => .Done,
    .Some(0) => .Yield(0, .None),
    .Some(n) => .Yield(n, .Some(n - 1)),
  }
}
fn down(n: Int) Iterator<Int> {
  start: Int? = if n < 0 { .None } else { .Some(n) }
  Iterator.unfold(start, down_step)
}
fn pairs(a: Int, b: Int, n: Int) Iterator<Int> {
  Iterator.unfold((a, b), fn(t) {
    (x, y) := t
    if x > n { UnfoldStep.Done } else { UnfoldStep.Yield(x, (y, x + y + 1)) }
  })
}
fn listed(xs: Vector<Int>) Iterator<Int> {
  Iterator.unfold(xs, fn(v) {
    case v.get(0) {
      .Some(x) => {
        v[0] = -1
        UnfoldStep.Yield(x, v.slice(1, v.len()))
      },
      .None => UnfoldStep.Done,
    }
  })
}
kept_step := fn(i: Int) { if i > 5 { UnfoldStep.Done } else { UnfoldStep.Yield(i * i, i + 2) } }
fn total(it: Iterator<Int>) Int {
  s := 0
  for x, i in it { s = s + x * (i + 1) }
  s
}
fn first_over(it: Iterator<Int>, limit: Int) Int? {
  for x in it {
    if x > limit { return .Some(x) }
  }
  .None
}
fn some_if(x: Int, m: Int) Int? { if x % m == 0 { .Some(x) } else { .None } }
fn show<T: Stringify>(xs: Vector<T>) { println("[" + xs.map(fn(x) { x.to_string() }).join(",") + "]") }
'''.replace('"[" + xs.map(fn(x) { x.to_string() }).join(",") + "]"', '"[${xs.map(fn(x) { x.to_string() }).join(",")}]"')


class Stop(Exception): pass


class Return(Exception): pass


class It:
    """`step` gives None, or a value and the next state."""
    def __init__(self, state, step): self.state, self.step = state, step

    def next(self):
        got = self.step(self.state)
        return None if got is None else (got[0], It(got[1], self.step))

    def __iter__(self):
        while (got := self.next()) is not None:
            value, self = got
            yield value


class Gen:
    def __init__(self, seed):
        self.r = random.Random(seed)
        self.out, self.names, self.runs = [], 0, 0
        self.may_fail = self.r.random() < .3

    def say(self, line):
        self.out.append(line)
        if len(self.out) > 4000: raise OverflowError

    def fresh(self, prefix):
        self.names += 1
        return f'{prefix}{self.names}'

    # ── Iterators of Int: the text, and a function from the variables to the iterator ──
    def source(self, env):
        r = self.r
        mine = [x for x, t in env if t == 'It']
        way = r.randrange(11)
        if mine and way < 4:
            x = r.choice(mine)
            return x, lambda e: e[x]
        n, by = r.randint(0, 5), r.randint(1, 3)
        if way == 5:
            return f'down({n - 1})', lambda e: It(n - 1, lambda s: None if s < 0 else (s, s - 1))
        if way == 6:
            def fib(s): return None if s[0] > n * 4 else (s[0], (s[1], s[0] + s[1] + 1))
            return f'pairs({by}, {n}, {n * 4})', lambda e: It((by, n), fib)
        if way == 7:
            xs = [r.randint(0, 9) for _ in range(n)]
            return f'listed({xs})', lambda e: It(xs, lambda s: (s[0], s[1:]) if s else None)
        if way == 8:
            return f'Iterator.unfold({n}, kept_step)', lambda e: It(n, lambda s: None if s > 5 else (s * s, s + 2))
        name = self.fresh('s')
        if way == 9 and self.may_fail:
            def step(s):
                self.say(f'{name}{s}')
                if s == n: raise Stop(f'no step {s}')
                return s, s + 1
            return f'fails("{name}", {n})', lambda e: It(0, step)
        def step(s):
            self.say(f'{name}{s}')
            return (s * by, s + 1) if s < n else None
        return f'count("{name}", {n}, {by})', lambda e: It(0, step)

    def chain(self, env, depth=3):
        text, go = self.source(env)
        for _ in range(self.r.randint(0, depth)): text, go = self.link(text, go)
        return text, go

    # A function of an Int and its meaning. Some print when they are called.
    def func(self, test):
        r, m, k = self.r, self.r.randint(2, 4), self.r.randint(0, 6)
        loud = r.random() < .3
        x = 'say(x)' if loud else 'x'
        def arg(v):
            if loud: self.say(f'f{v}')
            return v
        if not test: return f'fn(x) {{ {x} * {m} + {k} }}', lambda v: arg(v) * m + k
        if r.random() < .5: return f'fn(x) {{ {x} < {k * 2} }}', lambda v: arg(v) < k * 2
        return f'fn(x) {{ {x} % {m} != 0 }}', lambda v: arg(v) % m != 0

    def link(self, text, go):
        way, n = self.r.choice(['map', 'filter', 'take', 'drop', 'take_while', 'drop_while']), self.r.randint(-1, 4)
        if way in ('take', 'drop'):
            arg, f = f'{n}', None
        else:
            arg, f = self.func(way != 'map')
        def make(e):
            it = go(e)
            def step(s):
                inner, left = s
                if way == 'take' and left <= 0: return None
                while (got := inner.next()) is not None:
                    x, inner = got
                    if way == 'map': return f(x), (inner, left)
                    if way == 'filter' and not f(x): continue
                    if way == 'take_while' and not f(x): return None
                    if way == 'drop' and left > 0:
                        left -= 1
                        continue
                    if way == 'drop_while' and left is not None and f(x): continue
                    if way == 'drop_while': left = None
                    if way == 'take': left -= 1
                    return x, (inner, left)
                return None
            return It((it, n), step)
        return f'{text}.{way}({arg})', make

    # Places that an iterator can be in.
    def placed(self, env):
        text, go = self.chain(env)
        way = self.r.randrange(6)
        if way == 0: return f'Held.{{ it: {text}, more: [] }}.it', go
        if way == 1: return f'Held.{{ it: down(1), more: [{text}] }}.more[0]', go
        if way == 2: return f'(fn() {{ {text} }})()', go
        if way == 3: return f'(case Option.Some({text}) {{ .Some(i) => i, .None => down(0) }})', go
        return text, go

    # ── Statements ──
    def block(self, env, depth, size, looping):
        texts, runs = [], []
        for _ in range(size):
            text, run, env = self.statement(env, depth, looping)
            texts.append(text); runs.append(run)
        def go(e):
            for run in runs: run(e)
        return '\n'.join(texts), go

    def statement(self, env, depth, looping):
        r = self.r
        ints = [x for x, t in env if t == 'Int']
        ways = ['let', 'let', 'collect', 'vector', 'fold', 'first', 'next', 'kinds']
        if depth > 0: ways += ['loop'] * 5
        if looping: ways += ['leave'] * 3
        way = r.choice(ways)
        if way == 'leave':
            x, m, k = r.choice(ints), r.randint(2, 4), r.randrange(3)
            word = r.choice(['break', 'continue'])
            def leave(e):
                if e[x] % m == k: raise (StopIteration if word == 'break' else KeyError)
            return f'if {x} % {m} == {k} {{ {word} }}', leave, env
        text, go = self.placed(env)
        if way == 'let':
            mine = [x for x, t in env if t == 'It']
            if mine and r.random() < .4:
                x = r.choice(mine)
                def assign(e): e[x] = go(e)
                return f'{x} = {text}', assign, env
            x = self.fresh('it')
            def bind(e): e[x] = go(e)
            return f'{x} := {text}', bind, env + [(x, 'It')]
        if way == 'vector':
            def shown(e): self.say(f"[{','.join(map(str, go(e)))}]")
            return f'show({text}.to_vector())', shown, env
        if way == 'fold':
            return f'println(total({text}))', lambda e: self.say(str(sum(x * (i + 1) for i, x in enumerate(go(e))))), env
        if way == 'first':
            k = r.randint(0, 9)
            def first(e):
                self.say(str(next((x for x in go(e) if x > k), -1)))
            return f'println(first_over({text}, {k}).unwrap_or(-1))', first, env
        if way == 'next':
            # The rest becomes a variable of its own.
            x = self.fresh('it')
            def take(e):
                it = go(e); got = it.next()
                self.say(f'n{got[0]}' if got else 'end')
                e[x] = got[1] if got else it
            return (f'{x} := {text}\ncase {x}.next() {{\n.Some(item) => {{ println("n${{item.value}}")\n{x} = item.rest }},\n'
                    f'.None => println("end"),\n}}'), take, env + [(x, 'It')]
        if way == 'kinds':
            m = r.randint(2, 3)
            if r.random() < .5:
                def options(e):
                    vals = [x if x % m == 0 else -1 for x in go(e)]
                    self.say(f"[{','.join(map(str, vals))}]")
                return f'show(collect o in {text}.map(fn(x) {{ some_if(x, {m}) }}) {{ o.unwrap_or(-1) }})', options, env
            def tuples(e):
                vals = [f'{x}:{x % m}' for x in go(e) if x % m]
                self.say(f"[{','.join(vals)}]")
            return (f'show(collect (a, b) in {text}.map(fn(x) {{ (x, x % {m}) }}) {{ if b == 0 {{ continue }}\n'
                    f'"${{a}}:${{b}}" }})'), tuples, env
        x, i = self.fresh('x'), self.fresh('i')
        indexed = r.random() < .5
        inner = env + [(x, 'Int')] + ([(i, 'Int')] if indexed else [])
        head = f'{x}, {i}' if indexed else x
        cap = r.randint(3, 9)
        if way == 'collect':
            m = r.randint(1, 3)
            def gather(e):
                got = []
                for n, v in enumerate(go(e)):
                    if v == cap: continue
                    if v > cap * 2: break
                    got.append(v * m + (n if indexed else 0))
                self.say(f"[{','.join(map(str, got))}]")
            add = f' + {i}' if indexed else ''
            return (f'show(collect {head} in {text} {{ if {x} == {cap} {{ continue }}\nif {x} > {cap * 2} {{ break }}\n'
                    f'{x} * {m}{add} }})'), gather, env
        body, run = self.block(inner, depth - 1, r.randint(0, 3), True)
        def loop(e):
            for n, v in enumerate(go(e)):
                outer = set(e)
                e[x], e[i] = v, n
                self.say(f'b{v}')
                try: run(e)
                except KeyError: pass
                except StopIteration: break
                finally:
                    for name in set(e) - outer: del e[name]
        return f'for {head} in {text} {{\nprintln("b${{{x}}}")\n{body}\n}}', loop, env

    def program(self):
        body, go = self.block([], 2, self.r.randint(3, 7), False)
        # In a function, and at the top level, where variables are kept in another way.
        if self.r.random() < .5: body = f'fn run() {{\n{body}\n}}\nrun()'
        error = None
        try: go({})
        except Stop as s: error = str(s)
        return HEADER + body + '\nprintln("done")\n', self.out + ([] if error else ['done']), error


def generate(seed):
    # A program that prints too much is left out for the next one.
    for n in range(100):
        try: text, printed, error = Gen(seed * 100 + n).program()
        except OverflowError: continue
        return [Program({'main': text}, Ran(''.join(f'{line}\n' for line in printed), error))]
