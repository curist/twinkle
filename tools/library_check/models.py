"""What each function of docs/API.md should give, written from that page and docs/spec.md and not
from the library. An entry is

    F('Section.function', 'expression in Twinkle', [argument types], result type, model)

where the expression calls its arguments a, b, c and d, and the model takes the same ones."""
import base64
import functools
import hashlib
import hmac
import math
import posixpath
import re
import struct
from collections import Counter

from values import *

ENTRIES = []


class Entry:
    def __init__(self, key, code, args, result, model, close=False, uses=(), cases=None):
        self.key, self.code, self.args, self.result, self.model = key, code, args, result, model
        self.close, self.uses, self.cases = close, uses, cases


def F(key, code, args, result, model, **more):
    ENTRIES.append(Entry(key, code, args, result, model, **more))


def need(condition):
    if not condition:
        raise Trap()


def cmp(a, b):
    return (a > b) - (a < b)


def first(xs):
    return next(((x,) for x in xs), None)


# ── Option, Result ──────────────────────────────────────────────────────────
OI, OO, RI = Opt(Int), Opt(Opt(Int)), Res(Int, Text)


def unwrap(o):
    need(o is not None)
    return o[0]


def printed(o, show=str):
    return 'None' if o is None else f'Some({show(o[0])})'


for name, code, args, result, model in [
    ('is_some', 'a.is_some()', [OI], Bool, lambda o: o is not None),
    ('is_none', 'a.is_none()', [OI], Bool, lambda o: o is None),
    ('unwrap', 'a.unwrap()', [OI], Int, unwrap),
    ('unwrap_or', 'a.unwrap_or(b)', [OI, Int], Int, lambda o, d: o[0] if o else d),
    ('unwrap_or_else', 'a.unwrap_or_else(fn() { b })', [OI, Int], Int, lambda o, d: o[0] if o else d),
    ('map', 'a.map(fn(x) { x ^ 5 })', [OI], OI, lambda o: o and (o[0] ^ 5,)),
    ('and_then', 'a.and_then(fn(x) { if x > 3 { .Some(x - 1) } else { .None } })', [OI], OI,
     lambda o: (o[0] - 1,) if o and o[0] > 3 else None),
    ('flatten', 'a.flatten()', [OO], OI, lambda o: o and o[0]),
    ('filter', 'a.filter(fn(x) { x > 3 })', [OI], OI, lambda o: o if o and o[0] > 3 else None),
    ('or_some', 'a.or_some(b)', [OI, OI], OI, lambda o, p: o or p),
    ('or_else', 'a.or_else(fn() { b })', [OI, OI], OI, lambda o, p: o or p),
    ('ok_or', 'a.ok_or(b)', [OI, Text], RI, lambda o, e: ('ok', o[0]) if o else ('err', e)),
    ('ok_or_else', 'a.ok_or_else(fn() { b })', [OI, Text], RI, lambda o, e: ('ok', o[0]) if o else ('err', e)),
    ('transpose', 'a.transpose()', [Opt(RI)], Res(OI, Text),
     lambda o: ('ok', None) if o is None else ('ok', (o[0][1],)) if o[0][0] == 'ok' else o[0]),
    ('to_string', 'a.to_string()', [OI], Text, printed),
]:
    F(f'Option.{name}', code, args, result, model)
F('Option.inspect', '{ seen := Cell.new(0)\n r := a.inspect(fn(x) { seen.set(x) })\n (r, seen.get()) }', [OI], Tup(OI, Int),
  lambda o: (o, o[0] if o else 0))


def ok(r):
    return r[0] == 'ok'


for name, code, args, result, model in [
    ('is_ok', 'a.is_ok()', [RI], Bool, ok),
    ('is_err', 'a.is_err()', [RI], Bool, lambda r: not ok(r)),
    ('unwrap', 'a.unwrap()', [RI], Int, lambda r: unwrap((r[1],) if ok(r) else None)),
    ('unwrap_or', 'a.unwrap_or(b)', [RI, Int], Int, lambda r, d: r[1] if ok(r) else d),
    ('unwrap_or_else', 'a.unwrap_or_else(fn(e) { e.len() })', [RI], Int, lambda r: r[1] if ok(r) else len(r[1].encode())),
    ('map', 'a.map(fn(x) { x ^ 5 })', [RI], RI, lambda r: ('ok', r[1] ^ 5) if ok(r) else r),
    ('map_err', 'a.map_err(fn(e) { e.len() })', [RI], Res(Int, Int), lambda r: r if ok(r) else ('err', len(r[1].encode()))),
    ('and_then', 'a.and_then(fn(x) { if x > 3 { .Ok(x - 1) } else { .Err("low") } })', [RI], RI,
     lambda r: r if not ok(r) else ('ok', r[1] - 1) if r[1] > 3 else ('err', 'low')),
    ('or_else', 'a.or_else(fn(e) { if e == "" { .Ok(7) } else { .Err(e.len()) } })', [RI], Res(Int, Int),
     lambda r: r if ok(r) else ('ok', 7) if r[1] == '' else ('err', len(r[1].encode()))),
    ('ok', 'a.ok()', [RI], OI, lambda r: (r[1],) if ok(r) else None),
    ('err', 'a.err()', [RI], Opt(Text), lambda r: None if ok(r) else (r[1],)),
    ('transpose', 'a.transpose()', [Res(OI, Text)], Opt(RI),
     lambda r: (r,) if not ok(r) else None if r[1] is None else (('ok', r[1][0]),)),
    ('to_string', 'a.to_string()', [RI], Text, lambda r: f'Ok({r[1]})' if ok(r) else f'Err({quoted(r[1])})'),
]:
    F(f'Result.{name}', code, args, result, model)

# ── Cell, Task, Channel ─────────────────────────────────────────────────────
F('Cell.new', 'Cell.new(a).get()', [Text], Text, lambda a: a)
F('Cell.get', '{ c := Cell.new(a)\n (c.get(), c.get()) }', [Int], Tup(Int, Int), lambda a: (a, a))
F('Cell.set', '{ c := Cell.new(a)\n c.set(b)\n c.get() }', [Text, Text], Text, lambda a, b: b)
F('Cell.update', '{ c := Cell.new(a)\n c.update(fn(xs) { xs.append(b) })\n c.get() }', [Ints, Int], Ints, lambda a, b: a + [b])
F('Task.spawn', '{ c := Cell.new(0)\n t := Task.spawn(fn() { c.set(a) })\n t.await()\n c.get() }', [Int], Int, lambda a: a)
F('Task.await', '{ t := Task.spawn(fn() { 100 / a })\n t.await() }', [Small], Int, lambda a: need(a) or int(100 / a))
F('Task.try_await', 'Task.spawn(fn() { 100 / a }).try_await()', [Small], Res(Int, AnyError),
  lambda a: ('ok', int(100 / a)) if a else ('err', ''))
# How many it is depends on the machine.
F('Task.parallelism', 'Task.parallelism() >= 1', [], Bool, lambda: True)
F('Task.yield', '{ log: Cell<Vector<Int>> = Cell.new([])\n'
  ' work := fn(n: Int) { fn() { for i in 0..3 { log.update(fn(xs) { xs.append(n * 10 + i) })\n Task.yield() } } }\n'
  ' s := Task.spawn(work(1))\n t := Task.spawn(work(2))\n s.await()\n t.await()\n log.get().sort() }', [], Ints,
  lambda: [10, 11, 12, 20, 21, 22])
SEND = ('{ ch: Channel<Int> = %s\n t := Task.spawn(fn() { for x in a { _ := ch.send(x) }\n ch.close() })\n'
        ' got: Vector<Int> = []\n for true { case ch.recv() { .Some(x) => got = .append(x), .None => break } }\n t.await()\n got }')
F('Channel.new', SEND % 'Channel.new()', [Smalls], Smalls, lambda a: a)
F('Channel.recv', SEND % 'Channel.new()', [Texts and Smalls], Smalls, lambda a: a)
F('Channel.bounded', SEND % 'Channel.bounded(b)', [Smalls, Count], Smalls, lambda a, n: need(n > 0) or a)
F('Channel.send', '{ ch: Channel<Int> = Channel.bounded(3)\n r := ch.send(a)\n ch.close()\n s := ch.send(a)\n (r.is_ok(), s.is_ok()) }',
  [Int], Tup(Bool, Bool), lambda a: (True, False))
F('Channel.close', '{ ch: Channel<Int> = Channel.bounded(3)\n _ := ch.send(a)\n ch.close()\n ch.close()\n (ch.recv(), ch.recv()) }',
  [Int], Tup(OI, OI), lambda a: ((a,), None))

