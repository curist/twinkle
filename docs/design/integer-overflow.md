# When an `Int` does not fit

**Status:** built for Wasm, C and our own machine code, and merged into `no-deno`; always on, no flag. Checks that are proved unnecessary are still there, see "What could be left out later".

**Decided** by the author: `+`, `-`, `*` and unary `-` stop the program if the result does not fit, always. There is no switch. Code that wraps says so with methods.

"Today" below is the time before the change. The largest `Int` plus `1` was the smallest one, and nobody was told:

```tw
largest := 9223372036854775807
println(largest + 1)        // -9223372036854775808
println(2.pow(63))          // -9223372036854775808
```

**Now** a result of `+`, `-`, `*` or unary `-` that does not fit an `Int` stops the program, with the place and the numbers, as an index out
of bounds does. This is always so: in tests and in programs, on Wasm and native. Code that wants to wrap says so, with `a.wrapping_add(b)`.

---

## Why

- **The rule exists already, except here.** The smallest `Int` divided by `-1` stops the program, and so do a division by zero, `1e300.to_int()` and a wrong index. A literal that does not fit is an error when the
  program is compiled. Only the three most common operators give a wrong number.
- **A wrong number goes on.** It is stored, sent or compared, and the error shows up somewhere else, or never.
- **Code protects itself today, one place at a time.** `@std.date` has comments on why a sum that wraps is still refused, and the HTTP parser stops counting before it could wrap. Two functions say in their
  documentation that their result wraps (`lcm`, `gcd`), and one that it "overflows" (`abs`).
- **64 bits hide it well.** A program has to get to nine quintillions first, and so nobody tests it. Products get there: a time in nanoseconds times a thousand, a size times a size, a hash.

## What others do

| | `+` of the usual integer | To wrap on purpose |
| --- | --- | --- |
| Swift | Stops, always | `&+`, `&-`, `&*` |
| Roc | Stops. `I64.abs` too | `plus_wrap`, and also `plus_try`, `plus_saturated` |
| Zig | Stops in safe builds, undefined in fast ones | `+%` |
| Rust | Stops in debug builds, **wraps in release builds** | `wrapping_add`, `checked_add` |
| Go, OCaml | Wraps. OCaml has 63 bits | The same operator |
| Gleam | No largest number on Erlang. On JavaScript a float, so large numbers are rounded | |
| Koka | No largest number: small ones in 63 bits, others on the heap | `int32`, `int64` |

Three groups, then: stop, wrap, and grow. Rust's answer, which depends on the build, is the odd one: its book says that relying on wrapping is an error, and a release build does it without a word.

## The alternatives

**Wrap, as today.** Nothing to do, and no cost. Hashes are short to write. It is what the author does not want.

**Numbers without a limit**, as Koka and Gleam on Erlang. No program stops, and no result is wrong. But `Int` would not be an `i64` any more. Every addition asks whether both are small,
vectors of numbers hold references or a bit that says what they are, `Int` needs a garbage collector, and a hash in such numbers grows instead of wrapping. C, JavaScript and buffers need conversions that can fail. This is another language. A `BigInt` in the library can come
when a program needs one.

**63 bits**, as OCaml, where one bit says "number or reference". It saves objects where a number is in an anonymous place, which Wasm GC does with 31 bits at most (`i31ref`), and not with 63. It does not answer the
question either: 63 bits wrap too. Identifiers, hashes and times of others have 64.

**Stop only in tests,** as Rust. The program is as fast as before, and the mistake is silent exactly where it matters. And it would be the first rule of Twinkle that depends on how one builds.

**Give an `Option` or a `Result`.** Honest, and `a + b * c` would be unreadable. By our [conventions](api-conventions.md) this is a mistake in the program, and those stop it.

**Stop, always. Decided.** It is what the language does with the other mistakes of this kind.

## The rules

