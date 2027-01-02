"""Tasks that work for long, whose result does not depend on whose turn it is.

A native program can end the turn of a task in any loop and in any circle of calls. The tasks here share values that they
change for themselves, hand results over in channels and wait for each other, and what they print comes in a fixed
order. tools/checks/native/turn_check.py runs the same programs with turns that end at random places."""
import random

from case import Program, Ran

M = 1000003

HEAD = '''type Point = .{ x: Int, y: Int }
fn mix(a: Int, b: Int) Int { (a * 31 + b) % 1000003 }
fn range_loop(a: Int, n: Int) Int {
for i in 0..n { a = mix(a, i) }
a
}
fn while_loop(a: Int, n: Int) Int {
i := n
for i > 0 { a = mix(a, i)
i = i - 1 }
a
}
fn no_end(a: Int, n: Int) Int {
i := 0
for true {
if i >= n { break }
i = i + 1
if i % 3 == 0 { continue }
a = mix(a, i)
}
a
}
fn nested(a: Int, n: Int) Int {
for i in 0..n / 8 { for j in i..i + 8 { a = mix(a, j) } }
a
}
fn collected(a: Int, n: Int) Int {
xs := collect i in 0..n { if i % 5 == 1 { continue }
mix(a, i) }
for x, i in xs { a = mix(a, x + i) }
a
}
fn change_shared(a: Int, n: Int, shared: Vector<Int>) Int {
mine := shared
for i in 0..n { mine[(a + i) % mine.len()] = a
a = mix(a, mine[i % mine.len()]) }
for x in mine { a = mix(a, x) }
for x in shared { a = mix(a, x) }
a
}
fn dict_loop(a: Int, n: Int) Int {
d: Dict<Int, Int> = Dict.new()
for i in 0..n { d[(a + i * i) % 97] = i }
for k, v in d { a = mix(a, k * v) }
a
}
fn text_loop(a: Int, n: Int) Int {
s := ""
for i in 0..n { s = "${s}${(a + i) % 10}" }
for b in s { a = mix(a, b.to_int()) }
mix(a, s.len())
}
fn record_loop(a: Int, n: Int) Int {
p := Point.{ x: a, y: 1 }
for i in 0..n { p.x = mix(p.x, p.y)
p.y = i }
mix(p.x, p.y)
}
fn tree(a: Int, n: Int) Int {
if n <= 1 { mix(a, n) } else { tree(tree(a, n / 2), n - n / 2 - 1) }
}
fn even(a: Int, n: Int) Int {
if n == 0 { return a }
return odd(mix(a, n), n - 1)
}
fn odd(a: Int, n: Int) Int {
if n == 0 { return a + 1 }
return even(mix(a, 2 * n), n - 1)
}
fn through(f: fn(Int, Int) Int, a: Int, n: Int) Int {
if n == 0 { a } else { f(mix(a, n), n - 1) }
}
fn by_value(a: Int, n: Int) Int {
through(fn(b, m) { by_value(b, m) }, a, n)
}
fn sorted(a: Int, n: Int) Int {
xs := collect i in 0..n { mix(a, i * i) % 1000 }
for x in xs.sort_by(fn(p, q) { Int.compare(q, p) }) { a = mix(a, x) }
a
}
fn piped(a: Int, n: Int) Int {
c: Channel<Int> = Channel.bounded(1 + n % 3)
t := Task.spawn(fn() {
for i in 0..n { _ := c.send(mix(a, i)) }
c.close()
})
for x in c { a = mix(a, x) }
t.await()
a
}
'''


def mix(a, b):
    return (a * 31 + b) % M


def fold(a, values):
    for v in values:
        a = mix(a, v)
    return a


def collected(a, n):
    xs = [mix(a, i) for i in range(n) if i % 5 != 1]
    return fold(a, (x + i for i, x in enumerate(xs)))


def change_shared(a, n, shared):
    mine = list(shared)
    for i in range(n):
        mine[(a + i) % len(mine)] = a
        a = mix(a, mine[i % len(mine)])
    return fold(fold(a, mine), shared)


def dict_loop(a, n):
    d = {}
    for i in range(n):
        d[(a + i * i) % 97] = i
    return fold(a, (k * v for k, v in d.items()))


def record_loop(a, n):
    x, y = a, 1
    for i in range(n):
        x, y = mix(x, y), i
    return mix(x, y)


def tree(a, n):
    return mix(a, n) if n <= 1 else tree(tree(a, n // 2), n - n // 2 - 1)


def even(a, n):
    is_even = True
    while n:
        a, n, is_even = mix(a, n if is_even else 2 * n), n - 1, not is_even
    return a if is_even else a + 1


# How to compute the same here, and the longest that a program does.
WORK = {
    'range_loop': (lambda a, n: fold(a, range(n)), 30000),
    'while_loop': (lambda a, n: fold(a, range(n, 0, -1)), 5000),
    'no_end': (lambda a, n: fold(a, (i for i in range(1, n + 1) if i % 3)), 5000),
    'nested': (lambda a, n: fold(a, (j for i in range(n // 8) for j in range(i, i + 8))), 5000),
    'collected': (collected, 3000),
    'change_shared': (change_shared, 2000),
    'dict_loop': (dict_loop, 1000),
    'text_loop': (lambda a, n: mix(fold(a, (48 + (a + i) % 10 for i in range(n))), n), 1000),
    'record_loop': (record_loop, 5000),
    'tree': (tree, 2000),
    'even': (even, 5000),
    'by_value': (lambda a, n: fold(a, range(n, 0, -1)), 500),
    'sorted': (lambda a, n: fold(a, sorted((mix(a, i * i) % 1000 for i in range(n)), reverse=True)), 500),
    'piped': (lambda a, n: fold(a, (mix(a, i) for i in range(n))), 200),
}


def generate(seed):
    r = random.Random(f'turns {seed}')
    shared = [r.randrange(1000) for _ in range(r.choice([3, 40, 1500]))]
    count = r.randrange(2, 7)
    lines, results, sent = [], [], []
    for k in range(count):
        # Some start with the result of another one.
        start, a = str(k), k
        if k and r.random() < .3:
            other = r.randrange(k)
            start, a = f't{other}.await()', results[other]
        lines += [f't{k} := Task.spawn(fn() {{', f'a := {start}']
        for _ in range(r.randrange(1, 5)):
            name = r.choice(list(WORK))
            compute, most = WORK[name]
            n = r.randrange(most)
            lines.append(f'a = {name}(a, {n}{", shared" if name == "change_shared" else ""})')
            a = compute(a, n, shared) if name == 'change_shared' else compute(a, n)
            if r.random() < .2:
                lines.append('Task.yield()')
        if r.random() < .5:
            lines.append('_ := all.send(a)')
            sent.append(a)
        lines += ['a', '})']
        results.append(a)
    asked = r.sample(range(count), count)
    lines += [f'println("${{t{k}.await()}}")' for k in asked]
    main = (f'{HEAD}shared := [{", ".join(map(str, shared))}]\nall: Channel<Int> = Channel.bounded({count})\n' + '\n'.join(lines) +
            '\nall.close()\nsum := 0\nfor x in all { sum = sum + x }\nprintln("${sum}")\n')
    return [Program({'main': main}, Ran(''.join(f'{x}\n' for x in [results[k] for k in asked] + [sum(sent)])))]