# ── Range, Iterator ─────────────────────────────────────────────────────────


def steps(start, end, step):
    """The values of a range, or its first few."""
    return list(range(start, end, step)[:50]) if step else []


COLLECT = ('{ out: Vector<Int> = []\n for x in %s { out = .append(x)\n if out.len() == 50 { break } }\n out }')
F('Range.range', COLLECT % 'range(a)', [Int], Ints, lambda n: steps(0, n, 1))
F('Range.range_from', COLLECT % 'range_from(a, b)', [Int, Int], Ints, lambda a, b: steps(a, b, 1))
F('Range.range_from', COLLECT % '(a..b)', [Int, Int], Ints, lambda a, b: steps(a, b, 1))
F('Range.range_step', COLLECT % 'range_step(a, b, c)', [Int, Int, Int], Ints, steps)
F('Range.range_step', '(collect x in range_step(a, b, c) { x })', [Small, Small, Small], Ints, steps)
F('Range.range_step', '{ out: Vector<Int> = []\n for x, i in range_step(a, b, c) { if i % 2 == 0 { continue }\n out = .append(x) }\n out }',
  [Small, Small, Small], Ints, lambda a, b, c: steps(a, b, c)[1::2])

UP = 'Iterator.unfold(0, fn(i: Int) { if i >= a.len() { UnfoldStep.Done } else { UnfoldStep.Yield(a[i], i + 1) } })'


def take_while(xs, f):
    n = next((i for i, x in enumerate(xs) if not f(x)), len(xs))
    return xs[:n]


def drop_while(xs, f):
    return xs[len(take_while(xs, f)):]


def low(x):
    return x < 5


F('Iterator.unfold', UP + '.to_vector()', [Smalls], Smalls, lambda a: a)
F('Iterator.to_vector', UP + '.to_vector()', [Texts], Texts, lambda a: a)
F('Iterator.next', f'case {UP}.next() {{ .Some(item) => (item.value, item.rest.to_vector()), .None => (99, []) }}', [Smalls],
  Tup(Int, Ints), lambda a: (a[0], a[1:]) if a else (99, []))
F('Iterator.map', UP + '.map(fn(x) { x * 3 }).to_vector()', [Smalls], Smalls, lambda a: [x * 3 for x in a])
F('Iterator.filter', UP + '.filter(fn(x) { x < 5 }).to_vector()', [Smalls], Smalls, lambda a: list(filter(low, a)))
F('Iterator.take', UP + '.take(b).to_vector()', [Smalls, Index], Smalls, lambda a, n: a[:max(n, 0)])
F('Iterator.drop', UP + '.drop(b).to_vector()', [Smalls, Index], Smalls, lambda a, n: a[max(n, 0):])
F('Iterator.take_while', UP + '.take_while(fn(x) { x < 5 }).to_vector()', [Smalls], Smalls, lambda a: take_while(a, low))
F('Iterator.drop_while', UP + '.drop_while(fn(x) { x < 5 }).to_vector()', [Smalls], Smalls, lambda a: drop_while(a, low))

# ── Order, Int ──────────────────────────────────────────────────────────────


def compare_floats(a, b):
    return cmp(math.isnan(a), math.isnan(b)) or (0 if math.isnan(a) else cmp(a, b))


F('Order.Int.compare', 'a.compare(b)', [Int, Int], Order, cmp)
F('Order.Int.compare', '(a < b, a <= b, a == b, a != b)', [Small, Small], Tup(Bool, Bool, Bool, Bool),
  lambda a, b: (a < b, a <= b, a == b, a != b))
F('Order.Float.compare', 'a.compare(b)', [Float, Float], Order, compare_floats)
F('Order.Float.compare', '(a < b, a <= b, a == b, a > b)', [Float, Float], Tup(Bool, Bool, Bool, Bool),
  lambda a, b: (a < b, a <= b, a == b, a > b))
F('Order.String.compare', 'a.compare(b)', [Text, Part], Order, lambda a, b: cmp(a.encode(), b.encode()))
F('Order.Byte.compare', 'a.compare(b)', [Byte, Byte], Order, cmp)
F('Order.to_string', 'a.compare(b).to_string()', [Small, Small], Text, lambda a, b: ['Eq', 'Gt', 'Lt'][cmp(a, b)])


def quotient(a, b):
    need(b != 0 and not (a == MIN and b == -1))
    return abs(a) // abs(b) * (1 if (a < 0) == (b < 0) else -1)


def remainder(a, b):
    need(b != 0)
    return int(math.copysign(1, a)) * (abs(a) % abs(b))


def checked(n):
    return (n,) if MIN <= n <= MAX else None


def power(a, n):
    need(n >= 0)
    return exact(pow(a, n))


for code, model in [('a + b', lambda a, b: exact(a + b)), ('a - b', lambda a, b: exact(a - b)), ('a * b', lambda a, b: exact(a * b)),
                    ('a / b', quotient), ('a % b', remainder), ('a & b', int.__and__), ('a | b', int.__or__), ('a ^ b', int.__xor__),
                    ('a << b', lambda a, b: wrap(a << (b & 63))), ('a >> b', lambda a, b: a >> (b & 63)),
                    ('-a', lambda a, b: exact(-a)), ('~a', lambda a, b: ~a)]:
    F('Operators.Int', code, [Int, Int], Int, model)
for name, code, args, result, model in [
    ('min', 'a.min(b)', [Int, Int], Int, min),
    ('max', 'a.max(b)', [Int, Int], Int, max),
    ('clamp', 'a.clamp(b.min(c), b.max(c))', [Int, Int, Int], Int, lambda n, b, c: sorted([n, b, c])[1]),
    ('inc', 'a.inc()', [Int], Int, lambda a: exact(a + 1)),
    ('dec', 'a.dec()', [Int], Int, lambda a: exact(a - 1)),
    ('abs', 'a.abs()', [Int], Int, lambda a: exact(abs(a))),
    ('is_even', 'a.is_even()', [Int], Bool, lambda a: a % 2 == 0),
    ('is_odd', 'a.is_odd()', [Int], Bool, lambda a: a % 2 == 1),
    ('is_zero', 'a.is_zero()', [Small], Bool, lambda a: a == 0),
    ('is_positive', 'a.is_positive()', [Int], Bool, lambda a: a > 0),
    ('is_negative', 'a.is_negative()', [Int], Bool, lambda a: a < 0),
    ('sign', 'a.sign()', [Int], Int, lambda a: cmp(a, 0)),
    ('gcd', 'a.gcd(b)', [Int, Int], Int, lambda a, b: exact(math.gcd(a, b))),
    ('gcd', 'a.gcd(b)', [Small, Small], Int, math.gcd),
    ('lcm', 'a.lcm(b)', [Int, Int], Int, lambda a, b: exact(math.lcm(a, b))),
    ('lcm', 'a.lcm(b)', [Small, Small], Int, math.lcm),
    ('pow', 'a.pow(b)', [Int, variant(Int, lambda r, e: r.choice([-1, 0, 1, 2, 3, 5, 10, 62, 63, 64]))], Int, power),
    ('wrapping_add', 'a.wrapping_add(b)', [Int, Int], Int, lambda a, b: wrap(a + b)),
    ('wrapping_sub', 'a.wrapping_sub(b)', [Int, Int], Int, lambda a, b: wrap(a - b)),
    ('wrapping_mul', 'a.wrapping_mul(b)', [Int, Int], Int, lambda a, b: wrap(a * b)),
    ('checked_add', 'a.checked_add(b)', [Int, Int], OI, lambda a, b: checked(a + b)),
    ('checked_sub', 'a.checked_sub(b)', [Int, Int], OI, lambda a, b: checked(a - b)),
    ('checked_mul', 'a.checked_mul(b)', [Int, Int], OI, lambda a, b: checked(a * b)),
    ('isqrt', 'a.isqrt()', [Int], Int, lambda a: need(a >= 0) or math.isqrt(a)),
    ('to_hex', 'a.to_hex()', [Int], Text, lambda a: f'{a:x}'),
]:
    F(f'Numeric (Int).Int.{name}', code, args, result, model)

# ── Conversions, Float ──────────────────────────────────────────────────────


def js_number(x):
    """`Number.prototype.toString`: the shortest digits, with an exponent from 1e21 and below 1e-6."""
    if not math.isfinite(x):
        return 'NaN' if math.isnan(x) else 'Infinity' if x > 0 else '-Infinity'
    if x == 0:
        return '0'
    mantissa, exponent = f'{abs(x)!r}e0'.split('e')[:2]
    whole, _, fraction = mantissa.partition('.')
    digits = (whole + fraction).lstrip('0')
    point = len(whole) + int(exponent) - (len(whole + fraction) - len(digits))
    digits = digits.rstrip('0')
    if 0 < point <= 21:
        text = digits.ljust(point, '0') if len(digits) <= point else digits[:point] + '.' + digits[point:]
    elif -6 < point <= 0:
        text = '0.' + '0' * -point + digits
    else:
        text = digits[0] + ('.' + digits[1:] if len(digits) > 1 else '') + f'e{point - 1:+d}'
    return '-' * (x < 0) + text