| | Today | Proposed |
| --- | --- | --- |
| `a + b`, `a - b`, `a * b` | Wrap | Stop |
| `-a` for the smallest `Int` | Itself | Stops, with the words for `0 - a` |
| `a / b`: the smallest by `-1` | Stops, "divide result unrepresentable" | Stops, with the same words as the others: "-9223372036854775808 / -1 does not fit an `Int`" |
| `a % b`: the smallest by `-1` | `0` | `0`, which is the right answer |
| `/`, `%` by `0` | Stop | The same |
| `abs`, `inc`, `dec`, `pow`, `gcd`, `lcm`, `sum`, `product` | Wrap | Stop, because they are made of these operators |
| `<<` | Bits at the top are lost | **The same.** Shifts and `&`, `\|`, `^`, `~` work on 64 bits and not on a number |
| `>>` | Keeps the sign | The same |
| Count of a shift | The lowest 6 bits of it | The same |
| `Byte` | `+` and the others give an `Int` | The same. `200` and `100` as bytes give `300`, so nothing can go wrong there |
| `Byte.from_int`, `Int.from_string` | `.None` if it does not fit | The same |
| `Float.to_int` | Stops | The same |
| `Int.to_float` | Rounds large ones | The same. It is the nearest `Float` |
| Decimal literal that does not fit | Error | The same. `-9223372036854775808` stays allowed, and is read with its sign |
| Hexadecimal literal | May use all 64 bits, so `0xFFFFFFFFFFFFFFFF` is `-1` | The same, but `-0x8000000000000000` is an error: the number without its sign is the smallest `Int` already. It names bits, which masks and hashes need |
| `for i in a..b` | Never passes the end | The same |
| `range_step` near the largest `Int` | Ends | The same. The compiler has to add without stopping there |
| Lengths and indexes | Cannot get that large | The same |
| `Float` | Infinity, never stops | The same |

**Constants.** If the compiler knows both numbers, and the result does not fit, it leaves the operation in the program, which stops when it gets there. This is what it does for a division by zero today. An error when compiling
would refuse programs that never get there.

**An operation whose result nobody uses** still stops the program, as a division does. So it may not be removed just like that, unless the compiler knows that it fits. Two equal ones can still become
one. They may not move in front of something that can be seen, such as output. Indexes of several accesses to a vector are computed ahead, to check
them together (`access_runs.tw`): this copy wraps, and the one in its place stops.

**The message** has the numbers, as the one for an index has:

```text
error: 9223372036854775807 + 1 does not fit an `Int`
 --> app.tw:4:10
  |
4 | total := total + price
  |          ^^^^^^^^^^^^^
```

## Wrapping on purpose

```tw fragment
pub fn wrapping_add(a: Int, b: Int) Int
pub fn wrapping_sub(a: Int, b: Int) Int
pub fn wrapping_mul(a: Int, b: Int) Int
```

They are methods of `Int`, and each is the one instruction that the operator is today. `0.wrapping_sub(a)` negates. The names are those of Rust, which many know. An operator such as `+%` or `&*` would be shorter. But it is there for a few lines in a few files, and those
are the lines where a reader should stop.

```tw fragment
key = (key ^ b.to_int()).wrapping_mul(0x100000001b3)
```

**And one that asks.** `checked_add`, `checked_sub` and `checked_mul` give an `Int?`. This is not only for completeness, the change needs them: `date.add_days` and the documentation of two modules
recommend `date.from_unix_days(d.to_unix_days() + n)` for a number from outside, "which gives a `Result`". Once `+` stops, it no longer does for an `n` near the largest `Int`. So these places need
an addition that says `.None`, or a check before it. Saturating ones, as Roc has, can wait until somebody needs one.

## Where our own code wraps

Found in two ways. The first is reading. For the second, a compiler was built in which each `+`, `-` and `*` of its own source reports when it wraps, and goes on. It compiled itself, and checked and linted our code. Only two functions
reported: `wymix`, and `mask` of `node_set.tw`, which the reading had missed. So in normal work the compiler does not depend on wrapping anywhere else. This says nothing about code that did not run, such as the collector, the
machine code generator, the tests and most of the library.

