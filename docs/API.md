# Twinkle API Reference

This reference documents concrete built-in and standard-library APIs. The
compiler-recognized contract reference is [contracts.md](contracts.md).

`opaque Digest` stands for a type that hides its fields. Use it through its functions and methods
(`docs/spec.md`, §8.2).

The names in a signature are also those that a call can use, all but the receiver's in a call with a dot:
`"7".pad_start(width: 3, fill: "0")` (`docs/spec.md`, §7.1).

## Primitive Types

| Type | Wasm repr | Description |
|------|-----------|-------------|
| `Int` | i64 | 64-bit integer |
| `Float` | f64 | 64-bit floating-point |
| `Bool` | i32 | Boolean (`true` / `false`) |
| `Byte` | i32 | Single byte (0–255) |
| `Void` | — | The type of what gives no result. Its only value is `{}` (spec §2). A function declared to return it may end in any value, which is dropped (spec §7.10) |
| `Never` | — | The type of expressions that never return normally (`error(...)`, `proc.exit(...)`). Has no values; used mostly as a return type |

## Built-in Types

### `Option<T>`
```tw fragment
type Option<T> = { None, Some(T) }
```
Shorthand: `T?` is equivalent to `Option<T>`.

| Function | Signature | Description |
|----------|-----------|-------------|
| `.is_some()` | `fn<T>(opt: Option<T>) Bool` | True when `opt` is `Some` |
| `.is_none()` | `fn<T>(opt: Option<T>) Bool` | True when `opt` is `None` |
| `.unwrap()` | `fn<T>(opt: Option<T>) T` | Extract `Some(v)`; traps if `opt` is `None` |
| `.unwrap_or(default)` | `fn<T>(opt: Option<T>, default: T) T` | Extract `Some(v)` or return `default` |
| `.unwrap_or_else(default)` | `fn<T>(opt: Option<T>, default: fn() T) T` | Extract `Some(v)` or lazily compute a default |
| `.map(f)` | `fn<T, U>(opt: Option<T>, f: fn(T) U) Option<U>` | Transform `Some(v)` into `Some(f(v))`; leaves `None` unchanged |
| `.and_then(f)` | `fn<T, U>(opt: Option<T>, f: fn(T) Option<U>) Option<U>` | Chain Option-producing steps without nesting |
| `.flatten()` | `fn<T>(opt: Option<Option<T>>) Option<T>` | Remove one level of nested `Option` |
| `.filter(pred)` | `fn<T>(opt: Option<T>, pred: fn(T) Bool) Option<T>` | Keep `Some(v)` only when `pred(v)` is true |
| `.or_some(other)` | `fn<T>(opt: Option<T>, other: Option<T>) Option<T>` | Return `opt` if it is `Some`, otherwise return `other` |
| `.or_else(other)` | `fn<T>(opt: Option<T>, other: fn() Option<T>) Option<T>` | Return `opt` if it is `Some`, otherwise lazily compute another option |
| `.inspect(f)` | `fn<T>(opt: Option<T>, f: fn(T) Void) Option<T>` | Run `f(v)` for `Some(v)` and return the original option |
| `.ok_or(err)` | `fn<T, E>(opt: T?, err: E) Result<T, E>` | Convert to Result: `Some(v)` → `Ok(v)`, `None` → `Err(err)` |
| `.ok_or_else(err)` | `fn<T, E>(opt: T?, err: fn() E) Result<T, E>` | Lazy variant — `err()` is only called when `opt` is `None` |
| `.transpose()` | `fn<T, E>(opt: Option<Result<T, E>>) Result<Option<T>, E>` | Convert `Option<Result<T,E>>` into `Result<Option<T>,E>` |
| `.to_string()` | `fn<T: Stringify>(opt: Option<T>) String` | Witnesses `Stringify`: `Some(v)` → `Some(<v>)`, `None` → `None`; enables `${opt}` interpolation |

`try` on Option: `try opt` extracts the `Some` value or propagates `None` via early return.
Only valid in functions returning `Option<U>`. Use `.ok_or(err)` to bridge to `Result` contexts.

```tw
fn first_valid(a: Int?, b: Int?) Int? {
  x := try a       // returns None if a is None
  y := try b
  .Some(x + y)
}
```

### `Result<T, E>`
```tw fragment
type Result<T, E> = { Ok(T), Err(E) }
```
Shorthand: `T!E` is equivalent to `Result<T, E>`.

Supports `try` sugar — `v := try expr` extracts the `Ok` value or propagates the `Err`.

| Function | Signature | Description |
|----------|-----------|-------------|
| `.is_ok()` | `fn<T, E>(res: Result<T, E>) Bool` | True when `res` is `Ok` |
| `.is_err()` | `fn<T, E>(res: Result<T, E>) Bool` | True when `res` is `Err` |
| `.unwrap()` | `fn<T, E: Stringify>(res: Result<T, E>) T` | Extract `Ok(v)`; traps with the error value if `res` is `Err(e)` |
| `.unwrap_or(default)` | `fn<T, E>(res: Result<T, E>, default: T) T` | Extract `Ok(v)` or return `default` |
| `.unwrap_or_else(default)` | `fn<T, E>(res: Result<T, E>, default: fn(E) T) T` | Extract `Ok(v)` or map the error to a fallback value |
| `.map(f)` | `fn<T, U, E>(res: Result<T, E>, f: fn(T) U) Result<U, E>` | Transform `Ok(v)` into `Ok(f(v))`; leaves `Err(e)` unchanged |
| `.map_err(f)` | `fn<T, E, F>(res: Result<T, E>, f: fn(E) F) Result<T, F>` | Transform `Err(e)` into `Err(f(e))`; leaves `Ok(v)` unchanged |
| `.and_then(f)` | `fn<T, U, E>(res: Result<T, E>, f: fn(T) Result<U, E>) Result<U, E>` | Chain Result-producing steps without nested Results |
| `.or_else(f)` | `fn<T, E, F>(res: Result<T, E>, f: fn(E) Result<T, F>) Result<T, F>` | Recover from an error by lazily producing another Result |
| `.ok()` | `fn<T, E>(res: Result<T, E>) Option<T>` | Convert `Ok(v)` to `Some(v)` and discard errors |
| `.err()` | `fn<T, E>(res: Result<T, E>) Option<E>` | Convert `Err(e)` to `Some(e)` and discard success values |
| `.transpose()` | `fn<T, E>(res: Result<Option<T>, E>) Option<Result<T, E>>` | Convert `Result<Option<T>,E>` into `Option<Result<T,E>>` |
| `.to_string()` | `fn<T: Stringify, E: Stringify>(res: Result<T, E>) String` | Witnesses `Stringify`: `Ok(v)` → `Ok(<v>)`, `Err(e)` → `Err(<e>)`; enables `${res}` interpolation |

### `Cell<T>`
Mutable reference cell for imperative state.

| Function | Signature | Description |
|----------|-----------|-------------|
| `Cell.new` | `fn<T>(value: T) Cell<T>` | Create a cell containing `value` |
| `.get()` | `fn<T>(cell: Cell<T>) T` | Read current value |
| `.set(value)` | `fn<T>(cell: Cell<T>, value: T) Void` | Overwrite value |
| `.update(f)` | `fn<T>(cell: Cell<T>, f: fn(T) T) T` | Replace the value by `f(value)` in one step, and return the new one: `id := next.update(fn(n) { n + 1 })`. If another task changes the cell meanwhile, `f` runs again, so it should only calculate, and be short: where others change the cell all the time, a slow `f` can be too late again and again. It is a runtime error if `f` changes `cell` itself, also through another function |

### `Task<T>`