def to_fixed(x, places):
    if not math.isfinite(x):
        return js_number(x)
    from decimal import ROUND_CEILING, ROUND_HALF_DOWN, ROUND_HALF_UP, Context, Decimal
    places = max(places, 0)
    value = Decimal(repr(x))
    rounding = ROUND_HALF_UP if x > 0 else ROUND_HALF_DOWN    # a half goes up, on both sides of zero
    text = f'{value.quantize(Decimal(1).scaleb(-places), rounding, Context(prec=800)):f}'
    return text.lstrip('-') if not text.strip('-0.') else text


def parse_int(s):
    if not re.fullmatch(r'[+-]?[0-9]+', s):
        return None
    return (int(s),) if MIN <= int(s) <= MAX else None


NumberText = variant(Text, lambda r, e: r.choice([
    lambda: str(some_int(r)), lambda: '+' + str(abs(some_int(r))), lambda: str(some_int(r) * r.randint(1, 30)),
    lambda: str(r.choice([MAX, MIN]) + r.randint(-3, 3)), lambda: '0' * r.randint(1, 30) + str(abs(some_int(r))),
    lambda: str(r.getrandbits(r.choice([64, 65, 66, 70, 128]))), lambda: r.choice(['', '-', '+', '--1', '1a', ' 1', '1 ', '0x1', '1.0', '１'])
])())
DecimalText = variant(Text, lambda r, e: r.choice([
    lambda: f'{r.randint(-10**6, 10**6)}.{r.randint(0, 10**9)}', lambda: repr(some_float(r)).replace('inf', '1').replace('nan', '2'),
    lambda: f'{r.randint(1, 99)}e{r.randint(-330, 310)}', lambda: str(r.getrandbits(200)),
    lambda: r.choice(['', 'abc', '1.2.3', '--1', '1e', 'e5', '-', '.', '1_000', 'nan'])])())


def parse_float(s):
    return (float(s),) if re.fullmatch(r'[+-]?([0-9]+(\.[0-9]*)?|\.[0-9]+)(e[+-]?[0-9]+)?', s) else None


def to_int(x):
    need(math.isfinite(x) and MIN <= int(x) <= MAX)
    return int(x)


def encoded(n):
    return (chr(n),) if 0 <= n <= 0x10FFFF and not 0xD800 <= n <= 0xDFFF else None


CodePoint = variant(Int, lambda r, e: r.choice([r.randint(-1, 0x110000), r.randint(0, 255), some_int(r), 0x7F, 0x80, 0x7FF, 0x800,
                                               0xD7FF, 0xD800, 0xDFFF, 0xE000, 0xFFFF, 0x10000, 0x10FFFF, 0x110000, 2**32 + 65]))
TC = 'Type Conversions.'
for name, code, args, result, model in [
    ('Int.to_string', '"${a}|${a.to_string()}"', [Int], Text, lambda a: f'{a}|{a}'),
    ('Float.to_string', 'a.to_string()', [Float], Text, js_number),
    ('Float.to_fixed', 'a.to_fixed(b)', [Float, Digits], Text, to_fixed),
    ('Bool.to_string', 'a.to_string()', [Bool], Text, lambda a: str(a).lower()),
    ('Void.to_string', 'Void.to_string({})', [], Text, lambda: '{}'),
    ('String.to_string', 'a.to_string()', [Text], Text, lambda a: a),
    ('Int.from_string', 'Int.from_string(a)', [NumberText], OI, parse_int),
    ('Float.from_string', 'Float.from_string(a)', [DecimalText], Opt(Float), parse_float),
    ('Int.to_float', 'a.to_float()', [Int], Float, float),
    ('Float.to_int', 'a.to_int()', [Float], Int, to_int),
    ('Float.bits', 'if a != a { 0 } else { a.bits() }', [Float], Int, lambda a: 0 if math.isnan(a) else bits(a)),
    ('Float.from_bits', 'Float.from_bits(a)', [Int], Float, from_bits),
    ('String.from_byte', 'String.from_byte(a)', [Byte], Opt(Text), lambda n: (chr(n),) if n < 128 else None),
    ('String.from_code_point', 'String.from_code_point(a)', [CodePoint], Opt(Text), encoded),
]:
    F(TC + name, code, args, result, model)


def float_round(x):
    if not math.isfinite(x):
        return x
    down = math.floor(x)
    return math.copysign(float(down + (x - down >= .5)), x)


def least(a, b, pick):
    if math.isnan(a) or math.isnan(b):
        return math.nan
    return pick([a, b], key=lambda x: (x, math.copysign(1, x)))


def whole(f):
    return lambda x: math.copysign(float(f(x)), x) if math.isfinite(x) else x


def fround(x):
    if math.isnan(x):
        return x
    try:
        return struct.unpack('f', struct.pack('f', x))[0]
    except OverflowError:
        return math.copysign(math.inf, x)


def fmod(a, b):
    return math.nan if math.isnan(a) or math.isnan(b) or math.isinf(a) or b == 0 else math.fmod(a, b)


def divide(a, b):
    if b != 0 or math.isnan(a):
        return a / b if b != 0 else math.nan
    return math.nan if a == 0 else math.copysign(math.inf, a) * math.copysign(1, b)


for code, model in [('a + b', float.__add__), ('a - b', float.__sub__), ('a * b', float.__mul__), ('a / b', divide), ('a % b', fmod),
                    ('-a', lambda a, b: -a)]:
    F('Operators.Float', code, [Float, Float], Float, model)
for name, args, model in [
    ('sqrt', [Float], lambda x: math.sqrt(x) if x >= 0 else math.nan), ('abs', [Float], abs),
    ('floor', [Float], whole(math.floor)), ('ceil', [Float], whole(math.ceil)), ('trunc', [Float], whole(math.trunc)),
    ('round', [Float], float_round),
    ('min', [Float, Float], lambda a, b: least(a, b, min)), ('max', [Float, Float], lambda a, b: least(a, b, max)),
    ('sign', [Float], lambda x: x if x == 0 or math.isnan(x) else math.copysign(1.0, x)), ('fround', [Float], fround),
]:
    F(TC + 'Float.' + name, f'a.{name}({", ".join("bcd"[:len(args) - 1])})', args, Float, model)
F(TC + 'Float.is_nan', 'a.is_nan()', [Float], Bool, math.isnan)
F(TC + 'Float.is_finite', 'a.is_finite()', [Float], Bool, math.isfinite)


def real(f):
    """`f` as Math has it: NaN outside its domain, infinity where the result is too large."""
    def g(*xs):
        try:
            return f(*xs)
        except ValueError:
            poles = {math.log: 0, math.log2: 0, math.log10: 0, math.log1p: -1}
            if f in poles and xs[0] == poles[f]:
                return -math.inf
            if f is math.atanh and abs(xs[0]) == 1:
                return math.copysign(math.inf, xs[0])
            return math.nan
        except OverflowError:
            return math.copysign(math.inf, xs[0]) if f is math.sinh else math.inf
    return g


def float_power(x, y):
    if math.isnan(y) or abs(x) == 1 and math.isinf(y):
        return math.nan
    odd = math.isfinite(y) and y == int(y) and int(y) % 2 == 1
    sign = math.copysign(1.0, x) if odd else 1.0
    if x == 0 and y < 0:
        return sign * math.inf
    try:
        return math.pow(x, y)
    except OverflowError:
        return sign * math.inf
    except ValueError:
        return math.nan


Angle = variant(Float, lambda r, e: r.choice([0.0, -0.0, 1.0, -1.0, .5, math.inf, math.nan, r.uniform(-1, 1), r.uniform(-30, 30),
                                             r.uniform(0, 1e5), r.uniform(-1e-9, 1e-9), 800.0, -800.0]))
for name in 'sin cos tan asin acos atan sinh cosh tanh asinh acosh atanh exp expm1 log log1p log2 log10'.split():
    F(TC + 'Float.' + name, f'a.{name}()', [Angle], Float, real(getattr(math, name)), close=True)
F(TC + 'Float.cbrt', 'a.cbrt()', [Angle], Float,
  lambda x: x if not math.isfinite(x) or x == 0 else math.copysign(abs(x) ** (1 / 3), x), close=True)