So this was done again with a native compiler, which ran the tests of `twk test` with it. Those that run a program as Wasm cannot run there. It found the table for a `case`
and the tags of an enum, which looked for a result with the wrong sign after it had wrapped. The first runs with the checks found the masks in the tests of the collector, and what it does with the smallest `Int` on a stack. Neither
way sees what runs on Wasm in the tests of the compiler: those programs, such as the ones with chosen keys for dicts, only showed it when they stopped.

**On purpose, becomes `wrapping_*`:**

| Where | What |
| --- | --- |
| `src/lib/query/keys.tw`, `wymix` | wyhash. The product `a * b`, and also the four products of halves and their sum: each half has 32 bits without a sign, so a product can need all 64 |
| `src/lib/debug/function_key.tw` | FNV-1a, a product |
| `src/compiler/codegen/runtime/dict_hash.tw` | Hashes of keys. It is written in Wasm instructions, which still wrap, so nothing changes |
| `src/tests/helpers/random_numbers.tw`, and generators in `src/tests`, `tools/bench/programs` and `examples/performance` | The next random number, a product and a sum with constants of 64 bits |
| `src/tests/helpers/run_ssa.tw`, `halves.tw`, `rows.tw`, `array_instructions.tw` | They say what machine instructions give, and those wrap |
| `src/compiler/parser/literals.tw` | The value of a hexadecimal literal of sixteen digits. Shifts and `\|` say it better |
| `src/compiler/lower_core/iteration.tw` | The step of a range with steps, which goes past the largest `Int` and then sees that it did |

**By accident, needs a change:**

| Where | What |
| --- | --- |
| `src/collector/bits.tw` | `-bit_of(at)` makes a mask. For the last bit this is the smallest `Int` with a minus, so **the collector itself would stop**. `~(bit_of(at) - 1)` does not work there either, but `-1 << n` does |
| `(1 << n) - 1`, the usual way to write a mask | For `n = 63` this is the smallest `Int` minus one. `mask` in `src/compiler/backend/node_set.tw` gets there, and `starts_of_runs` in `src/collector/lines.tw` in its first round each time, so **the collector would stop here too**. `ones` in `arm64/masks.tw` can. `~(-1 << n)` gives the same bits and never stops |
| `src/collector/mark.tw` | Looks at each word on the stack, and in front of it, since a loop may have stopped behind an object. In front of the smallest `Int` there is nothing. Numbers that are not above 0 are left out now |
| `Int.pow` | Squares the base once more than it needs. `2.pow(62)` fits, and the square that nobody uses may not |
| The literal `-9223372036854775808` | Is read without its sign, which does not fit, and then negated. The sign has to be read with it |
| `date.add_days`, `add_months`, `timestamp.add_ms` | Add first and then look whether the sum is in the range. Need `checked_add` |
| `.lcm` in its test | `9223372036854775807.lcm(2)` is expected to be `-2`. It stops |
| `dense_table_plan.tw`, `choices.tw` of the own machine code, the tag after the largest `Int` in `resolver.tw` | Calculated first and then looked whether the result had wrapped. They compare before |
| Loops over a range with steps, in stage0 | One that ended near the largest `Int` wrapped around and never ended |

**Nothing to do:** SHA-256 and MD5 add numbers of 32 bits and mask the sum. LEB128 is made of shifts and `|`. The HTTP parser, which stops counting in time, can stay as it is. Random numbers with a small modulus (`% 2147483648`) fit.


## How it is built

### Which operations

The program has to say which additions may wrap. So the operators of the intermediate code get three more, for the wrapping methods, and `+` means "stops" in all steps. Each step that looks at an operator has to decide what
it does with the new ones, and the compiler lists those places, since a `case` has to name them all. The additions that the compiler makes itself (the next round of a loop, an index) use the wrapping ones, where it knows that they
fit or wants to see a wrap itself, as in `range_step`.

C and machine code are both made from the instructions for Wasm. If these had the calculation below in them, both would have to recognize it to use the flag of the processor. So there are three
more instructions inside of the compiler, "add, and stop if it does not fit" and so on, as the ones for division are there today. Only what writes a Wasm file spells them out.

