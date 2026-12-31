# A native code generator: outline and roadmap

**Status: outline.** It starts after the C backend is merged into `main`, and only when the author says so. The first three stages lead to a decision, the others to a backend. A first slice goes through
all steps for functions that only work on numbers, to try out the [contracts](#contracts). `twk` does not use it.

## What it is for

The whole way from source to a running program would be ours: no clang, no zig, no library in another language. `twk` would run programs and tests natively on a
machine without a C compiler ([`twk run`](../design/native-backend.md#twk-run) and `twk test` need one until then), and build in much less time. Most of the time of a complete native build is spent inside
clang, on optimizing and on producing machine code. No change of our C can make that part fast.

Our code will probably run slower than that of clang, above all because clang inlines the small functions of the runtime and cleans up after that. So clang stays for the fastest
final program. That means two native backends, and the survey has to show that this is worth it.

**What counts, in this order** (the author, 2026-12-31):

1. **`twk run` without a C compiler,** from memory. With that the work has reached its goal.
2. As a bonus: fast code.
3. As a bonus: a program file on disk.

Everything else is an [extended goal](#later-code-that-is-added-to-a-running-program), and nothing in the contracts prepares for it now. We work as with the C backend: first it has to work and be correct, and then it gets faster step by step, each
measured. No stage works on speed before its results are right.

## What we have already

| Layer | Today |
| --- | --- |
| Type checker, optimizer, strings, vectors, dicts, collector | In Twinkle |
| Tasks, files, network, processes, traces | In C (`tools/native`) |
| Machine code, program files | clang or zig |
| Below that | libc |

- The seam `LinkedModule` has few kinds of instructions, and the C backend shows what each has to do.
- The collector finds references in registers and on stacks by itself. A code generator needs no maps of them.
- Two backends exist to compare every result with.

## Why SSA fits

A function in ANF gives each `let` its value once, which is SSA. Only `assign` breaks it, where a name gets another value in a branch or loop. In SSA it becomes a parameter of the loop, or
of what follows the branch.

- There is no `goto`, so the nesting of `if`, `case` and loops says which value arrives where. The general algorithm for that is not needed.
- Nobody can take the address of a variable, so each one can be in a register.
- A field that was read keeps its value, also after a call of any function. `Cell`, `Buffer`, and what the runtime changes in place are the exceptions, and have to be known exactly.
- In SSA, the registers a function needs are as many as there are values alive at the same time. What goes to the stack can be decided first, and giving out registers after that always works out.
  Fixed registers of calls make this less simple.

## How much of LLVM matters

Measured on December 31, 2026, with the benchmarks of `examples/performance/native`: LLVM 22 gets our C, but may run only some of its passes. The runtime and the collector have `-O2` in each case, since
`twk` would carry them compiled. All results are the same. Time of an operation, with `-O2` as 1, average of all cases:

| Passes | Time | Strings | Parser |
| --- | --- | --- | --- |
| None | about 14 | 12.5 | 10.9 |
| Variables in registers | 3.6 | 4.2 | 3.6 |
| That, equal values merged, unused ones and branches removed, but nothing inlined | 3.3 | 3.9 | 3.5 |
| **The same with inlining: "simple"** | **1.32** | 1.70 | 1.71 |
| Simple, and arithmetic made simpler (`instcombine`) | 1.28 | 1.48 | 1.37 |
| Simple, and no value read twice (`gvn`) | 1.33 | 1.70 | 1.69 |
| Simple, and work moved out of loops (`licm`) | 1.32 | 1.68 | 1.66 |
| All of these together | 1.24 | 1.40 | 1.36 |
| `-O2` | 1 | 1 | 1 |

- **A few simple passes give three quarters to four fifths of the speed.** Inlining is by far the most important one. It includes the small functions of `twinkle.h`, which our own code would have to write in place.
- After inlining, simplifying arithmetic helps strings and parsers. The other two bring little alone. They see only C, which does not say that a field of a record never changes.
- The compiler itself, which checks its own source, comes closer than the benchmarks: "simple" needs 1.18 times the instructions of `-O2`, all of these passes together 1.14 times.
- A simpler register allocator (`-regalloc=basic`) costs 2 to 3 percent.
- **This is an upper limit.** LLVM still chose the instructions in all rows but the first. The machine was busy, so differences of a few percent mean nothing.

## Roadmap

It begins after the C backend is in `main`, and when the author says so. Sizes are relative to each other. Each stage is of use or tells us something, and it is possible to stop after any of them.

| | Stage | Size | Gives or tells us | Stop if |
| --- | --- | --- | --- | --- |
| 1 | **SSA in our optimizer.** `assign` becomes parameters of loops and branches, for all backends | M | A simpler optimizer that merges equal reads, for Wasm and C too | Wasm or C get slower, or the optimizer does not get simpler |
| 2 | **Trial: numbers.** arm64 on macOS, straight into memory. Numbers, comparisons, calls, loops, tail calls. Greedy patterns and linear scan | M | Our own numbers in place of the guess, against the C backend with `-O2` and `-O0` | It is not clearly faster to compile than clang `-O0`, or its code is not clearly faster |
| 3 | **Trial: objects.** Fields, allocation, calls of the runtime, collections with references in our registers. | M | What it costs that clang no longer inlines the functions of `twinkle.h`, and whether to write our own at all | Programs with objects are slower than on V8, and no known remedy helps |
| | **The author decides:** go on, or stay with clang | | | |
| 4 | **The whole language,** arm64 on macOS. All native tests and random programs, compared with C and Wasm. Tasks, traps, stack overflow | L | The same results as the C backend | |
| 5 | **`twk run` from memory, then program files for macOS.** The compiled runtime inside of `twk`, stack traces, installed C libraries. Then Mach-O with its signature for `twk build`. The compiler builds itself, with identical output | M | **`twk run`, `twk test` and `twk build` without a C compiler** | |
| 6 | **Linux, then x86-64.** ELF for arm64 first, so that only one thing is new at a time | L | One `twk` for each system that needs nothing else. Programs for Linux from a Mac | |
| 7 | **Speed.** Better registers, more patterns, functions of the runtime in Twinkle | L | Each part measured alone, and dropped if it does not pay | |
| 8 | **Does clang stay?** For the fastest programs, for C libraries in source form, or not at all | S | One native backend or two | |

- **Stage 1 pays for itself.** It is worth doing even if nothing follows.
- **Stage 1 does not begin at zero.** Until December 2026 there was a control-flow graph beside ANF, for the ownership analysis. It already gave parameters to the blocks where branches and loops meet, for the values that need it. See `boot/compiler/cfg.tw` before
  commit `cecd6327`, and [its design](sound-uniqueness/analysis/cfg-ownership-ir.md). No code was generated from it.
- **SSA can stay in the tree of ANF** (proposal). Wasm wants nested blocks, and without `goto` the nesting says where values meet. A flat list of blocks with jumps is only made for machine code, at the end.
- **The C backend is what we compare with,** in results and in numbers (the author, 2026-12-31). For every program there is a second result to compare with, down to the message of a trap. The C backend had only Wasm for that.
- **`twk run` runs from memory and compiles each time** (the author, 2026-12-31). No file, no signature, no store that has to notice what changed. `twk build` writes the same code into a program file.
  - **Compiling each time is what happens today:** Twinkle and C of an unchanged program are made again, and only clang's part comes from the store. On a busy machine an unchanged small program took 0.14 s that way.
  - **One code generator.** Only the last step differs: put the pieces and addresses into memory, or into a file. The native tests run both ways, so that they cannot drift apart.
  - **The program needs a process of its own** (proposal), since the collector and the scheduler of the compiler are already at work in theirs. `twk` splits at the start, before it has threads. One half compiles and hands over the code, then it ends and its memory is free. The other
    half waits, and becomes the program. It is the process that was started, so terminal, signals and exit code are right without anybody in between.
  - **macOS allows it, and it starts much faster than a file** (trial of 2026-12-31, `tools/native/trials/code_in_memory.c`, macOS 27 on arm64, a busy machine):
    - Memory with `MAP_JIT` works in a plain program, on several threads, and in the process that waited while the other half made the code.
    - A release with Apple's hardened runtime needs the entitlement `com.apple.security.cs.allow-jit`. Without it `mmap` refuses. With it all works, signed on this machine. A notarized release was not tried.
    - Writing first and `mprotect` afterwards works only without the hardened runtime, so it is no way for us.
    - 1 MB of code was in place after less than 0.5 ms. Starting a new program file took 220 ms the first time and 8 ms the second, and signing it with `codesign` 38 ms.
    - Linux was not tried.
  - **To find out in stage 3:** the runtime inside of `twk` is compiled for the types of the compiler. It has to take the tables of another program.
  - **To find out in stage 5:** installed C libraries through `dlopen`, and stack traces and debuggers without a file. `twk test` can go the same way.
- **The bigger half is not the machine code** but stages 5 and 6: files, signatures, traces and a second processor.

## First numbers

From December 31, 2026, on a busy machine: the slice of stage 2 without any work on speed, against the C backend with clang's `-O2`. Each program is one function that is called once.

| | Cycles, ours | Cycles, clang | Instructions, ours | Instructions, clang |
| --- | --- | --- | --- | --- |
| `fib(40)`: calls | 1,484 M | 949 M | 5,988 M | 3,665 M |
| `primes`: loops and division | 22,667 M | 15,233 M | 89,286 M | 42,264 M |

So ours needs about 1.5 times the cycles, which is 60 to 70% of clang's speed, as guessed. These are two programs on numbers only and prove little about programs with objects. A loop that adds squares is left out, because clang replaces it
by a formula.

**Against `-O0`**, counted again for all three, with a smaller number of primes and another program for them than above. `-O0` is that of the C backend, with the runtime at `-O0` as well:

| Cycles | Ours | `-O2` | `-O0` |
| --- | --- | --- | --- |
| `fib(40)` | 1,363 M | 876 M | 3,457 M |
| `primes(3000000)` | 1,322 M | 864 M | 4,048 M |

**Programs with records** (`tools/native/machine_code_speed.py`), from December 31, 2026, on a busy machine:

| Millions | Cycles, ours | `-O2` | `-O0` | Instructions, ours | `-O2` | `-O0` |
| --- | --- | --- | --- | --- | --- | --- |
| `trees`: makes objects in recursive functions | 179 | 127 | 533 | 829 | 556 | 1,695 |
| `walks`: only reads a tree | 247 | 154 | 880 | 1,075 | 729 | 2,722 |
| `lists`: makes objects in loops | 360 | 279 | 1,411 | 1,649 | 770 | 4,622 |
| `moved`: a loop, its records are variables | 106 | 104 | 608 | 617 | 257 | 1,740 |
| `shapes`: reads an enum with several kinds | 277 | 156 | 1,912 | 1,240 | 747 | 4,329 |

So ours needs 1.0 to 1.8 times the cycles of `-O2`, and `-O0` needs 3 to 7 times ours. Nothing was done for speed yet. From reading the code of `weight` in `walks` next to that of clang, these differ. What each is worth was not measured:

- The tag of an enum is read and compared again for the second variant, although the first comparison has settled it. Clang reads it once. This is work for the optimizer, or for SSA with fields that never change.
- Registers are saved one by one, and clang does it in pairs.
- `x * 3` is a multiplication, and with clang an addition with a shift.
- Two fields next to each other are read one by one.
- A check for null jumps over a call. Clang puts the call behind the function.
- For each allocation, the place of the thread's state is calculated again from the stack pointer.

**Whole programs** (`tools/native/machine_code_times.py`), from January 1, 2027, on a quiet machine with 10 processors, before any work on registers in loops. Times are the least of a round:

| | Time, ours / `-O2` | ours / `-O0` | ours / V8 | M instructions, ours | `-O2` | V8 |
| --- | --- | --- | --- | --- | --- | --- |
| `vector_updates` | 1.73 | 0.19 | 1.26 | 10,231 | 6,767 | 11,166 |
| `dict_updates_int` | 1.65 | 0.22 | 1.17 | 6,447 | 4,243 | 6,908 |
| `dict_updates_string` | 1.66 | 0.21 | 1.30 | 9,631 | 5,866 | 8,933 |
| `records` | 1.76 | 0.16 | 1.72 | 7,432 | 3,036 | 5,088 |
| `number_loops` | 2.15 | 0.18 | 1.65 | 51,830 | 22,830 | 37,236 |
| `sorting` | 1.58 | 0.27 | 1.53 | 10,920 | 6,737 | 10,076 |
| `dicts` | 1.89 | 0.17 | 1.76 | 9,859 | 5,621 | 7,149 |
| `parser` | 2.20 | 0.20 | 1.96 | 8,547 | 5,061 | 7,572 |
| `tail_calls` | 2.31 | 0.20 | 1.72 | 18,911 | 6,890 | 12,364 |
| `calls` | 2.14 | 0.23 | 1.64 | 15,496 | 8,302 | 12,177 |
| `strings` | 2.71 | 0.28 | 1.45 | 18,907 | 5,434 | 14,169 |
| `string_search` | 1.49 | 0.29 | 0.50 | 11,119 | 7,717 | 41,219 |
| `awfy` | 1.98 | 0.19 | 1.86 | 20,614 | 9,382 | 12,673 |
| **all cases** | 1.86 | 0.21 | 1.33 |  |  |  |

So ours needs 1.9 times the time of `-O2` and 1.3 times that of V8, and `-O0` nearly 5 times ours.

**The compiler,** in milliseconds:

| | Ours | `-O2` | `-O0` | V8 |
| --- | --- | --- | --- | --- |
| Checks its source, one thread | 587 | 416 | 2,302 | |
| All processors | 199 | 166 | 662 | 560 |
| Makes Wasm of its source, one thread | 4,643 | 3,386 | 16,266 | |
| All processors | 1,272 | 1,034 | 4,312 | 3,739 |

V8 runs the tasks of the program on one thread, but compiles and collects on others. The memory is the same as with `-O2`, up to 1.2 GB for the build, and V8 needs 0.9 GB.

**To the first line of output,** in milliseconds:

| | Ours | C, empty store | C, filled store | V8 |
| --- | --- | --- | --- | --- |
| `println("hi")` | 28 | 1,216 | 159 | 133 |
| `awfy`, without running a case | 63 | 2,447 | 186 | 209 |
| The compiler, with `--help` | 3,372 | 20,986 | 2,102 | 3,769 |

- **For the compiler, C with a filled store is faster:** nothing has changed there, so clang does nothing. Ours makes everything again.
- **Of the 3.2 s for the compiler,** 1.0 s goes from the source to `LinkedModule`, 0.55 s to SSA and 1.9 s to the code behind that. With one thread it is 3.2, 2.1 and 6.3 s. All three use several tasks. The code needs about 3 GB of memory while it is made, which is much.
- **Starting code that is ready takes 2 to 8 ms.**
- **Output of a native program comes late,** with C as well: the runtime keeps it until there is much of it, or the program waits or ends. A program that calculates for a second and prints a line first shows it after that second, and on V8 at once. For `twk run` on a terminal somebody has to decide that.

**Where the rest against `-O2` is.** For this, clang lost some of its abilities, one after the other, for the same programs:

| M cycles | `-O2` | without merging functions of the program | and without vectors | Ours | Part of the gap that is merging |
| --- | --- | --- | --- | --- | --- |
| `strings` | 968 | 2,113 | 2,000 | 4,126 | 36% |
| `tail_calls` | 1,860 | 2,742 | 2,540 | 4,479 | 34% |
| `parser` | 993 | 1,217 | 1,214 | 2,142 | 20% |
| `number_loops` | 4,447 | 4,856 | 5,053 | 8,718 | 10% |
| The compiler makes Wasm, one thread | 13,762 | 16,731 | 16,714 | 18,986 | not 57%, but 18% |

- **The last row was read wrongly at first.** Clang could not merge the functions of the collector either in that trial, and our machine code runs with the same collector as C, which clang has merged. With only the functions of the program left apart, it is 14,480 M, and ours needs 18,313 M by now. So for the
  compiler merging is about a fifth of the gap, and the code of single functions the rest. For `strings` and `tail_calls` it stays a third: in `strings`, `is_alnum` calls `in_range` twice for each byte. Our optimizer merges functions too, but stops earlier.
- **Vectors matter little,** at most a tenth of the instructions of the gap in `number_loops`.
- **What is left is in the code of one function.** From a profile (`tools/native/machine_code_profile.py`) and the code at its hot places. None of these was measured alone:
  - The same index was checked three times for one byte of a string: against the length of the string, against the range of 32 bits, and against the length of the array. Now it is twice, see below.
  - A comparison that is put together with `and` became a number first, and then a jump. Now it is one jump.
  - In `tail_calls`, 23% of the ticks are at reads and writes of the stack. Each function in a circle of tail calls saves its registers and loads them again for the next one, one by one. In `strings` it is 4% and in the compiler too, so registers are not where most programs lose.
- **What this says about the next step:** registers in loops can win something in `number_loops` and `tail_calls`. Merging small functions is worth more in some programs, and it would help Wasm and C too. For programs like the compiler, better code in each function is worth most.

**Why the code of one function has more instructions than clang's.** Counted, not from a profile: both sides got a counter at the start of each block, and clang was kept from merging functions. The compiler writes itself as Wasm with 47.7 G instructions of ours in its functions, and with 31.7 G of clang's. `awfy` needs 17.9 G and 10.7 G. A script then removed one cause after another from our code, together with all that only the removed instructions needed. So no instruction counts twice, but what a cause is worth depends on the order.

| Cause | Compiler | `awfy` |
| --- | --- | --- |
| **Instructions that do too little** | **36%** | **32%** |
| - A number is cut to 32 bits that has no more (`mov w1, w1`) | 9% | 16% |
| - A shift is not part of the addition behind it, mostly for the address of an element | 8% | 9% |
| - `and`, `cmp` with 0 and a jump, in place of one jump that looks at a bit or at zero | 7% | 3% |
| - A copy is read where the original is still there | 5% | 3% |
| - A mask is put into a register, and `and` could contain it | 5% | 1% |
| - The address of a global is not part of the load, `mul` and `add` are two | 3% | 0% |
| **A `case` compares with one variant after another.** Clang jumps through a table | **17%** | **2%** |
| **Registers are saved and loaded one by one,** and the room on the stack is made on its own | **16%** | **10%** |
| **Something is known already** | **14%** | **33%** |
| - It was computed on every way to this place | 5% | 9% |
| - A constant is in a register already | 4% | 2% |
| - It was loaded, and nothing can have changed it | 4% | 9% |
| - A check was made before: a length, null, the type of an object | 2% | 13% |
| **A result does not go where it is wanted,** and two fields side by side are not read together | **5%** | **2%** |
| **Left over:** more moves for arguments, a jump back at the end of each loop, numbers that stay in a register during a loop | **11%** | **22%** |

- **To count again:** `tools/native/machine_code_gap.py SOURCE [-- ARG ...]` shows the kinds of instructions on both sides and the functions that differ most, and `--show NAME` the code of a function on both sides with how often each block runs. It is exact and the same each time. For the compiler: `machine_code_gap.py boot/main.tw -- build boot/main.tw -o /tmp/out.wasm`.
- After these steps each kind of instruction is close to its number in clang's code, except for moves. So the causes are the right ones.
- **Few functions matter in `awfy`:** `bubble` has half of the gap. It checks each index twice, against the length of the vector and that of the array, and does so for each of up to six uses of the same two elements. In the compiler no function has more than 6%, and those with the most are in the vectors and dicts of the runtime: `rt_arr__get`, the hashes of strings and numbers, and the search in a dict.
- **Instructions are not time.** Saving registers in pairs wins less time than its share, since two stores next to each other are cheap. The long rows of comparisons in a `case` may win more, since each is a jump that can be guessed wrong. Both have to be measured when they are built.

**How long the code takes to make**, in instructions (`tools/native/machine_code_cost.py`). Ours is a native program that was built from the code generator with `-O2`. All begin where `LinkedModule` is ready. Clang also needs the C, which the C backend writes first:

| | Ours | Write C | clang `-O0` | clang `-O2` |
| --- | --- | --- | --- | --- |
| The whole compiler | 71,597 M | 22,767 M | 328,461 M | 646,342 M |
| Its longest functions | 8,249 M | 2,149 M | 5,644 M | 7,324 M |
| Long random functions, with many variables and very short blocks | 8,704 M | 1,463 M | 5,366 M | 5,434 M |

- **The whole compiler: 4.9 times less than C and `-O0` together,** and 9.3 times less than C and `-O2`.
- **The longest: about as much as C and `-O0` together,** and 1.1 times less than C and `-O2`. More than half of ours is the register allocator. With the random functions, which are even harder, it is more than three quarters, and ours needs 1.3 times as much as C and `-O0`.
- **Where a task can be stopped is decided in the first step now,** and that needs the graph of all calls. This step costs more than it did with the functions alone. That the graph is the reason was not measured.
- **No step gets out of hand with the length any more.** Functions that are four times as long need at most about five times the work, and the script checks that.
- **A function value with a whole state in it is expensive.** `c.steps.any(fn(v) { c.needed[v.id] })` makes a second owner of `c`, so that the next write to each vector in it has to copy. That and other needless copies cost 11% to 13% of the instructions in this table. A profile with callers
  found them (`machine_code_profile.py`). Nearly half of the time still goes into filling new memory, spread over many small vectors.
- What is left is spread evenly: a fifth to a quarter is collecting, and most of the rest reads and changes vectors. Known ways to less, none of them tried: sets of bits for what lives at the start of a block, and fewer and flatter records in `lifetimes.tw`.

**So making the code is cheap for a whole program, and for long functions no better than clang without optimizing.**

The code of `fib` shows a simple step that is left for later: a result is copied to another register and back before the function ends.

## Settled so far

- **No comparison with Cranelift or MIR** (the author, 2026-12-31). Our C backend, with clang's `-O2` and `-O0`, tells enough. A library would need an adapter only to be measured, brings its own rules for calls and stacks, and cannot be told all that we know: to it, a field that never changes is
  memory that anybody may have written. If the trial is slow, the numbers in the papers have to show whether the way or our version of it is the reason.
- **libc stays.** On macOS, only its functions are guaranteed to go on working, not direct system calls.
- **The runtime in C can stay.** `twk` would carry it compiled. Parts can move to Twinkle later, as the collector did.
- **C libraries** in source form still need a C compiler. Installed ones only have to be linked.

## Open

- Is it one backend for development, or the only native one some day?
- How do we test it: all programs of the native tests and the random programs, compared with C and Wasm?

## Name, and where processors and systems belong

It is called the **native code generator**. "Native backend" would not say which one is meant, since the C backend makes native programs too.

Processor and system are two questions, and most of the code should know neither:

| Part | Knows | Contains |
| --- | --- | --- |
| Shared | nothing of both | SSA, the optimizer, how long values live, linear scan |
| Processor: arm64, x86-64 | instructions and registers | patterns for instructions, their bytes, which registers there are |
| System: macOS, Linux | program files | Mach-O with its signature, ELF, tables for stack traces, how symbols are called |
| Both together | how C is called | which registers and stack places C functions expect |

- **Calls of C need both.** On arm64, macOS passes the arguments of functions like `printf` in another way than Linux, and keeps one register (`x18`) for itself. So this is a small table for each pair, and not a part of either.
- **Between Twinkle functions the convention is ours,** and only depends on the processor.
- **Files, network and tasks stay in the runtime,** behind the POSIX calls that it uses today. The code generator knows nothing of them. Only switching between stacks has a few instructions for each processor, as today.
- A target is a value with a processor and a system, and each place that differs is a `case` over all of them. So a new one is a compile error wherever something is missing.

A code generator for one function only reads what all share: layouts, signatures, addresses of the runtime. So functions can be compiled on all cores without locks, and one short step at the end puts them together.

## Contracts

The types are in `boot/compiler/codegen/native/`. A slice of the generator goes through all of them: functions of numbers, with loops, calls and calls at the end, for arm64 on macOS. Nothing in `twk` uses it yet.

    LinkedModule -> ssa.Function -> Selected<I> -> Allocated<I> -> Piece -> memory or file
                    shared          processor      shared          processor  system

| Step | File | Checked by |
| --- | --- | --- |
| SSA from the variables and nested blocks | `make_ssa.tw`, `unused.tw` | `check_ssa.tw`, an evaluator in the tests, Wasm |
| Instructions, from the end to the start | `arm64/select.tw` | running them |
| How long values live, registers, moves | `lifetimes.tw`, `registers.tw`, `moves.tw` | `check_registers.tw`, which follows each value to each read |
| Bytes | `arm64/encode.tw` | words that clang's assembler gave |
| Functions next to each other | `place.tw` | running them |

- **It begins at `LinkedModule`,** as C does. Collector, vectors, dicts and strings are in there with the program, so a single way compiles all of them. What an object looks like and which fields never change is known there.
- **It makes its own SSA** from the variables and nested blocks of `LinkedModule`. So the trials do not wait for SSA in the optimizer (stage 1), which stays worthwhile for all backends.
- **A processor is a record of functions** (`processor.tw`) with a type of its own for instructions. The register allocator only asks what an instruction reads, writes and destroys, so there is one for all processors.
- **A finished function is a `Piece`:** bytes, the places that need an address, and those that a call returns to. It knows others only by name, so all cores can work at the same time, and only the last step knows whether it goes into memory or a file.

`tools/native/machine_code_check.py` runs the code from memory and compares with Wasm and C. `tools/native_codegen_mistakes.py` puts mistakes into the generator, which the tests have to notice.

All `machine_code_*` checks are parts of `make native-test` (`tools/native/run_all.py`), which says `NOT RUN` where there is no macOS on arm64. `make machine-code-mistakes` takes long and is run by hand. `make mistakes-test` looks whether all scripts with mistakes still find the texts that they change, since a formatter or a merge can take one away without notice.

### What the slice changed

| Change | Why |
| --- | --- |
| Only `Go` hands values over. A block behind a `Branch` or `Choose` has no parameters and no other way into it | Moves on the way between two blocks need a place. If both ends have several ways, there is none, and a later step would have to add blocks and change jumps inside of instructions. Nested code gives such blocks by itself |
| The order of blocks is part of the contract: a loop in one piece, and each block behind one that leads to it | One pass over the blocks for lifetimes only works that way |
| Division and conversion of floats never trap in SSA. `make_ssa` checks the operands with a branch to a block that ends with `Trap` and a reason | On arm64 a division by 0 gives 0, on x86-64 it is a signal. A branch is the same everywhere, and goes away where the divisor is known |
| `Trap` is an end of a block, and each block has a `span` for its end | Traps and calls at the end need a place in stack traces |
| `Convert`, `Either` and comparisons without sign were added | Wasm has them, and nothing else could stand for them |
| **`Together`: moves at the same time are a step of their own**, next to instructions | Arguments and results of calls can exchange places just like the values of a loop. The allocator orders all of them in one way |
| A block says how it ends: `Goes`, `Splits` or `Leaves` | The allocator has to put moves in front of the last jump. It cannot find that jump in instructions that it does not know |
| `Copy`, `Save` and `Load` are steps of the allocated code. `move`, `save` and `load` of the processor are gone | The check can follow values without asking the processor, and only the encoder knows how such a step is written |
| `scratch`: two registers of each class that are never given away | Moves in a circle need one, and from the stack to the stack the second one, at the same time |
| `survives_call` is gone | Nobody asked. `destroys` of the call says it, and the order in `free` says what to take first |
| `changes`, for registers that are read and written as one | Instructions with a result in the place of an operand |
| `with_registers` gets the number of a wanted register and gives a real one | Fixed registers cannot be changed by mistake |
| `select` can say that it has no instructions for something | A clear error instead of wrong code |
| `Reference` and `Int64` are different kinds, and only `AsAddress` and `AsReference` go from one to the other | Room for an object is a number until the object is in it. The checker notices code that calculates with a reference |
| `LastOfStack` is an operation | What the runtime keeps for each thread lies at the end of its stack, which is found from the stack pointer. It depends on the processor how |
| Reasons for `Trap` have a function of the runtime each | A trap is a call that never comes back, with the message of the runtime. The function gets a frame first, so that a trace can have it |
| `place` gets the list of variables, and `Placed` says where the addresses of C functions go | Globals are 8 bytes each on pages behind the code. Each function of C that is called gets a jump there, since a call reaches only 128 MB |
| `far_jump` of the processor | What such a jump looks like |
| `Closure` holds a value, and `Call` of arm64 goes to a name or to a register | The address of the function must not be where an argument goes. On arm64 it is always `x8`, which has no other meaning in a call |
| `CountOnes` | Dicts count bits. arm64 only does that with the registers for floats |
| Constants have places behind the code, next to the variables | Strings and arrays are made from them |
| `fill` of the processor puts an address into the bytes | How a distance is written into a call is part of the instruction, and not of memory or file |
| `Piece` has `calls` and `frame` in place of `lines`, and the processor has a `unit` | A trace only asks where a call was made, and whether a function had its frame yet when the stack ran out. All other lines would be for a debugger |
| `whole_program` gets what to do with each function | The SSA form of all functions at the same time takes much memory, and nobody needs more than one |

### What we know now

- **`Processor<I>` as a record reads well.** `I` appears in the signatures of the shared part and nowhere else, `compile_for` is the only place that joins the two, and tests take registers away from a processor by changing `free`. The price is
  that `operands` and `with_registers` go through the same instructions twice and have to agree. A test compares them for each instruction. Variants that stand for all instructions with the same registers keep both short. If that
  gets too much, the shared part could own the lists of registers, and `I` would only be the name of the operation. Then the encoder would have to trust that the lists have the right length.
- **The allocator needs little that the types did not give:** the ends of blocks, moves at the same time, scratch registers, and `changes`.
- **Saving a value once, where it is made, makes the allocator simple.** A value of SSA never changes, so its place on the stack stays right. A register can be given up anywhere, also between what an instruction reads and writes, and without code
  on the ways between blocks. Only coming back needs a `Load`. The price is a `Save` on ways that never needed it, above all in loops.
- **Fixed registers of calls fit without a special case.** A real register has lifetimes like a value, from the move into it to the call, and what a call destroys is a lifetime of one position. Values that live across a call get another register or the stack by themselves.
  A value also asks for the register that it is moved to or comes from, so most of these moves disappear.
- **Instructions of two addresses (x86-64)** work as `Together([a -> d])` and then the instruction with `d` in `changes`. `movk` of arm64 is one of these, so this is tried. The allocator gives `d` the register of `a` if that ends there. `idiv`, which takes and gives `rax` and `rdx`,
  can be written like a call, with fixed registers and moves on both sides. Only one thing is refused with an error: an instruction that destroys registers and also changes one that is not fixed, if no other register is left.
  Two scratch registers of each class are more of a loss there than on arm64. `xchg` could save one.
- **Our convention is that of C,** for up to eight arguments of each class. So C and Twinkle could call each other without anything in between. A register that is not in `free` is never used, which is how the state of the runtime gets its own (`x28`). More arguments are an error so far.
- **`Void` is a value in `LinkedModule`,** a small number in place of a reference. So functions of numbers have one too, although nobody reads it.
- **Every call that `LinkedModule` marks as `return_call` gives up its frame,** whatever its parameters are, since arguments are in registers. Not marked is the call of another function at the end of a body without `return`:
  [the language](../spec.md#79-calls-that-give-up-the-frame) keeps that frame, for Wasm and C as well.

Seen in the code, for stage 2:

- Constants are made again in each round of a loop, and `x * 1 + 0` of `for i in 0..n` is calculated. The second one belongs into the optimizer, for all backends.
- A jump back can load a value into a register that is given up before anybody reads it.
- The blocks of traps are in the middle of the code.

### What of the runtime depends on the program

**One compiled runtime takes the tables of another program,** without a change in its files. `tools/native/machine_code/program.c` does it for the tests: types, globals and addresses of C functions come from a list, the collector is compiled once.

- **The `.c` files of the runtime know nothing of a program** but these names, which the linker connects: the table of types with its length and their names, the list of globals, the tables for traces, and the function to run. One compiled runtime could get them from memory. They are
  constants there. `tables.c` has them as variables instead, which are filled in before `tw_main`.
- **The ids of the runtime's own types come first** and are the same in each program.
- **The functions of the host and of strings are in headers,** which make strings, arrays and enums. So the four types that they use have the same ids in every program, in the order of one list in `boot/compiler/codegen/c/type_ids.tw`. `runtime.c` in `tools/native/machine_code` compiles the
  headers once, with the types as the compiler writes them for C, and gives each function a name in a table.
- **Where things are is compared before anything runs:** clang compiles a file with the types of a program and what the code generator believes about each field (`boot/tests/make_runtime_types.tw`). The runtime compares the places in the state of a task when it gets the code.
- **What `twinkle.h` puts in place of a call** (allocation, checks, casts, access to fields) is no part of a compiled runtime at all. Our own code has to do the same.

### What our code has to guarantee to the collector

The rules are those of the C backend (see "Allocation" in `tools/native/twinkle.h`). There is no table of live values. The collector looks through the whole stack and all registers, and an object that it finds this way stays where it is.

1. **A reference that is needed later is in a register or on the stack as it is:** the address of the object or one inside of it, never only one outside, and never changed or packed. The register allocator does that by itself, since it only copies whole values. It also holds in the
   middle of `Together`: a move copies before the old place is written, and the scratch registers are registers too.
2. **An object is complete before anything else is allocated.** So its fields are operands before there is room for it, and nothing between the room and the last field can start a collection.
3. **The collector knows the size and the references of each type, and each global with a reference.**
4. **Whoever writes to an object has its address in a register** until then. What it calculates from it for one instruction does not matter.

Rule 1 forbids something for later: a loop over an array may not keep only an address that runs past the end, or that starts in front of the first element. The object itself has to stay a value as long as that.

`machine_code_check.py` runs everything with a collection at each allocation, with moving objects, and with free memory written over. Its mistakes hide references on purpose, for example by turning around the bits of what is on the stack, and only the collections notice those.

### Arrays, strings, closures and dicts

All of these are functions of the program, except for a handful of instructions for arrays. So with arrays and calls of values, nearly the whole of the runtime that is in Twinkle goes through.

- **In place:** the length, reading and writing an element with its check, and new arrays with a known length. An element is read from the reference plus the index, which is an address inside of the object, so the collector finds the array by that alone.
- **As calls of C:** filling, copying, and arrays from constants, in `runtime.c`. They get the size of an element and not its type. An element goes there as 64 bits, and that of a reference is its address, so it still keeps its object alive.
- **Functions that have a version in C** (`boot/compiler/codegen/c/versions.tw`) are called there, by the same list as in the C backend. So are those of the host. Calls of C libraries are an error so far.
- **What each task has for itself** is in its state at the end of the stack.
- **A call of C at the end of a function gives the frame back later than the C backend does.** Functions of C are in no cycle, so no stack grows from that.

`array_instructions.tw` in `boot/tests/helpers` has each instruction for each kind of element with every wrong index, because the prelude checks before the instruction does, and no program in Twinkle gets to these traps.

### What tasks share

`boot/compiler/codegen/native/shared.tw` decides like the C backend which order a read or write needs, and arm64 has one instruction for each:

| In C | In SSA | On arm64 |
|---|---|---|
| `TW_FIELD`, `TW_AT`, `TW_SHARED_FIELD`, `TW_SHARED_AT`, `TW_SHARED` | `Read` | `ldr`. A reader only follows the address that it has read, and the processor keeps that order. |
| `TW_SET_FIELD`, `TW_SET_AT`, `TW_SET_SHARED_NUMBER` | `Write` | `str` |
| `TW_CHANGE_SHARED_NUMBER` | `Read`, a branch, `Write` | `ldr`, and `str` only if it is another number |
| `TW_PUBLISH`, `TW_PUBLISH_IN_FIELD`, `TW_PUBLISH_AT` (release) | `Publish` | `stlr`. `TW_PUBLISH_IN_FIELD` also in programs without tasks, for the threads of the collector. |
| `TW_LOAD_CELL` (one order for all) | `ReadCell` | `ldar` |
| `TW_STORE_CELL` (the same) | `WriteCell` | `stlr`, which a later `ldar` waits for |
| `TW_SWAP_FIELD`, `TW_SWAP_AT` (the same) | `Swap` | `casal`, and a comparison of what was there |

These instructions take an address without an offset, so there is an addition before them, and floats go through a general register. They are operations of their own in SSA, and not a property of `Read` and `Write`: nothing that is allowed to
move or leave out an ordinary read or write can take one of them for that by mistake.

An access that is too weak may never go wrong on the machine that runs the tests. So `native_shared_suite` does not run anything: it goes through each time at which a field, element or global can change, each type, and programs with and without tasks,
takes the name of the macro out of the C for the same function, and compares the instructions with this table.

### More arguments than registers

The first eight of each class are in registers like in C, and all others have 8 bytes each on the stack. **The callee takes them away.** So a function can go on at its end with any other one, also if that one needs more room for arguments than it has
itself: the new arguments are moved up over the frame, to end where its own ended. `Return` and `TailCall` say how many bytes the function got, and `Call` how many it hands over, since the room at the bottom of the frame is gone behind a call and has to be taken
again. A function in C with more arguments than registers is refused: C packs them on macOS, and none of the runtime needs that.

### Whole programs

`boot/compiler/codegen/native/program.tw` takes everything the linker gives for a program, and says all that is missing at once. The compiler itself goes through: from memory, on several threads, it checks and compiles its own source with the same output as the usual one.

- **Where a task can be stopped.** The same function puts the checks into the program as for the C backend, and `Check` reads one byte of the task's state. If somebody has asked, a small piece of code saves all registers on the stack, where the collector finds references, and calls the runtime. So a check
  costs nothing else in registers. A loop with a counter is divided into pieces as in C, with one check for each piece.
- **Programs whose tasks nobody can stop are refused:** those that were not compiled for a native build. They could wait forever for a collection.
- **Linear memory** (`memory.tw`): each access compares its end with the size, and the address counts as a number without a sign.
- **An array with many elements** gets a new address from time to time, since an instruction only reaches so far from one. Its constants are made one at a time, and not all before the first is written.

These programs are compared by `machine_code_programs.py` (as usual, with collections, with moving objects) and `machine_code_tasks.py` (every kind of loop has to give others a turn, random orders of turns, eight threads). `tools/native/machine_code/twk` stands for `twk run`, so that
`tools/program_fuzz` can use it.

### The end of the stack

Our code does not look for it, like C from the C backend. In front of each stack is a guard of 16 MB, and whoever touches it ends its task with "stack overflow" (`tools/native/twinkle_stacks.c`). That works for our frames without a change: the handler finds the stack from the stack
pointer, and the trace follows the saved `x29`. The only condition is that no frame is larger than the guard. Ours end with an error of the code generator far below that.

### Stack traces

An error prints the same text as on Wasm and through C. `boot/compiler/codegen/native/traces.tw` writes the two tables that a program in C has as well, and the same program shows them, `boot/native_trace_renderer.tw`. So the runtime did not have to change.

- **From an address to a call:** the encoder notes the place behind each call, with where in the source it was made. That includes the checks whether a task should stop and the calls that end the program with an error. Through C, `twk` has to find this in the assembly of clang.
- **From a call to the source:** where the C backend has a line of C, we have a number that grows by one when the place in the source changes. `lib/debug/native_positions.tw` does not notice the difference.
- **Both are behind the constants of the code,** and each table of calls knows its functions by the distance from itself. So they can go into memory or a file as they are.
- **The runtime wants the positions as an array with a name,** which the linker gives it. A program in memory has none, so `tools/native/machine_code/tables.c` keeps room for them and copies them there. A pointer in the runtime would do without the copy.
- **A function that our optimizer has put into another one** has no line of its own, as on Wasm.

For the compiler the tables are 1.0 MB behind 11.9 MB of code. Making them costs nothing that can be seen among all else.

`tools/native/machine_code_traces.py` compares all errors of `trace_check.py` with Wasm: in closures, tasks, the prelude, at the top level, in functions that call each other at their end, when the stack or the memory runs out, and without the source.

### To fix in the C backend

Found on the way. After the present round is merged:

- **`tw_cast_none` lets null through** also where the cast does not allow null, and Wasm traps there. `cast` in `boot/compiler/codegen/c/instructions.tw` does not pass on `nullable`. The compiler never makes such a cast today.
- **A field `WhileRead` with the type `Anyref` is not published,** since `writing` in `boot/compiler/codegen/c/instructions.tw` only looks for `.Ref`. No type of the compiler has such a field today. Our code publishes it.

### Still missing

Calls of C libraries, `twk test` (which also needs something before each call that others can notice, `TW_OUTSIDE_CALL`), `call_indirect` and `f64.reinterpret_i32`, which the compiler never writes, and data for a debugger. All of these but the last are an error that names what is missing.
`twk run` does not use any of this yet.

## Later: code that is added to a running program

Not part of the stages. These become practical because a function is a piece of its own that knows others by name, and because code can go into memory. Through C, each piece would have to go through clang and be loaded as a library, which needs a C
compiler and takes too long to do while somebody waits.

- **A REPL** at the full speed of compiled code.
- **Hot reload:** a function changes while the program runs, as long as the types stay the same. Open: what happens to calls that are still running, and to closures that exist already.
- **Compiling a function when it is first called,** through a stub that puts the address in place. Only if the trials show that generating code takes a noticeable part of the start.
- **Two levels:** quick code first, better code in the background for what runs often. After stage 7, if at all.
- **Writing a program file from a running session,** for example what was defined in a REPL. The pieces are the same as for `twk build`.
- **Values in the file:** tables that are computed while building, and are there when the program starts.
- **A running program that is paused, saved, and goes on later or elsewhere.** The stack would have to be readable: which values are alive at each call, and where. The register allocator knows that, but nothing keeps it today, because the
  collector looks through the whole stack. Open files, connections and C libraries cannot be saved.

Optimizing by watching the program, as V8 does, would give little: types are known before the start, and generic functions have a version for each type. What is left is which calls are worth inlining.

To begin with, everything is compiled before the program starts.

## The first version

Agreed with the author as good enough for an early version. Each part is a known method, and the simple one of its kind:

1. **SSA in our optimizer,** with inlining and the simple cleanup measured above.
2. **Greedy instruction selection.** Take the largest pattern that fits, with a handful of patterns: a comparison with its branch, an address with its load or store, constants inside of instructions.
3. **Linear scan for registers, directly on SSA.** Most of the care goes here.

The guess is 50 to 70% of the speed of clang's `-O2`. No paper below measures this combination against LLVM, so stage 2 has to.

**Two things that were better in clang's code, now in ours too** (January 1, 2027). Counted one after the other:

- **An index is compared once with the length, without a sign.** A negative number is a very large one then, so `0 <= i and i < len` is one comparison, and nobody has to ask after it whether the number fits into 32 bits. This is in the shared emitter (`codegen/emit/arrays.tw`), so Wasm and C have it
  as well. Instructions of our machine code: `strings` 15.0% less, `tail_calls` 7.8%, the compiler 3.6%, `string_search` 3.4%, `parser` 3.1%, all others 0.4 to 1.8%. On V8 `strings` has 15% less, `tail_calls` 8% and `parser` 2.5%.
- **A comparison that decides about a jump does not become a number first.** `known_branches.tw` finds blocks that only ask for a condition which is already decided on the way there, and leads each way on. What is left of `and` and `or` becomes `ccmp`: the second comparison only counts if the first one was true.
  And where the next block does nothing, the opposite condition saves a second jump. All together: `strings` and `awfy` 5.9% less, `number_loops` 4.6%, `calls` 3.6%, `parser` 3.0%, the compiler 2.8%, all others 1.0 to 2.7%. The code is 2% shorter. Making that of the compiler takes 1.6% more
  instructions.

In a small loop that counts words, both together save 23% of the instructions. Clang's code still has far fewer there. Most of the rest are the two calls of `in_range` for each byte, and the length that is read again each time.

## Better registers in loops

**Tried on January 1, 2027, and not kept.** A test confirmed what reading had suggested: the allocator does not know about loops when it decides who gives up a register. A value that is read at the start of a loop looks unused until behind the loop. So it went to the stack in each round,
while values that are only used behind the loop kept their registers. Three remedies, and each did for its own test what it should:

1. **A wish for a register at the end of each loop,** for each value that the loop needs. Who is only needed behind the loop gives up first.
2. **Giving up in front of the loop** and not in its middle. Otherwise the jump back has to bring the value into its register each time.
3. **Coming back in front of the loop,** for a value that had to go to the stack before.

Counted alone and together, for all programs in `examples/performance/native` and the compiler checking itself: **none of them changes the instructions that run by more than noise,** which is some tenths of a percent up or down, and up to 0.9% where hashes are random. The code has as many bytes as before. The reason is that nearly no
loop of a real program has more values than registers. Arm64 has 25 that can be given away.

**The same with as many registers as x86-64 has** (12 general ones and 14 for floats): the programs need up to 4% more instructions, the compiler 1%. The three remedies together win up to 1% in `sorting` and `number_loops`, and nothing elsewhere. So this is no reason to build them for x86-64 either.
[Braun and Hack (2009)](https://doi.org/10.1007/978-3-642-00722-4_13) have another algorithm for the same loss, so it is not worth it for the same reason. The first two remedies are from [Wimmer and Mössenböck (2005)](https://doi.org/10.1145/1064979.1064998), who won 4% on average.

**The check of registers** could go backwards and only keep what is still needed, as in [Rideau, Leroy, 2010](https://doi.org/10.1007/978-3-642-11970-5_13). Its sets then grow with how long values live and not with the length of the function. That is only of interest if the check should
run in ordinary builds, or is too slow for long functions.

## Merging small functions into their callers

**Not built.** Clang does this for the C backend. For `strings` and `tail_calls` it explains a third of the gap between ours and `-O2`, for the compiler about a fifth. This is what it would take, and what each kind of function is worth.

**What we have already** is `boot/compiler/opt/inline.tw`, which works on ANF for all backends. It copies a function of at most 16 operations without a loop, closure or deferred code. It leaves most calls alone, for these reasons:

- **Outside of loops** it only copies functions of up to 3 operations on an unboxed vector. A call in a function without a loop counts as outside, also if that function is called from a loop somewhere else.
- **At most three deep.** In `count_words`, `is_alnum` calls `is_alpha`, that `is_upper`, and that `in_range`. The last one is too deep, so it stays a call, twice for each byte.
- **A function with a match or an early return** is only copied where that saves a record. The reason in the file is that the engine merges such functions itself. That holds for V8, and clang does it for C. Nobody does it for our machine code.
- **A function gains at most 256 operations.**

**Counted with changed limits,** as a trial that is not in the code. Instructions of our machine code against now, and for the compiler the size of its code and the instructions to get from its source to the code:

| | `strings` | `tail_calls` | `records` | `calls` | Compiler checks its source | Its code | To make it |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Six deep | -4.9% | 0 | 0 | 0 | -0.4% | 0 | -0.4% |
| Outside of loops, up to 4 operations | 0 | -15.1% | -0.8% | -0.2% | -1.4% | +4.2% | +5.9% |
| Outside of loops, up to 8 | 0 | -15.1% | -1.3% | -3.4% | -1.5% | +7.1% | +10.0% |
| Outside of loops, up to 16 | 0 | -15.1% | -11.1% | -4.7% | -1.7% | +8.9% | +14.2% |
| Six deep, and up to 8 | -4.9% | -15.1% | -1.3% | -2.4% | -1.9% | +7.1% | +9.9% |

All other programs change by less than 2%. Six deep is not free either: `awfy` gets 6% more code, and 12% more work to make it. Functions with a match or an early return were still left alone in all rows.

- **Larger limits alone do not close the gap for the compiler.** They win 2% of its instructions and cost 10% more work before it starts. For `twk run` of a short program that is a loss.
- **What clang wins there comes from something that these rows do not have:** the functions of vectors and dicts. The next table shows that.

**What clang gains with each kind of function.** All functions of the program were marked so that clang merges none of them, and then all but one kind. The numbers are the instructions against no merging at all, on January 1, 2027. The functions of the C runtime and of the collector were merged in every
row, as they are for our machine code. The kinds are those that `inline.tw` knows, after it has done its work. "Others" are what the compiler and the runtime add: strings, the entries of closures, comparisons of records.

| | `strings` | `tail_calls` | `records` | `parser` | `awfy` | `calls` | Compiler checks its source | It makes Wasm |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Without a loop, a match or an early return | -27.6% | -18.1% | -13.1% | -0.1% | -1.4% | -2.6% | -1.8% | -0.4% |
| With a match or an early return | 0 | -11.3% | -13.2% | -1.8% | -0.2% | -0.1% | -0.6% | -1.1% |
| With a loop | -5.0% | 0 | -0.9% | 0 | -0.2% | -0.4% | +0.2% | -1.1% |
| Vectors and dicts | -1.2% | -1.0% | -1.2% | -8.8% | -12.2% | -3.0% | -3.7% | -3.9% |
| Others | -16.0% | -4.2% | +0.1% | -1.5% | -0.2% | 0 | -0.6% | -0.3% |
| All | -46.5% | -32.6% | -30.4% | -12.1% | -17.5% | -7.0% | -6.6% | -5.8% |

- **For programs like the compiler, `parser` and `awfy`, it is the functions of vectors and dicts:** more than half of what merging wins there, and nearly all of it in cycles. ANF never sees them, since they are made as Wasm in `codegen/runtime` and only come in when the program is linked.
- **Functions with a match or an early return matter for two of these programs only,** `tail_calls` and `records`, and there as much as the plain ones or somewhat less.
- **Plain functions still have much to give in small programs.** `inline.tw` leaves them alone because of its limits, as in the table before.
- For the compiler all of it together is 6% to 7%. So merging is no large step there, whatever the kind.

**Where it belongs:**

- **In our optimizer on ANF, for small functions of the program.** It is there already, and what is known about the variables helps the steps behind it. All backends get it. For Wasm and C it may win little, since V8 and clang do the same later, and it makes their input longer. So the limits may have to
  depend on the backend. That is a number for each and not a second mechanism.
- **On `LinkedModule` or SSA, before machine code, for the functions of vectors and dicts.** Only there are they visible. On SSA the arguments become the parameters of the first block, and each return a jump to the block behind the call. The call has to keep its place in the source for stack traces, and a
  function in place still has to show up in them. Merged functions also have to keep the check whether a task should stop.

**What to do first, if at all:** the functions of vectors and dicts, on `LinkedModule` or SSA. And then a choice by what a call costs and not by size alone: a function with one caller makes the code no longer, and a call that hardly ever runs, such as one that ends in an
error, should stay.

## The memory it takes to make code

**Functions are finished one by one.** `whole_program` gets a function that makes something from the SSA form of each of them, and calls it right behind `make_ssa`. For machine code that is `compile`, which chooses instructions, gives out registers and writes bytes. So only the SSA form of one
function for each task is in use. Tests give `whole_program` a function that changes nothing and get the SSA form of all. An error in one function does not keep the others from being tried, so all problems are still said at once.

For the code of the compiler, on January 1, 2027. The bytes are the same as before, with one thread and with several:

| | Before | Now, one thread | Now, ten threads |
| --- | --- | --- | --- |
| Highest point of the process, with the usual limit for the heap | 2.73 GB | 2.19 GB | 2.25 GB |
| In use, at most after a collection | 658 MB | 306 MB | 423 MB |
| Smallest limit for the heap that is enough | between 800 and 1000 MB | between 500 and 600 MB | between 500 and 600 MB |
| Instructions | 117,700 M | 109,400 M | 113,200 M |

**What is left at the highest point is garbage** that no collection has looked for yet. The collector lets a program make much before it starts again, a choice of time against memory for all programs. A limit changes that choice (one thread):

| `TW_HEAP_MB` | Highest point | Instructions |
| --- | --- | --- |
| The usual one, 12 GB | 2.19 GB | 109,400 M |
| 1500 | 1.71 GB | 111,800 M |
| 1000 | 1.16 GB | 143,000 M |
| 600 | 0.71 GB | 180,100 M |

For comparison, the compiler that C makes needs 1.28 GB at its highest point to write Wasm of its own source. So less is only to be had with less garbage: new arrays alone were 11.2 GB before the copies were removed. Fewer small vectors help here, and also with time. The other way is another choice in the collector.

`LinkedModule` stays until the last function is done, since the tasks share it. It is the largest part of what is in use now, 269 MB.

## What the papers say

- **[TPDE](https://arxiv.org/abs/2505.22610)** (Schwarz, Kamm, Engelke, 2025) selects instructions, assigns registers and writes the bytes in one pass over SSA. For code that was already optimized, on ARM, it compiles 80 times
  faster than the backend of LLVM `-O1`, and the programs take 1.77 times as long. The authors blame mainly LLVM's better registers and instruction selection. So one pass alone is not enough for our goal.
- **[Near-optimal instruction selection on DAGs](https://doi.org/10.1145/1356058.1356065)** (Koes, Goldstein, 2008) finds the best choice in 99.7% of the cases where it is known. Against the greedy selector that LLVM had then, the
  final code is only 1.2% smaller on average. That is size on x86, not speed, but it is why we begin with the greedy way.
- **[Survey on instruction selection](https://arxiv.org/abs/1306.4898)** (Hjort Blindell, 2013), read in parts. The way of Davidson and Fraser, which GCC uses in a variant, is simple too: translate each operation naively, then combine
  neighbouring instructions. An alternative if patterns become too many.
- **[Linear scan register allocation on SSA form](https://doi.org/10.1145/1772954.1772979)** (Wimmer, Franz, 2010): on SSA, finding out how long values live needs no data flow analysis, and SSA is resolved together with the moves that linear scan
  inserts anyway. In the client compiler of HotSpot, the backend became 13 to 19% faster, with equally good code. It wants all blocks of a loop next to each other. Loops with several entrances need special care there; Twinkle has no
  `goto`, so they do not occur.
- **[Copy-and-patch](https://doi.org/10.1145/3485513)** (Xu, Kjolstad, 2021) glues prepared pieces of machine code together. Not for us: the pieces have to be made with clang, and the speed depends on the programs. It was 14% faster than
  LLVM `-O0` for database queries in that paper, and 2.4 times slower in the measurements of TPDE.
- **[QBE](https://c9x.me/compile/)**, a small backend, has the goal of 70% of the performance in 10% of the code. That is its goal, not a measurement of ours.

Still to look up before it is relied on: ANF and SSA as the same thing, and how Go and OCaml do it. Building SSA without dominance frontiers has turned out to need no paper: the nesting says where values meet.