F(TC + 'Float.atan2', 'a.atan2(b)', [Angle, Angle], Float, math.atan2, close=True)
F(TC + 'Float.hypot', 'a.hypot(b)', [Angle, Angle], Float, math.hypot, close=True)
F(TC + 'Float.pow', 'a.pow(b)', [Angle, Angle], Float, float_power, close=True)

# ── Byte ────────────────────────────────────────────────────────────────────


def within(ranges):
    return lambda b: any(lo <= chr(b) <= hi for lo, hi in ranges)


F('Byte.to_int', 'a.to_int()', [Byte], Int, lambda b: b)
F('Byte.from_int', 'Byte.from_int(a)', [CodePoint], Opt(Byte), lambda n: (n,) if 0 <= n <= 255 else None)
F('Byte.to_string', 'a.to_string()', [Byte], Text, str)
F('Byte.compare', 'a.compare(b)', [Byte, Byte], Order, cmp)
F('Byte.in_range', 'a.in_range(b, c)', [Byte, Byte, Byte], Bool, lambda b, lo, hi: lo <= b <= hi)
ENTRIES[-1].code = 'a.in_range(b.to_int(), c.to_int())'
for name, ranges in [('is_upper', ['AZ']), ('is_lower', ['az']), ('is_digit', ['09']), ('is_hex_digit', ['09', 'af', 'AF']),
                     ('is_alpha', ['az', 'AZ']), ('is_alnum', ['az', 'AZ', '09']), ('is_newline', ['\n\n']),
                     ('is_space', ['  ', '\t\t', '\n\n', '\r\r'])]:
    F(f'Byte.{name}', f'(collect n in 0..256 {{ byte(n).{name}() }}).append(a.{name}())', [Byte], Vec(Bool),
      lambda b, f=within(ranges): [f(n) for n in range(256)] + [f(b)])

# ── String ──────────────────────────────────────────────────────────────────


def byte_slice(s, a, b):
    s = s.encode()
    a, b = (min(max(n, 0), len(s)) for n in (a, b))
    try:
        s[:a].decode(), s[:b].decode()
    except UnicodeDecodeError:
        raise Trap()
    return s[a:b].decode()


def lines(s):
    if s == '':
        return []
    out = [line[:-1] if line.endswith('\r') else line for line in s.split('\n')]
    return out


def find(s, part):
    n = s.encode().find(part.encode())
    return None if n < 0 else (n,)


def byte_at(s, i):
    s = s.encode()
    need(0 <= i < len(s))
    return s[i]


def valid_utf8(data):
    try:
        return (bytes(data).decode(),)
    except UnicodeDecodeError:
        return None


Utf8 = variant(Bytes, lambda r, e: (lambda b: b if r.random() < .5 or not b else b[:r.randrange(len(b))] + [r.randrange(256)] + b[r.randrange(len(b)):])(
    list(some_text(r).encode())))
Fill = variant(Text, lambda r, e: r.choice(['', ' ', '0', 'é', '👍']))
SP = ' \t\n\r'
Quotable = variant(Text, lambda r, e: ''.join(r.choice(['"', '\\', '\n', '\r', '\t', '$', '{', '${', '\0', '\x1b', '\x7f', 'a', 'é']) for _ in range(r.randint(0, 9))))


for name, code, args, result, model in [
    ('len', 'a.len()', [Text], Int, lambda s: len(s.encode())),
    ('is_empty', 'a.is_empty()', [Text], Bool, lambda s: s == ''),
    ('get', 'a.get(b)', [Text, Index], Opt(Byte), lambda s, i: (s.encode()[i],) if 0 <= i < len(s.encode()) else None),
    ('slice', 'a.slice(b, c)', [Text, Index, Index], Text, byte_slice),
    ('slice', 'a[b..c]', [Text, Index, Index], Text, byte_slice),
    ('concat', 'a.concat(b)', [Text, Text], Text, str.__add__),
    ('s[i]', 'a[b].to_int()', [Text, Index], Int, byte_at),
    ('utf8_bytes', 'a.utf8_bytes()', [Text], Bytes, lambda s: list(s.encode())),
    ('String.from_utf8', 'String.from_utf8(a)', [Utf8], Opt(Text), valid_utf8),
    ('String.from_byte', 'String.from_byte(a)', [Byte], Opt(Text), lambda n: (chr(n),) if n < 128 else None),
    ('index_of', 'a.index_of(b)', [Text, Part], OI, find),
    ('contains', 'a.contains(b)', [Text, Part], Bool, lambda s, p: p in s),
    ('starts_with', 'a.starts_with(b)', [Text, Part], Bool, str.startswith),
    ('ends_with', 'a.ends_with(b)', [Text, Part], Bool, str.endswith),
    ('quoted', 'a.quoted()', [Text], Text, quoted),
    ('quoted', 'a.quoted()', [Quotable], Text, quoted),
    ('split', 'a.split(b)', [Text, Part], Texts, lambda s, p: s.split(p) if p else [s]),
    ('lines', 'a.lines()', [Text], Texts, lines),
    ('trim', 'a.trim()', [Text], Text, lambda s: s.strip(SP)),
    ('trim_start', 'a.trim_start()', [Text], Text, lambda s: s.lstrip(SP)),
    ('trim_end', 'a.trim_end()', [Text], Text, lambda s: s.rstrip(SP)),
    ('strip_prefix', 'a.strip_prefix(b)', [Text, Part], Opt(Text), lambda s, p: (s[len(p):],) if s.startswith(p) else None),
    ('strip_suffix', 'a.strip_suffix(b)', [Text, Part], Opt(Text), lambda s, p: (s[:len(s) - len(p)],) if s.endswith(p) else None),
    ('count', 'if b == "" { 0 } else { a.count(b) }', [Text, Part], Int, lambda s, p: s.count(p) if p else 0),
    ('replace', 'if b == "" { a } else { a.replace(b, c) }', [Text, Part, Text], Text, lambda s, p, q: s.replace(p, q) if p else s),
    ('repeat', 'a.repeat(b)', [Text, Count], Text, lambda s, n: s * n),
    ('pad_start', 'a.pad_start(b, c)', [Text, Count, Fill], Text, lambda s, n, f: f * (n - len(s)) + s),
    ('pad_end', 'a.pad_end(b, c)', [Text, Count, Fill], Text, lambda s, n, f: s + f * (n - len(s))),
    ('to_ascii_upper', 'a.to_ascii_upper()', [Ascii], Text, str.upper),
    ('to_ascii_upper', 'a.to_ascii_upper()', [Text], Text, lambda s: s.encode().upper().decode()),
    ('to_ascii_lower', 'a.to_ascii_lower()', [Ascii], Text, str.lower),
    ('to_ascii_lower', 'a.to_ascii_lower()', [Text], Text, lambda s: s.encode().lower().decode()),
    ('chars', 'a.chars().to_vector()', [Text], Texts, list),
    ('char_len', 'a.char_len()', [Text], Int, len),
    ('code_point_at', 'a.code_point_at(b)', [Text, Index], OI, lambda s, i: (ord(s[i]),) if 0 <= i < len(s) else None),
    ('s[i]', 'a[b]', [Text, Index], Byte, byte_at),
]:
    F(f'String.{name.removeprefix("String.")}', code, args, result, model)
# The clusters are known because the text is made of them. None of them joins its neighbour.
CLUSTERS = ['a', '7', ' ', 'é', 'e\u0301', 'o\u0302\u0323', '日', '👍', '👍🏽', '🇺🇸', '👨\u200d👩\u200d👧', '❤\ufe0f', 'क\u0901', '\r\n']
F('String.graphemes', 'a.join("").graphemes().to_vector()',
  [variant(Texts, lambda r, e: [r.choice(CLUSTERS) for _ in range(r.randint(0, 9))])], Texts, lambda a: a)

# ── Vector ──────────────────────────────────────────────────────────────────


def cut(xs, a, b):
    need(0 <= a <= b <= len(xs))
    return xs[a:b]


def element(xs, i):
    need(0 <= i < len(xs))
    return xs[i]


def order_of(t):
    return functools.cmp_to_key(compare_floats) if t is Float else str.encode if t is Text else int


def between(xs, sep):
    return [y for x in xs for y in (sep, x)][1:]


def dedup(xs):
    return [x for i, x in enumerate(xs) if i == 0 or x != xs[i - 1]]


def chunks(xs, n):
    return [xs[i:i + n] for i in range(0, len(xs), n)] if n > 0 else []


def windows(xs, n):
    return [xs[i:i + n] for i in range(len(xs) - n + 1)] if n > 0 else []