### Wasm

Wasm has no flag for an overflow. So the program calculates it:

**Addition and subtraction.** The result has the wrong sign if both operands have the other one. On a processor these are three operations on bits and a jump that is not taken:

```text
r = a + b                          r = a - b
if ((a ^ r) & (b ^ r)) < 0         if ((a ^ b) & (a ^ r)) < 0
  stop(r, b)                         stop(r, b)
```

**The functions that stop get the result and `b`,** and not `a`. They calculate it for the message: `r - b` after an addition and `r + b` after a subtraction, both wrapping, which gives exactly `a` also when `r` did not
fit. With `a` itself, the call behind the code would keep `a` alive, and `i = i + 1` would need a second register and a copy in each round. On Wasm and in C it would be one more local.

If one side is a constant, which is the most common case (`i + 1`), one comparison is enough:

```text
r = a + 1
if r < a  stop(r, 1)               for a constant below zero: r > a
```

**Negation** is `0 - a`, which is a subtraction with a constant: `if a == smallest` is enough. It needs no instruction of its own, and the message has `0 - a`.

**Multiplication** is the hard one, since the upper half of the result is what is needed. Three ways:

1. `i64.mul_wide_s` of the proposal *wide arithmetic* gives both halves, and the check is `high != low >> 63`. It is in phase 4, and not in V8 as far as its list of engines says, so it is no basis yet. It can replace the other ones
   later, without a change of meaning.
2. Divide again: `r / b != a`, with `b == 0` and `b == -1` handled before. Correct and short, and a division each time is the slowest instruction there is.
3. **Built: ask first whether both are small.** If both fit 32 bits, the product always fits. The rest goes to a function that divides:

```text
r = a * b
if extend32(a) == a && extend32(b) == b   goto done        two comparisons, one jump
r = multiply_large(a, b)                                   a call, divides, stops if it does not fit
done:
```

With a **constant**, no multiplication of halves is needed. The numbers `a` for which `a * 10` fits are one range, and a range is one subtraction and one comparison without a sign:

```text
if (a - least) >u (most - least)  stop(a, 10)              least = smallest / 10, most = largest / 10
r = a * 10
```

These sequences were tried in Wasm against exact numbers: all pairs of numbers around 0, 2^31, 2^32, 2^62 and 2^63, and 200000 random ones of every size. All gave the exact result or stopped, whichever is right, also with constants,
among them `-1` and the smallest `Int`. A mistake in one of them on purpose was noticed. Their **speed is not measured**, only their instructions.

Each of these `stop` is a function that never returns, one for each operator, and its call stands behind the code that usually runs. Otherwise each addition would need its own text. **The one for a multiplication gets both
operands,** since the result does not tell them. Where a constant is checked before the multiplication, they are at hand anyway.

### C

`__builtin_add_overflow`, `__builtin_sub_overflow` and `__builtin_mul_overflow` of clang and gcc, in the place of `TW_ADD64` and the others. They become an addition and a jump on the flag of the processor. The result is stored
first and then used, as for `tw_div64` today, since the order of evaluation in C is open.

Loops that run in pieces (`counted_loops`) look for `at = at + 1`. They have to know the new form of it, or that loop is not cut into pieces any more.

### Our own machine code

On arm64, the flag costs nothing and the jump is not taken:

| | Today | Proposed |
| --- | --- | --- |
| `a + b` | `add` | `adds`, `b.vs stop` |
| `a - b` | `sub` | `subs`, `b.vs stop` |
| `-a` | `neg` | `negs`, `b.vs stop` |
| `a * b` | `mul` | `mul`, `smulh`, `cmp high, low, asr #63`, `b.ne stop` |

On amd64 it is `jo` after `add`, `sub`, `neg` and `imul`, which has the flag too.

On arm64 the conditions `vs` and `vc` are missing in the list of the generator today. In SSA, a checked addition becomes two plain instructions, the wrapping sum and "`a + b` overflows", which is 0 or 1 like a comparison. Then comes the
usual jump to a block that stops. Choosing instructions joins them to `adds` and `b.vs`. So no block needs an end that also adds, and the passes over SSA see nothing new but one more comparison. Blocks that stop are
moved behind the function already (`failures.tw`).