A computation that can run beside others. Tasks may run at the same time on several cores, as in native programs, or take turns on one, as in Wasm. A program must not rely on either: another task may run between any two operations. Values cannot change, so all tasks can use them. What tasks share in a `Cell` they change with `.update(f)`. The rules are in [section 15 of the specification](spec.md#15-concurrency). A call of a C library or of the system that only ends when another task does something can hold up that task for ever. A native program with very many tasks prints a note when it looks like that, and goes on.

| Function | Signature | Description |
|----------|-----------|-------------|
| `Task.spawn` | `fn<T>(f: fn() T) Task<T>` | Start `f` as a task and return a handle for its eventual result |
| `Task.await` | `fn<T>(task: Task<T>) T` | Suspend until `task` completes, then return its result; propagates a task failure as a trap |
| `Task.try_await` | `fn<T>(task: Task<T>) Result<T, String>` | Suspend until `task` completes; return `.Ok(value)` on success or `.Err(message)` for any failure raised by the task, including runtime traps. `proc.exit` is no failure, it ends the program |
| `Task.yield` | `fn() Void` | Give other tasks a turn, if any can go on. It does not mean that all of them have run: to wait for a task, use `await` or a channel |
| `Task.parallelism` | `fn() Int` | How many tasks can really run at once, at least 1. In a native program it is the number of threads that run its tasks, which is that of the processors it may use, also in a container. On Wasm it is always 1. It does not change while the program runs, and to ask starts no thread |

Tasks that wait, for a connection, a file or each other, cost little, and there can be many more of them than `Task.parallelism()`: a server starts one for each connection and needs none of this. The number is for work that only calculates. That goes faster in as many parts as can run at once, and not in more:

```tw
fn square_sum(from: Int, to: Int) Int {
  sum := 0
  for i in from..to {
    sum = sum + i * i
  }
  sum
}

n := 1000000
parts := Task.parallelism()
tasks := collect part in 0..parts {
  Task.spawn(fn() { square_sum(n * part / parts, n * (part + 1) / parts) })
}
total := 0
for task in tasks {
  total = total + task.await()
}
println(total)
```

The sum is the same with any number of parts. If some parts take much longer than others, make more parts than tasks, and let each task take the next one when it is done.

### `Channel<T>`

Typed channel for passing values between tasks. A send or a receive that has to wait lets others run. Otherwise the task may go on without a switch, so a loop that polls a channel must call `Task.yield()`. What one task sends arrives in this order. A channel is iterable with `for value in ch { ... }`, which receives until the channel is closed and drained.

| Function | Signature | Description |
|----------|-----------|-------------|
| `Channel.new` | `fn<T>() Channel<T>` | Unbuffered rendezvous channel (a send and a receive hand off directly) |
| `Channel.bounded` | `fn<T>(capacity: Int) Channel<T>` | Buffered channel with a fixed capacity; `capacity >= 1` (0 or negative traps — use `Channel.new()` for unbuffered) |
| `.send(value)` | `fn<T>(ch: Channel<T>, value: T) Result<Void, SendError>` | Send `value`, suspending under backpressure; returns `.Err(.Closed)` if the channel closes before delivery |
| `.recv()` | `fn<T>(ch: Channel<T>) T?` | Receive the next value, or `.None` once the channel is closed and drained |
| `.close()` | `fn<T>(ch: Channel<T>) Void` | Close the channel; closing an already-closed channel is a no-op |

`SendError` has one variant, `.Closed`, whose text is `the channel is closed`. Because values are immutable, the
caller retains the attempted value after a failed send. `.Err(.Closed)`
guarantees that value was not delivered; `.Ok` records a completed send but
does not guarantee that a receiver remains alive afterward.

### `Range`
Record with fields `{ start: Int, end: Int, step: Int }`. Iterable in `for` loops.

| Function | Signature | Description |
|----------|-----------|-------------|
| `range` | `fn(end: Int) Range` | Range `[0, end)` with step 1 |
| `range_from` | `fn(start: Int, end: Int) Range` | Range `[start, end)` with step 1 |
| `range_step` | `fn(start: Int, end: Int, step: Int) Range` | Range with custom step |

### `Iterator<T>`
Lazy iterator type.

| Function | Signature | Description |
|----------|-----------|-------------|
| `Iterator.next` | `fn<T>(it: Iterator<T>) Option<IterItem<T>>` | Advance iterator |
| `Iterator.unfold` | `fn<T,S>(seed: S, step: fn(S) UnfoldStep<T,S>) Iterator<T>` | Build iterator from seed + step function |
| `Iterator.map` | `fn<T,U>(it: Iterator<T>, f: fn(T) U) Iterator<U>` | Lazy adapter that transforms each yielded value |
| `Iterator.filter` | `fn<T>(it: Iterator<T>, pred: fn(T) Bool) Iterator<T>` | Lazy adapter that yields only matching values |
| `Iterator.take` | `fn<T>(it: Iterator<T>, n: Int) Iterator<T>` | Lazy adapter that yields at most `n` values (`n <= 0` yields empty) |
| `Iterator.drop` | `fn<T>(it: Iterator<T>, n: Int) Iterator<T>` | Lazy adapter that drops the first `n` values (`n <= 0` drops none) |
| `Iterator.take_while` | `fn<T>(it: Iterator<T>, pred: fn(T) Bool) Iterator<T>` | Lazy adapter that yields values until `pred` returns false |
| `Iterator.drop_while` | `fn<T>(it: Iterator<T>, pred: fn(T) Bool) Iterator<T>` | Lazy adapter that drops values while `pred` returns true, then yields the rest |
| `Iterator.to_vector` | `fn<T>(it: Iterator<T>) Vector<T>` | Materialize iterator into a vector. Equivalent to `collect x in it { x }`. Traverses the full iterator — infinite iterators will not terminate. O(n) memory. The iterator itself is persistent and can be reused. |

Supporting types:
```tw fragment
type IterItem<T> = .{ value: T, rest: Iterator<T> }
type UnfoldStep<T, S> = { Done, Yield(T, S) }
```

### `Order`
```tw fragment
type Order = { Lt, Eq, Gt }
```
Comparison result type used by `sort_by` and primitive comparators.

| Function | Signature | Description |
|----------|-----------|-------------|
| `Int.compare` | `fn(a: Int, b: Int) Order` | Compare two integers |
| `Float.compare` | `fn(a: Float, b: Float) Order` | Compare two floats |
| `String.compare` | `fn(a: String, b: String) Order` | Lexicographic byte-order comparison |
| `Byte.compare` | `fn(a: Byte, b: Byte) Order` | Compare two bytes by numeric value |
| `Order.to_string` | `fn(o: Order) String` | Render as `"Lt"`/`"Eq"`/`"Gt"` |

`Order` satisfies the `Stringify` contract, so values interpolate (`"${o}"`) and
work with generic helpers that require `Stringify` (e.g. `assert.equal`).

Comparators can be passed directly as function references:
```tw fragment
nums.sort_by(Int.compare)
names.sort_by(String.compare)
```

## Numeric (`Int`)

| Function | Signature | Description |
|----------|-----------|-------------|
| `Int.min` | `fn(a: Int, b: Int) Int` | The smaller of two integers |
| `Int.max` | `fn(a: Int, b: Int) Int` | The larger of two integers |
| `Int.clamp` | `fn(n: Int, min: Int, max: Int) Int` | Clamp `n` into the inclusive range `[min, max]` (assumes `min <= max`) |
| `Int.inc` | `fn(n: Int) Int` | Add one to an integer |
| `Int.dec` | `fn(n: Int) Int` | Subtract one from an integer |
| `Int.abs` | `fn(n: Int) Int` | Absolute value. Traps for the smallest `Int`, whose does not fit |
| `Int.is_even` | `fn(n: Int) Bool` | True when `n` is even |
| `Int.is_odd` | `fn(n: Int) Bool` | True when `n` is odd |
| `Int.is_zero` | `fn(n: Int) Bool` | True when `n` is zero |
| `Int.is_positive` | `fn(n: Int) Bool` | True when `n > 0` |
| `Int.is_negative` | `fn(n: Int) Bool` | True when `n < 0` |
| `Int.sign` | `fn(n: Int) Int` | `-1`, `0`, or `1` by sign |
| `Int.gcd` | `fn(a: Int, b: Int) Int` | Greatest common divisor (non-negative; `gcd(0,0)=0`). Only 2^63, the divisor of the smallest `Int` and itself or 0, does not fit, and traps |
| `Int.lcm` | `fn(a: Int, b: Int) Int` | Least common multiple (`0` when either is `0`). Traps if it does not fit an `Int` |
| `Int.pow` | `fn(base: Int, exp: Int) Int` | Integer exponentiation; traps on negative `exp`; `pow(0,0)=1` |
| `Int.wrapping_add` | `fn(a: Int, b: Int) Int` | The lowest 64 bits of `a + b`, for hashes, random numbers and checksums |
| `Int.wrapping_sub` | `fn(a: Int, b: Int) Int` | The lowest 64 bits of `a - b` |
| `Int.wrapping_mul` | `fn(a: Int, b: Int) Int` | The lowest 64 bits of `a * b` |
| `Int.checked_add` | `fn(a: Int, b: Int) Int?` | `a + b`, or `.None` if that does not fit an `Int` |
| `Int.checked_sub` | `fn(a: Int, b: Int) Int?` | `a - b`, or `.None` if that does not fit an `Int` |
| `Int.checked_mul` | `fn(a: Int, b: Int) Int?` | `a * b`, or `.None` if that does not fit an `Int` |
| `Int.isqrt` | `fn(n: Int) Int` | Floor of the integer square root; traps when `n < 0` |
| `Int.to_hex` | `fn(n: Int) String` | Render `n` as lowercase hexadecimal, no `0x` prefix, leading `-` for negatives (signed); `"0"` for zero |

```tw fragment
lo.max(0).min(width)   // clamp via chained dot-calls
i.clamp(0, xs.len())   // or directly
i.inc()                // i + 1
i.dec()                // i - 1
n.abs()                // magnitude
nums.filter(Int.is_even)   // predicates as first-class refs
12.gcd(18)             // 6
99.isqrt()             // 9   (floored integer root)
n.to_float().sqrt()    // exact float root (native f64.sqrt)
```

## I/O

| Function | Signature | Description |
|----------|-----------|-------------|
| `print` | `fn<T: Stringify>(value: T) Void` | Print a Stringify value to stdout (no newline) |
| `println` | `fn<T: Stringify>(value: T) Void` | Print a Stringify value to stdout with newline. A byte order mark (U+FEFF) at the very start of the text is left out, here and in the functions beside this one; `@std.io.stdout.write_text` keeps it |
| `eprint` | `fn<T: Stringify>(value: T) Void` | Print a Stringify value to stderr (no newline) |
| `eprintln` | `fn<T: Stringify>(value: T) Void` | Print a Stringify value to stderr with newline |
| `error` | `fn<T: Stringify>(value: T) Never` | Trap with an unrecoverable error message rendered from a Stringify value |

Because these functions are generic over `Stringify`, pass values directly:
`println(value)` instead of `println("${value}")` or `println(value.to_string())`.
`twk lint` flags the redundant forms (`redundant-print-stringify`) and
`twk lint --fix-redundant-print-stringify` rewrites them when the whole argument
is only stringification.

Native programs collect what they print to a file or a pipe, and write it when there is enough of it, when
they wait, and at their end. A terminal shows it at once. To draw a whole screen, build the text first and print it once.

Under `twk run`, an out-of-bounds access, division by zero, or `error(msg)`
traps with a source-mapped trace (headline + snippet + backtrace); see spec §6.

## Type Conversions

Trigonometric and hyperbolic functions, `exp`, logarithms, `pow`, `cbrt` and `hypot` can differ in the last digit between WebAssembly and
native programs, and between systems, because each brings its own library for them. Compare their results with a tolerance. Everything
else gives the same result everywhere: arithmetic, `sqrt`, rounding, and how a `Float` is printed.

| Function | Signature | Description |
|----------|-----------|-------------|
| `Int.to_string` | `fn(n: Int) String` | Convert `Int` to `String` |
| `Float.to_string` | `fn(f: Float) String` | Shortest digits that read back as the same value, as in JavaScript: `1e21`, `NaN`, `Infinity`. Negative zero gives `0` |
| `Float.to_fixed` | `fn(f: Float, digits: Int) String` | Format with exactly `digits` decimal places, rounded to nearest, with halves toward +∞. What is rounded is the number that `to_string` prints, so `1.45.to_fixed(1)` is `1.5`. Negative `digits` clamp to 0; NaN and the infinities give `NaN`, `Infinity` and `-Infinity` |
| `Bool.to_string` | `fn(b: Bool) String` | Convert `Bool` to `String` |
| `Void.to_string` | `fn(_v: Void) String` | `{}`, so the text of `.Ok` for a `Result<Void, E>` is `Ok({})` |
| `String.to_string` | `fn(s: String) String` | Identity (returns input) |
| `Int.from_string` | `fn(s: String) Option<Int>` | Parse decimal digits with an optional `+` or `-`; `None` for anything else, also for spaces and for a number that does not fit in `Int` |
| `Float.from_string` | `fn(s: String) Option<Float>` | Parse a whole string as a decimal number. Spaces around it and `Infinity` are accepted. `.None` if it is empty or not a number, `NaN` included |
| `Int.to_float` | `fn(n: Int) Float` | Convert `Int` to `Float` |
| `Float.to_int` | `fn(f: Float) Int` | Convert to `Int`, dropping the fraction (`2.9` gives `2`, `-2.9` gives `-2`). Traps on NaN and on numbers outside the range of `Int` |
| `Float.bits` | `fn(f: Float) Int` | Return the IEEE 754 bit pattern of the float as an `Int`. A NaN that a calculation gives always has the bits `0x7FF8000000000000` |
| `Float.from_bits` | `fn(n: Int) Float` | Reinterpret an IEEE 754 bit pattern as a `Float` |
| `Float.sqrt` | `fn(f: Float) Float` | Square root, lowered to native `f64.sqrt` |
| `Float.abs` | `fn(f: Float) Float` | Absolute value, lowered to native `f64.abs` |
| `Float.floor` | `fn(f: Float) Float` | Round toward -∞, lowered to native `f64.floor` |
| `Float.ceil` | `fn(f: Float) Float` | Round toward +∞, lowered to native `f64.ceil` |
| `Float.trunc` | `fn(f: Float) Float` | Round toward zero, lowered to native `f64.trunc` |
| `Float.min` | `fn(a: Float, b: Float) Float` | Lesser float, lowered to native `f64.min` |
| `Float.max` | `fn(a: Float, b: Float) Float` | Greater float, lowered to native `f64.max` |
| `Float.round` | `fn(f: Float) Float` | Round to nearest integer with halves toward +∞, matching JS `Math.round` |
| `Float.is_nan` | `fn(x: Float) Bool` | Whether `x` is NaN |
| `Float.is_finite` | `fn(x: Float) Bool` | Whether `x` is finite (neither NaN nor an infinity) |
| `Float.sin` / `cos` / `tan` | `fn(x: Float) Float` | Trigonometric functions, radians (host `Math.*`) |
| `Float.asin` / `acos` / `atan` | `fn(x: Float) Float` | Inverse trigonometric functions, radians (host `Math.*`) |
| `Float.atan2` | `fn(y: Float, x: Float) Float` | Quadrant-aware arc-tangent (host `Math.atan2`) |
| `Float.sinh` / `cosh` / `tanh` | `fn(x: Float) Float` | Hyperbolic functions (host `Math.*`) |
| `Float.asinh` / `acosh` / `atanh` | `fn(x: Float) Float` | Inverse hyperbolic functions (host `Math.*`) |
| `Float.exp` / `expm1` | `fn(x: Float) Float` | `e^x` and `e^x - 1` (host `Math.*`) |
| `Float.log` / `log1p` | `fn(x: Float) Float` | Natural log and `ln(1+x)` (host `Math.*`) |
| `Float.log2` / `log10` | `fn(x: Float) Float` | Base-2 and base-10 logarithms (host `Math.*`) |
| `Float.cbrt` | `fn(x: Float) Float` | Cube root (host `Math.cbrt`) |
| `Float.hypot` | `fn(x: Float, y: Float) Float` | `sqrt(x*x + y*y)` (host `Math.hypot`) |
| `Float.pow` | `fn(base: Float, exp: Float) Float` | Exponentiation (host `Math.pow`) |
| `Float.sign` | `fn(x: Float) Float` | Floating-point sign: -1.0, 0.0, -0.0, 1.0, or NaN (host `Math.sign`) |
| `Float.fround` | `fn(x: Float) Float` | Round to nearest 32-bit float value (host `Math.fround`) |
| `String.from_byte` | `fn(byte: Byte) Option<String>` | Single-char string from byte value (ASCII range) |
| `String.from_code_point` | `fn(code: Int) Option<String>` | String from Unicode code point (full range) |

Conversion functions can be used as first-class function references (e.g. `nums.map(Int.to_string)`). The dot-call form `.to_string()` also works on values directly.

`Float.bits` and `Float.from_bits` are low-level operations mainly useful for binary encoding, hashing, and other bit-exact work.
Processors differ in the sign of a NaN that they calculate, so `Float.bits` never shows it: `0xFFF8000000000000` becomes `0x7FF8000000000000`. A
NaN with other bits, which only `Float.from_bits` can make, keeps them until something is calculated with it.

## Byte

Primitive type representing a single byte (0–255). Returned by string indexing (`s[i]`) and byte iteration (`for b in s`).

| Function | Signature | Description |
|----------|-----------|-------------|
| `Byte.to_int` | `fn(b: Byte) Int` | Convert byte to integer |
| `Byte.from_int` | `fn(n: Int) Option<Byte>` | Convert integer in range 0..255 to `Byte` |
| `Byte.to_string` | `fn(b: Byte) String` | Convert byte to string representation |
| `Byte.compare` | `fn(a: Byte, b: Byte) Order` | Compare two bytes by numeric value |
| `.in_range(min, max)` | `fn(b: Byte, min: Int, max: Int) Bool` | Whether byte is in the inclusive ASCII range `[min, max]` |
| `.is_upper()` | `fn(b: Byte) Bool` | Whether byte is an ASCII uppercase letter |
| `.is_lower()` | `fn(b: Byte) Bool` | Whether byte is an ASCII lowercase letter |
| `.is_digit()` | `fn(b: Byte) Bool` | Whether byte is an ASCII decimal digit |
| `.is_hex_digit()` | `fn(b: Byte) Bool` | Whether byte is an ASCII hexadecimal digit |
| `.is_alpha()` | `fn(b: Byte) Bool` | Whether byte is an ASCII letter |
| `.is_alnum()` | `fn(b: Byte) Bool` | Whether byte is an ASCII letter or decimal digit |
| `.is_newline()` | `fn(b: Byte) Bool` | Whether byte is LF (`0x0A`) |
| `.is_space()` | `fn(b: Byte) Bool` | Whether byte is an ASCII whitespace character recognized by the lexer |

## String

Strings are immutable, UTF-8 encoded, and GC-managed. String interpolation: `"hello ${name}"`.

**Byte-oriented model:** Lengths, indices, and slicing all operate on **byte offsets**, not characters. Indexing (`s[i]`) returns a `Byte`. This is efficient but means multi-byte UTF-8 characters occupy multiple index positions. Use the Unicode helpers below for character-level operations.

### Core (builtin)

| Method | Signature | Description |
|--------|-----------|-------------|
| `.len()` | `fn(s: String) Int` | Length in **bytes** |
| `.is_empty()` | `fn(s: String) Bool` | Whether the string has no bytes |
| `s[i]` | — | Byte at byte offset `i` (returns `Byte`, traps on OOB) |
| `.get(index)` | `fn(s: String, index: Int) Option<Byte>` | Safe byte lookup at byte offset |
| `.slice(start, end)` | `fn(s: String, start: Int, end: Int) String` | Substring by **byte offsets** `[start, end)`. Out-of-range indices are clamped to `[0, len]`. Traps if a clamped index falls mid-codepoint. Also written `s[start..end]` (the `Sliceable` contract) |
| `.concat(b)` | `fn(a: String, b: String) String` | Concatenate two strings |
| `.utf8_bytes()` | `fn(s: String) Vector<Byte>` | Copy string bytes into a vector |
| `String.from_utf8` | `fn(bytes: Vector<Byte>) Option<String>` | Validate UTF-8 and create string |
| `String.from_byte` | `fn(byte: Byte) Option<String>` | Create a one-character string from an ASCII byte; returns `None` for non-ASCII bytes |

### Prelude (auto-imported, no import needed)

| Method | Signature | Description |
|--------|-----------|-------------|
| `.index_of(needle)` | `fn(s: String, needle: String) Option<Int>` | First byte offset of `needle` |
| `.contains(needle)` | `fn(s: String, needle: String) Bool` | Whether `s` contains `needle` |
| `.starts_with(prefix)` | `fn(s: String, prefix: String) Bool` | Prefix check |
| `.ends_with(suffix)` | `fn(s: String, suffix: String) Bool` | Suffix check |
| `.quoted()` | `fn(s: String) String` | As in source code, in quotes and with escapes for `"`, `\`, `${` and control characters |
| `String.from_part(value)` | `fn<T: Stringify>(value: T) String` | The text of a value inside of another one: a string as by `.quoted()`, any other value as by its `to_string`. For a `to_string` that shows parts as the library does |
| `.split(sep)` | `fn(s: String, sep: String) Vector<String>` | Split on separator (empty sep returns `[s]`) |
| `.lines()` | `fn(s: String) Vector<String>` | Split on newlines (handles both `\n` and `\r\n`). A newline at the end gives an empty last line; an empty string has no lines. A `\r` at the very end is left out too |
| `.trim()` | `fn(s: String) String` | Strip leading/trailing ASCII whitespace |
| `.trim_start()` | `fn(s: String) String` | Strip leading ASCII whitespace only |
| `.trim_end()` | `fn(s: String) String` | Strip trailing ASCII whitespace only |
| `.strip_prefix(prefix)` | `fn(s: String, prefix: String) Option<String>` | Remove prefix and return remainder, or `None` |
| `.strip_suffix(suffix)` | `fn(s: String, suffix: String) Option<String>` | Remove suffix and return remainder, or `None` |
| `.count(needle)` | `fn(s: String, needle: String) Int` | Count non-overlapping occurrences of `needle` |
| `.replace(old, new)` | `fn(s: String, old: String, new: String) String` | Replace all non-overlapping occurrences |
| `.repeat(n)` | `fn(s: String, n: Int) String` | Concatenate `n` copies (`n <= 0` yields `""`) |
| `.pad_start(width, fill)` | `fn(s: String, width: Int, fill: String) String` | Left-pad to `width` characters with single-character `fill`; unchanged when already wide enough or `fill` is empty |
| `.pad_end(width, fill)` | `fn(s: String, width: Int, fill: String) String` | Right-pad to `width` characters with single-character `fill`; unchanged when already wide enough or `fill` is empty |
| `.to_ascii_upper()` | `fn(s: String) String` | Uppercase ASCII letters (a–z → A–Z); non-ASCII bytes unchanged |
| `.to_ascii_lower()` | `fn(s: String) String` | Lowercase ASCII letters (A–Z → a–z); non-ASCII bytes unchanged |

### Unicode helpers (prelude)

| Method | Signature | Description |
|--------|-----------|-------------|
| `.chars()` | `fn(s: String) Iterator<String>` | Iterate Unicode scalars (each as a 1–4 byte `String`) |
| `.char_len()` | `fn(s: String) Int` | Number of Unicode scalars |
| `.code_point_at(index)` | `fn(s: String, index: Int) Option<Int>` | Code point at **scalar index** `index` (O(n)) |
| `.graphemes()` | `fn(s: String) Iterator<String>` | Iterate extended grapheme clusters (user-perceived characters). Handles combining marks, ZWJ emoji sequences, and regional indicator flags via a simplified UAX #29 implementation. |

**Iteration:** `for b in s { ... }` iterates **bytes** (`b: Byte`). Use `for ch in s.chars() { ... }` to iterate Unicode scalars, or `for g in s.graphemes() { ... }` for user-perceived characters (grapheme clusters).

Qualified forms (`String.len`, `String.trim`, etc.) also work.

## Vector\<T\>

Persistent vector with structural sharing. Literal syntax: `[1, 2, 3]`.

| Method | Signature | Description |
|--------|-----------|-------------|
| `.len()` | `fn<T>(xs: Vector<T>) Int` | Number of elements |
| `.is_empty()` | `fn<T>(xs: Vector<T>) Bool` | Whether the vector has no elements |
| `.append(value)` | `fn<T>(xs: Vector<T>, value: T) Vector<T>` | Append element, return new vector. O(log n) amortized, effectively constant with the tail buffer |
| `.get(index)` | `fn<T>(xs: Vector<T>, index: Int) Option<T>` | Safe index lookup. O(log n) |
| `.set(index, value)` | `fn<T>(xs: Vector<T>, index: Int, value: T) Option<Vector<T>>` | Safe update at index. O(log n) |
| `.concat(b)` | `fn<T>(a: Vector<T>, b: Vector<T>) Vector<T>` | Concatenate two vectors structurally. O(log n), sharing both operands' trees |
| `.slice(start, end)` | `fn<T>(xs: Vector<T>, start: Int, end: Int) Vector<T>` | Subvector `[start, end)`. O(log n), sharing the source tree except boundary spines. Traps unless `0 <= start <= end <= len`; `String.slice` clamps instead. Also written `xs[start..end]` (the `Sliceable` contract) |
| `.gather(indices)` | `fn<T>(xs: Vector<T>, indices: Vector<Int>) Vector<T>` | Bulk index: `result[k] = xs[indices[k]]`, length `indices.len()`. Traps on OOB index. Permute/select/duplicate in one op |
| `.map(f)` | `fn<A,B>(xs: Vector<A>, f: fn(A) B) Vector<B>` | Transform each element |
| `.filter(pred)` | `fn<A>(xs: Vector<A>, pred: fn(A) Bool) Vector<A>` | Keep elements where `pred` returns true |
| `.fold(init, f)` | `fn<A,B>(xs: Vector<A>, init: B, f: fn(B,A) B) B` | Left fold |
| `.first()` | `fn<A>(xs: Vector<A>) Option<A>` | First element, or `.None` if empty |
| `.last()` | `fn<A>(xs: Vector<A>) Option<A>` | Last element, or `.None` if empty |
| `.drop_first()` | `fn<A>(xs: Vector<A>) Vector<A>` | Vector without its first element, or empty if already empty. O(log n) via structural slice |
| `.drop_last()` | `fn<A>(xs: Vector<A>) Vector<A>` | Vector without its last element, or empty if already empty. O(log n) worst-case, O(1) when shrinking the tail |
| `.pop()` | `fn<T>(xs: Vector<T>) (T, Vector<T>)?` | `.Some((last, rest))`, or `.None` when empty — the last element together with the vector without it |
| `.take(n)` | `fn<A>(xs: Vector<A>, n: Int) Vector<A>` | First `n` elements; clamps negative counts to zero and too-large counts to length |
| `.drop(n)` | `fn<A>(xs: Vector<A>, n: Int) Vector<A>` | Skip first `n` elements; clamps negative counts to zero and too-large counts to length |
| `.take_while(pred)` | `fn<A>(xs: Vector<A>, pred: fn(A) Bool) Vector<A>` | Longest prefix whose elements satisfy `pred` |
| `.drop_while(pred)` | `fn<A>(xs: Vector<A>, pred: fn(A) Bool) Vector<A>` | Suffix after the prefix whose elements satisfy `pred` |
| `.find_map(f)` | `fn<A,B>(xs: Vector<A>, f: fn(A) Option<B>) Option<B>` | First `.Some` produced by `f`, short-circuiting |
| `.count_where(pred)` | `fn<A>(xs: Vector<A>, pred: fn(A) Bool) Int` | Count elements satisfying `pred` |
| `.zip_with(b, f)` | `fn<A,B,C>(a: Vector<A>, b: Vector<B>, f: fn(A,B) C) Vector<C>` | Combine elementwise, stopping at the shorter input |
| `.chunks(size)` | `fn<T>(xs: Vector<T>, size: Int) Vector<View<Vector<T>>>` | Non-overlapping zero-copy windows over the vector; invalid sizes return empty |
| `.windows(size)` | `fn<T>(xs: Vector<T>, size: Int) Vector<View<Vector<T>>>` | Sliding zero-copy windows over the vector; invalid or too-large sizes return empty |
| `.find(pred)` | `fn<A>(xs: Vector<A>, pred: fn(A) Bool) Option<A>` | First element matching predicate |
| `.any(pred)` | `fn<A>(xs: Vector<A>, pred: fn(A) Bool) Bool` | True if any element matches |
| `.all(pred)` | `fn<A>(xs: Vector<A>, pred: fn(A) Bool) Bool` | True if all elements match |
| `.contains(value)` | `fn<A>(xs: Vector<A>, value: A) Bool` | True if `value` is in the vector |
| `.position(pred)` | `fn<A>(xs: Vector<A>, pred: fn(A) Bool) Option<Int>` | Index of first element matching predicate |
| `.flat_map(f)` | `fn<A,B>(xs: Vector<A>, f: fn(A) Vector<B>) Vector<B>` | Map each element to a vector and flatten |
| `.compact()` | `fn<A>(xs: Vector<Option<A>>) Vector<A>` | Drop `.None` entries and unwrap `.Some` values |
| `.dedup()` | `fn<A: Eq>(xs: Vector<A>) Vector<A>` | Remove adjacent duplicate elements |
| `.unique()` | `fn<A: Eq>(xs: Vector<A>) Vector<A>` | Remove duplicates globally, keeping the first occurrence of each (order-preserving, O(n²)) |
| `.intersperse(sep)` | `fn<A>(xs: Vector<A>, sep: A) Vector<A>` | Insert `sep` between elements |
| `.reverse()` | `fn<A>(xs: Vector<A>) Vector<A>` | Reverse order |
| `.sort()` | `fn<T: Ord>(xs: Vector<T>) Vector<T>` | Return a new sorted vector using the `Ord` contract (e.g. `nums.sort()`) |
| `.sort_by(compare)` | `fn<T>(xs: Vector<T>, compare: fn(T,T) Order) Vector<T>` | Return a new sorted vector using comparator (e.g. `xs.sort_by(Int.compare)`) |
| `.join(sep)` | `fn(xs: Vector<String>, sep: String) String` | Join strings with separator |
| `Vector.make` | `fn<T>(len: Int, value: T) Vector<T>` | Create vector of `len` filled with `value` |
| `.to_string()` | `fn<T: Stringify>(xs: Vector<T>) String` | Witnesses `Stringify`: `["a", "b"]`; enables `${xs}` interpolation |
| `.sum()` | `fn(xs: Vector<Int>) Int` | Sum of elements; `0` for an empty vector |
| `.product()` | `fn(xs: Vector<Int>) Int` | Product of elements; `1` for an empty vector |
| `.min()` | `fn<T: Ord>(xs: Vector<T>) Option<T>` | Least element by the `Ord` contract; `.None` when empty |
| `.max()` | `fn<T: Ord>(xs: Vector<T>) Option<T>` | Greatest element by the `Ord` contract; `.None` when empty |
| `.min_by(compare)` | `fn<T>(xs: Vector<T>, compare: fn(T,T) Order) Option<T>` | Least element by comparator; `.None` when empty |
| `.max_by(compare)` | `fn<T>(xs: Vector<T>, compare: fn(T,T) Order) Option<T>` | Greatest element by comparator; `.None` when empty |
| `.min_by_key(f)` | `fn<T,K: Ord>(xs: Vector<T>, f: fn(T) K) Option<T>` | Element with the least projected key; `.None` when empty |
| `.max_by_key(f)` | `fn<T,K: Ord>(xs: Vector<T>, f: fn(T) K) Option<T>` | Element with the greatest projected key; `.None` when empty |

**Indexing syntax:** `v[i]` — unsafe, traps on out-of-bounds (see the
source-mapped trap trace note under [I/O](#io)).

**Index assignment:** `v[i] = x` — sets element at index `i`.

Vectors are iterable: `for x in v { ... }` and `for x, i in v { ... }`.
Qualified forms (`Vector.map`, `Vector.filter`, etc.) also work.

## `@std.queue`

Persistent double-ended queue. Import with `use @std.queue` for constructors and
qualified calls, and `use @std.queue.{Queue}` when naming the type directly.
The queue is immutable: push and pop operations return a new queue while sharing
structure where possible.

`opaque Queue<T>` is designed for efficient operations at both ends. It uses vectors
internally and normally pushes/pops against vector tails; when one side empties,
it rebalances by reversing/splitting the remaining elements. Prefer conservative
amortized-performance assumptions until benchmark data is available. For tiny
collections, raw `Vector<T>` may still be faster due to lower overhead.

The pop operations return a `Pop<T>` payload (the queue's own type):

```tw fragment
pub type Pop<T> = .{ value: T, rest: Queue<T> }
```

| Function / Method | Signature | Description |
|-------------------|-----------|-------------|
| `queue.new()` | `fn<T>() Queue<T>` | Create an empty queue |
| `queue.from_vector(xs)` | `fn<T>(xs: Vector<T>) Queue<T>` | Build a queue preserving vector order |
| `.to_vector()` | `fn<T>(q: Queue<T>) Vector<T>` | Materialize values from front to back |
| `.len()` | `fn<T>(q: Queue<T>) Int` | Number of values |
| `.is_empty()` | `fn<T>(q: Queue<T>) Bool` | Whether the queue has no values |
| `.push_front(value)` | `fn<T>(q: Queue<T>, value: T) Queue<T>` | Return a queue with `value` added at the front |
| `.push_back(value)` | `fn<T>(q: Queue<T>, value: T) Queue<T>` | Return a queue with `value` added at the back |
| `.peek_front()` | `fn<T>(q: Queue<T>) Option<T>` | Front value without removing it |
| `.peek_back()` | `fn<T>(q: Queue<T>) Option<T>` | Back value without removing it |
| `.pop_front()` | `fn<T>(q: Queue<T>) Option<Pop<T>>` | Remove the front value, returning `{ value, rest }` |
| `.pop_back()` | `fn<T>(q: Queue<T>) Option<Pop<T>>` | Remove the back value, returning `{ value, rest }` |

Qualified forms (`queue.push_back(q, x)`) and method-call forms
(`q.push_back(x)`) both work.

## `@std.heap`

Persistent priority queue, implemented as a pairing heap. Import with
`use @std.heap` for constructors and qualified calls, and
`use @std.heap.{Heap}` when naming the type directly. The heap is immutable:
every operation returns a new heap while sharing structure where possible.

Priority is defined by a comparator stored in the `opaque Heap<T>`. The value for which the
comparator returns `.Lt` against all others is dequeued first, so a comparator
of `Int.compare` gives a **min-heap** and a reversed comparator
(`fn(a, b) Order { b.compare(a) }`) gives a **max-heap**. `new_ord` is a
shorthand for the `Ord`-contract min-heap. Because the comparator rides with the
heap, `push` / `pop` / `merge` take no comparator argument; only mix heaps built
with the same ordering.

Performance is amortized: `push` and `merge` are O(1), `pop` is O(log n).
The `examples/performance/compiler/heap_*` benchmarks confirm both a build-and-drain heapsort and a
mixed push/pop workload scale as n·log n with no quadratic blowup. For a
*one-shot* sort, `Vector.sort_by` is ~3–5× faster than build-then-drain; reach
for the heap when priorities arrive incrementally or you only need the top few.

`pop` returns a `Pop<T>` payload (the heap's own type, distinct from
`@std.queue`'s `Pop`):

```tw fragment
pub type Pop<T> = .{ value: T, rest: Heap<T> }
```

| Function / Method | Signature | Description |
|-------------------|-----------|-------------|
| `heap.new(compare)` | `fn<T>(compare: fn(T, T) Order) Heap<T>` | Empty heap ordered by `compare` |
| `heap.new_ord()` | `fn<T: Ord>() Heap<T>` | Empty min-heap using the `Ord` contract |
| `heap.from_vector(xs, compare)` | `fn<T>(xs: Vector<T>, compare: fn(T, T) Order) Heap<T>` | Build a heap from a vector |
| `.to_vector()` | `fn<T>(h: Heap<T>) Vector<T>` | Drain into a vector in priority order |
| `.len()` | `fn<T>(h: Heap<T>) Int` | Number of values |
| `.is_empty()` | `fn<T>(h: Heap<T>) Bool` | Whether the heap has no values |
| `.push(value)` | `fn<T>(h: Heap<T>, value: T) Heap<T>` | Return a heap with `value` inserted |
| `.peek()` | `fn<T>(h: Heap<T>) Option<T>` | Highest-priority value without removing it |
| `.pop()` | `fn<T>(h: Heap<T>) Option<Pop<T>>` | Remove the highest-priority value, returning `{ value, rest }` |
| `.merge(other)` | `fn<T>(a: Heap<T>, other: Heap<T>) Heap<T>` | Combine two heaps (uses the left comparator) |

Qualified forms (`heap.push(h, x)`) and method-call forms (`h.push(x)`) both
work.

## Dict\<K, V\>

Persistent hash map. Keys must be `Int`, `String`, or `Byte`. `keys()`, dict iteration,
and helpers built on top of them preserve insertion order of first insertion; updating an
existing key keeps its position, and remove+reinsert appends it at the end.

| Method | Signature | Description |
|--------|-----------|-------------|
| `Dict.new()` | `fn<K,V>() Dict<K,V>` | Create empty dict |
| `.get(key)` | `fn<K,V>(d: Dict<K,V>, key: K) Option<V>` | Look up value by key |
| `.set(key, value)` | `fn<K,V>(d: Dict<K,V>, key: K, value: V) Dict<K,V>` | Insert/replace key-value pair, return new dict |
| `.len()` | `fn<K,V>(d: Dict<K,V>) Int` | Number of entries |
| `.is_empty()` | `fn<K,V>(d: Dict<K,V>) Bool` | Whether the dict has no entries |
| `.has(key)` | `fn<K,V>(d: Dict<K,V>, key: K) Bool` | Check if key exists |
| `.keys()` | `fn<K,V>(d: Dict<K,V>) Vector<K>` | All keys as a vector |
| `.values()` | `fn<K,V>(d: Dict<K,V>) Vector<V>` | All values as a vector |
| `.remove(key)` | `fn<K,V>(d: Dict<K,V>, key: K) Dict<K,V>` | Remove key, return new dict |
| `.upsert(key, f)` | `fn<K,V>(d: Dict<K,V>, key: K, f: fn(Option<V>) V) Dict<K,V>` | Insert or transform: `f` sees `.Some(v)` if present, `.None` if absent, and returns the new value. General form |
| `.update(key, default, f)` | `fn<K,V>(d: Dict<K,V>, key: K, default: V, f: fn(V) V) Dict<K,V>` | Apply `f` to the existing value, or seed `default` when absent (`f` not applied to the default). Common case for counters/accumulators |
| `.merge(other)` | `fn<K,V>(d: Dict<K,V>, other: Dict<K,V>) Dict<K,V>` | Merge `other` into `d`; `other`'s value wins on shared keys |
| `.to_string()` | `fn<K: Stringify, V: Stringify>(d: Dict<K,V>) String` | Witnesses `Stringify`: `{"a": 1, "b": 2}`, in the order of iteration; enables `${d}` interpolation |

**Lookup syntax:** `d[key]` — returns `Option<V>`.

**Assignment syntax:** `d[key] = value` — sets key-value pair (sugar for `Dict.set`).

Absence is ordinary data for a keyed lookup, so there is no unchecked dict read:
`Dict.get` (and `d[key]`) return `Option<V>`. When a key is known to be present,
force it with `d.get(key).unwrap()`.

Dicts are iterable: `for k, v in d { ... }`.
Qualified forms (`Dict.values`, etc.) also work.

## Set\<K\>

`opaque Set<K>` is a persistent set that uses a `Dict<K, Void>`. Elements must be `Int`, `String`, or
`Byte` (the same key constraint as `Dict`). Insertion order of first insertion is
preserved, so `to_vector` and iteration are deterministic. No import needed.

| Method | Signature | Description |
|--------|-----------|-------------|
| `Set.new()` | `fn<K>() Set<K>` | Create an empty set |
| `.insert(value)` | `fn<K>(s: Set<K>, value: K) Set<K>` | Return a new set with `value` added (no-op if present) |
| `.remove(value)` | `fn<K>(s: Set<K>, value: K) Set<K>` | Return a new set with `value` removed |
| `.contains(value)` | `fn<K>(s: Set<K>, value: K) Bool` | Whether `value` is a member |
| `.len()` | `fn<K>(s: Set<K>) Int` | Number of elements |
| `.is_empty()` | `fn<K>(s: Set<K>) Bool` | Whether the set has no elements |
| `.to_vector()` | `fn<K>(s: Set<K>) Vector<K>` | Elements as a vector, in insertion order |
| `.iter()` | `fn<K>(s: Set<K>) Iterator<K>` | Iterate elements in insertion order |
| `Set.from_vector(xs)` | `fn<K>(xs: Vector<K>) Set<K>` | Build a set from a vector, deduplicating |
| `.union(b)` | `fn<K>(a: Set<K>, b: Set<K>) Set<K>` | Elements in either set (order: `a` then new from `b`) |
| `.intersection(b)` | `fn<K>(a: Set<K>, b: Set<K>) Set<K>` | Elements in both sets (order from `a`) |
| `.difference(b)` | `fn<K>(a: Set<K>, b: Set<K>) Set<K>` | Elements in `a` but not `b` (order from `a`) |
| `.is_subset(b)` | `fn<K>(a: Set<K>, b: Set<K>) Bool` | Whether every element of `a` is in `b` |
| `.to_string()` | `fn<K: Stringify>(s: Set<K>) String` | Witnesses `Stringify`: `{"a", "b"}`, in the order of iteration; enables `${s}` interpolation |

Sets support `==`/`!=` using membership equality, so insertion order does not
affect equality. Sets are directly iterable in insertion order; `.to_vector()`
returns the same order when a materialized vector is needed. Qualified forms
(`Set.union`, etc.) also work.

```tw
seen: Set<Int> = Set.new()
seen = seen.insert(3).insert(7)
seen.contains(7)                   // true
Set.from_vector([1, 1, 2]).len()   // 2
for k in seen { println(k) }       // iterate directly
```

## Operators

### Putting together
`a + b` is `a.concat(b)` for two strings, two vectors, or two values of a type with a function
`concat(a: T, b: T) T` in its file (the contract `Concat`, see [contracts.md](contracts.md#concat)).
Both sides need the same type: write `"n=${n}"` to put a number in a string, and `xs.append(x)` to
add one element.

```tw
greeting := "Hello, " + "Ada"
all := [1, 2] + [3]                // [1, 2, 3]
```

### Arithmetic (`Int` and `Float`)
`+`, `-`, `*`, `/`, `%`, unary `-`

A result that does not fit an `Int` traps (`wrapping_add` and the others wrap around), `/` truncates toward
zero and `%` has the sign of the left operand. `Int` division by zero traps, and so does the smallest `Int` divided by `-1`.
`Float` arithmetic never traps, and `%` is the exact remainder, like C's `fmod`. A `Byte`
operand counts as an `Int`. See `docs/spec.md`, section 14.

### Comparison
`==`, `!=`, `<`, `<=`, `>`, `>=`

### Logical
`and`, `or`, `!` (prefix not)

### Bitwise (`Int`)
`&` (and), `|` (or), `^` (xor), `<<` (shift left), `>>` (shift right)

Operate on the full 64-bit two's-complement representation. `>>` is an
**arithmetic** shift — it sign-extends, so `-8 >> 1` is `-4`. Precedence follows
C: `&` binds tighter than `^`, which binds tighter than `|`, and all three bind
looser than the shifts. Parenthesize when mixing with comparisons.

```tw
fn single_number(nums: Vector<Int>) Int {
  acc := 0
  for n in nums { acc = acc ^ n }   // pairs cancel, unique value remains
  acc
}
```

### String interpolation
`"text ${expr} more"` — calls `.to_string()` on interpolated expressions. A record or an enum without that function is shown by its
parts, as `User { name: "Ada", age: 36 }`. A string inside of another value is in quotes, as in `["a", "b"]` and `Some("hi")` (see [contracts.md](contracts.md#text-made-by-the-compiler)).

---

## Standard Library

Everything above (primitives, built-in types, I/O, type conversions, String/Vector/Dict methods, operators) is available as **prelude** — no import needed.

Its functions are methods: `xs.len()`, not `len(xs)`. Only `print`, `println`, `eprint`, `eprintln`, `error`, `range`, `range_from` and `range_step` are called by their name alone.

Only non-prelude stdlib modules require explicit imports: `use @std.path`, `use @std.fs`, `use @std.io.stdin`, `use @std.io.stdout`, `use @std.io.stderr`, `use @std.proc`, `use @std.time`, `use @std.timestamp`, `use @std.date`, `use @std.time_of_day`, `use @std.net`, `use @std.json`, `use @std.html`, `use @std.http` with the modules below it, `use @std.view`, `use @std.math`, `use @std.regexp`, `use @std.crypto`, `use @std.buffer`, `use @std.cffi`.

### `@std.crypto`

Digest, MAC, and binary encoding helpers. The module is an umbrella over pure
Twinkle implementations. MD5 and SHA-1 are legacy digest algorithms, included
for compatibility with old protocols, checksums, and programming puzzles; do not
use them for passwords, signatures, or collision-resistant security decisions.
Prefer SHA-256 or HMAC-SHA-256 for new digest/MAC use cases.

The `*_bytes` digests (and the `String` entry points) route through a transient
linear-memory `Buffer` scratch internally — faster than the functional path even
counting the copy-in, so any program that hashes pulls in a Wasm memory section.
The `*_buf` variants skip the copy when the bytes already live in a reused `Buffer`.

They all return an `opaque Digest`.

| Function | Signature | Description |
|----------|-----------|-------------|
| `crypto.md5` | `fn(input: String) Digest` | MD5 digest of a UTF-8 string |
| `crypto.md5_bytes` | `fn(input: Vector<Byte>) Digest` | MD5 digest of raw bytes |
| `crypto.md5_buf` | `fn(input: Buffer) Digest` | MD5 digest of the whole `Buffer` (`buf.len()` bytes); pair with `buffer.from_bytes` to amortize the copy when hashing reused data |
| `crypto.sha1` | `fn(input: String) Digest` | SHA-1 digest of a UTF-8 string |
| `crypto.sha1_bytes` | `fn(input: Vector<Byte>) Digest` | SHA-1 digest of raw bytes |
| `crypto.sha1_buf` | `fn(input: Buffer) Digest` | SHA-1 digest of the whole `Buffer` (`buf.len()` bytes) |
| `crypto.sha256` | `fn(input: String) Digest` | SHA-256 digest of a UTF-8 string |
| `crypto.sha256_bytes` | `fn(input: Vector<Byte>) Digest` | SHA-256 digest of raw bytes |
| `crypto.sha256_buf` | `fn(input: Buffer) Digest` | SHA-256 digest of the whole `Buffer` (`buf.len()` bytes) |
| `crypto.hmac_sha256` | `fn(key: String, message: String) Digest` | HMAC-SHA-256 over UTF-8 key/message strings |
| `crypto.hmac_sha256_bytes` | `fn(key: Vector<Byte>, message: Vector<Byte>) Digest` | HMAC-SHA-256 over raw key/message bytes |
| `crypto.hex_encode` | `fn(bytes: Vector<Byte>) String` | Lowercase hexadecimal encoding |
| `crypto.hex_decode` | `fn(text: String) Result<Vector<Byte>, String>` | Decode uppercase/lowercase hexadecimal text |
| `crypto.base64_encode` | `fn(bytes: Vector<Byte>) String` | Standard Base64 with `=` padding |
| `crypto.base64_decode` | `fn(text: String) Result<Vector<Byte>, String>` | Decode standard padded Base64 |
| `.to_bytes()` | `fn(d: Digest) Vector<Byte>` | Raw digest bytes |
| `.hex()` | `fn(d: Digest) String` | Lowercase hexadecimal representation |
| `.base64()` | `fn(d: Digest) String` | Standard Base64 representation |
| `.to_string()` | `fn(d: Digest) String` | Stringify witness; renders `.hex()` |

```tw
use @std.crypto

digest := crypto.sha256("abc")
println(digest.hex()) // ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad
```

### `@std.math`

Constants and the pseudorandom generator. The number-theory helpers (`sign`,
`gcd`, `lcm`, `pow`, `isqrt`) now live on `Int` in the prelude, and the
trigonometric / exponential / logarithmic helpers live on `Float`; call them as
inherent methods (`n.gcd(m)`, `x.sin()`) — see the `Int` and `Float` sections
above. This module keeps only the pieces with no natural receiver: the
constants and `random`. Constants are exported with lowercase Twinkle value
names because value identifiers are snake_case.

| Constant | Type | Description |
|----------|------|-------------|
| `e` | `Float` | Euler's number (`Math.E`) |
| `pi` | `Float` | Pi (`Math.PI`) |

| Function | Signature | Description |
|----------|-----------|-------------|
| `random` | `fn() Float` | Pseudorandom number in `[0, 1)` (host `Math.random`) |

```tw
use @std.math

math.pi                 // 3.141592653589793
math.random()           // e.g. 0.4271…

// The former math.* functions are now inherent methods:
12.gcd(18)              // 6
2.pow(10)               // 1024
99.isqrt()              // 9 (floored integer root)
(math.pi / 2.0).sin()   // 1.0
```

### `@std.regexp`

Pure-Twinkle regular expressions for structured text parsing. Compile once with
`regexp.compile`/`regexp.must` (or `compile_with`/`must_with` for options), then
use the inherent methods on `opaque Regexp`. Matches use Unicode scalar offsets;
captures are 1-based (`group(0)` is the whole match). Matching is linear-time
(Pike VM): there is no backtracking, so patterns never blow up on adversarial
input.

| Type / Function | Signature | Description |
|-----------------|-----------|-------------|
| `RegexError` | `.{ pos: Int, message: String }` | Compile error; `pos` is a scalar offset in the pattern. `"${e}"` gives the text that `must` traps with |
| `CompileOptions` | `.{ ignore_case: Bool, multiline: Bool, dotall: Bool }` | Global flags; also expressible inline (`(?i)`/`(?m)`/`(?s)`) |
| `Match` | `.{ start: Int, end: Int, groups: Vector<String?>, group_names: ... }` | Successful match with pre-materialized capture text |
| `regexp.compile(pattern)` | `fn(pattern: String) Result<Regexp, RegexError>` | Compile a pattern (all flags off) |
| `regexp.compile_with(pattern, options)` | `fn(pattern: String, options: CompileOptions) Result<Regexp, RegexError>` | Compile with global flags |
| `regexp.must(pattern)` | `fn(pattern: String) Regexp` | Compile or trap with `regexp:${pos}: ...` |
| `regexp.must_with(pattern, options)` | `fn(pattern: String, options: CompileOptions) Regexp` | Compile with flags or trap |
| `.test(s)` | `fn(re: Regexp, s: String) Bool` | True if the pattern matches anywhere |
| `.find(s)` | `fn(re: Regexp, s: String) Match?` | Leftmost match, if any |
| `.find_all(s)` | `fn(re: Regexp, s: String) Iterator<Match>` | Non-overlapping matches. After an empty match the search goes on one character later, as in JavaScript |
| `.replace(s, replacement)` | `fn(re: Regexp, s: String, replacement: String) String` | Replace the first match |
| `.replace_all(s, replacement)` | `fn(re: Regexp, s: String, replacement: String) String` | Replace every match |
| `Match.group(index)` | `fn(m: Match, index: Int) String?` | Capture text by index, or `.None` if absent/unmatched |
| `Match.group_named(name)` | `fn(m: Match, name: String) String?` | Capture text by group name, or `.None` |
| `Match.text()` | `fn(m: Match) String` | Whole-match text |

Supported syntax: literals, `.`, character classes and ranges (`[abc]`, `[a-z]`,
`[^...]`), predefined classes (`\d \w \s`, and outside of `[...]` their uppercase
negations), greedy and
lazy quantifiers (`* + ? {m} {m,} {m,n}`, each with a trailing `?` for the lazy
form), capturing, non-capturing, and named groups, alternation, `^`/`$`, and
escapes (`\n \t \r \f \v \\` and escaped metacharacters). Replacement templates
expand `$0`..`$9`, with `$$` for a literal dollar.

A backslash before any other letter stands for that letter, without an error: `\b`
is a `b` and not a word boundary, and `\x41` is `x41`.

**Flags** are ASCII-only and can be set globally (via `CompileOptions`) or inline:

- `ignore_case` / `(?i)` — case-insensitive matching.
- `multiline` / `(?m)` — `^` also matches after `\n`, `$` also before `\n`.
- `dotall` / `(?s)` — `.` also matches `\n`.

Inline flags apply to the rest of the pattern when leading (`(?im)abc`), or to a
scoped group: `(?i:abc)` enables, `(?-i:abc)` disables, `(?i-m:abc)` combines.
Scoped flags override global options within their extent.

**Named groups** use `(?<name>…)` or `(?P<name>…)`; names must be `snake_case`
(lowercase first) and unique. A named group is also a numbered group in source
order, so `group(1)` and `group_named("id")` can refer to the same capture.

**Not supported** (by design, to keep matching linear-time): backreferences
(`\1`, `\k<name>`), lookaround (`(?=…)`, `(?!…)`, `(?<=…)`, `(?<!…)`), and other
backtracking-engine features (atomic groups, possessive quantifiers, conditional
patterns).

Raw string literals (`r"…"`) avoid doubling backslashes in patterns; both
spellings compile identically (`r"\d+"` is the same pattern as `"\\d+"`).

```tw
use @std.regexp

re := regexp.must(r"(?<n>\d+) (?<color>red|green|blue)")
for m in re.find_all("Game 1: 3 blue, 4 red") {
  n := Int.from_string(m.group_named("n").unwrap()).unwrap()
  color := m.group_named("color").unwrap()
  println("${n} ${color}")
}

// Case-insensitive via options, or inline (?i):
regexp.must_with("error", .{ ignore_case: true, multiline: false, dotall: false }).test("ERROR")  // true
regexp.must("(?i)error").test("ERROR")                                                            // true

// Lazy quantifier stops at the first match:
regexp.must("<.*?>").find("<a><b>").unwrap().text()  // "<a>"

regexp.must(r"mul\((\d+),(\d+)\)").replace_all("mul(2,4)", "$1*$2")  // "2*4"
```

### `@std.path`

Path manipulation (string-based, no I/O).

| Function | Signature | Description |
|----------|-----------|-------------|
| `is_absolute` | `fn(path: String) Bool` | Starts with `/` |
| `join` | `fn(base: String, part: String) String` | Join two path segments |
| `join_all` | `fn(parts: Vector<String>) String` | Join multiple segments |
| `dirname` | `fn(path: String) String` | Directory component: what is before the last `/`, so `a/b/` gives `a/b` |
| `basename` | `fn(path: String) String` | Filename component: what is after the last `/`, so `a/b/` gives an empty string |
| `stem` | `fn(path: String) String` | Filename without extension |
| `extension` | `fn(path: String) String` | Extension including dot, or an empty string. `.profile` and `..` have none |
| `normalize` | `fn(path: String) String` | Canonicalize (resolve `.` and `..`) |

### `@std.fs`

File system operations. Functions return `Result` types with `FsError`. Its `path` is the one that the program passed, not made
absolute, and its `kind` says what is wrong: a failure without a case of its own is `.Other` with the words of the system. So the text of
an error is a whole message, such as `config.toml: no such file or directory`:

```tw
use @std.fs

fn load(path: String) String!fs.FsError {
  case fs.read_text(path) {
    .Err(e) => if e.kind == .NotFound {
      .Ok("")
    } else {
      .Err(e)
    },
    text => text,
  }
}
```

An error of `rename` can be about either path, and the system does not say which. So there `path` is the old one and
`new_path` the new one, and the text names both: `old.txt -> new.txt: no such file or directory`. Everywhere else `new_path` is `.None`.

```tw
type FsErrorKind = { NotFound, PermissionDenied, InvalidUtf8, Other(String) }
type FsError = .{ kind: FsErrorKind, path: String, new_path: String? }
type EntryKind = { File, Dir, Other }
type DirEntry = .{ name: String, kind: EntryKind }
type FileInfo = .{ kind: EntryKind, size: Int, modified: Int }
```

| Function | Signature | Description |
|----------|-----------|-------------|
| `read_bytes` | `fn(path: String) Vector<Byte>!FsError` | Read raw file bytes |
| `read_buffer` | `fn(path: String) Buffer!FsError` | Read raw file bytes directly into a linear-memory buffer |
| `read_text` | `fn(path: String) String!FsError` | Read UTF-8 text straight to a `String` (host-validated; skips the `Vector<Byte>` round-trip). Use `read_bytes` for raw bytes |
| `write_text` | `fn(path: String, content: String) !FsError` | Write string to file |
| `write_bytes` | `fn(path: String, bytes: Vector<Byte>) !FsError` | Write bytes to file |
| `write_buffer` | `fn(path: String, buf: Buffer) !FsError` | Write bytes directly from a linear-memory buffer |
| `mkdirp` | `fn(path: String) !FsError` | Create directory (and parents) |
| `list_dir` | `fn(path: String) Vector<DirEntry>!FsError` | List directory entries, in no particular order. The kind is that of a link's target |
| `info` | `fn(path: String) FileInfo!FsError` | Kind, size in bytes, and the last change in seconds since 1970. For a link, those of its target |
| `rename` | `fn(from: String, to: String) !FsError` | Give a file or directory another path on the same file system. A file that is there is replaced in one step |
| `remove` | `fn(path: String) !FsError` | Remove a file or an empty directory. Of a link, only the link goes |
| `remove_all` | `fn(path: String) !FsError` | Remove a file, or a directory with all that is in it. Of a link, only the link goes |
| `make_temp_dir` | `fn() String!FsError` | Make a new, empty directory for temporary files, and give its path |
| `make_temp_file` | `fn() String!FsError` | The same for a new, empty file |
| `touch` | `fn(path: String) !FsError` | Set the time of the last change to now |
| `error_at` | `fn(path: String, kind: FsErrorKind) FsError` | An error about one path, for a function of yours that gives such errors |
| `exists` | `fn(path: String) Bool` | Check if path exists |

**Temporary files** are in the folder that `TMPDIR` names, or in `/tmp` if it is not set or empty. The path is absolute,
nobody else gets the same one, also at the same moment, and only the user can read what is there. A file is
closed, so write to its path. If `TMPDIR` does not exist, that is `.NotFound`, and `.PermissionDenied` if the program may not
write there. The `path` of the error is this folder. Nothing goes away by itself, so remove what you make:

```tw
use @std.fs

fn count_words(text: String) Int!fs.FsError {
  dir := try fs.make_temp_dir()
  defer fs.remove_all(dir)
  try fs.write_text("${dir}/words", text)
  written := try fs.read_text("${dir}/words")
  .Ok(written.split(" ").len())
}
```

Nobody hears of a failure to remove it. A `defer` does not run after a trap or `proc.exit`.

**`remove_all`** never follows a link, neither `path` itself nor one inside. A path that does not exist is `.NotFound`, as for `remove`.
What cannot be removed stays, all else goes, and the error is about the first thing that stayed. That can be something
inside, and then the `path` of the error is longer than the one passed, as in `build/a/b: permission denied`. The path has to end with a name: an empty one, `/`, `.`, `..` and `a/..` are errors,
and nothing happens.

A native program also keeps to this if somebody puts a link into the folder while it goes, and it can remove folders that are deeper than a path
may be long. On JavaScript neither is possible, so do not use it there on a folder in which others can write whom you do not trust.
In a folder of `make_temp_dir` nobody else can.

### `@std.io.stdin`, `@std.io.stdout`, `@std.io.stderr`

The input and the two outputs of a program. A task that reads stdin lets others go on. These functions remain I/O APIs rather than `Task` APIs.

**A slow reader.** If whoever reads the output is slower than the program, the program waits for it, and nothing is lost. That is so for everything here, for `println` and the functions
beside it, and for the message of an error. In a native program only the tasks that print wait. On Wasm all tasks stand still until the output is written, also those that serve
connections. A server on Wasm should not print much to somebody who may not read it.

`@std.io.stdin`:

| Function | Signature | Description |
|----------|-----------|-------------|
| `read_chunk` | `fn(max_bytes: Int) Vector<Byte>` | Read up to `max_bytes` from stdin; returns an empty vector at EOF |
| `read_timeout` | `fn(max_bytes: Int, timeout_ms: Int) Vector<Byte>` | Read up to `max_bytes`, waiting at most `timeout_ms`; returns empty on timeout or EOF |
| `eof` | `fn() Bool` | True after stdin reaches EOF |
| `is_terminal` | `fn() Bool` | True when stdin is attached to a terminal |

`@std.io.stdout`:

| Function | Signature | Description |
|----------|-----------|-------------|
| `write_bytes` | `fn(bytes: Vector<Byte>) Void` | Write raw bytes to stdout |
| `write_text` | `fn(text: String) Void` | Write UTF-8 text to stdout |
| `is_terminal` | `fn() Bool` | True when stdout is attached to a terminal |

`@std.io.stderr`:

| Function | Signature | Description |
|----------|-----------|-------------|
| `write_bytes` | `fn(bytes: Vector<Byte>) Void` | Write raw bytes to stderr |
| `write_text` | `fn(text: String) Void` | Write UTF-8 text to stderr |
| `is_terminal` | `fn() Bool` | True when stderr is attached to a terminal |

### `@std.proc`

Process and environment.

| Function | Signature | Description |
|----------|-----------|-------------|
| `args` | `fn() Vector<String>` | The path of the program, then its arguments: those after `--` in `twk run file.tw -- a b` |
| `env` | `fn(name: String) Option<String>` | Environment variable lookup |
| `cwd` | `fn() String` | Current working directory |
| `exit` | `fn(code: Int) Never` | End the whole program with this exit code, also when a task calls it (see below) |
| `command` | `fn(words: Vector<String>) Command` | A program and its arguments, with the environment and working directory of this process |
| `.run()` | `fn(cmd: Command) Finished!RunError` | Start the program with an empty input, and wait for its end |

```tw
type Command = .{ words: Vector<String>, folder: String, env: Dict<String, String> }
type Finished = .{ exit_code: Int, stdout: String, stderr: String }
type RunError = { NotFound, PermissionDenied, Other(String) }   // "${e}" gives a text for messages
```

`exit` ends all of the program. Everything printed before is written. Other tasks do not get to finish, whoever waits for the task that called it
gets no answer, also not with `try_await`, and no `defer` runs. A task that only wants to end itself returns.
A program that was started with `.run()` goes on without this one.

In a test block, `exit` is a failure of that test, whatever the code is. A test of a suite that calls it ends the whole test program, and
the tests after it do not run. So `twk test` treats `proc.exit(0)` in a
test program as a failure and shows where the call is. When all tests are done, let the program run to its end instead.

Where JavaScript runs the program, `run` returns the exit code and the process goes on. A library from `twk build --lib` has
ended after it as well: the call of the export throws an error with the name `HostExit` and the `code`, and so does each later call.

No shell looks at the words. A name without `/` is looked up in `PATH`. `env` has variables beside those of this process or in place
of them, and `folder` is another working directory. `NotFound` means that there is no such program or no such folder. If a signal ended the
program, the exit code is 128 and its number. Bytes of the output that are not UTF-8 become U+FFFD.

While one task waits, others go on. So several programs run at once if each has a task:

```tw
use @std.proc

running := collect file in ["a.c", "b.c"] {
  Task.spawn(fn() { proc.command(["clang", "-c", file]).run() })
}
for task in running {
  case task.await() {
    .Ok(done) => println("exit code ${done.exit_code}"),
    .Err(_) => println("clang did not start"),
  }
}
```

On Wasm this needs a host that can start programs and has JSPI, as Node does. In a browser, `run` gives an error.

### `@std.time`

A stopwatch, and waiting. `now` is no date: two programs that ask at the same moment get different numbers. For the date there is `@std.timestamp`.

| Function | Signature | Description |
|----------|-----------|-------------|
| `now` | `fn() Float` | Milliseconds since about the start of the program. It never goes back, so the difference of two is how long something took |
| `sleep` | `fn(ms: Int) Void` | Wait for at least `ms` milliseconds, while other tasks go on. Needs a runtime where a program can wait (JSPI), or a native program |

### `@std.timestamp`

`opaque Timestamp` is a moment, to the millisecond. It is the same everywhere on earth. Moments have `==`, `<` and the others, and `sort`.

| Function | Signature | Description |
|----------|-----------|-------------|
| `timestamp.now()` | `fn() Timestamp` | This moment, as the clock of the machine has it |
| `timestamp.parse(text)` | `fn(text: String) Result<Timestamp, String>` | Takes RFC 3339: `2026-12-31T07:52:10Z`, with or without a fraction, and with an offset such as `+02:00` in place of the `Z` |
| `.to_string()` | `fn(t: Timestamp) String` | `2026-12-31T07:52:10.123Z`, always in UTC and with three digits at the end |
| `timestamp.from_unix_ms(ms)` | `fn(ms: Int) Result<Timestamp, String>` | So many milliseconds after the start of 1970 in UTC |
| `.to_unix_ms()` | `fn(t: Timestamp) Int` | The same number, negative before 1970 |
| `timestamp.from_utc(day, time)` | `fn(day: Date, time: TimeOfDay) Timestamp` | When a clock that shows UTC has this day and time |
| `.utc_date()` | `fn(t: Timestamp) Date` | The day that it is in UTC |
| `.utc_time()` | `fn(t: Timestamp) TimeOfDay` | What a clock that shows UTC has |
| `.add_ms(n)` | `fn(t: Timestamp, n: Int) Timestamp` | So many milliseconds later, or earlier if `n` is negative |
| `.ms_until(other)` | `fn(t: Timestamp, other: Timestamp) Int` | Milliseconds from this moment to the other, negative if that is earlier |
| `timestamp.parse_http(text)` | `fn(text: String) Result<Timestamp, String>` | Takes the form of HTTP headers in RFC 9110, `Thu, 31 Dec 2026 07:52:10 GMT`, if the day of the week is right |
| `.to_http()` | `fn(t: Timestamp) String` | Writes that form, without the fraction of the second |

```tw
use @std.timestamp

created := timestamp.parse("2027-01-01T01:30:00+02:00").unwrap()
println(created)                          // 2026-12-31T23:30:00.000Z
println(created.utc_date())               // 2026-12-31
println(created.to_http())                // Thu, 31 Dec 2026 23:30:00 GMT
ends := created.add_ms(30 * 60 * 1000)
println(timestamp.now() < ends)
```

These rules are for `@std.date` and `@std.time_of_day` too:

- **The years go from 1 to 9999**, in the Gregorian calendar, also for the days before it was introduced. What makes a value gives an `Err` for anything outside. Arithmetic
  that leaves these years traps, as division by zero does, and never wraps.
- **There is no time zone.** What goes from a moment to a day or back has UTC in its name.
- **There are no leap seconds.** The second `:60` is an `Err`.
- **`parse` is strict**, and gives an `Err` for any text that it does not take. It never traps. What is below a millisecond is left out.
- `to_string` writes texts that sort as the values do, and that `parse` takes.

### `@std.date`

`opaque Date` is a day of the calendar, without a time and without a zone. Days have `==`, `<` and the others, and `sort`. Today is
`timestamp.now().utc_date()`.

| Function | Signature | Description |
|----------|-----------|-------------|
| `date.new(year, month, day)` | `fn(year: Int, month: Int, day: Int) Result<Date, String>` | `date.new(2026, 1, 31)` is the last day of January |
| `date.parse(text)` | `fn(text: String) Result<Date, String>` | Takes `2026-01-31` |
| `.to_string()` | `fn(d: Date) String` | `2026-01-31` |
| `date.from_unix_days(days)` | `fn(days: Int) Result<Date, String>` | So many days after 1970-01-01, a short form to store days in |
| `.to_unix_days()` | `fn(d: Date) Int` | The same number, negative before 1970 |
| `.year()` / `.month()` / `.day()` | `fn(d: Date) Int` | The parts. Months go from 1 to 12 |
| `.weekday()` | `fn(d: Date) Weekday` | The day of the week, see below |
| `.day_of_year()` | `fn(d: Date) Int` | 1 is the first of January |
| `.iso_week()` | `fn(d: Date) IsoWeek` | The week of ISO 8601, `.{ year: Int, week: Int }`. Its year is not always that of the day |
| `.is_leap_year()` | `fn(d: Date) Bool` | Whether its year has a 29 February |
| `.days_in_month()` | `fn(d: Date) Int` | From 28 to 31 |
| `.first_of_month()` / `.last_of_month()` | `fn(d: Date) Date` | The ends of its month |
| `.add_days(n)` | `fn(d: Date, n: Int) Date` | So many days later, or earlier if `n` is negative |
| `.add_months(n)` | `fn(d: Date, n: Int) Date` | The same day of another month, or the last one if that month has no such day |
| `.add_years(n)` | `fn(d: Date, n: Int) Date` | The same as twelve months for each year |
| `.days_until(other)` | `fn(d: Date, other: Date) Int` | Days from this one to the other, negative if that is earlier |

```tw
use @std.date

start := date.new(2026, 1, 31).unwrap()
println("${start}, a ${start.weekday()}")        // 2026-01-31, a Saturday
for n in 1..4 {
  println(start.add_months(n))                   // 2026-02-28, 2026-03-31, 2026-04-30
}
case date.parse("2026-02-29") {
  .Ok(day) => println(day),
  .Err(reason) => println(reason),               // 2026-02 has 28 days, so there is no day 29
}
week := date.parse("2027-01-03").unwrap().iso_week()
println("week ${week.week} of ${week.year}")     // week 53 of 2026
```

### `@std.date.weekday`

`Weekday` is `{ Monday, Tuesday, Wednesday, Thursday, Friday, Saturday, Sunday }`. A program that only asks for one needs no import: `day.weekday() == .Sunday`.

| Function | Signature | Description |
|----------|-----------|-------------|
| `weekday.from_int(n)` | `fn(n: Int) Weekday?` | 1 is `.Monday`, and 7 is `.Sunday` |
| `.to_int()` | `fn(w: Weekday) Int` | The number of ISO 8601, from 1 to 7 |
| `.to_string()` | `fn(w: Weekday) String` | The English name, such as `Monday` |

### `@std.time_of_day`

`opaque TimeOfDay` is what a clock on the wall shows, from `00:00:00.000` to `23:59:59.999`. It has no day and no zone. Times have `==`, `<` and the others, and `sort`.

| Function | Signature | Description |
|----------|-----------|-------------|
| `time_of_day.new(hour, minute, second, millisecond)` | `fn(hour: Int, minute: Int, second: Int, millisecond: Int) Result<TimeOfDay, String>` | `time_of_day.new(7, 52, 0, 0)` |
| `time_of_day.midnight()` | `fn() TimeOfDay` | The start of a day |
| `time_of_day.parse(text)` | `fn(text: String) Result<TimeOfDay, String>` | Takes `07:52`, `07:52:10` and `07:52:10.123` |
| `.to_string()` | `fn(t: TimeOfDay) String` | `07:52:10.123`, always with three digits at the end |
| `time_of_day.from_ms(ms)` | `fn(ms: Int) Result<TimeOfDay, String>` | So many milliseconds after midnight |
| `.to_ms()` | `fn(t: TimeOfDay) Int` | The same number |
| `.hour()` / `.minute()` / `.second()` / `.millisecond()` | `fn(t: TimeOfDay) Int` | The parts |

```tw
use @std.date
use @std.time_of_day
use @std.timestamp

day := date.new(2026, 12, 31).unwrap()
opens := time_of_day.parse("07:30").unwrap()
println(timestamp.from_utc(day, opens))           // 2026-12-31T07:30:00.000Z
println(opens < timestamp.now().utc_time())
```

### `@std.net`

TCP connections, in programs that Node runs and in native ones. A call that has to wait lets other
tasks go on, so a server has one task for each connection. For HTTP there is [`@std.http`](#stdhttp).

| Function | Signature | Description |
|----------|-----------|-------------|
| `listen` | `fn(host: String, port: Int) Result<Listener, NetError>` | Take connections at an address of this machine: `"127.0.0.1"` for programs on this machine only, `"0.0.0.0"` or `"::"` for all. Port `0` is any free one |
| `.accept()` | `fn(l: Listener) Conn?` | Wait for the next connection. `.None` once the listener is stopped |
| `.stop()` | `fn(l: Listener) Void` | Take no more connections, and wake every task in `accept`. Accepted connections stay open |
| `.port()` | `fn(l: Listener) Int` | The port that it has, also after `stop` |
| `connect` | `fn(host: String, port: Int, timeout_ms: Int) Result<Conn, NetError>` | Connect to a port of a machine, by name or address |
| `.read(max_bytes, timeout_ms)` | `fn(c: Conn, max_bytes: Int, timeout_ms: Int) Result<Vector<Byte>, NetError>` | The next bytes, from 1 to `max_bytes` and at most 64 KB, as soon as there are any. An empty vector means that the other side sends no more. `max_bytes` must be at least 1 |
| `.write(bytes, timeout_ms)` | `fn(c: Conn, bytes: Vector<Byte>, timeout_ms: Int) Result<Void, NetError>` | Send all bytes. Returns when the system has taken them, which does not mean that the other side has them |
| `.close()` | `fn(c: Conn) Void` | Close the connection, and wake every task that waits for it with `.Err(.Closed)` |

`Listener` and `Conn` are opaque. The errors, which have a text for messages:

```tw
pub type NetError = { AddressInUse, PermissionDenied, Refused, Closed, Timeout, Other(String) }
```

- **Time limits** are in milliseconds, and 0 or less takes only what is there already. After a `read` that ends with `.Timeout` the connection is as before. After such a
  `write` nobody knows how much was sent, so it closes the connection.
- **Several tasks at one connection** get their turn in the order in which they called. The bytes of one `write` stay together.
- **Clients that nobody has accepted yet** wait, but not without an end: up to 511 for each listener, or fewer if the system allows only fewer. So a server that accepts nobody for a while
  does not fill its memory. What one more client sees depends on the system: a native program leaves the clients with the system, which lets the next one wait longer, or refuses it. On Wasm it is
  connected, and at once cut off with an error such as `ECONNRESET`. In both cases it can try again later.
- **A connection stays open until `close`**, also if nobody holds the `Conn` any more. The end of the program closes all.
- **Closing before everything was read** that the other side sent can take away what it has not received yet. That is so on every system.
- In browsers and on engines without JSPI, `listen` and `connect` give `.Err(.Other(...))` with the reason.
- The standalone `twk` lets every program that it runs use the network, as it does with files.

### `@std.json`

JSON values, from text and to text, and decoders that turn them into the types of a program.

```tw
use @std.json

type User = .{ name: String, age: Int? }

user: json.Decoder<User> = .{
  decode: fn(value) {
    .Ok(.{
      name: try json.field("name", json.string()).decode(value),
      age: try json.optional_field("age", json.int()).decode(value),
    })
  },
}

text := json.object([("name", .Str("Ada")), ("age", .Int(36))]).to_string()
case json.parse(text).and_then(user.decode) {
  .Ok(u) => println("${u.name}, ${u.age}"),
  .Err(message) => println(message),             // for example: field 'age': expected int
}
```

```tw
pub type Json = { Null, Bool(Bool), Int(Int), Float(Float), Str(String), Array(Vector<Json>), Object(Dict<String, Json>) }
pub type Decoder<A> = .{ decode: fn(Json) Result<A, String> }
```

| Function | Signature | Description |
|----------|-----------|-------------|
| `json.parse(input)` | `fn(input: String) Result<Json, String>` | The value that a text stands for, or what is wrong and at which byte |
| `.get(key)` | `fn(json: Json, key: String) Json?` | What an object has at this key, also if it is `null`. `.None` for a missing key, and for a value that is no object |
| `.to_string()` | `fn(json: Json) String` | JSON in one line, without spaces. Infinite numbers and NaN become `null` |
| `json.object(fields)` | `fn(fields: Vector<(String, Json)>) Json` | An object of its keys and values. Of equal keys, the last one counts |
| `json.string()` | `fn() Decoder<String>` | Takes a string |
| `json.int()` | `fn() Decoder<Int>` | Takes a number that is an `Int`. `1.0` and `1e3` are not |
| `json.float()` | `fn() Decoder<Float>` | Takes any number |
| `json.bool()` | `fn() Decoder<Bool>` | Takes `true` and `false` |
| `json.raw()` | `fn() Decoder<Json>` | Takes any value, as it is |
| `json.field(key, decoder)` | `fn<A>(key: String, decoder: Decoder<A>) Decoder<A>` | Takes an object, and decodes the value of a key that has to be there |
| `json.optional_field(key, decoder)` | `fn<A>(key: String, decoder: Decoder<A>) Decoder<A?>` | The same, with `.None` for `null` or if the key is missing |
| `json.index(index, decoder)` | `fn<A>(index: Int, decoder: Decoder<A>) Decoder<A>` | Takes an array, and decodes the item at this position |
| `.list()` | `fn<A>(decoder: Decoder<A>) Decoder<Vector<A>>` | Takes an array, and decodes each item: `json.int().list()` |
| `.dict()` | `fn<A>(decoder: Decoder<A>) Decoder<Dict<String, A>>` | Takes an object with any keys, and decodes each value |
| `.nullable()` | `fn<A>(decoder: Decoder<A>) Decoder<A?>` | `.None` for `null` |
| `.map(f)` | `fn<A, B>(decoder: Decoder<A>, f: fn(A) B) Decoder<B>` | Change the result |
| `.and_then(f)` | `fn<A, B>(decoder: Decoder<A>, f: fn(A) Decoder<B>) Decoder<B>` | Choose with the result what decodes the same value again |
| `json.one_of(decoders)` | `fn<A>(decoders: Vector<Decoder<A>>) Decoder<A>` | The first decoder that takes the value gives the result |
| `json.succeed(value)` | `fn<A>(value: A) Decoder<A>` | This result for any value |
| `json.fail(message)` | `fn<A>(message: String) Decoder<A>` | An error for any value, for rules of a program: `json.int().and_then(fn(n) { ... })` |

It reads and writes what JavaScript does, with these differences:

- A number that is written without a fraction and an exponent is an `Int`, exactly. One that does not fit is a `Float`, as all others.
- Half of a surrogate pair, such as `"\ud834"`, is an error, since no `String` can hold it.
- Objects keep the order of their keys, also of those that look like numbers.
- Arrays and objects that are nested more than 512 levels deep are an error, because text from outside could use up the stack otherwise.

`user.decode(value)` takes a value apart. It is the field of the decoder, so any function can be made a decoder, and one for a record is a function as `user` above. It stops at the first field that does not fit, and any decoder can be used inside of others:
`json.field("users", user.list())`.

### `@std.html`

HTML as values. An element is a function, and so are a component and a layout. Attributes are methods.

```tw
use @std.html.{Html, a, li, text, ul}

fn links(names: Vector<String>) Html {
  ul(names.map(fn(name) { li([a([text(name)]).href("/users/${name}")]) })).class("list")
}

println(links(["ada", "<bob>"]).render())
```

| Function | Signature | Description |
|----------|-----------|-------------|
| `html.text(s)` | `fn(s: String) Html` | A text, in which nothing is a tag |
| `html.raw(s)` | `fn(s: String) Html` | HTML that is written as it is. This is the only way around escaping |
| `html.fragment(children)` | `fn(children: Vector<Html>) Html` | Several pieces beside each other, without an element around them. `fragment([])` is nothing |
| `html.element(name, children)` | `fn(name: String, children: Vector<Html>) Html` | An element without a function of its own, such as those of SVG. Traps if the name cannot be one |
| `.attr(name, value)` | `fn(node: Html, name: String, value: String) Html` | Set an attribute. One that is there already gets the new value |
| `.flag(name)` | `fn(node: Html, name: String) Html` | Set an attribute without a value, such as `checked` |
| `.id(value)` / `.class(value)` / `.lang(value)` / `.href(value)` / `.rel(value)` / `.src(value)` / `.alt(value)` / `.name(value)` / `.value(value)` / `.placeholder(value)` / `.action(value)` / `.method(value)` / `.content(value)` | `fn(node: Html, value: String) Html` | The same as `.attr` with this name |
| `.render()` | `fn(node: Html) String` | What a browser gets, for a part of a page |
| `.render_document()` | `fn(page: Html) String` | The same after `<!DOCTYPE html>`, for a whole page |

`opaque Html` has a function for every element of HTML that is in use, under its name: `div`, `h1`, `table`, and so on. They take their children as
`Vector<Html>`. Those that cannot have any take nothing: `area`, `base`, `br`, `col`, `embed`, `hr`, `img`, `input`, `link`, `meta`, `source`, `track` and `wbr`.

- Attributes that share their name with an element or a word of the language have no method: `.attr("title", "...")`, `.attr("type", "email")`, `.attr("for", "name")`.
- Only elements have attributes. On a text or a fragment, `.attr` traps, and it does if the name cannot be one.
- A link is escaped and not checked. One from outside can begin with `javascript:`.
- What is in `script` and `style` is no text of HTML for a browser. Give it as `raw`, and never with input in it.

### `@std.http`

Requests and responses of HTTP, and a server. An app is a function from a request to a response, so a test calls it like this:

```tw
use @std.http
use @std.http.{Handler}
use @std.http.request
use @std.http.router

fn hello(name: String) Handler {
  fn(_) { http.text("hello ${name}") }
}

app := router
  .new()
  .get("/", fn(_) { hello("you") })
  .get("/hello/:name", fn(params) { hello(params.get("name").unwrap()) })
  .handler()

res := app(request.new(.Get, "/hello/Ada%20L"))
println("${res.status}: ${res.body_text().unwrap()}")   // 200 OK: hello Ada L
println(app(request.new(.Post, "/")).status)             // 405 Method Not Allowed
```

```tw fragment
pub type Method = { Get, Head, Post, Put, Patch, Delete, Options, Other(String) }
pub opaque type Headers
pub type Request = .{ method: Method, path: String, query: String, headers: Headers, body: Vector<Byte> }
pub type Body = { Empty, Bytes(Vector<Byte>), Stream(fn(Channel<Vector<Byte>>) Void) }
pub type Response = .{ status: Status, headers: Headers, body: Body }
pub type Handler = fn(Request) Response
```

| Function | Signature | Description |
|----------|-----------|-------------|
| `http.text(body)` | `fn(body: String) Response` | 200 with a plain text |
| `http.html(page)` | `fn(page: String) Response` | 200 with a page: `http.html(page.render_document())` |
| `http.json(value)` | `fn(value: Json) Response` | 200 with a value as JSON |
| `http.redirect(location)` | `fn(location: String) Response` | 303, after which the client asks for that address with `GET` |
| `http.from_status(status)` | `fn(status: Status) Response` | A response with a status and no body, such as 204 |
| `http.stream(content_type, produce)` | `fn(content_type: String, produce: fn(Channel<Vector<Byte>>) Void) Response` | 200 with a body that `produce` sends in pieces. It is done when it returns |

**Serving.** `serve` is for a program that does nothing else, and `start` for all others and for tests. If the program cannot listen, this ends
it with a message such as `the address is in use`, the place, and the exit code 1:

```tw fragment
try http.serve(app, http.on_port(8080))
```

```tw fragment
pub type Options = .{ host: String, port: Int, max_body: Int, max_connections: Int }
pub type ServeError = { AddressInUse, PermissionDenied, Other(String) }
pub opaque type Server
pub type Shutdown = { AllDone, StillRunning(Int) }
```

| Function | Signature | Description |
|----------|-----------|-------------|
| `http.on_port(port)` | `fn(port: Int) Options` | For programs on this machine only (127.0.0.1), a body of 1 MiB at most, and 1000 connections at the same time. 0 is any free port |
| `http.serve(app, options)` | `fn(app: Handler, options: Options) Result<Void, ServeError>` | Serve clients until the program ends. It only returns if it cannot listen |
| `http.start(app, options)` | `fn(app: Handler, options: Options) Result<Server, ServeError>` | Serve clients beside the rest of the program |
| `.port()` | `fn(s: Server) Int` | The port that the server has |
| `.stop()` | `fn(s: Server) Void` | Take no more clients. Silent connections and streams end at once, and a request that is worked on still gets its answer |
| `.wait()` | `fn(s: Server) Shutdown` | Wait for the end after `stop`, at most about 10 seconds. `.StillRunning(n)` if so many handlers and streams run even then, because nothing can end them from outside |
| `.to_string()` | `fn(e: ServeError) String` | A text for messages |

- Every request gets a task of its own. If a handler traps, the client gets a plain 500, and the message goes to stderr.
- The server decides about `Content-Length`, `Transfer-Encoding` and `Connection`, and leaves out what a handler says about them, except for `Connection: close`. A header that has a line break in it
  is a 500 as well, because it could forge another one.
- Every answer has the header `Date`, unless the handler set one.
- `HEAD`, 204 and 304 get no body, and a stream is not even started for them.
- A stream goes out piece by piece. When the client leaves, `send` gives `.Err(.Closed)`, but only at the next piece or the one after it. One that waits for something else should therefore send
  something now and then.
- The server speaks plain HTTP/1.1. For `https` and HTTP/2, put a proxy in front of it. What the proxy says, such as `X-Forwarded-For`, is a header like any other. Without a
  proxy that replaces what clients send, it proves nothing.

These are the limits. A program can only change those of `Options`, with `options.max_body = n`; `on_port` sets the values here.

| What | Default | Beyond it |
|------|---------|-----------|
| Body of a request (`max_body`) | 1 MiB | 413 |
| Connections at the same time (`max_connections`) | 1000 | New clients wait |
| Request line and headers | 16 KiB | 431 |
| Silence between two requests | 30 seconds | The connection is closed |
| Time for a request to arrive | 20 seconds, and one more for each 1000 bytes that have come | 408 |
| Time for a client to take an answer | 30 seconds for each 64 KiB | The connection is closed |
| Handlers and streams after `stop` | 10 seconds | Their connections are closed, and `wait` returns |

[examples/web](../examples/web) is a whole app with a page, a form, JSON, events and calls to another service.

The types and their methods are in modules of their own. `@std.http` passes the types on, and methods work wherever a value is, so most programs do not
import these.

### `@std.http.client`

Calls to other servers, with `http` and `https`. It is for programs that run as Wasm for now: a native program that sends with it does not compile, because it has no TLS yet.

```tw
use @std.http.client
use @std.json

fn add_user(token: String) String!String {
  res := try client
    .post("https://api.example.com/users")
    .with_header("Authorization", "Bearer ${token}")
    .with_json(json.object([("name", .Str("Ada"))]))
    .with_timeout(2000)
    .send()
    .map_err(client.to_string)
  if !res.status.is_success() {
    return .Err("the service says ${res.status}")
  }
  json.field("id", json.string()).decode(try res.body_json())
}
```

```tw fragment
pub type Call = .{ method: Method, url: String, headers: Headers, body: Vector<Byte>, timeout_ms: Int, max_body: Int }
pub type ClientError = { BadCall(String), Timeout, TooLarge, Other(String) }
pub type Send = fn(Call) Response!ClientError
pub type Reply = .{ status: Status, headers: Headers, read: fn() Vector<Byte>!ClientError, close: fn() Void }
```

| Function | Signature | Description |
|----------|-----------|-------------|
| `client.get(url)` / `client.post(url)` / `client.put(url)` / `client.patch(url)` / `client.delete(url)` | `fn(url: String) Call` | A call with this method, 30 seconds of time, and at most 10 MiB for the answer |
| `client.call(method, url)` | `fn(method: Method, url: String) Call` | The same for any method |
| `.with_param(name, value)` | `fn(c: Call, name: String, value: String) Call` | Add to the query. Both are encoded here |
| `.with_header(name, value)` | `fn(c: Call, name: String, value: String) Call` | Set a header. It replaces all of that name |
| `.add_header(name, value)` | `fn(c: Call, name: String, value: String) Call` | Add a header, and keep others of that name |
| `.with_body(body)` | `fn(c: Call, body: Vector<Byte>) Call` | Set the body |
| `.with_json(value)` | `fn(c: Call, value: Json) Call` | The body and the type for JSON |
| `.with_form(pairs)` | `fn(c: Call, pairs: Vector<(String, String)>) Call` | The body and the type of a form |
| `.with_timeout(ms)` | `fn(c: Call, ms: Int) Call` | How long the call can take |
| `.with_max_body(bytes)` | `fn(c: Call, bytes: Int) Call` | How long the answer can be |
| `.send()` | `fn(c: Call) Response!ClientError` | Send the call and wait for all of the answer. Its body is `Empty` or `Bytes` |
| `.open()` | `fn(c: Call) Reply!ClientError` | Send the call and wait only for the head of the answer |
| `.to_string()` | `fn(e: ClientError) String` | A text for messages |

- A 404 or a 500 is `.Ok`. `.Err` means that there is no complete answer. One that breaks off is never a short one.
- `BadCall` is a mistake in the call, so nothing was sent: an address without `http://` or `https://` or with a name and a password in it, a line break in a header, a body
  with `GET` or `HEAD`, or the method `CONNECT` or `TRACE`.
- With `send`, the time limit is for everything until the last byte. With `open` it is for the head, and then for each `read`, and `max_body` has no meaning. When it is over, the
  call ends.
- `reply.read()` gives the next piece, and no bytes at the end. The next one only comes when the program asks for it. A program that stops before the end calls `reply.close()`.
- At most 20 redirects are followed. `Authorization`, `Proxy-Authorization` and `Cookie` do not go on to another server, and all other headers do.
- There are no retries and no cookies. Only the task that calls waits.
- A function that calls out takes a `Send`. The program gives it `client.send`, and a test a function: `fn(_) { .Ok(http.text("sunny")) }`.
- On Wasm it needs Node.js 26, or a browser with WebAssembly JSPI. In a browser, the rules for pages (CORS) hold as well.

### `@std.http.request`

| Function | Signature | Description |
|----------|-----------|-------------|
| `request.new(method, target)` | `fn(method: Method, target: String) Request` | A request without headers and body, for tests: `request.new(.Get, "/users?page=2")` |
| `.with_header(name, value)` / `.add_header(name, value)` | `fn(req: Request, name: String, value: String) Request` | Replace every header of that name, or add one beside them |
| `.with_body(body)` | `fn(req: Request, body: Vector<Byte>) Request` | Replace the body |
| `.with_json(value)` | `fn(req: Request, value: Json) Request` | The body and the `Content-Type` of a client that sends JSON |
| `.with_form(pairs)` | `fn(req: Request, pairs: Vector<(String, String)>) Request` | The same for a page that sends a form: `.with_form([("name", "Ada")])` |
| `.segments()` | `fn(req: Request) Vector<String>?` | The path, split at `/` and then decoded. `/` is `[]`, and `/a/` is `["a", ""]`. `.None` if it cannot be decoded. A segment can be `..` or contain a `/` |
| `.param(name)` | `fn(req: Request, name: String) String?` | The first value of this name in the query, decoded |
| `.params()` | `fn(req: Request) Params?` | The whole query, decoded. `.None` if a part of it cannot be decoded |
| `.body_text()` | `fn(req: Request) String?` | The body as text, `.None` if it is not UTF-8 |
| `.form()` | `fn(req: Request) Params?` | The body as a form of a page. `.None` if it cannot be decoded |
| `.body_json()` | `fn(req: Request) Result<Json, String>` | The body as JSON |

`form` and `body_json` do not look at the header `Content-Type`.

### `@std.http.response`

| Function | Signature | Description |
|----------|-----------|-------------|
| `.with_status(status)` | `fn(res: Response, status: Status) Response` | Replace the status |
| `.with_header(name, value)` | `fn(res: Response, name: String, value: String) Response` | Set a header, which replaces all of that name |
| `.add_header(name, value)` | `fn(res: Response, name: String, value: String) Response` | Add a header, and keep others of that name |
| `.body_text()` | `fn(res: Response) String?` | The body as text. `.None` for a stream, or if it is not UTF-8 |
| `.body_json()` | `fn(res: Response) Result<Json, String>` | The body as JSON. `.Err` for a stream |

### `@std.http.status`

`Status` has a variant for every registered code, and `Other(Int)` for the rest: `.Ok`, `.NotFound`, `.ContentTooLarge`, `.InternalServerError`. Two are equal if their
numbers are, so `Status.Other(404) == .NotFound`.

| Function | Signature | Description |
|----------|-----------|-------------|
| `status.from_int(n)` | `fn(n: Int) Status` | 404 is `.NotFound`, 799 is `.Other(799)`. A number that has a name is never in `Other` |
| `.to_int()` | `fn(s: Status) Int` | `.NotFound` is 404 |
| `.to_string()` | `fn(s: Status) String` | "404 Not Found", and only the number for a code without a name |
| `.is_success()` | `fn(s: Status) Bool` | 200 to 299 |
| `.is_redirect()` | `fn(s: Status) Bool` | 300 to 399 |
| `.is_client_error()` | `fn(s: Status) Bool` | 400 to 499 |
| `.is_server_error()` | `fn(s: Status) Bool` | 500 to 599 |

### `@std.http.shutdown`

| Function | Signature | Description |
|----------|-----------|-------------|
| `.to_string()` | `fn(s: Shutdown) String` | "all handlers and streams are done", or "2 handlers or streams still run" |

### `@std.http.method`

| Function | Signature | Description |
|----------|-----------|-------------|
| `method.from_string(name)` | `fn(name: String) Method` | "GET" is `.Get`. Upper and lower case differ, so "get" is `.Other("get")` |
| `.to_string()` | `fn(m: Method) String` | `.Get` is "GET". Two methods are equal if these are |

### `@std.http.headers`

`opaque Headers` is a list of names with values. Names are compared without regard to case, and may occur several times. The order stays.

| Function | Signature | Description |
|----------|-----------|-------------|
| `headers.from(pairs)` | `fn(pairs: Vector<(String, String)>) Headers` | `headers.from([("Accept", "text/html")])` |
| `.get(name)` | `fn(h: Headers, name: String) String?` | The first value of this name |
| `.all(name)` | `fn(h: Headers, name: String) Vector<String>` | All of its values |
| `.set(name, value)` | `fn(h: Headers, name: String, value: String) Headers` | Give the name this one value |
| `.add(name, value)` | `fn(h: Headers, name: String, value: String) Headers` | Add one, and keep others of that name |
| `.remove(name)` | `fn(h: Headers, name: String) Headers` | Without those of this name |
| `.to_vector()` | `fn(h: Headers) Vector<(String, String)>` | Names and values as they were given |
| `.to_string()` | `fn(h: Headers) String` | For logs: `Accept: text/html, Cookie: a` |

### `@std.http.router`

| Function | Signature | Description |
|----------|-----------|-------------|
| `router.new()` | `fn() Router` | Without any route |
| `.get(path, make)` / `.post(path, make)` / `.put(path, make)` / `.patch(path, make)` / `.delete(path, make)` | `fn(r: Router, path: String, make: fn(Params) Handler) Router` | Add a route for this method. One for `GET` answers `HEAD` too |
| `.route(method, path, make)` | `fn(r: Router, method: Method, path: String, make: fn(Params) Handler) Router` | The same for any method |
| `.handler()` | `fn(r: Router) Handler` | The app. The first route that fits path and method answers. Otherwise the answer is 404, or 405 with `Allow` if the path has routes for other methods, or 400 if it cannot be decoded |

- `/users/:id` fits `/users/7`, and neither `/users/` nor `/users/7/`. The parameter is decoded.
- A route has a function from the parameters to a handler, so any middleware fits around the handler.
- A path that cannot be right traps when the app is built: one without `/` at the start, or with a name that is missing or there twice.

### `@std.http.params`

`opaque Params` has names with their values, decoded: the open parts of a route, a query, or a form.

| Function | Signature | Description |
|----------|-----------|-------------|
| `.get(name)` | `fn(p: Params, name: String) String?` | The first value of this name |
| `.all(name)` | `fn(p: Params, name: String) Vector<String>` | All of its values, for instance of checkboxes with one name |
| `.to_vector()` | `fn(p: Params) Vector<(String, String)>` | Names and values in their order |
| `.to_string()` | `fn(p: Params) String` | For logs: `id=7, tag=a` |
| `params.from(pairs)` | `fn(pairs: Vector<(String, String)>) Params` | For tests: `params.from([("id", "7")])` |

### `@std.http.parser`

From the bytes of a connection to requests, without a connection. This is for servers. Other programs do not need it.

```tw fragment
pub type Limits = .{ head: Int, body: Int }
pub type Incoming = .{ request: Request, stays_open: Bool, takes_chunks: Bool }
pub type Step = { NeedsMore(Parser), SendContinue(Parser), Complete(Incoming, Parser), Refused(Status) }
```

| Function | Signature | Description |
|----------|-----------|-------------|
| `parser.new(limits)` | `fn(limits: Limits) Parser` | The start of a connection. The limits are the most bytes of a head and of a body |
| `.feed(bytes)` | `fn(p: Parser, bytes: Vector<Byte>) Parser` | Add what was read |
| `.next()` | `fn(p: Parser) Step` | The next request, or what is missing for it. No bytes make it trap |
| `.is_idle()` | `fn(p: Parser) Bool` | Whether nothing of a request is there |

- `NeedsMore`: feed more, and ask again. `SendContinue`: the client waits for "100 Continue" before it sends the body. `Refused`: answer with this status, and close.
- `opaque Parser` is a value, and looks at each byte once, however they are cut.
- It takes HTTP/1.1 and 1.0, and refuses what could be read in more than one way: two lengths, a length and chunks, a space before a colon, line ends without `\r`, and any
  `Transfer-Encoding` but `chunked`. Headers have to be UTF-8.
- A head that is too large gets a 431, a body a 413 before it is read, and an unknown version a 505.

### `@std.view`

A read-only, zero-copy window `opaque View<C>` over any `IndexRead` backing (a `Vector`,
a `String`, or another `View`). Element reads delegate through the contract, so
`at` is a direct backing read plus an integer add; the window ops are O(1) and
share the one backing. A `View` itself satisfies `IndexRead<E>`. Requires
`use @std.view` (and `use @std.view.{View}` to name the type). The element type
`E` follows from the backing via the functional dependency. See
[plans/view.md](plans/archive/view.md).

**API shape:** a `View` method returns a `View` (cheaper sub-window), a scalar /
`Option` (a reduction), or an `Iterator` — it never silently materializes a
`Vector` of transformed elements. To transform or collect, opt in explicitly:
`v.iter().map(f).filter(g).to_vector()` (lazy, via `Iterator`) or `v.to_vector()`
(eager). Iterate with `for x in v`, as over the buffer views
(`@std.buffer`), and read an element with `v[i]`. The only `Vector`-returning members are the explicit
materializer `to_vector` and the structural windowers `chunks` / `windows`
(which yield sub-`View`s, not copied elements).

| Function | Signature | Description |
|----------|-----------|-------------|
| `view.from(c)` | `fn<C: IndexRead<E>, E>(c: C) View<C>` | Wrap a whole backing in a window (O(1)) |
| `.len()` | `fn<C>(v: View<C>) Int` | Number of elements in the window |
| `.is_empty()` | `fn<C>(v: View<C>) Bool` | True when the window has no elements |
| `.at(index)` | `fn<C: IndexRead<E>, E>(v: View<C>, index: Int) E` | Element at window-relative index (traps OOB); backs `IndexRead` |
| `.first()` | `fn<C: IndexRead<E>, E>(v: View<C>) Option<E>` | First element, or `.None` if empty |
| `.last()` | `fn<C: IndexRead<E>, E>(v: View<C>) Option<E>` | Last element, or `.None` if empty |
| `.drop_first()` | `fn<C>(v: View<C>) View<C>` | Drop the first element (O(1), shares backing; total) |
| `.drop_last()` | `fn<C>(v: View<C>) View<C>` | Drop the last element (O(1), shares backing; total) |
| `.slice(start, end)` | `fn<C>(v: View<C>, start: Int, end: Int) View<C>` | Relative sub-window `[start, end)`, the same as `v[start..end]` (O(1), shares backing). Endpoints clamp into `[0, len()]`, so out-of-range or reversed ones give a smaller or an empty window |
| `.to_vector()` | `fn<C: IndexRead<E>, E>(v: View<C>) Vector<E>` | Materialize the window into an owned `Vector` |
| `.iter()` | `fn<C: IndexRead<E>, E>(v: View<C>) Iterator<E>` | Zero-copy iterator over the window, for lazy `iter()`-driven transformation chains |
| `.fold(init, f)` | `fn<C: IndexRead<E>, E, B>(v: View<C>, init: B, f: fn(B, E) B) B` | Left-fold over the window |
| `.take(n)` | `fn<C>(v: View<C>, n: Int) View<C>` | First `n` elements (O(1), shares backing; clamps like `sub`) |
| `.drop(n)` | `fn<C>(v: View<C>, n: Int) View<C>` | Skip first `n` elements (O(1), shares backing; clamps like `sub`) |
| `.take_while(pred)` | `fn<C: IndexRead<E>, E>(v: View<C>, pred: fn(E) Bool) View<C>` | Prefix whose elements satisfy `pred` (O(1) result, shares backing) |
| `.drop_while(pred)` | `fn<C: IndexRead<E>, E>(v: View<C>, pred: fn(E) Bool) View<C>` | Suffix after the prefix whose elements satisfy `pred` (O(1) result, shares backing) |
| `.find_map(f)` | `fn<C: IndexRead<E>, E, U>(v: View<C>, f: fn(E) Option<U>) Option<U>` | First `.Some` produced by `f`, short-circuiting |
| `.count_where(pred)` | `fn<C: IndexRead<E>, E>(v: View<C>, pred: fn(E) Bool) Int` | Count elements satisfying `pred` |
| `.chunks(size)` | `fn<C>(v: View<C>, size: Int) Vector<View<C>>` | Non-overlapping contiguous windows; invalid sizes return empty |
| `.windows(size)` | `fn<C>(v: View<C>, size: Int) Vector<View<C>>` | Sliding contiguous windows; invalid or too-large sizes return empty |
| `.find(pred)` | `fn<C: IndexRead<E>, E>(v: View<C>, pred: fn(E) Bool) Option<E>` | First element matching predicate |
| `.any(pred)` | `fn<C: IndexRead<E>, E>(v: View<C>, pred: fn(E) Bool) Bool` | True if any element matches |
| `.all(pred)` | `fn<C: IndexRead<E>, E>(v: View<C>, pred: fn(E) Bool) Bool` | True if all elements match |
| `.position(pred)` | `fn<C: IndexRead<E>, E>(v: View<C>, pred: fn(E) Bool) Option<Int>` | Index of first matching element |

### Tuples

First-class positional grouping for lightweight multi-return, built into the
language — no import. `(a, b)` … `(a, b, c, d)` construct a tuple; `(A, B)` …
`(A, B, C, D)` are the corresponding types; elements are accessed positionally
as `._0` … `._3` (0-indexed, matching vectors and strings).

Tuples are the sanctioned exception to Twinkle's nominal "name your data" rule.
Reach for them for genuinely positional, short-lived groupings and multi-return
— **not** for values whose fields have meaningful names. Coordinates
(`x, y, z`), colors (`r, g, b, a`), and parser state want a record. The arity
cap is 2–4; past four you are almost certainly describing a record.

They are backed by compiler-known records `Tuple2`/`Tuple3`/`Tuple4` (you never
write those names). Being records, they get conditional structural `==`/`!=` for
free when their elements satisfy `Eq`, plus `compare` (`Ord`, lexicographic by
position) and `to_string` (`Stringify`, rendering `(a, b)`) when their elements
satisfy those contracts — so `${t}` interpolation and `assert.equal` just work.

| Syntax | Meaning |
|--------|---------|
| `(a, b)` | Construct a 2-tuple |
| `(a, b, c)` / `(a, b, c, d)` | 3- and 4-tuples |
| `(A, B)` … `(A, B, C, D)` | Tuple types |
| `t._0` … `t._3` | Positional element access |
| `(A, B)?` | `Option<(A, B)>` — the `?` wraps the whole tuple |
| `(A, B)!E` | `Result<(A, B), E>` |

```tw
divmod := fn(a: Int, b: Int) (Int, Int) { (a / b, a % b) }
qr := divmod(17, 5)
q := qr._0   // 3
r := qr._1   // 2

// Value-and-rest multi-return (see Vector.pop):
case [1, 2, 3].pop() {
  .Some(p) => println("${p._0} ${p._1}"),   // 3 [1, 2]
  .None => {},
}
```

Grouping is unaffected: `(a)` is still just a parenthesized expression, and `()`
is not a value (use `{}` / `Void`). `(q, r) := divmod(17, 5)` takes a tuple apart, and
so can `case`, loops and the parameters of closures: see [spec.md](spec.md), "Tuples".

### `@std.buffer`

Sandboxed, low-level, manually-managed linear-memory buffers — Twinkle's second
mutate-in-place reference type alongside `Cell`. `Buffer` is an opt-in escape
hatch for workloads where GC-managed `Vector<Byte>` is too slow (e.g. byte codecs,
dense numeric arrays). Correctness — calling `free`, not using after free — is the
**programmer's responsibility, like C**. Only calling `free` more than once is safe. Two tasks that use the same
buffer at the same time have to agree on who writes where. Nothing protects its
content. Making and freeing buffers is safe. The only safety floor Wasm provides for
free is that all access stays within linear memory, so the worst case is corrupting
another buffer's bytes or trapping, never an escape from the sandbox. See
[docs/design/buffer.md](design/buffer.md) for the design rationale.

Like `@std.view`, two import lines give the full surface:

```tw
use @std.buffer                                    // buffer.new(n), buf.view_i64(..)
use @std.buffer.{Buffer, U8View, I64View, F64View} // type names for annotations
```

The constructors are module-qualified (`buffer.new`, not `Buffer.new`).

**Types:** `opaque Buffer` is a small GC record that knows where its region of linear
memory starts and how many bytes it has. Its views are `opaque U8View`,
`opaque I64View` and `opaque F64View`.

**Lifetime:**

| Function | Signature | Description |
|----------|-----------|-------------|
| `buffer.new(size)` | `fn(size: Int) Buffer` | Allocate an uninitialized region. Traps on a negative or oversized request (linear-memory pointers are 32-bit) |
| `buffer.from_bytes(bytes)` | `fn(bytes: Vector<Byte>) Buffer` | Allocate and copy a byte vector into linear memory |
| `buf.free()` | `fn(b: Buffer) Void` | Release the region. Only the first call does it, for all copies and every `truncate` of the buffer together, also if two tasks call it at the same time. Later calls do nothing |
| `buf.len()` | `fn(b: Buffer) Int` | Byte length of the region |
| `buf.address()` | `fn(b: Buffer) Int` | Where the region starts in linear memory, to give it to a host function |
| `buf.truncate(n)` | `fn(b: Buffer, n: Int) Buffer` | The first `n` bytes of the same region, without a copy. Both share the memory, and freeing either of them frees all of it. Traps if `n` is negative or more than `len` |
| `buf.to_bytes()` | `fn(b: Buffer) Vector<Byte>` | Copy the bytes back out into an owned `Vector<Byte>` |
| `buf.to_string(offset, len)` | `fn(b: Buffer, offset: Int, len: Int) String` | Decode `len` bytes at `offset` directly into a `String`, skipping the per-byte `Vector<Byte>`/builder round-trip and UTF-8 validation. **Caller guarantees the range is in-bounds and holds valid UTF-8** |

**Raw byte-addressed accessors** (`offset` in bytes, little-endian, unaligned OK, **unchecked against `len`** — only the whole-memory bound traps):

| Function | Signature | Description |
|----------|-----------|-------------|
| `buf.get_u8(offset)` | `fn(b: Buffer, offset: Int) Byte` | Read one byte at byte offset `offset` |
| `buf.set_u8(offset, value)` | `fn(b: Buffer, offset: Int, value: Byte) Void` | Write one byte |
| `buf.set_byte(offset, value)` | `fn(b: Buffer, offset: Int, value: Int) Void` | Write the low 8 bits of an `Int` directly, skipping the `Byte` wrapper — for hot codec loops that already hold the value as an `Int` |
| `buf.get_u32(offset)` | `fn(b: Buffer, offset: Int) Int` | Read 4 bytes as an unsigned little-endian word, zero-extended to `Int` |
| `buf.set_u32(offset, value)` | `fn(b: Buffer, offset: Int, value: Int) Void` | Write the low 32 bits of `value` as a little-endian word |
| `buf.get_i64(offset)` | `fn(b: Buffer, offset: Int) Int` | Read 8 bytes as a little-endian i64 |
| `buf.set_i64(offset, value)` | `fn(b: Buffer, offset: Int, value: Int) Void` | Write 8 bytes as a little-endian i64 |
| `buf.get_f64(offset)` | `fn(b: Buffer, offset: Int) Float` | Read 8 bytes as a little-endian f64 |
| `buf.set_f64(offset, value)` | `fn(b: Buffer, offset: Int, value: Float) Void` | Write 8 bytes as a little-endian f64 |

**Element-indexed views** (handles over a slice of the buffer; O(1) construction, no extra allocation; element index `i`, **unchecked against `count`**):

| Function | Signature | Description |
|----------|-----------|-------------|
| `buf.view_u8(byte_offset, count)` | `fn(b: Buffer, byte_offset: Int, count: Int) U8View` | Byte-element view over `[byte_offset, byte_offset + count)` |
| `buf.view_i64(byte_offset, count)` | `fn(b: Buffer, byte_offset: Int, count: Int) I64View` | i64-element view; `count` is in elements, `byte_offset` in bytes |
| `buf.view_f64(byte_offset, count)` | `fn(b: Buffer, byte_offset: Int, count: Int) F64View` | f64-element view; `count` is in elements, `byte_offset` in bytes |

Each view type (`U8View`, `I64View`, `F64View`) exposes the same interface:

| Method | Element type | Description |
|--------|-------------|-------------|
| `v.len()` | — | Element count |
| `v.at(index)` | `Int` / `Int` / `Float` | Element at this index (unchecked) |
| `v.set(index, value)` | — | Write element at this index in place (unchecked) |
| `v.slice(start, end)` | same view type | Sub-window `[start, end)` — O(1), shares backing, endpoints clamped |
| `v.iter()` | `Iterator<Int>` / `Iterator<Int>` / `Iterator<Float>` | Iterate elements; `for x in v` works without it |

`U8View` elements are raw byte values in the `Int` domain (0–255), avoiding the
`Byte.from_int` round-trip in hot loops. `I64View` elements are `Int`; `F64View`
elements are `Float`.

```tw
use @std.buffer
use @std.buffer.{Buffer, I64View}

// alloc, write, read back, free
buf := buffer.new(64)
v := buf.view_i64(0, 8)   // 8-element i64 window over the first 64 bytes
i := 0
for i < 8 {
  v.set(i, i * 10)
  i = i + 1
}
total := 0
for x in v { total = total + x }
println("${total}")   // 280
buf.free()
```

**Manual-lifetime caveat.** There is no automatic `free`, and no use-after-free
detection: not for the buffer, not for its views, not for `address()`. These are programmer
responsibilities. To free again is safe, so an early `free` and a `defer` go together. Inside a
function or block body the idiomatic pattern is `defer buf.free()` at the allocation
site (a `defer` runs when its enclosing `{ }` block exits). At top level, the module
initialization sequence acts as the enclosing block, so deferred cleanup runs when it
completes. A freed region may be reused by the next `buffer.new` call (address-ordered
free-list coalescing), so use-after-free silently reads or corrupts the next allocation.

### `@std.cffi`

What a program needs around [functions of C](calling-c.md), besides the declarations in a block `extern "c"`. **It works only in
native programs:** a build to Wasm that uses it is an error.

```tw
use @std.cffi.{Address}

extern "c" libc from "stdlib.h" {
  fn getenv(name: String) Address?
}

fn variable(name: String) Vector<Byte>? {
  libc.getenv(name).map(fn(address) { address.bytes_until_zero() })
}
```

**Types:** `Address` is a pointer of C to anything. In a declaration it fits every pointer, as a parameter and as a result. Write
`Address?` if it can be null.

| Function | Signature | Description |
|----------|-----------|-------------|
| `address.bytes(count)` | `fn(from: Address, count: Int) Vector<Byte>` | Copy the `count` bytes that start there. Traps if `count` is negative or more than a `Buffer` can have. Nothing can check that C has so many bytes there |
| `address.bytes_until_zero()` | `fn(from: Address) Vector<Byte>` | Copy the bytes up to the first zero, without it. `String.from_utf8` makes a text of them |