def best(xs, key, sign):
    return (min(xs, key=lambda x: sign * key(x)),) if xs else None


IntList = variant(Ints, lambda r, e: [near(r, size_of(e[0])) if r.random() < .03 else r.randrange(max(size_of(e[0]), 1))
                                      for _ in range(r.choice([0, 1, 5, 33]))])
Short = Vec(Small, [0, 1, 2, 3, 9, 33], long=False)
LOW = 'fn(x) { x < 5 }'
PAIRS = Vec(Tup(Small, Int), [0, 1, 2, 5, 33, 70], long=False)
Lists = Vec(Smalls)
# The storage of a vector depends on its elements, so what moves elements runs for several types.
for t in [Int, Float, Bool, Byte, Text]:
    V = Vec(t) if t is not Text else Texts
    for name, code, args, result, model in [
        ('append', 'a.append(b)', [V, t], V, lambda a, x: a + [x]),
        ('append', '{ for x in b { a = .append(x) }\n a }', [V, V], V, lambda a, b: a + b),
        ('get', 'a.get(b)', [V, Index], Opt(t), lambda a, i: (a[i],) if 0 <= i < len(a) else None),
        ('get', 'a[b]', [V, Index], t, element),
        ('set', 'a.set(b, c)', [V, Index, t], Opt(V), lambda a, i, x: (a[:i] + [x] + a[i + 1:],) if 0 <= i < len(a) else None),
        ('set', '{ old := a\n a[b] = c\n (old, a) }', [V, Index, t], Tup(V, V),
         lambda a, i, x: need(0 <= i < len(a)) or (a, a[:i] + [x] + a[i + 1:])),
        ('concat', 'a.concat(b)', [V, V], V, lambda a, b: a + b),
        ('concat', 'a.concat(b).concat(a).append(c)', [V, V, t], V, lambda a, b, x: a + b + a + [x]),
        ('slice', 'a.slice(b, c)', [V, Index, Index], V, cut),
        ('slice', 'a[b..c].concat(a)', [V, Index, Index], V, lambda a, b, c: cut(a, b, c) + a),
        ('gather', 'a.gather(b)', [V, IntList], V, lambda a, idx: [element(a, i) for i in idx]),
        ('first', 'a.first()', [V], Opt(t), lambda a: first(a)),
        ('last', 'a.last()', [V], Opt(t), lambda a: first(a[::-1])),
        ('drop_first', 'a.drop_first()', [V], V, lambda a: a[1:]),
        ('drop_last', 'a.drop_last()', [V], V, lambda a: a[:-1]),
        ('pop', 'a.pop()', [V], Opt(Tup(t, V)), lambda a: ((a[-1], a[:-1]),) if a else None),
        ('take', 'a.take(b)', [V, Index], V, lambda a, n: a[:max(n, 0)]),
        ('drop', 'a.drop(b)', [V, Index], V, lambda a, n: a[max(n, 0):]),
        ('reverse', 'a.reverse()', [V], V, lambda a: a[::-1]),
        ('intersperse', 'a.intersperse(b)', [V, t], V, between),
        ('make', 'Vector.make(a, b)', [Count, t], V, lambda n, x: need(n >= 0) or [x] * n),
        ('sort', 'a.sort()', [V], V, lambda a, order=order_of(t): sorted(a, key=order)),
        ('dedup', 'a.dedup()', [V], V, dedup),
        ('contains', 'a.contains(b)', [V, t], Bool, lambda a, x: any(x == y for y in a)),
        ('min', 'a.min()', [V], Opt(t), None), ('max', 'a.max()', [V], Opt(t), None),
    ]:
        if name in ('sort', 'min', 'max') and t is Bool:
            continue
        if model is None:
            model = lambda a, pick=min if name == 'min' else max, order=order_of(t): (pick(a, key=order),) if a else None
        F(f'Vector.{name}', code, args, result, model)
for name, code, args, result, model in [
    ('len', 'a.len()', [Ints], Int, len),
    ('is_empty', 'a.is_empty()', [Ints], Bool, lambda a: not a),
    ('map', 'a.map(fn(x) { "${x}" })', [Smalls], Vec(Text), lambda a: list(map(str, a))),
    ('filter', f'a.filter({LOW})', [Smalls], Smalls, lambda a: list(filter(low, a))),
    ('fold', 'a.fold(b, fn(acc, x) { acc * 3 + x })', [Ints, Int], Int, lambda a, b: functools.reduce(lambda p, x: exact(exact(p * 3) + x), a, b)),
    ('take_while', f'a.take_while({LOW})', [Smalls], Smalls, lambda a: take_while(a, low)),
    ('drop_while', f'a.drop_while({LOW})', [Smalls], Smalls, lambda a: drop_while(a, low)),
    ('find_map', 'a.find_map(fn(x) { if x > 5 { .Some(x * 2) } else { .None } })', [Smalls], OI, lambda a: first(x * 2 for x in a if x > 5)),
    ('count_where', f'a.count_where({LOW})', [Smalls], Int, lambda a: sum(map(low, a))),
    ('zip_with', 'a.zip_with(b, fn(x, y) { x * 100 + y })', [Smalls, Smalls], Smalls, lambda a, b: [x * 100 + y for x, y in zip(a, b)]),
    ('chunks', 'a.chunks(b).map(fn(v) { v.to_vector() })', [Short, Count], Lists, chunks),
    ('windows', 'a.windows(b).map(fn(v) { v.to_vector() })', [Short, Count], Lists, windows),
    ('find', 'a.find(fn(x) { x > 5 })', [Smalls], OI, lambda a: first(x for x in a if x > 5)),
    ('any', 'a.any(fn(x) { x > 5 })', [Short], Bool, lambda a: any(x > 5 for x in a)),
    ('all', 'a.all(fn(x) { x < 9 })', [Short], Bool, lambda a: all(x < 9 for x in a)),
    ('position', 'a.position(fn(x) { x > 5 })', [Smalls], OI, lambda a: first(i for i, x in enumerate(a) if x > 5)),
    ('flat_map', 'a.flat_map(fn(x) { if x < 0 { [] } else { [x, x + 1] } })', [Smalls], Smalls,
     lambda a: [y for x in a if x >= 0 for y in (x, x + 1)]),
    ('compact', 'a.compact()', [Vec(OI)], Ints, lambda a: [x[0] for x in a if x]),
    ('dedup', 'a.dedup()', [Smalls], Smalls, dedup),
    ('unique', 'a.unique()', [Smalls], Smalls, lambda a: list(dict.fromkeys(a))),
    ('sort', 'a.sort()', [Smalls], Smalls, sorted),
    ('sort_by', 'a.sort_by(fn(x, y) { x._0.compare(y._0) })', [PAIRS], PAIRS, lambda a: sorted(a, key=lambda p: p[0])),
    ('sort_by', 'a.sort_by(fn(x, y) { y.compare(x) })', [Ints], Ints, lambda a: sorted(a, reverse=True)),
    ('join', 'a.join(b)', [Texts, Text], Text, lambda a, s: s.join(a)),
    ('sum', 'a.sum()', [Ints], Int, lambda a: functools.reduce(lambda p, x: exact(p + x), a, 0)),
    ('product', 'a.product()', [Ints], Int, lambda a: functools.reduce(lambda p, x: exact(p * x), a, 1)),
    ('min_by', 'a.min_by(fn(x, y) { (x % 4).compare(y % 4) }).map(fn(x) { x % 4 })', [Smalls], OI,
     lambda a: first(sorted(remainder(x, 4) for x in a))),
    ('max_by', 'a.max_by(fn(x, y) { (x % 4).compare(y % 4) }).map(fn(x) { x % 4 })', [Smalls], OI,
     lambda a: first(sorted((remainder(x, 4) for x in a), reverse=True))),
    ('min_by_key', 'a.min_by_key(fn(x) { 0 - x })', [Smalls], OI, lambda a: best(a, int, -1)),
    ('max_by_key', 'a.max_by_key(fn(x) { 0 - x })', [Smalls], OI, lambda a: best(a, int, 1)),
]:
    F(f'Vector.{name.removeprefix("Vector.")}', code, args, result, model)

# ── Queue, Heap ─────────────────────────────────────────────────────────────
Steps = Vec(Tup(Small, variant(Int, lambda r, e: r.choice([0, 1, -1, -1, 2, 2]))), [0, 1, 2, 5, 33, 90], long=False)


def queue_of(moves):
    q = []
    for k, v in moves:
        q = q[1:] if v == 0 else q[:-1] if v == 1 else [k] + q if v < 0 else q + [k]
    return q


