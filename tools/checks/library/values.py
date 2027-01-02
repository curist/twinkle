"""Values of the types that the library takes and returns: how to make some, how a program reads one, and
how both sides print one so that the texts can be compared."""
import math
import struct

MAX, MIN = 2**63 - 1, -2**63
TRAP = 'TRAP'


class Trap(Exception):
    """Raised by a model where docs/API.md or docs/spec.md says that the program stops."""


def wrap(n):
    return (n - MIN) % 2**64 + MIN


def exact(n):
    """A result of `+`, `-` or `*`, which stops the program if it does not fit."""
    if not MIN <= n <= MAX:
        raise Trap()
    return n


def bits(x):
    return struct.unpack('<q', struct.pack('<d', x))[0]


def from_bits(n):
    return struct.unpack('<d', struct.pack('<q', n))[0]


INTS = [0, 1, -1, 2, -2, 3, 7, 10, -10, 63, 64, 65, 100, 255, 256, 2**31 - 1, 2**31, -2**31, -2**31 - 1, 2**32 - 1,
        2**32, 2**32 + 1, -2**32 + 1, 2**53, 2**53 + 1, -2**53 - 1, MAX, MAX - 1, MIN, MIN + 1, 10**18, 3037000500,
        MAX // 10, MAX // 2 + 1]
FLOATS = [0.0, -0.0, 0.5, -0.5, 1.0, -1.0, 1.5, 2.5, -2.5, 0.1, 0.005, -0.005, 1.005, 1.45, 0.49999999999999994, 3.14159,
          1e-7, 1.5e-7, 123456789.125, 1e15, 1e20, 1e21, 1.5e21, -1e22, 1e300, 1.7976931348623157e308, 5e-324, 2.0**52 + .5,
          2.0**53, 2.0**63, -2.0**63, 2.0**62, 250000000000.0, 999.9999, math.inf, -math.inf, math.nan]
PIECES = ['a', 'b', 'ab', 'A', 'Z', '0', '9', ' ', '\t', '\n', '\r\n', '\r', '.', '/', '..', '-', '$', '"', '\\', '\0', '\x7f',
          'é', 'ß', '日', '本', '\u07ff', '\u0800', '\uffff', '👍', '🏽', '\U0010ffff', 'e\u0301', '\ufeff']
LENGTHS = [0, 1, 2, 3, 5, 31, 32, 33, 40, 64, 65]
LONG = [1023, 1024, 1025, 1056, 1057, 1100]


def some_int(r):
    return r.choice([lambda: r.choice(INTS), lambda: r.randint(-20, 20), lambda: wrap(r.getrandbits(64)),
                     lambda: r.randint(-10**6, 10**6)])()


def some_float(r):
    return r.choice([lambda: r.choice(FLOATS), lambda: r.randint(-10**6, 10**6) / 1000, lambda: r.uniform(-5, 5),
                     lambda: from_bits(wrap(r.getrandbits(64))), lambda: float(r.randint(-10**17, 10**17))])()


def some_text(r):
    few = r.sample(PIECES, r.randint(1, 4))
    return ''.join(r.choice(few) for _ in range(r.choice([0, 1, 2, 3, 5, 8, 20, 40])))


class Type:
    """`make(random, earlier)` gets the arguments before this one, so that an index can fit them.

    A program has its arguments as data, since a compiler takes long for many values that are written as code.
    `data(value)` is the text for one, and `read` the expression that reads it from the `Inputs` in `d`. Both are
    None for what is only a result."""

    def __init__(self, name, make, data, read, show, printed):
        self.name, self.make, self.data, self.read, self.show, self.printed = name, make, data, read, show, printed


def text_literal(s):
    """A text as it is written in a program."""
    return '"' + ''.join(c if c.isascii() and c.isalnum() or c in ' .-/' else '\\u{%x}' % ord(c) for c in s) + '"'


def int_data(n):
    return f'{n} '


def text_data(s):
    return f'{len(s.encode())} {s}'


def float_printed(x):
    return 'nan' if math.isnan(x) else str(bits(x))


Int = Type('Int', lambda r, e: some_int(r), int_data, 'd.int()', lambda x: f'{x}.to_string()', str)
Float = Type('Float', lambda r, e: some_float(r), lambda x: int_data(bits(x)), 'Float.from_bits(d.int())',
             lambda x: f'show_float({x})', float_printed)
Text = Type('String', lambda r, e: some_text(r), text_data, 'd.text()', lambda x: f'show_text({x})',
            lambda s: 'x' + s.encode().hex())
Bool = Type('Bool', lambda r, e: r.random() < .5, lambda b: int_data(int(b)), 'd.int() == 1', lambda x: f'{x}.to_string()',
            lambda b: str(bool(b)).lower())
Byte = Type('Byte', lambda r, e: r.choice([r.randrange(256), r.randrange(128), 0, 127, 128, 255]),
            int_data, 'byte(d.int())', lambda x: f'{x}.to_int().to_string()', str)
Order = Type('Order', None, None, None, lambda x: f'{x}.to_string()', lambda n: 'Lt' if n < 0 else 'Gt' if n > 0 else 'Eq')
Void = Type('Void', None, None, None, lambda x: f'show_void({x})', lambda _: '()')


def variant(base, make):
    return Type(base.name, make, base.data, base.read, base.show, base.printed)


def near(r, size):
    return r.choice([r.randint(-2, size + 2), r.randint(0, max(size, 1)), r.randint(0, max(size, 1)), size,
                     r.choice([MAX, MIN, 2**31, 2**32, 2**32 + 1, -2**32 + 1])])


def size_of(value):
    return len(value.encode()) if isinstance(value, str) else len(value)


Small = variant(Int, lambda r, e: r.randint(-9, 9))
Index = variant(Int, lambda r, e: near(r, size_of(e[0])))           # into the first argument
Count = variant(Int, lambda r, e: r.choice([-1, 0, 1, 2, 3, 7, 31, 32, 33, 40]))
Digits = variant(Int, lambda r, e: r.choice([-3, 0, 1, 2, 3, 8, 17, 19, 20, 25]))
Part = variant(Text, lambda r, e: r.choice([                       # often found in the first argument
    lambda: '', lambda: some_text(r), lambda: r.choice(PIECES),
    lambda: (lambda s, i: s[i:i + r.randint(1, 3)])(e[0], r.randint(0, len(e[0])))])())
Ascii = variant(Text, lambda r, e: ''.join(chr(r.randrange(128)) for _ in range(r.randint(0, 12))))


def same(a, b):
    """Whether two printed floats differ by no more than rounding in the last places."""
    if a == b:
        return True
    try:
        x, y = from_bits(int(a)), from_bits(int(b))
    except ValueError:
        return False
    return math.isfinite(x) and math.isfinite(y) and abs(x - y) <= 1e-13 * max(abs(x), abs(y))


def Vec(t, lengths=LENGTHS, long=True):
    def make(r, e):
        n = r.choice(LONG) if long and r.random() < .06 else r.choice(lengths)
        return [t.make(r, e) for _ in range(n)]
    return Type(f'Vector<{t.name}>', make, lambda xs: int_data(len(xs)) + ''.join(map(t.data, xs)), f'd.vector(fn(d) {{ {t.read} }})',
                lambda x: f'show_vector({x}, fn(e) {{ {t.show("e")} }})', lambda xs: '[' + ' '.join(map(t.printed, xs)) + ']')


def Opt(t):
    """None, or a tuple of one value."""
    return Type(f'Option<{t.name}>', lambda r, e: None if r.random() < .3 else (t.make(r, e),),
                lambda o: '0 ' if o is None else '1 ' + t.data(o[0]), f'if d.int() == 0 {{ .None }} else {{ .Some({t.read}) }}',
                lambda x: f'show_option({x}, fn(e) {{ {t.show("e")} }})',
                lambda o: 'None' if o is None else f'Some({t.printed(o[0])})')


def Res(t, u):
    """('ok', value) or ('err', value)."""
    return Type(f'Result<{t.name}, {u.name}>', lambda r, e: ('ok', t.make(r, e)) if r.random() < .6 else ('err', u.make(r, e)),
                lambda v: '0 ' + t.data(v[1]) if v[0] == 'ok' else '1 ' + u.data(v[1]),
                f'if d.int() == 0 {{ .Ok({t.read}) }} else {{ .Err({u.read}) }}',
                lambda x: f'show_result({x}, fn(e) {{ {t.show("e")} }}, fn(e) {{ {u.show("e")} }})',
                lambda v: f'Ok({t.printed(v[1])})' if v[0] == 'ok' else f'Err({u.printed(v[1])})')


def Tup(*ts):
    return Type('(' + ', '.join(t.name for t in ts) + ')', lambda r, e: tuple(t.make(r, e) for t in ts),
                lambda v: ''.join(t.data(x) for t, x in zip(ts, v)), '(' + ', '.join(str(t.read) for t in ts) + ')',
                lambda x: '"(${' + '} ${'.join(t.show(f'{x}._{i}') for i, t in enumerate(ts)) + '})"',
                lambda v: '(' + ' '.join(t.printed(x) for t, x in zip(ts, v)) + ')')


# An error whose text is not compared, only that there is one.
AnyError = Type('String', None, None, None, lambda x: f'show_error({x})', lambda _: 'error')
Ints = Vec(Int)
Smalls = Vec(Small)
Floats = Vec(Float, long=False)
Texts = Vec(Text, [0, 1, 2, 3, 5, 33], long=False)
Bytes = Vec(Byte, [0, 1, 2, 3, 54, 55, 56, 57, 63, 64, 65, 100, 119, 120, 128], long=False)

HELPERS = r'''
// The cases of a function: how many, and then the arguments of each. Numbers end with a space, and texts and vectors
// begin with their length.
type Inputs = .{ all: String, at: Cell<Int> }
fn inputs(all: String) Inputs { .{ all: all, at: Cell.new(0) } }
fn int(d: Inputs) Int {
  i := d.at.get()
  below := d.all[i].to_int() == '-'
  if below { i = i + 1 }
  n := 0
  // Below zero there is room for one more number.
  for d.all[i].to_int() != ' ' {
    n = n * 10 - (d.all[i].to_int() - 48)
    i = i + 1
  }
  d.at.set(i + 1)
  if below { n } else { -n }
}
fn text(d: Inputs) String {
  size := d.int()
  start := d.at.get()
  d.at.set(start + size)
  d.all.slice(start, start + size)
}
fn vector<T>(d: Inputs, one: fn(Inputs) T) Vector<T> {
  size := d.int()
  collect _ in 0..size { one(d) }
}

// The folder with the inputs of each function, and the function to begin with, to go on after one that ended the program.
folder := proc.args()[1]
first := inputs("${proc.args()[2]} ").int()
fn from_first(n: Int, run: fn(Inputs) Void) {
  if n >= first {
    d := case fs.read_text("${folder}/${n}") {
      .Ok(all) => inputs(all),
      .Err(_) => error("no inputs in ${folder}/${n}"),
    }
    run(d)
    if d.at.get() != d.all.len() { error("the program did not read all of its inputs") }
  }
}

fn byte(n: Int) Byte { Byte.from_int(n).unwrap() }
fn show_float(x: Float) String { if x != x { "nan" } else { x.bits().to_string() } }
fn show_void(x: Void) String { "()" }
fn show_error(x: String) String { "error" }
// Makes no object for a byte. There are many, and `tools/checks/native` collects every few objects.
fn show_text(s: String) String {
  digits := "0123456789abcdef"
  out: Vector<Byte> = ['x']
  for i in 0..s.len() {
    b := s[i].to_int()
    out = .append(digits[b / 16]).append(digits[b % 16])
  }
  String.from_utf8(out).unwrap()
}
fn show_vector<T>(xs: Vector<T>, f: fn(T) String) String {
  out := "["
  for x, i in xs { out = if i == 0 { "${out}${f(x)}" } else { "${out} ${f(x)}" } }
  "${out}]"
}
fn show_option<T>(o: Option<T>, f: fn(T) String) String {
  case o { .Some(x) => "Some(${f(x)})", .None => "None" }
}
fn show_result<T, E>(r: Result<T, E>, f: fn(T) String, g: fn(E) String) String {
  case r { .Ok(x) => "Ok(${f(x)})", .Err(e) => "Err(${g(e)})" }
}
fn guarded(id: String, f: fn() String) {
  // Also gets out what was printed before, so that a program that ends here has said how far it came.
  eprintln("case ${id}")
  case Task.spawn(f).try_await() {
    .Ok(s) => println("${id} ${s}"),
    .Err(_) => println("${id} TRAP"),
  }
}
fn dict_of(steps: Vector<(Int, Int)>) Dict<Int, Int> {
  d: Dict<Int, Int> = Dict.new()
  for (k, v) in steps { d = if v == 0 { d.remove(k) } else { d.set(k, v) } }
  d
}
fn text_dict_of(steps: Vector<(String, Int)>) Dict<String, Int> {
  d: Dict<String, Int> = Dict.new()
  for (k, v) in steps { d = if v == 0 { d.remove(k) } else { d.set(k, v) } }
  d
}
fn set_of(steps: Vector<(Int, Int)>) Set<Int> {
  s: Set<Int> = Set.new()
  for (k, v) in steps { s = if v == 0 { s.remove(k) } else { s.insert(k) } }
  s
}
fn queue_of(steps: Vector<(Int, Int)>) Queue<Int> {
  q: Queue<Int> = queue.new()
  for (k, v) in steps {
    q = cond {
      v == 0 => case q.pop_front() { .Some(p) => p.rest, .None => q },
      v == 1 => case q.pop_back() { .Some(p) => p.rest, .None => q },
      v < 0 => q.push_front(k),
      _ => q.push_back(k),
    }
  }
  q
}
'''


ESCAPES = {'"': '\\"', '\\': '\\\\', '\n': '\\n', '\r': '\\r', '\t': '\\t'}


def quoted(s):
    """A string inside of the text of another value."""
    shown = ''.join(ESCAPES.get(c) or (f'\\x{ord(c):02x}' if ord(c) < 32 or ord(c) == 127 else c) for c in s)
    return '"' + shown.replace('${', '\\${') + '"'