What this loses: each checked addition ends a block, and there are many of them. Passes that look at one block see less, and `madd`, which adds and multiplies at once, sets no flags, should we want it. Additions that
the generator makes for addresses are not concerned.

### What it costs

With everything merged, the compiler checking and building its own source, as instructions retired by the whole process. The compiler without checks is the same source built by a compiler that emits wrapping operations; the least of three runs on arm64:

| The compiler | Check, no checks | Check, with checks | | Build, no checks | Build, with checks | |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| V8 | 21,395 M | 21,687 M | +1.4% | 112,678 M | 113,832 M | +1.0% |
| clang `-O2` | 7,082 M | 7,133 M | +0.7% | 49,407 M | 49,513 M | +0.2% |
| Our own machine code | 7,331 M | 7,372 M | +0.6% | 51,834 M | 51,696 M | in the noise |

What our machine code leaves out makes no measurable difference for the compiler itself: with every check present it needs 7,340 M instructions to check its source, against 7,347 M with what is left out (the same run, one thread).

Measured by the main session in the worst loop that we could think of, two checked additions in a round and nothing else (`h = (h + i) ^ (i + 7)`), on an Apple processor:

| | Before | With checks |
| --- | --- | --- |
| Our own machine code | 2.30 cycles for a round | 2.87 |
| clang, V8 | | About the same as before |

A real loop also reads memory, where one addition more or less is lost in the noise. What this does not say: how multiplication does on Wasm, and how much larger programs get. Each of the two needs a measurement before the change is merged, the first with a program that
multiplies large numbers (above 32 bits), where way 3 above divides.

**clang loses its vectors** where a loop counts or sums something. It turned `count_words` of `examples/performance/native/strings.tw` into code that looks at 16 bytes at once: the loop only adds 1 to a count, and not in
each round. Now the program has to stop at the right one, so clang looks at one byte after the other, with 3.5 times the instructions. That is the one loop of the benchmarks where it is so, and there is no function of the library in it that could say `wrapping_add`.
Our own machine code never had vectors, and V8 makes none of its own. What would bring them back helps all three: a count that grows by at most a constant in each round of a loop over an index cannot get larger than its start
plus 2^31 times that constant. So one question in front of the loop is enough, as for index checks.

**The collector was nearly all that the checks cost the compiler.** It takes several sums of addresses to follow one reference. With a check in each, clang no longer merged `use_for` into the loop of marking, nor the search for free lines into allocation.
`raw.offset` in `src/collector/raw.tw` moves an address without a check, and the code that runs for each reference or each free range uses it. Counts, and sizes that come from the program, are still checked. That took away half of what the compiler
paid, on both native ways. Its own source, the trees of vectors and the dicts together are below 1%.

**clang makes frames.** A check is one jump that is not taken. But as soon as two blocks of a function end in calls that never return, clang makes the frame for the whole function, since it has one place to make it and one to give it up. A small recursive function
then does so in each step, as in `tail_calls`. Two index checks always had the same effect. A better form would do without the frame: the block that stops notes the numbers and the place in the state of the thread, and then ends with a tail call (`musttail`) of a function that stops.
For the compiler, checks that fault instead of calling anything were worth about 3% before the change of the collector.

## What could be left out later

A check can go where the compiler knows that the result fits. **Nothing of this is needed for the change.** In the order of what it is worth:

Our own machine code does this now, for points 2 to 4 and for a product with 1, see [Results that fit](../plans/known-facts.md#results-that-fit).

1. **The variable of a loop.** In `for i in a..b`, `i + 1` is at most `b`. The compiler makes this addition itself and knows it from the start. Most additions in tight loops are of this kind.
2. **Lengths.** `xs.len()` is between 0 and 2^31. So `xs.len() - 1` and `xs.len() + n` for a small `n` always fit.
3. **Bytes and masks.** A `Byte` is at most 255, `x & 0xFF` too, `x % 10` between -9 and 9, `x >> 32` fits 32 bits. This is most of the arithmetic in lexers and codecs, and nearly all of SHA-256.
4. **Counts.** Variables that grow by at most a constant in each round of a loop over an index, see above.
5. **After a comparison.** Behind `if i < n`, `i + 1` fits.
6. **A check that was made already.** After `xs[i]`, `i` is an index, so `i + 1` and `i - 1` fit.

The same facts are wanted for index checks. So they should be one analysis, over the SSA form of the generator, where each value is set once: "this value is between these two numbers". Hashes do not profit, and say `wrapping_mul` anyway.

They must not change what a program does. If a fact is wrong, the program wraps in silence again, which is worse than before, since nobody expects it. So a test mode should keep all checks that were left out, and report one that fails.

## Steps

1. **The methods,** `wrapping_*` and `checked_*`, in all ways to run a program. They change nothing for anybody else.
2. **Our own code** uses them where it wraps on purpose, and a new seed is made (`make pin-seed`). A compiler that only reports, as the one above, says what is left. This time it should run the tests too, natively as well, since the collector is only there.
3. **The checks,** for Wasm, C and machine code in one change, since the same program must do the same everywhere. With the specification (§6 and §14), the messages and the tests: each operator at both ends of its range, with constants and without, with a result that
   nobody uses, in loops. `number_rules.tw` has these numbers today and expects that they wrap. Deliberate mistakes: a check with the wrong sign, a multiplication whose small case is too wide, a constant that is off by one.
4. **Measure** the two things named above, then the loop variable and lengths.

What programs notice: one that wrapped by mistake now stops. One that wrapped on purpose has to be changed. The message has the operands and the place and does not say how: no error at
run time has a line with help, and most sums that do not fit are mistakes, for which `wrapping_add` is the wrong advice.

## Questions for the author

The first one is decided. The others were built as proposed.

1. **Stop always, in every build?** Decided: yes. No switch to turn it off. A program that needs the last cycle in one loop uses `wrapping_add` there.
2. **Methods or operators for wrapping?** Proposed: the methods `wrapping_add`, `wrapping_sub` and `wrapping_mul`. Our code needs them in a few functions.
3. **Is `checked_add` and so on part of this?** Proposed: yes, since `@std.date` and `@std.timestamp` recommend a sum that would stop.
4. **Does `<<` stop if bits are lost?** Proposed: no. A shift is about bits, and `1 << 63` and `hash << 13` are right as they are. It means that `n << 3` and `n * 8` differ for large `n`, and that `(1 << 63) - 1` stops at the minus.
5. **Does a hexadecimal literal with all 64 bits stay allowed?** Proposed: yes, for the same reason.
6. **May a constant operation that never fits be an error when compiling?** Proposed: no error, maybe a lint. The same holds for `1 / 0`.

## Sources

Read on January 1, 2027.

- Swift: [overflow operators](https://docs.swift.org/swift-book/documentation/the-swift-programming-language/advancedoperators/#Overflow-Operators)
- Roc: [the builtin module](https://github.com/roc-lang/roc/blob/main/src/build/roc/Builtin.roc), `I64.plus`, `plus_wrap`, `plus_try`, `abs`
- Zig: [integer overflow](https://ziglang.org/documentation/master/#Integer-Overflow)
- Rust: [data types](https://doc.rust-lang.org/book/ch03-02-data-types.html#integer-overflow)
- Go: [integer overflow](https://go.dev/ref/spec#Integer_overflow)
- OCaml: [Int](https://ocaml.org/manual/5.3/api/Int.html)
- Gleam: [ints](https://tour.gleam.run/basics/ints/)
- Koka: [the language](https://koka-lang.github.io/koka/doc/book.html), integers with 63 bits in place
- Wasm: [wide arithmetic](https://github.com/WebAssembly/wide-arithmetic/blob/main/proposals/wide-arithmetic/Overview.md), which also says why a flag for overflow was not chosen, and [the phases of proposals](https://github.com/WebAssembly/proposals)