QU = ['queue']
for name, code, args, result, model in [
    ('queue.new', '{ q: Queue<Int> = queue.new()\n q.to_vector() }', [], Ints, lambda: []),
    ('queue.from_vector', 'queue.from_vector(a).push_back(b).push_front(b).to_vector()', [Ints, Int], Ints, lambda a, b: [b] + a + [b]),
    ('to_vector', 'queue_of(a).to_vector()', [Steps], Ints, queue_of),
    ('len', 'queue_of(a).len()', [Steps], Int, lambda a: len(queue_of(a))),
    ('is_empty', 'queue_of(a).is_empty()', [Steps], Bool, lambda a: not queue_of(a)),
    ('push_front', 'queue_of(a).push_front(b).to_vector()', [Steps, Int], Ints, lambda a, b: [b] + queue_of(a)),
    ('push_back', 'queue_of(a).push_back(b).to_vector()', [Steps, Int], Ints, lambda a, b: queue_of(a) + [b]),
    ('peek_front', 'queue_of(a).peek_front()', [Steps], OI, lambda a: first(queue_of(a))),
    ('peek_back', 'queue_of(a).peek_back()', [Steps], OI, lambda a: first(queue_of(a)[::-1])),
    ('pop_front', 'queue_of(a).pop_front().map(fn(p) { (p.value, p.rest.to_vector()) })', [Steps], Opt(Tup(Int, Ints)),
     lambda a: (lambda q: ((q[0], q[1:]),) if q else None)(queue_of(a))),
    ('pop_back', 'queue_of(a).pop_back().map(fn(p) { (p.value, p.rest.to_vector()) })', [Steps], Opt(Tup(Int, Ints)),
     lambda a: (lambda q: ((q[-1], q[:-1]),) if q else None)(queue_of(a))),
]:
    F(f'@std.queue.{name}', code, args, result, model, uses=QU)
H = 'heap.from_vector(a, Int.compare)'
for name, code, args, result, model in [
    ('heap.new', '{ h: Heap<Int> = heap.new(fn(x, y) { y.compare(x) })\n for x in a { h = .push(x) }\n h.to_vector() }', [Smalls], Ints,
     lambda a: sorted(a, reverse=True)),
    ('heap.new_ord', '{ h: Heap<String> = heap.new_ord()\n for x in a { h = .push(x) }\n h.to_vector() }', [Texts], Texts,
     lambda a: sorted(a, key=str.encode)),
    ('heap.from_vector', H + '.to_vector()', [Ints], Ints, sorted),
    ('to_vector', H + '.to_vector()', [Smalls], Ints, sorted),
    ('len', H + '.len()', [Smalls], Int, len),
    ('is_empty', H + '.is_empty()', [Smalls], Bool, lambda a: not a),
    ('push', H + '.push(b).to_vector()', [Smalls, Int], Ints, lambda a, b: sorted(a + [b])),
    ('peek', H + '.peek()', [Ints], OI, lambda a: first(sorted(a))),
    ('pop', H + '.pop().map(fn(p) { (p.value, p.rest.to_vector(), p.rest.len()) })', [Smalls], Opt(Tup(Int, Ints, Int)),
     lambda a: (lambda s: ((s[0], s[1:], len(s) - 1),) if s else None)(sorted(a))),
    ('merge', H + '.merge(heap.from_vector(b, Int.compare)).to_vector()', [Smalls, Smalls], Ints, lambda a, b: sorted(a + b)),
]:
    F(f'@std.heap.{name}', code, args, result, model, uses=['heap'])

# ── Dict, Set ───────────────────────────────────────────────────────────────
Key = variant(Int, lambda r, e: r.choice([r.randint(-9, 9), r.randint(-9, 9), r.randint(-9, 9), r.randint(0, 40), r.choice(INTS)]))
Value = variant(Int, lambda r, e: r.choice([0, 1, 2, 3, 4, 5]))
Changes = Vec(Tup(Key, Value), [0, 1, 2, 5, 33, 90, 200], long=False)
TextChanges = Vec(Tup(Text, Value), [0, 1, 2, 5, 33], long=False)
D, S = 'dict_of(a)', 'set_of(a)'


def dict_of(changes):
    d = {}
    for k, v in changes:
        if v:
            d[k] = v
        else:
            d.pop(k, None)
    return d


def Entries(key):
    ks, vs = Vec(key), Ints
    return Type(f'Dict<{key.name}, Int>', None, None, None, lambda x: f'{{ d := {x}\n "${{{ks.show("d.keys()")}}}${{{vs.show("d.values()")}}}${{d.len()}}" }}',
                lambda d: ks.printed(list(d)) + vs.printed(list(d.values())) + str(len(d)))


DI, DT = Entries(Int), Entries(Text)
for name, code, args, result, model in [
    ('Dict.new', D, [Changes], DI, dict_of),
    ('get', D + '.get(b)', [Changes, Key], OI, lambda a, k: (dict_of(a)[k],) if k in dict_of(a) else None),
    ('get', D + '[b]', [Changes, Key], OI, lambda a, k: (dict_of(a)[k],) if k in dict_of(a) else None),
    ('set', D + '.set(b, c)', [Changes, Key, Int], DI, lambda a, k, v: {**dict_of(a), k: v}),
    ('set', 'text_dict_of(a).set(b, c)', [TextChanges, Text, Int], DT, lambda a, k, v: {**dict_of(a), k: v}),
    ('set', f'{{ d := {D}\n old := d\n d[b] = c\n "${{old.keys()}}|${{d.keys()}}" }}', [Changes, Key, Int], Text,
     lambda a, k, v: f'{list(dict_of(a))}|{list({**dict_of(a), k: v})}'),
    ('len', D + '.len()', [Changes], Int, lambda a: len(dict_of(a))),
    ('is_empty', D + '.is_empty()', [Changes], Bool, lambda a: not dict_of(a)),
    ('has', D + '.has(b)', [Changes, Key], Bool, lambda a, k: k in dict_of(a)),
    ('keys', D + '.keys()', [Changes], Ints, lambda a: list(dict_of(a))),
    ('keys', 'text_dict_of(a).keys()', [TextChanges], Texts, lambda a: list(dict_of(a))),
    ('values', D + '.values()', [Changes], Ints, lambda a: list(dict_of(a).values())),
    ('values', f'{{ out: Vector<Int> = []\n for k, v in {D} {{ out = .append(k ^ v) }}\n out }}', [Changes], Ints,
     lambda a: [k ^ v for k, v in dict_of(a).items()]),
    ('remove', D + '.remove(b)', [Changes, Key], DI, lambda a, k: {x: v for x, v in dict_of(a).items() if x != k}),
    ('upsert', D + '.upsert(b, fn(o) { case o { .Some(v) => v + 10, .None => 77 } })', [Changes, Key], DI,
     lambda a, k: {**dict_of(a), k: dict_of(a).get(k, 67) + 10}),
    ('update', D + '.update(b, c, fn(v) { v + 10 })', [Changes, Key, Small], DI,
     lambda a, k, d: {**dict_of(a), k: dict_of(a).get(k, d - 10) + 10}),
    ('merge', D + '.merge(dict_of(b))', [Changes, Changes], DI, lambda a, b: {**dict_of(a), **dict_of(b)}),
    ('to_string', f'"${{{D}}}"', [Changes], Text, lambda a: str(dict_of(a))),
    ('to_string', 'text_dict_of(a).to_string()', [TextChanges], Text,
     lambda a: '{' + ', '.join(f'{quoted(k)}: {quoted(v) if isinstance(v, str) else v}' for k, v in dict_of(a).items()) + '}'),
]:
    F(f'Dict.{name.removeprefix("Dict.")}', code, args, result, model)
