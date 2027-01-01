# What the language knows, for the native code generator

**Agreed with the author.** "What the count says" has the numbers, and "Steps" the order. It is the next work on speed after [inlining](inlining.md).

The SSA of the [native code generator](machine-code.md) is made from the linked program. There a value is a number or "some reference", and most of what the type checker and the language know is gone. One fact is kept: a read of something that never changes (`Changes.Never`). This is about more of them.

Other compilers have to find such facts out, and often cannot, since anybody could change a value meanwhile. In Twinkle many of them follow from the language.

| | Fact | Where it comes from | What can go away |
| --- | --- | --- | --- |
| 1 | **A number lies in a range,** or below the length of a certain array | Lengths are never negative. Conditions of loops and branches. Constants | Index checks, also a single one before a loop in place of one for each round. Checks of sums for the size of a vector |
| 2 | **A call is pure,** or only reads | Effects only come from `Cell`, `Buffer`, tasks, channels and what is outside, see [pure functions](native-speed.md#what-immutable-values-still-allow) | The second of two equal calls, and forgetting everything at each call |
| 3 | **A reference has this type and is not null** | The type checker, and the operation that made it | Checks for null and type |
| 4 | **It is this variant** | The branch of the `case` that the code is in | Asking again |
| 5 | **Nobody else has this object yet** | It was made here and did not leave | Writes in an order that others can see, or the object itself |

**Why in this order.** In `int_read_by_index` clang needs a fifth of our cycles, because it proves the index from the limits of the loop. That is row 1. Row 2 is also needed for work at compile time and for a `collect` on several cores. Row 5 may win much, but it is the most work.

## What the count says

`tools/native/known_facts.py` counts how often each block of SSA runs, after inlining, and looks for what could go away. The numbers are parts of all instructions that the process executes, in percent. How many instructions a step becomes is an estimate, so a difference of a few tenths says nothing. The tool also compares each answer that it finds with what happened: none was wrong.

| | `vector_updates` | `dict_updates_int` | `dict_updates_string` | `records` | `number_loops` | `sorting` | `dicts` | `parser` | `tail_calls` | `calls` | `strings` | `string_search` | `awfy` | The compiler |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1. All checks of an index | 8.0 | 7.5 | 10.6 | 1.5 | 24.9 | 11.5 | 13.7 | 12.7 | 4.0 | 6.5 | 13.8 | 7.9 | 17.1 | 5.6 |
| 1a. What was asked before, constants and the limits of loops prove it | 0.5 | 1.0 | 0.7 | 0.6 | 3.8 | 0.5 | 1.1 | 1.4 | 0.0 | 0.9 | 5.1 | 0.8 | 3.5 | 0.7 |
| 1b. And the array in a vector is as long as the vector | 1.3 | 1.4 | 0.7 | 0.8 | 14.9 | 0.9 | 1.6 | 2.6 | 1.6 | 2.3 | 11.4 | 0.9 | 9.9 | 1.5 |
| 1c. And one check before a loop | 1.8 | 3.6 | 2.3 | 0.8 | 14.9 | 8.4 | 4.4 | 8.7 | 1.6 | 2.3 | 11.8 | 2.7 | 10.1 | 2.4 |
| 2a. The same calculation or read again, no call between | 0.8 | 0.4 | 0.3 | 2.2 | 0.8 | 1.1 | 0.0 | 0.6 | 0.7 | 0.2 | 2.7 | 0.6 | 2.9 | 0.9 |
| 2b. And with calls between | 1.9 | 1.3 | 1.0 | 2.5 | 1.4 | 1.4 | 0.7 | 1.1 | 0.7 | 0.2 | 5.1 | 0.9 | 3.5 | 1.5 |
| 2c. The same call again | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 4.5 | 0.6 | 0.0 | 1.7 |
| 3a. Checks for null | 2.3 | 1.2 | 1.5 | 2.2 | 2.2 | 4.3 | 2.1 | 1.9 | 5.5 | 3.6 | 1.7 | 2.0 | 2.1 | 1.9 |
| 3b. And for the type | 6.7 | 4.5 | 5.8 | 3.5 | 8.6 | 7.9 | 8.7 | 8.7 | 9.8 | 12.7 | 3.3 | 6.7 | 3.5 | 5.5 |
| 4. Questions that are answered already, null and variants | 0.9 | 0.1 | 0.5 | 0.0 | 0.2 | 0.0 | 0.2 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.5 | 0.2 |
| 5a. Objects that stay in the function that made them | 0.1 | 1.2 | 0.9 | 8.9 | 0.0 | 0.2 | 0.7 | 0.6 | 0.0 | 0.0 | 0.2 | 0.1 | 1.0 | 0.8 |
| 5b. And that are only given to functions | 0.2 | 2.9 | 2.1 | 9.6 | 0.0 | 0.7 | 1.4 | 0.9 | 1.1 | 0.0 | 0.3 | 0.4 | 3.0 | 1.5 |

1a to 1c, 2a and 2b, 3a and 3b, and 5a and 5b each contain the row before. Rows cannot be added up, since one check can be in several. Each is the most that the fact can win, if it is always found and costs nothing.

**Index checks (row 1).** The largest part comes from one fact that costs almost nothing: a vector is never longer than its array. A read asks for both today. With what was asked before, that is most of what can be won in `number_loops`, `strings` and `awfy`. `parser` and `sorting` need the check before a loop. Most of what is left are checks in the tree of vectors and dicts, and indexes that come from data.

**The same again (row 2).** Little. Most of it has no call between, and the rest are mostly fields that never change, which are the same after any call. So knowing which calls are pure brings almost nothing here: at most 0.3% for reads, and equal pure calls are 0.2% in the compiler and nothing elsewhere. The equal calls of row 2c are two other things:

- **Literals of strings** are functions that are called each time. In `strings` they are 4.5% for the second and later ones, and all of them 5.9% of its own code. They could be finished objects in the image, without any fact.
- **`retire`,** which takes away the mark that only one owner has an object, is called twice for the same record in the compiler.

**Null and type (row 3).** Nearly all of it follows from the type checker. The most frequent type check is the one behind `get` of a vector, where the caller knows what is in it. No other row helps all programs as evenly.

**Questions that are answered already (row 4)** are not worth a pass of their own. That includes those whose answer depends on the way to them: at most 0.4%.

**Objects (row 5)** matter for `records`, and for `awfy` and the dicts a little. Most objects are stored somewhere or returned.

**What else came up:** a division by a constant keeps its checks, since `and` of something with zero is not calculated when the code is made. In `calls` that is most of 4%.

### `get` of a vector in `parser`

Each of its 11.7 million calls goes through the tree, and needs about 210 instructions, 41% of all that the process executes:

| | Instructions for each call |
| --- | --- |
| Checks of an index | 29 |
| Checks of a type | 16 |
| Checks for null | 4 |
| Enter and leave `get`, and the search in a node | 24 |
| The search through the tree, and the rest | 137 |

So all checks together are a quarter of it, and the search is the large part. **The search should not be there.** A node of a vector has a table of sizes only if its children are not full, as after `concat`, and `get` searches in this table. Without one it takes 5 bits of the index for each level. But each vector of references with more than one level has such tables, also if it was only made with `append` or `collect`: `promote_full_tail` in `runtime/arr.tw` adds a full leaf with `concat_trees`. The vectors of numbers push it along the right edge with `push_tail`, and have no tables. A vector of references also gets one level more than it needs. In a loop over 20,000 elements a read takes about 217 instructions, and 22 if the elements are of type `Int`, whose loop also reads whole leaves.

What the searches cost, in percent of all instructions: `parser` 23.3, `dicts` 7.8, `string_search` 4.3, `sorting` 3.1, `dict_updates_int` 1.6, `strings` 1.3, `dict_updates_string` 1.2, `vector_updates` 0.5, the compiler 0.1. This is a defect of the runtime, and all backends have it.

**After the trees of vectors were made regular,** the order stayed the same. `get` in `parser` needs 70 instructions for each call now, not 210, and is 21% of the process. Of row 1, 8.1% is left there, and the check before a loop brings it nothing more. Index checks are still the largest row, then types.

### The order that the numbers propose

1. **Regular trees for vectors of references,** if only `append` made them. That is no fact, but more than any fact brings `parser`, and it helps Wasm and C too. Count again after it, since many checks in the search go away with it.
2. **Limits without loops:** the array of a vector, what was asked on the way, constants, and equal reads without a call between. One pass can do all of it. Up to 15%.
3. **Types and null,** as the type checker knows them, above all behind `get`. Between 3% and 13%. Null alone could also be left to the processor, as in many runtimes: reading at address 0 fails, and the handler says where. That needs no facts, but a handler for signals.
4. **One check before a loop,** for `parser` and `sorting`. About 2% to 7%, and the most difficult of the limits.
5. **Literals of strings as finished objects,** and `retire` once. Small jobs without facts.
6. **Objects that stay,** for programs like `records`, after a design of their own.

**Not for speed:** pure functions and variants. Pure functions are still needed for work at compile time and for a `collect` on several cores.

**What the count does not say:** how many cycles this is. A check that never fails is cheap for the processor, so cycles will be less than these numbers.

## Index checks that cannot fail

**Built.** Three things work together, each in a file of its own in `codegen/native/`:

- **What is read says what it is.** `codegen/runtime/lengths.tw` is the one place that knows which field of a vector or string counts the elements of which array. So a read can have two facts: this is a length, so it is not negative, and this is an array with room for as many elements as that field says. A vector that is a tree has only its end in the array, so the second fact also needs the fields that say that it is flat.
- **Equal reads and calculations have one name,** also if they are made again behind a call (`known.tw`, `known_values.tw`). A field that can change keeps its name until something writes to fields, and an element until something writes to memory that is not a field (`loops.tw` says it for whole loops). A value is still not kept over a call.
- **`limits.tw` looks for a proof** when a comparison comes: from the question back over sums, differences, the smaller of two values, and the answers on the way here. This is the method of ABCD (Bodik, Gupta and Sarkar). `small_numbers.tw` finds the numbers that are not negative and far from the end of 64 bits, like all that count up in small steps, so that a sum cannot go over the end.

What it gave, in the whole process:

| | Instructions | Cycles |
| --- | --- | --- |
| `number_loops` | -19.8% | in the noise |
| `strings` | -14.6% | -8% |
| `awfy` | -13.3% | -3% |
| its `bubble` | -44.9% | -33% |
| its `sieve` | -18.7% | -4% |
| its `permute` | -11.7% | in the noise |
| `records` | -7.1% | -9% |
| `vector_updates` | -4.0% | in the noise |
| `parser`, `calls`, `sorting`, `string_search`, `tail_calls` | -2.6% to -3.5% | in the noise |
| The compiler | -2.4% to -3.0% | -1% to -6% |
| `dicts`, `dict_updates_int`, `dict_updates_string` | -0.4% to -1.6% | in the noise |

The code is 1.5% smaller in the compiler and 3.7% in `awfy`. Making it costs 1% more for a program that only prints, 2% for `awfy`, and 4% to 5% for the compiler. Rows 1a and 1b of the table above are 0.0% to 0.7% in all programs now. Row 1c is 6.9% in `sorting`, 2.7%, 1.9% and 1.8% in the dicts, 1.2% in the compiler, and next to nothing elsewhere. So **one check before a loop is worth less than it was.**

**Each part was tried without the others** (`tools/native/known_values_limits.py`). Without the room in arrays, `number_loops` needs 14% more, and `strings` and `awfy` 8%. Without the search, 6% to 7%. Reading again what can change costs 0.5% in the mean. Questions with a sign bring less than 1%, but make the code smaller and a little cheaper to make. The search goes at most 8 steps back; more than 4 bring nothing, and cost nothing.

**Memory that C can have** is never remembered: each read through an address of C and of the linear memory, where a `Buffer` is, is done where the program has it, also when nobody needs the number (`Changes.AnyTime`). C can write there at any time, from a thread of its own too. What the address is made of can be known. Whoever adds a read through an address of C has to give it this mark.

**How mistakes are noticed:** the evaluator checks both facts at each read, and does each comparison again that was left out. Random functions compare sums and differences at the ends of 64 bits. Loops with an index that goes one too far have to end at the same element, and `traces/indexes.tw` compares message, place and trace with Wasm. `tools/native_known_values_mistakes.py` has a deliberate mistake for each rule.

## Types and null

**Built.** The type checker has settled the type of each reference, and that there is an object where the program uses one. So our machine code does not ask again: a cast and a check for null are no instructions any more. They would only find a mistake of the compiler.

**One null is real:** a function can run before the statement that binds a variable that it reads. `codegen/unbound_reads.tw` finds these reads. The start of the program is a list of statements, and a function that nothing before a binding leads to cannot run before it. A function leads to those that it calls, and to those that it takes as a value, as somebody may call these from there on, also in another task. The compiler has no such read.

**Such a read stops the program, in the words of Twinkle,** for numbers too, which were 0 in silence before:

```text
error: `count` has no value yet
 --> app.tw:4:27
  |
4 |   for i in 0..n { s = s + count * i }
  |                           ^^^^^^^^^
  = help: it gets its value in line 11, and `size` runs before that
```

A variable that can be read too early has a second one, which says whether it has its value, and the read asks that one first. All others cost nothing. The check is made before the program is linked, from usual instructions, so Wasm, C and our machine code need to know nothing about it. One thing is special: if tasks run at the same time, who sees the sign also has to see the value, so it is written with release and read with acquire.

**Everything else that is null is asked for by the program itself:** `None` where it is null, strings and tables that are made when they are first needed, and keys that were removed. A function of C that returns null without an option in its type is stopped by the code around the call.

**Tests still ask.** `references.Program` has `checks_references`, and the evaluator of SSA and `make_whole_program ... known` set it. With it every cast and every check is there, and each program of `machine_code_programs` and the compiler itself run like that too. Instructions by hand with wrong casts only run like that. All programs also run with a collection at each allocation, without the checks.

What it gave, in the whole process:

| | Types: instructions | Types and null: instructions | Cycles |
| --- | --- | --- | --- |
| The compiler | -5.4% | -7.3% | -3% |
| `calls` | -9.2% | -13.8% | -12% |
| `number_loops` | -8.5% | -12.8% | -5% |
| `parser` | -8.9% | -12.2% | -2% |
| `dicts` | -7.0% | -9.9% | -4% |
| `sorting` | -4.0% | -8.9% | -3% |
| `tail_calls` | -4.4% | -7.8% | in the noise |
| `string_search` | -5.1% | -7.6% | in the noise |
| `vector_updates` | -4.7% | -7.4% | -5% |
| `dict_updates_string`, `dict_updates_int` | -4.3%, -3.6% | -6.5%, -5.7% | in the noise |
| `strings` | -2.2% | -4.2% | in the noise |
| `records`, `awfy` | -1.2%, -1.1% | -3.7%, -3.7% | -1% |
| of `awfy`: `bounce` | -7.1% | -10.7% | -8% |
| of `awfy`: `sieve` | 0.0% | -8.8% | -4% |
| of `awfy`: `towers` | +3.7% | +2.1% | +2% |

**Making the code costs less,** since a check that is never made needs no block, no name and no register. The index checks had added 4% to 5% for the compiler, so this is more than paid back:

| From the source to the code | M instructions before | Types | Types and null |
| --- | --- | --- | --- |
| The compiler | 138,803 | -6.4% | **-12.4%** |
| `awfy` | 1,623 | -3.7% | **-6.1%** |
| A program that only prints | 476 | +0.1% | -0.5% |

The code of the compiler is 11.9% smaller, and that of `awfy` 9.6%.

**Why `towers` needs 2.1% more.** What puts functions in place of calls sees their real size now, and most are smaller. So it decides otherwise in some places. In `towers` the slow way of `drop_last` was in place inside `move_top`, and is a call now, which saves and restores registers each time. Other limits were tried again with `inlining_limits.py`: 20 is still right. 26 makes programs 0.4% faster and the work to compile 1.4% more, 32 makes them 1.0% faster, and the work 7% and the code 10% more.

**How mistakes are noticed:** `tools/unbound_reads_mistakes.py` has the mistakes in which reads are checked and what is said, and `native_codegen_mistakes.py` the ones of tests that do not ask any more. `traces/unbound.tw` compares message, place and trace of all kinds of values with Wasm, for C and for our machine code.

### The count after it

| In % of all instructions | `vector_updates` | `dict_updates_int` | `dict_updates_string` | `records` | `number_loops` | `sorting` | `dicts` | `parser` | `tail_calls` | `calls` | `strings` | `string_search` | `awfy` | The compiler |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1. All checks of an index | 6.5 | 6.8 | 10.7 | 1.3 | 11.7 | 10.6 | 13.1 | 5.8 | 3.7 | 4.9 | 2.2 | 5.7 | 6.2 | 4.4 |
| 1c. What one check before a loop could do | 0.2 | 2.8 | 2.0 | 0.4 | 0.0 | 7.6 | 2.1 | 0.2 | 0.0 | 0.0 | 0.2 | 0.8 | 0.1 | 1.2 |
| 1d. What only the code around an array asks, not the program | 4.9 | 6.4 | 10.2 | 0.8 | 6.7 | 10.1 | 13.0 | 5.2 | 1.5 | 4.4 | 2.2 | 5.4 | 2.3 | 3.6 |

**Row 1d is new, and changes the order.** A wrong index of a program, in `xs[i]` or a string, ends with an error of its own, "index 7 out of bounds for length 2". That check is explicit and stays. The second one belongs to the array below it. Wasm makes it at each access, and our machine code too. It can only fail if the code of the runtime itself is wrong, for vectors, dicts and strings. So it is like a wrong type: a mistake of ours and not of the program.

**Decided: these checks stay.** Without them, in time and against the same code with them: `dicts` -7.1%, `parser` -2.7%, `sorting` -2.3%, `strings` -1.7%, `number_loops` -1.6%, the compiler -1.5%. That is not enough to leave out something that nobody proves. What can be proved is left out, as for the checks of a program.

### Checks in dicts

`dicts` was 13.1%, and half of it was `hash_short`, which reads the bytes of a short string at places that follow from its length. They are proved now, with what `limits.tw` learned for it: sums of 32 bits, what follows when a number is not below another one without a sign, the smaller of two values, and that half of a number is less than it. The hash function gets the string and no longer its array and length, since only then it is known that they belong together. It chooses the place in the middle with two questions, not with `n >> 3 << 2`, whose limits are harder to see. **The hash values are the same.** `dict_secrets/formula.tw` calculates them again from `dict-hash.md`, and passes with the code from before too.

`dicts` needs 6.1% fewer instructions, `parser` 0.8%, and the others stay as they were. In cycles that is in the noise. Checks of an index are 6.9% of `dicts` now.

**What is left there, and why it stays:**

| | Part of `dicts` | What would be needed |
| --- | --- | --- |
| The index of a loop over a vector | 1.9% | One check before the loop |
| The table of a dict, `hash & (length - 1)` | 2.1% with the entries behind it | That a table is never empty, which only the code that makes it knows. To ask that first is a check too |
| A node of a tree, 5 bits of the index | 0.5% | That it has room for 32. Nodes and leaves have the same type, and leaves can be shorter |

## Results that fit

`+`, `-`, `*` and unary minus stop the program if the result does not fit 64 bits. `limits.fits` finds results that always do, and leaves out the check:

- from questions before, as for an index: behind `i < n`, `i + 1` fits
- a difference of two numbers that are not negative
- a product with 1, which is what `harness` and other functions in place of their calls often have
- from the number of bits that a number needs, which `widths.tw` finds: a `Byte` needs 8, `x & 0xffff` 16, and a product as many as both factors together

| Against no checks | All checks: instructions | With what is left out | clang: instructions | Time with what is left out | clang: time |
| --- | --- | --- | --- | --- | --- |
| `number_loops` | +24.5% | +5.5% | +7.2% | in the noise | +10.8% |
| `strings` | +13.0% | +6.7% | +28.1% | +0.4% | +27.0% |
| `awfy` | +13.7% | +1.7% | +7.4% | +4.2%, before the last point below | +1.3% |
| `dicts` | +4.2% | +2.5% | +2.9% | | |
| `parser` | +2.5% | +0.7% | +0.8% | | |
| `sorting` | +1.6% | +0.1% | +0.5% | | |

What is left in `number_loops` are mostly sums of numbers from a vector, `sum * 31 + x`, `sum + (xs[i] ^ i)` and `xs[i] + xs[i - 1] + r`. clang keeps these sums too. It leaves out the product `sum * 31` from the second round on, since it does the first round apart, and behind it `sum` is always masked.

**A loop lost more than the check was worth.** `bubble` in `awfy` took 27% more time, with 4% more instructions. Where the check of a sum was left out, the start of the loop was in two blocks, and only a start of one block is copied to the end of a round. `joined_blocks.tw` makes it one again, and `bubble` needs as many cycles as without checks. To join all such blocks was tried too: 0.4% to 1.9% more instructions in the programs and 2.3% more to make the code, so only the start of a loop is joined.

Making the code of the compiler costs 2.4% more instructions with all of this, and a program that only prints 0.2%. Half of the 2.4% is `joined_blocks.tw`, which writes each function again even if nothing is joined. That can be left out, and is not done yet. The code is 0.3% smaller.

## Rules

- **Count first.** For each row: how many checks, calls and reads it would remove, weighted by how often they run, in the benchmarks and the compiler, after inlining. Removing repeated reads sounded good as well, and brought nothing for the C backend. A fact that nobody uses is not kept.
- **One place for each fact.** It follows from the operation that made the value, the block that the code is in, or the function that is called. It is not copied from pass to pass by hand.
- **A wrong fact gives a wrong result, and nobody would see it.** So the evaluator of SSA checks each fact while it runs: the number is in its range, the reference is not null and has its type, two equal pure calls have the same result. Each kind of fact gets a deliberate mistake that this has to notice.
- **An error stays where it is.** A check before a loop must not fail for a round that would never have come, and what the program did before an error has to have happened. So if the check before the loop says no, the loop runs with its checks.
- **A pure call can still fail or never end.** It can be made once in place of twice, but not earlier than the program makes it.
- **The work to compile counts.** `twk run` does it each time.

## Steps

The author agreed to this order on January 1, 2027. Each step has its own tests, mistakes and measurement, and is removed again if its gain is lost in the noise.

1. Count all rows after inlining. **Done.**
2. Regular trees for vectors of references, and count again. **Done, and in `main`:** the order stayed the same.
3. Checks of an index that cannot fail, without looking at loops as a whole: the array of a vector, what was asked on the way, constants, and equal reads without a call between. **Done,** see [above](#index-checks-that-cannot-fail).
4. Types and null that the type checker has settled, above all behind `get`. **Done,** see [above](#types-and-null).
5. One check before a loop. **Left out.** It needs each such loop twice, one without checks and one with them for when the question before it says no. That is more code and more work to compile, in every program. After the steps before it, only `sorting` would gain much, 7.6% of its instructions, the dicts 2% to 3%, and all others next to nothing. Most of it is checks that [only the runtime asks](#the-count-after-it) as well.

Using the result of an equal pure call again is dropped as an idea for speed. Literals of strings as finished objects, `retire` once, and objects that stay in their function come later.