for name, code, args, result, model in [
    ('Set.new', S + '.to_vector()', [Changes], Ints, lambda a: list(dict_of(a))),
    ('insert', S + '.insert(b).to_vector()', [Changes, Key], Ints, lambda a, k: list({**dict_of(a), k: 1})),
    ('remove', S + '.remove(b).to_vector()', [Changes, Key], Ints, lambda a, k: [x for x in dict_of(a) if x != k]),
    ('contains', S + '.contains(b)', [Changes, Key], Bool, lambda a, k: k in dict_of(a)),
    ('len', S + '.len()', [Changes], Int, lambda a: len(dict_of(a))),
    ('is_empty', S + '.is_empty()', [Changes], Bool, lambda a: not dict_of(a)),
    ('to_vector', S + '.to_vector()', [Changes], Ints, lambda a: list(dict_of(a))),
    ('iter', S + '.iter().to_vector()', [Changes], Ints, lambda a: list(dict_of(a))),
    ('Set.from_vector', 'Set.from_vector(a).to_vector()', [Smalls], Ints, lambda a: list(dict.fromkeys(a))),
    ('to_string', '"${Set.from_vector(a)}"', [Smalls], Text, lambda a: '{' + ', '.join(map(str, dict.fromkeys(a))) + '}'),
    ('union', S + '.union(set_of(b)).to_vector()', [Changes, Changes], Ints, lambda a, b: list({**dict_of(a), **dict_of(b)})),
    ('intersection', S + '.intersection(set_of(b)).to_vector()', [Changes, Changes], Ints, lambda a, b: [x for x in dict_of(a) if x in dict_of(b)]),
    ('difference', S + '.difference(set_of(b)).to_vector()', [Changes, Changes], Ints, lambda a, b: [x for x in dict_of(a) if x not in dict_of(b)]),
    ('is_subset', S + '.is_subset(set_of(b))', [Changes, Changes], Bool, lambda a, b: set(dict_of(a)) <= set(dict_of(b))),
    ('is_subset', f'{S}.intersection(set_of(b)).is_subset({S})', [Changes, Changes], Bool, lambda a, b: True),
]:
    F(f'Set.{name.removeprefix("Set.")}', code, args, result, model)

# ── @std.crypto ─────────────────────────────────────────────────────────────
Data = variant(Text, lambda r, e: r.choice([some_text(r), 'a' * r.choice([55, 56, 57, 63, 64, 65, 119, 120, 128, 1000])]))
CR = ['crypto', 'buffer']


def digest(h):
    return lambda a: h(a.encode() if isinstance(a, str) else bytes(a)).hexdigest()


def decode_hex(s):
    good = re.fullmatch('([0-9a-fA-F]{2})*', s)
    return ('ok', list(bytes.fromhex(s))) if good else ('err', '')


def decode_base64(s):
    try:
        data = base64.b64decode(s.encode(), validate=True)
    except ValueError:
        return ('err', '')
    return ('ok', list(data))


HexText = variant(Text, lambda r, e: r.choice(['', '0', 'zz', 'aé', '0g', '0x12', bytes(Bytes.make(r, e)).hex(), bytes(Bytes.make(r, e)).hex().upper()]))
Base64Text = variant(Text, lambda r, e: r.choice(['', '=', 'A', 'AA', 'AA=', 'A===', 'AAA=A', 'AB==', 'AAB=', '!AAA', 'AA==AA==', 'AA A',
                                                 *[base64.b64encode(bytes(Bytes.make(r, e))).decode() for _ in range(9)]]))
for h, f in [('md5', hashlib.md5), ('sha1', hashlib.sha1), ('sha256', hashlib.sha256)]:
    F(f'@std.crypto.crypto.{h}', f'crypto.{h}(a).hex()', [Data], Text, digest(f), uses=CR)
    F(f'@std.crypto.crypto.{h}_bytes', f'crypto.{h}_bytes(a).hex()', [Bytes], Text, digest(f), uses=CR)
    F(f'@std.crypto.crypto.{h}_buf', f'{{ b := buffer.from_bytes(a)\n d := crypto.{h}_buf(b).hex()\n b.free()\n d }}', [Bytes], Text,
      digest(f), uses=CR)
for name, code, args, result, model in [
    ('crypto.hmac_sha256', 'crypto.hmac_sha256(a, b).hex()', [Data, Data], Text, lambda k, m: hmac.new(k.encode(), m.encode(), 'sha256').hexdigest()),
    ('crypto.hmac_sha256_bytes', 'crypto.hmac_sha256_bytes(a, b).hex()', [Bytes, Bytes], Text,
     lambda k, m: hmac.new(bytes(k), bytes(m), 'sha256').hexdigest()),
    ('crypto.hex_encode', 'crypto.hex_encode(a)', [Bytes], Text, lambda a: bytes(a).hex()),
    ('crypto.hex_decode', 'crypto.hex_decode(a)', [HexText], Res(Bytes, AnyError), decode_hex),
    ('crypto.base64_encode', 'crypto.base64_encode(a)', [Bytes], Text, lambda a: base64.b64encode(bytes(a)).decode()),
    ('crypto.base64_decode', 'crypto.base64_decode(a)', [Base64Text], Res(Bytes, AnyError), decode_base64),
    ('to_bytes', 'crypto.sha1(a).to_bytes()', [Data], Bytes, lambda a: list(hashlib.sha1(a.encode()).digest())),
    ('hex', 'crypto.md5(a).hex()', [Data], Text, digest(hashlib.md5)),
    ('base64', 'crypto.md5(a).base64()', [Data], Text, lambda a: base64.b64encode(hashlib.md5(a.encode()).digest()).decode()),
    ('to_string', '"${crypto.md5(a)}"', [Data], Text, digest(hashlib.md5)),
]:
    F(f'@std.crypto.{name}', code, args, result, model, uses=CR)

# ── @std.math, @std.path ────────────────────────────────────────────────────
F('@std.math.e', 'math.e', [], Float, lambda: math.e, uses=['math'])
F('@std.math.pi', 'math.pi', [], Float, lambda: math.pi, uses=['math'])
F('@std.math.random', '(collect _ in 0..200 { math.random() }).all(fn(x) { x >= 0.0 and x < 1.0 })', [], Bool, lambda: True, uses=['math'])

NAMES = ['a', 'b.txt', 'é', '日本.é', '..', '.', '', '.rc', 'x.tar.gz', 'c d', 'end.']
PathText = variant(Text, lambda r, e: r.choice(['', '/']) + '/'.join(r.choice(NAMES) for _ in range(r.randint(0, 5))))
Clean = variant(Text, lambda r, e: r.choice(['', '/']) + '/'.join(r.choice(['a', 'b.txt', 'é', '日本.é', '.rc', 'x.tar.gz', 'end.']) for _ in range(r.randint(1, 5))))


def join(a, b):
    return b if a == '' else a if b == '' else (a[:-1] if a.endswith('/') else a) + '/' + (b[1:] if b.startswith('/') else b)


def split_name(p):
    name = posixpath.basename(p)
    return (name, '') if name == '..' else posixpath.splitext(name)


def normal(p):
    n = posixpath.normpath(p) if p else '.'
    return n[1:] if n.startswith('//') else n


for name, code, args, result, model in [
    ('is_absolute', 'path.is_absolute(a)', [PathText], Bool, lambda p: p.startswith('/')),
    ('join', 'path.join(a, b)', [PathText, PathText], Text, join),
    ('join_all', 'path.join_all(a)', [Vec(Clean, [0, 1, 2, 5], long=False)], Text, lambda a: functools.reduce(join, a) if a else ''),
    ('dirname', 'path.dirname(a)', [Clean], Text, lambda p: posixpath.dirname(p) or '.'),
    ('basename', 'path.basename(a)', [PathText], Text, posixpath.basename),
    ('stem', 'path.stem(a)', [PathText], Text, lambda p: split_name(p)[0]),
    ('extension', 'path.extension(a)', [PathText], Text, lambda p: split_name(p)[1]),
    ('normalize', 'path.normalize(a)', [PathText], Text, normal),
]:
    F(f'@std.path.{name}', code, args, result, model, uses=['path'])

# ── @std.view, over a window that leaves out elements at both ends of its vector ──
Window = Tup(*[variant(Int, lambda r, e: r.choice([0, 0, 1, 2, 5, 33]))] * 2)
W = 'view.from(a).slice(b._0, a.len() - b._1)'


def window(f):
    return lambda a, b, *more: f(a[b[0]:max(len(a) - b[1], 0)], *more)


def clamped(a, i, j):
    i, j = (min(max(n, 0), len(a)) for n in (i, j))
    return a[i:j]


TV = '.to_vector()'
for name, code, args, result, model in [
    ('view.from', TV, [], Smalls, lambda a: a), ('len', '.len()', [], Int, len), ('is_empty', '.is_empty()', [], Bool, lambda a: not a),
    ('at', '.at(c)', [Index], Int, element), ('first', '.first()', [], OI, first), ('last', '.last()', [], OI, lambda a: first(a[::-1])),
    ('drop_first', '.drop_first()' + TV, [], Smalls, lambda a: a[1:]), ('drop_last', '.drop_last()' + TV, [], Smalls, lambda a: a[:-1]),
    ('slice', '.slice(c, d)' + TV, [Index, Index], Smalls, clamped),
    ('to_vector', TV, [], Smalls, lambda a: a), ('iter', '.iter()' + TV, [], Smalls, lambda a: a),
    ('fold', '.fold(1, fn(acc, x) { acc * 3 + x })', [], Int, lambda a: functools.reduce(lambda p, x: exact(exact(p * 3) + x), a, 1)),
    ('take', '.take(c)' + TV, [Index], Smalls, lambda a, n: a[:max(n, 0)]), ('drop', '.drop(c)' + TV, [Index], Smalls, lambda a, n: a[max(n, 0):]),
    ('take_while', f'.take_while({LOW})' + TV, [], Smalls, lambda a: take_while(a, low)),
    ('drop_while', f'.drop_while({LOW})' + TV, [], Smalls, lambda a: drop_while(a, low)),
    ('find_map', '.find_map(fn(x) { if x > 5 { .Some(x * 2) } else { .None } })', [], OI, lambda a: first(x * 2 for x in a if x > 5)),
    ('count_where', f'.count_where({LOW})', [], Int, lambda a: sum(map(low, a))),
    ('find', '.find(fn(x) { x > 5 })', [], OI, lambda a: first(x for x in a if x > 5)),
    ('any', '.any(fn(x) { x > 5 })', [], Bool, lambda a: any(x > 5 for x in a)), ('all', f'.all({LOW})', [], Bool, lambda a: all(map(low, a))),
    ('position', '.position(fn(x) { x > 5 })', [], OI, lambda a: first(i for i, x in enumerate(a) if x > 5)),
]:
    F(f'@std.view.{name}', W + code, [Smalls, Window] + args, result, window(model), uses=['view'])
for name, model in [('chunks', chunks), ('windows', windows)]:
    F(f'@std.view.{name}', f'{W}.{name}(c).map(fn(v) {{ v.to_vector() }})', [Short, Window, Count], Lists, window(model), uses=['view'])
F('@std.view.view.from', 'view.from(a).slice(b, c).to_vector()', [Text, Index, Index], Bytes,
  lambda s, i, j: clamped(list(s.encode()), i, j), uses=['view'])

# ── Tuples ──────────────────────────────────────────────────────────────────
T2, T3 = Tup(Small, Text), Tup(Small, Small, Int)
F('Tuples.compare', '(a.compare(b), a == b)', [T2, T2], Tup(Order, Bool),
  lambda a, b: (cmp((a[0], a[1].encode()), (b[0], b[1].encode())), a == b))
F('Tuples.compare', '(a.compare(b), a == b)', [T3, T3], Tup(Order, Bool), lambda a, b: (cmp(a, b), a == b))
F('Tuples.to_string', '"${a}"', [T3], Text, lambda a: str(a))
F('Tuples.to_string', '"${a}"', [T2], Text, lambda a: f'({a[0]}, {quoted(a[1])})')
# Strings inside of other values, with all that needs an escape.
Quotables = Vec(Quotable)
F('Vector.to_string', '"${a}"', [Quotables], Text, lambda a: '[' + ', '.join(map(quoted, a)) + ']')
F('Set.to_string', '"${Set.from_vector(a)}"', [Quotables], Text, lambda a: '{' + ', '.join(map(quoted, dict.fromkeys(a))) + '}')
F('Option.to_string', '"${a}"', [Opt(Quotable)], Text, lambda o: printed(o, quoted))
F('String.from_part', '"${String.from_part(a)}${String.from_part(b)}"', [Quotable, Int], Text, lambda a, b: f'{quoted(a)}{b}')
F('Tuples.elements', 'case a { (x, y, z) => z ^ y ^ x + a._0 + a._1 }', [T3], Int, lambda a: a[2] ^ a[1] ^ exact(exact(a[0] + a[0]) + a[1]))

# ── @std.buffer ─────────────────────────────────────────────────────────────
Room = variant(Bytes, lambda r, e: [r.randrange(256) for _ in range(r.choice([8, 9, 16, 33, 64]))])
Offset = variant(Int, lambda r, e: r.randint(0, len(e[0]) - 8))


def put(data, off, fmt, value):
    out = bytearray(data)
    struct.pack_into(fmt, out, off, value)
    return list(out)


BU = ['buffer']
B = '{ b_ := buffer.from_bytes(a)\n r_ := %s\n b_.free()\n r_ }'
P = '{ b_ := buffer.from_bytes(a)\n b_.%s\n r_ := b_.to_bytes()\n b_.free()\n r_ }'
for name, code, args, result, model in [
    ('buffer.new', '{ b_ := buffer.new(a)\n n := b_.len()\n b_.free()\n n }', [variant(Int, lambda r, e: r.choice([-1, 0, 1, 100, 70000, 2**32, MIN]))], Int,
     lambda n: need(0 <= n < 2**32) or n),
    ('buffer.from_bytes', B % 'b_.to_bytes()', [Bytes], Bytes, lambda a: a),
    ('free', '{ for i in 0..50 { b_ := buffer.new(100000)\n b_.set_i64(99992, i)\n b_.free() }\n c_ := buffer.from_bytes(a)\n r_ := c_.to_bytes()\n c_.free()\n r_ }',
     [Bytes], Bytes, lambda a: a),
    ('address', B % 'b_.address() - b_.truncate(1).address()', [Room], Int, lambda a: 0),
    ('truncate', B % 'b_.truncate(b).to_bytes()', [Bytes, Index], Bytes, lambda a, n: need(0 <= n <= len(a)) or a[:n]),
    ('len', B % 'b_.len()', [Bytes], Int, len), ('to_bytes', B % 'b_.to_bytes()', [Bytes], Bytes, lambda a: a),
    ('to_string', B.replace('from_bytes(a)', 'from_bytes(a.utf8_bytes())') % 'b_.to_string(1, b_.len() - 1)',
     [variant(Text, lambda r, e: 'a' + some_text(r))], Text, lambda a: a[1:]),
    ('get_u8', B % 'b_.get_u8(b)', [Room, Offset], Byte, lambda a, i: a[i]),
    ('get_u32', B % 'b_.get_u32(b)', [Room, Offset], Int, lambda a, i: struct.unpack_from('<I', bytes(a), i)[0]),
    ('get_i64', B % 'b_.get_i64(b)', [Room, Offset], Int, lambda a, i: struct.unpack_from('<q', bytes(a), i)[0]),
    ('get_f64', B % 'b_.get_f64(b)', [Room, Offset], Float, lambda a, i: struct.unpack_from('<d', bytes(a), i)[0]),
    ('set_u8', P % 'set_u8(b, c)', [Room, Offset, Byte], Bytes, lambda a, i, x: put(a, i, 'B', x)),
    ('set_byte', P % 'set_byte(b, c)', [Room, Offset, Int], Bytes, lambda a, i, x: put(a, i, 'B', x % 256)),
    ('set_u32', P % 'set_u32(b, c)', [Room, Offset, Int], Bytes, lambda a, i, x: put(a, i, '<I', x % 2**32)),
    ('set_i64', P % 'set_i64(b, c)', [Room, Offset, Int], Bytes, lambda a, i, x: put(a, i, '<q', x)),
    ('set_f64', '{ b_ := buffer.from_bytes(a)\n b_.set_f64(b, c)\n r_ := b_.get_f64(b)\n b_.free()\n r_ }', [Room, Offset, Float], Float, lambda a, i, x: x),
    ('view_u8', B % 'b_.view_u8(b, 8).at(7)', [Room, Offset], Int, lambda a, i: a[i + 7]),
    ('view_i64', B % 'b_.view_i64(b, 1).at(0)', [Room, Offset], Int, lambda a, i: struct.unpack_from('<q', bytes(a), i)[0]),
    ('view_f64', B % 'b_.view_f64(b, 1).at(0)', [Room, Offset], Float, lambda a, i: struct.unpack_from('<d', bytes(a), i)[0]),
    ('at', B % 'b_.view_u8(b, 8).at(3)', [Room, Offset], Int, lambda a, i: a[i + 3]),
    ('set', '{ b_ := buffer.from_bytes(a)\n v_ := b_.view_i64(b, 1)\n v_.set(0, c)\n r_ := b_.to_bytes()\n b_.free()\n r_ }', [Room, Offset, Int],
     Bytes, lambda a, i, x: put(a, i, '<q', x)),
    ('slice', B % 'b_.view_u8(0, b_.len()).slice(b, c).iter().to_vector()', [Room, Index, Index], Ints, lambda a, i, j: clamped(a, i, j)),
    ('iter', B % 'b_.view_u8(b, 8).iter().to_vector()', [Room, Offset], Ints, lambda a, i: a[i:i + 8]),
]:
    F(f'@std.buffer.{name}', code, args, result, model, uses=BU)

# ── @std.json, @std.html, @std.http ─────────────────────────────────────────
import web  # noqa: E402

web.rules(F, js_number)

# ── @std.date, @std.time_of_day, @std.timestamp ─────────────────────────────
import dates  # noqa: E402

dates.rules(F)
