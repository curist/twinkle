# A native code generator: outline and roadmap

**Status: built for macOS with arm64, as far as `twk run` and `twk test` need it.** A native `twk` there runs programs and tests [from memory](../design/running-from-memory.md) with it. Calls of C libraries,
program files, Linux and x86-64 are still to do, see the [roadmap](#roadmap).

**Decided by the author on January 1, 2027: the native `twk` is the canonical one, and `twk build` uses our own generator by default** once it covers macOS and Linux. Wasm and clang are then behind flags. Until then `twk build` stays as it is.

## What it is for

The whole way from source to a running program would be ours: no clang, no zig, no library in another language. `twk` runs programs and tests natively on a
machine without a C compiler ([on macOS it does](../design/running-from-memory.md)), and will build in much less time. Most of the time of a complete native build is spent inside
clang, on optimizing and on producing machine code. No change of our C can make that part fast.

**Original forecast for the trial**

Our code will probably run slower than that of clang, above all because clang inlines the small functions of the runtime and cleans up after that. So clang stays for the fastest
final program, behind a flag.

**What counts, in this order** (the author, 2026-12-31):

1. **`twk run` without a C compiler,** from memory. With that the work has reached its goal.
2. As a bonus: fast code.
3. As a bonus: a program file on disk.

Everything else is an [extended goal](#later-code-that-is-added-to-a-running-program), and nothing in the contracts prepares for it now. We work as with the C backend: first it has to work and be correct, and then it gets faster step by step, each
measured. No stage works on speed before its results are right.

**Performance goal adopted on January 1, 2027.** [Beat LLVM `-O2` on the native suite](../design/native-policies.md#performance-goal)
while keeping `twk run` fast. The [research brief](../design/native-policies.md#brief-for-the-agent)
leaves the choice of approach to the agent. The first version's forecast describes where we expected to start.
The [early measurements](#first-numbers) below predate subsequent optimizations.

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

Sizes are relative to each other. Each stage is of use or tells us something.

**Where we are:** stages 2 to 4 are done, and the author has decided to go on. Of stage 5, `twk run` and `twk test` are done, program files and C libraries are not. Inlining and other steps of stage 7 came earlier, as did some facts about values that stage 1 is about.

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
| 8 | **Our generator becomes the default of `twk build`,** when it can do on macOS and Linux all that a program may need. Wasm and clang each get a flag. Clang stays for the fastest and smallest programs, and for C files of a project | S | `run`, `test` and `build` by one generator | |

- **Stage 1 pays for itself.** It is worth doing even if nothing follows.
- **Stage 1 does not begin at zero.** Until December 2026 there was a control-flow graph beside ANF, for the ownership analysis. It already gave parameters to the blocks where branches and loops meet, for the values that need it. See `boot/compiler/cfg.tw` before
  commit `cecd6327`, and [its design](sound-uniqueness/analysis/cfg-ownership-ir.md). No code was generated from it.
- **SSA can stay in the tree of ANF** (proposal). Wasm wants nested blocks, and without `goto` the nesting says where values meet. A flat list of blocks with jumps is only made for machine code, at the end.
- **The C backend is what we compare with,** in results and in numbers (the author, 2026-12-31). For every program there is a second result to compare with, down to the message of a trap. The C backend had only Wasm for that.
- **`twk run` runs from memory and compiles each time** (the author, 2026-12-31). No file, no signature, no store that has to notice what changed. `twk build` writes the same code into a program file.
  - **Compiling each time is what happens today:** Twinkle and C of an unchanged program are made again, and only clang's part comes from the store. On a busy machine an unchanged small program took 0.14 s that way.
  - **One code generator.** Only the last step differs: put the pieces and addresses into memory, or into a file. The native tests run both ways, so that they cannot drift apart.
  - **The program needs memory of its own,** since the collector and the scheduler of the compiler are already at work in theirs. So `twk` starts itself again in the same process, with the finished code as an open file. The first proposal was to split at the
    start and let one half compile. [Running from memory](../design/running-from-memory.md) compares the two, and has the whole design: what `twk` carries, what goes through C meanwhile, and in which steps.
  - **macOS allows it, and it starts much faster than a file** (trial of 2026-12-31, `tools/native/trials/code_in_memory.c`, macOS 27 on arm64, a busy machine):
    - Memory with `MAP_JIT` works in a plain program, on several threads, and in the process that waited while the other half made the code.
    - A release with Apple's hardened runtime needs the entitlement `com.apple.security.cs.allow-jit`. Without it `mmap` refuses. With it all works, signed on this machine. A notarized release was not tried.
    - Writing first and `mprotect` afterwards works only without the hardened runtime, so it is no way for us.
    - 1 MB of code was in place after less than 0.5 ms. Starting a new program file took 220 ms the first time and 8 ms the second, and signing it with `codesign` 38 ms.
    - Linux was not tried.
  - **The runtime inside of `twk` takes the tables of another program,** see [what depends on the program](#what-of-the-runtime-depends-on-the-program).
  - **To find out in stage 5:** how installed C libraries are found and called, which [needs a design of its own](../design/running-from-memory.md#c-libraries). `twk test` goes the same way as `twk run`, and starts `twk` as another process.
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

**The same again after better instructions** (January 1, 2027, quiet machine, least of three), with the first round next to it. What changed is in the table of causes below:

| | Time, ours / `-O2` | before | ours / V8 | before | M cycles, ours | `-O2` | V8 | M instructions, ours | before |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `vector_updates` | 1.67 | 1.73 | 1.22 | 1.26 | 1,915 | 1,216 | 1,913 | 8,799 | 10,231 |
| `dict_updates_int` | 1.54 | 1.65 | 1.09 | 1.17 | 1,422 | 1,045 | 1,678 | 5,277 | 6,447 |
| `dict_updates_string` | 1.45 | 1.66 | 1.12 | 1.30 | 1,938 | 1,391 | 2,074 | 7,334 | 9,631 |
| `records` | 1.69 | 1.76 | 1.66 | 1.72 | 1,405 | 836 | 1,016 | 6,977 | 7,432 |
| `number_loops` | 1.97 | 2.15 | 1.52 | 1.65 | 8,126 | 4,499 | 5,796 | 37,125 | 51,830 |
| `sorting` | 1.51 | 1.58 | 1.46 | 1.53 | 2,835 | 1,953 | 2,277 | 8,940 | 10,920 |
| `dicts` | 1.61 | 1.89 | 1.52 | 1.76 | 1,674 | 978 | 1,342 | 7,199 | 9,859 |
| `parser` | 1.99 | 2.20 | 1.79 | 1.96 | 1,951 | 984 | 1,427 | 6,778 | 8,547 |
| `tail_calls` | 2.27 | 2.31 | 1.73 | 1.72 | 4,041 | 1,840 | 2,497 | 15,652 | 18,911 |
| `calls` | 2.06 | 2.14 | 1.63 | 1.64 | 3,183 | 1,369 | 1,871 | 12,843 | 15,496 |
| `strings` | 2.40 | 2.71 | 1.40 | 1.45 | 3,233 | 967 | 2,239 | 13,558 | 18,907 |
| `string_search` | 1.39 | 1.49 | 0.49 | 0.50 | 2,146 | 1,465 | 7,146 | 9,351 | 11,119 |
| `awfy` | 1.84 | 1.98 | 1.74 | 1.86 | 4,510 | 2,439 | 2,809 | 15,814 | 20,614 |
| **all cases** | **1.72** | 1.86 | **1.25** | 1.33 |  |  |  |  |  |

| Milliseconds | Ours | before | `-O2` | `-O0` | V8 |
| --- | --- | --- | --- | --- | --- |
| The compiler checks its source, one thread | 588 | 587 | 441 | 2,450 | |
| All processors | 188 | 199 | 153 | 655 | 588 |
| Makes Wasm of its source, one thread | 4,386 | 4,643 | 3,403 | 16,569 | |
| All processors | 1,232 | 1,272 | 1,032 | 4,425 | 3,749 |
| First line of `println("hi")` | 29 | 28 | | | 133 |
| First line of `awfy` | 58 | 63 | | | 208 |
| First line of the compiler | 2,436 | 3,372 | | | 3,760 |

**Fewer instructions gave much less in time:** for the compiler that makes Wasm, 5% less time. Many of those that are gone had cost nearly nothing. So from here on cycles are counted next to instructions, as the least of several runs on one thread, and a change has to show there to stay, unless it makes the code smaller or simpler.

**The same steps again, in cycles.** Each row has all changes of those above it, and the numbers are for the whole process with its collector, against the first row:

| | Instructions, compiler | Cycles, compiler | Instructions, `awfy` | Cycles, `awfy` |
| --- | --- | --- | --- | --- |
| Before | 59,604 M | 18,502 M | 19,079 M | 4,323 M |
| Whoever reads a copy reads the original | -1.5% | +0.7% | -2.5% | -1.0% |
| The lower half is the same register | -2.7% | -0.3% | -5.6% | -5.1% |
| No needless cuts | -4.6% | +0.3% | -8.9% | -3.4% |
| Shifts and cuts inside of other instructions | -6.8% | -0.5% | -15.1% | -0.9% |
| Numbers for bits | -8.9% | -1.2% | -15.7% | -2.5% |
| `cbz` | -9.8% | -0.9% | -16.8% | -4.8% |
| `tbz` | -10.5% | -1.5% | -17.1% | -1.6% |
| Address of a global inside of the access | -11.2% | -1.2% | -17.1% | +0.3% |
| A choice from six numbers on | -14.9% | -3.9% | -17.1% | -0.1% |

- **The noise is about 0.5% for the compiler, and 4% for `awfy`.** Two codes of `awfy` with the same instructions, only at other places, differ by that much. So `awfy` says nothing about small changes.
- **Only the choice shows clearly,** with 2.8% of the cycles of the compiler. The seven rules before it are 1.2% together, of which the numbers for bits may be the largest part. By cycles alone, nothing speaks for the copies, the needless cuts, `cbz`, `tbz` and the address of a global. But they make the code smaller, 8% together, and copies and cuts are what the later ones build on.
- **From how many numbers on a choice pays:** with 3, 6 and 8 the compiler needs 17,780, 17,779 and 17,731 M cycles, which is the same, and without any choice 18,278 M. So six stays.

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
- **To compare cycles:** `tools/native/machine_code_cycles.py --keep NAME` makes the compiler and `awfy` with the code generator as it is, and `machine_code_cycles.py NAME NAME` compares what was kept.
- After these steps each kind of instruction is close to its number in clang's code, except for moves. So the causes are the right ones.
- **Few functions matter in `awfy`:** `bubble` has half of the gap. It checks each index twice, against the length of the vector and that of the array, and does so for each of up to six uses of the same two elements. In the compiler no function has more than 6%, and those with the most are in the vectors and dicts of the runtime: `rt_arr__get`, the hashes of strings and numbers, and the search in a dict.
- **Instructions are not time.** Saving registers in pairs wins less time than its share, since two stores next to each other are cheap. The long rows of comparisons in a `case` may win more, since each is a jump that can be guessed wrong. Both have to be measured when they are built.

**What the first two causes gave when they were removed** (January 1, 2027). All instructions in our own code, for the same two programs, each row on top of those above it. `twk` and `awfy` give the same results as before.

| Change | Compiler | `awfy` |
| --- | --- | --- |
| Whoever reads a copy reads the original (`copies.tw`) | -1.8% | -2.7% |
| The lower half of a number is the same register | -1.5% | -3.4% |
| No cut where the upper half is zero already (`arm64/upper_half.tw`) | -2.8% | -3.7% |
| Shifts and cuts inside of `add`, `sub`, `and`, `orr`, `eor` | -2.7% | -7.3% |
| Numbers for bits in the instruction (`arm64/masks.tw`) | -2.9% | -0.8% |
| `cbz` for a number that is a condition | -1.4% | -1.5% |
| `tbz` for one bit | -0.9% | -0.3% |
| The address of a global inside of the load or store | -1.1% | 0.0% |
| A row of questions becomes a choice (`choices.tw`) | -5.4% | 0.0% |
| **All** | **-18.6%** | **-18.2%** |

The functions of the compiler need 38.9 G instructions now where clang's need 30.6 G, and those of `awfy` 14.7 G against 10.7 G. So half of the gap is gone, and 45% of it for `awfy`. The code of the compiler is 9% smaller.

**Built, counted and dropped,** each 0.2% or less for both programs: `tst` in place of `and` and a comparison where no jump follows, `tbz` for the sign of a number, `sub` for adding a constant below 0, and `madd`.

- **Whether the upper half of a register is zero is said in one place.** `leaves_zeros` in `arm64/upper_half.tw` has an answer for each instruction. A register has zeros there if all that write it leave them, also through copies, over the borders of blocks and around loops. Parameters, results of calls and arguments on the stack are unknown. A test compares the answers with the assembler: an instruction that writes to `w3` leaves zeros, one that writes to `x3` does not, and the few that do so because of their number are named. `boot/tests/helpers/halves.tw` has functions for each way in which such a number comes about, with inputs around 2^31, 2^32 and below 0.
- **A choice is a jump into a row of jumps:** `cmp`, `b.hs`, `adr`, `add`, `br`, and one `b` for each place. There is no table of numbers in the code, so whatever reads code finds only instructions. `adr` and `b` only know distances, so the code can be in memory or in a file, at any address.
- **From six numbers on.** By instructions alone, anything from 3 to 8 is the same for the compiler, within 0.2%. A processor can guess the first questions of a short row better than a jump that leads to many places, so the larger number is safer. Cycles are the same as well, see above.
- **Numbers that are far apart stay questions,** if there are more than eight places for each number. Between 4 and 40 places nothing changes, because hardly any program has such a row: what is left of rows costs the compiler 1.4%, nearly all of it in rows of two to five. Numbers in between lead to the block for all others, and a row that does not begin at 0 takes its first number off before.

**The cases that are furthest behind clang,** and why. In M cycles without the start of the program. "Apart" is clang without merging functions of the program:

| | Before "Remembering what is known" | With its first two steps | `-O2` | `-O2`, apart | The cause |
| --- | --- | --- | --- | --- | --- |
| `count_words` | 1,146 | 1,129 | 77 | 559 | `is_alnum` calls `in_range` twice for each byte, and clang merges all of it into the loop. The other factor of two is in `in_range`: clang compares without a jump there, and ours jumps by the bytes of a text, which nobody can guess. |
| `int_read_by_index` | 451 | 301 | 62 | 62 | Clang sees from the limits of the loop that no index can be wrong, and then adds several numbers at once. Ours checks each index twice. |
| `scanner_states` | 1,142 | 1,242 | 159 | 646 | Merged, all states are one loop. Apart, clang still makes a loop of a function that ends with a call of itself. Ours saves and loads its registers for each letter. |
| `float_write_in_order` | 289 | 215 | 62 | 153 | The checks of two indices in each round, which clang does with the limits of the loop, and constants that are made again in each round. |
| `sum_numbers` | 1,114 | 965 | 211 | 572 | A call for the length of the string for each byte, which clang merges and then does once. |
| `bubble` | 1,032 | 802 | 354 | 444 | The checks of two indices in each round, and before an exchange both elements are read again. |

- **What remembering cures:** the third and more checks of one index in `bubble`, `int_read_by_index` and `float_write_in_order` are gone. Its third step also takes the second reads in `bubble`, and a second read of the same byte in `sum_numbers`. It does nothing for `count_words` and `scanner_states`.
- **What needs merging of functions:** `count_words`, `sum_numbers` and the largest part of `scanner_states`.
- **What neither of them cures:** checks that follow from the limits of a loop, what is the same in each round, and a call of the function itself at its end, which could be a jump to its start behind the place where registers are saved.
- **In all of these loops a check jumps over its trap,** each time and for each check, and the loop ends with a jump back to its question. In `bubble` ours has only 12% more instructions than clang apart, but needs 80% more cycles. Clang has all traps behind the function, so that a right index does not jump. That was the reason, see [What mostly happens goes straight on](#what-mostly-happens-goes-straight-on).

**How long the code takes to make**, in instructions (`tools/native/machine_code_cost.py`). Ours is a native program that was built from the code generator with `-O2`. All begin where `LinkedModule` is ready. Clang also needs the C, which the C backend writes first:

| | Ours | Write C | clang `-O0` | clang `-O2` |
| --- | --- | --- | --- | --- |
| The whole compiler | 81,779 M | 22,699 M | 330,183 M | 648,631 M |
| Its longest functions | 9,503 M | 2,497 M | 5,650 M | 7,325 M |
| Long random functions, with many variables and very short blocks | 8,676 M | 1,462 M | 5,366 M | 5,437 M |

- **The whole compiler: 4.3 times less than C and `-O0` together,** and 8.2 times less than C and `-O2`. Remembering what is known made it 13% more than before. Most of that is in the step to SSA, where each block gets its own copy of what is known. That copy is probably the reason, but it was not measured.
- **The longest: 1.2 times as much as C and `-O0` together,** and about as much as C and `-O2`. More than half of ours is the register allocator. With the random functions, which are even harder, it is more than three quarters, and ours needs 1.3 times as much as C and `-O0`.
- **Where a task can be stopped is decided in the first step now,** and that needs the graph of all calls. This step costs more than it did with the functions alone. That the graph is the reason was not measured.
- **No step gets out of hand with the length any more.** Functions that are four times as long need five to six times the work at most, and the script checks that.
- **A function value with a whole state in it is expensive.** `c.steps.any(fn(v) { c.needed[v.id] })` makes a second owner of `c`, so that the next write to each vector in it has to copy. That and other needless copies cost 11% to 13% of the instructions in this table. A profile with callers
  found them (`machine_code_profile.py`). Nearly half of the time still goes into filling new memory, spread over many small vectors.
- What is left is spread evenly: a fifth to a quarter is collecting, and most of the rest reads and changes vectors. Known ways to less, none of them tried: sets of bits for what lives at the start of a block, and fewer and flatter records in `lifetimes.tw`.

**So making the code is cheap for a whole program, and for long functions no better than clang without optimizing.**

The code of `fib` shows a simple step that is left for later: a result is copied to another register and back before the function ends.

## Settled so far

- **It is the native backend for all three commands,** and not one for development only (the author, 2027-01-01). Clang stays beside it, behind a flag, for the fastest and smallest programs.
- **How it is tested:** all programs of the native tests and random programs, compared with C and Wasm.
- **No comparison with Cranelift or MIR** (the author, 2026-12-31). Our C backend, with clang's `-O2` and `-O0`, tells enough. A library would need an adapter only to be measured, brings its own rules for calls and stacks, and cannot be told all that we know: to it, a field that never changes is
  memory that anybody may have written. If the trial is slow, the numbers in the papers have to show whether the way or our version of it is the reason.
- **libc stays.** On macOS, only its functions are guaranteed to go on working, not direct system calls.
- **The runtime in C can stay.** `twk` would carry it compiled. Parts can move to Twinkle later, as the collector did.
- **C libraries** in source form still need a C compiler. Installed ones only have to be linked.

## Open

- The names of the flags for Wasm and clang, see [the commands in the end](../design/running-from-memory.md#the-commands-in-the-end).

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

The types are in `boot/compiler/codegen/native/`. `twk run` and `twk test` go through all of them, for arm64 on macOS.

    LinkedModule -> ssa.Function -> Selected<I> -> Allocated<I> -> Piece -> memory or file
                    shared          processor      shared          processor  system

| Step | File | Checked by |
| --- | --- | --- |
| SSA from the variables and nested blocks | `make_ssa.tw`, `unused.tw` | `check_ssa.tw`, an evaluator in the tests, Wasm |
| Failures behind the rest | `failures.tw` | `check_ssa.tw`, and a test of the order |
| Instructions, from the end to the start | `arm64/select.tw` | running them |
| How long values live, registers, moves | `lifetimes.tw`, `registers.tw`, `moves.tw` | `check_registers.tw`, which follows each value to each read |
| Bytes | `arm64/encode.tw` | words that clang's assembler gave |
| Functions next to each other | `place.tw` | running them |

- **It begins at `LinkedModule`,** as C does. Collector, vectors, dicts and strings are in there with the program, so a single way compiles all of them. What an object looks like and which fields never change is known there.
- **It makes its own SSA** from the variables and nested blocks of `LinkedModule`. So the trials do not wait for SSA in the optimizer (stage 1), which stays worthwhile for all backends.
- **A processor is a record of functions** (`processor.tw`) with a type of its own for instructions. The register allocator only asks what an instruction reads, writes and destroys, so there is one for all processors.
- **A finished function is a `Piece`:** bytes, the places that need an address, and those that a call returns to. It knows others only by name, so all cores can work at the same time, and only the last step knows whether it goes into memory or a file.

`tools/native/machine_code_check.py` runs the code from memory and compares with Wasm and C. `tools/native_codegen_mistakes.py` puts mistakes into the generator, which the tests have to notice.

All `machine_code_*` checks are parts of `make test TEST=native` (`tools/native/run_all.py`), which says `NOT RUN` where there is no macOS on arm64. `tools/native_known_values_mistakes.py` does the same for what is left out since it is known. `make test TEST=mistakes` runs both and those of `tools/inlining_mistakes.py`, every night. `make test TEST=mistakes-test` looks whether they still find the texts that they change, since a formatter or a merge can take one away without notice.

### What the slice changed

| Change | Why |
| --- | --- |
| Only `Go` hands values over. A block behind a `Branch` or `Choose` has no parameters and no other way into it. One `Choose` can lead to the same block from several places, for the numbers in between | Moves on the way between two blocks need a place. If both ends have several ways, there is none, and a later step would have to add blocks and change jumps inside of instructions. Nested code gives such blocks by itself |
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
| `place` gets the list of variables. Behind them is a table with the address of each function of C that the code uses | Globals are 8 bytes each on pages behind the code. Only who loads the code can fill in the table, and the code itself never changes. So the same bytes can go into a program file |
| `jump_through` of the processor | A call reaches only 128 MB, so each function of C gets a jump behind the code, which takes the address from the table |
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

### What of the runtime depends on the program

**One compiled runtime takes the tables of another program,** without a change in its files. `tools/native/twinkle_machine_code.h` takes them from an image: one block of bytes with the code, types, names, and all else that the runtime has to know (`boot/compiler/codegen/native/image.tw`). `tools/native/machine_code/program.c` does that for the tests, and the collector is compiled once.

- **The `.c` files of the runtime know nothing of a program** but what `struct tw_program` in `tools/native/twinkle.h` says: the table of types with its length and their names, the list of globals, the tables for traces, the linear memory, and the functions to run. `tw_main` takes it as an
  argument, so the C of a program and a loader give the same. It is an argument and no variable of the program, because the program that shows errors has a `main` too, which starts when the first one has failed and would replace the tables that it is about to read.
- **The ids of the runtime's own types come first** and are the same in each program.
- **The functions of the host and of strings are in headers,** which make strings, arrays and enums. So the four types that they use have the same ids in every program, in the order of one list in `boot/compiler/codegen/c/type_ids.tw`. So the headers are compiled
  once, and the code finds each function by its number in a list.
- **All that the code generator believes about the runtime is in one place,** `boot/compiler/codegen/native/agreed.tw`: functions with the types of their arguments, variables, places of fields, and the form of an image. It writes the same for C, and clang refuses a runtime that has something else. The hash of it is in each
  image, so an image for another runtime is refused before anything runs.
- **An image is not trusted:** the loader checks every distance and size in it before it asks for memory. `tools/native/machine_code_image.py` damages images at random to see that. Whether the instructions are right is not checked, and cannot be.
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
- **As calls of C:** filling, copying, and arrays from constants, in `twinkle_machine_code.h`. They get the size of an element and not its type. An element goes there as 64 bits, and that of a reference is its address, so it still keeps its object alive.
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
- **A function that the optimizer on ANF has put into another one** has no line of its own, as on Wasm.
- **One that went in place of a call on SSA** has its line as before. A step only has a number, and `native/sites.tw` says what it stands for: a place in the source, the function that it is in, and the call that this is in place of. The table of calls has a list of places for such a step, as it has for clang.

For the compiler the tables are 1.0 MB behind 11.9 MB of code. Making them costs nothing that can be seen among all else.

`tools/native/machine_code_traces.py` compares all errors of `trace_check.py` with Wasm: in closures, tasks, the prelude, at the top level, in functions that call each other at their end, when the stack or the memory runs out, and without the source.

### To fix in the C backend

Found on the way. After the present round is merged:

- **`tw_cast_none` lets null through** also where the cast does not allow null, and Wasm traps there. `cast` in `boot/compiler/codegen/c/instructions.tw` does not pass on `nullable`. The compiler never makes such a cast today.
- **A field `WhileRead` with the type `Anyref` is not published,** since `writing` in `boot/compiler/codegen/c/instructions.tw` only looks for `.Ref`. No type of the compiler has such a field today. Our code publishes it.

### Still missing

Calls of C libraries, `call_indirect` and `f64.reinterpret_i32`, which the compiler never writes, and data for a debugger. All of these but the last are an error that names what is missing.
A program that calls C never comes here: `twk run` and `twk test` [take the way through C](../design/running-from-memory.md#what-still-goes-through-c) for it.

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

The initial estimate for this version was 50 to 70% of the speed of clang's `-O2`. Stage 2 was intended to measure it.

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

## Remembering what is known

**The first three steps of the order below are built, the last one is a design.** The third came with [index checks that cannot fail](known-facts.md#index-checks-that-cannot-fail), which also describes what follows from an answer. This is about the fourth cause above: something is computed, loaded or checked again although it is known already. That was 14% of the gap for the compiler and 33% for `awfy`, about 2.4 G instructions in each.

**One pass over SSA,** in a file of its own (`known_values.tw`), behind `known_branches.tw` and in front of `choices.tw`. It goes through the blocks in their order and has a table: from an operation with its operands to the value that has its result. An operation that is in the table is not done again, and whoever reads its result reads the known value. Operands are replaced first, so what is computed from equal values is equal as well. A block begins with what was known at the end of the block that every way to it comes through, less what is forgotten on the way. Nothing is ever done earlier than before, only left out. So nothing can trap that did not, and no address is used before its check.

### What is remembered

| What | Until when |
| --- | --- |
| **The result of a calculation or conversion** | Until the next call or `Check`. It would be right for longer, see below. |
| **Which way a question went.** Behind `branch c, yes, no`, `c` is not 0 in `yes` and 0 in `no`. | For good, in the blocks that are only reached through this one. |
| **What nobody can change:** the length of an array, the type of an object, a field or global that is never written after it was made (`Never`) | The same. |
| **What can change:** other fields, elements, globals, the state of the task, the linear memory | Until one of the points below. |
| **What was just written.** The next read of the same place gets the written value, if the place is as wide as the value. | As above. |

**Checks need no rule of their own.** A check for null, a type or an index is a comparison and a branch to a trap. The second one is the same comparison of the same values, so it is known, and the branch behind it goes one way only. That is how the second and third check of the same index go away in `bubble`.

**Nothing is kept over a call.** That was not the plan, but it is simpler and not worse. A value that is remembered over a call needs a register that calls leave as it is, which somebody has to save, or a place on the stack. All of these were built and counted for the compiler: to keep everything but addresses inside of objects, only what is not cheap, only what is not a read, and nothing. The instructions are the same within 0.3%, and the last two need about 1% fewer cycles than the first two, which is little more than the noise. With nothing kept, no address inside of an object can be left behind by one that moves, and `Never` only has to hold from one call to the next.

"For good" always means: where the value was made on every way. SSA demands that anyway, and `check_ssa` finds it if not.

### What forgets it

| Point | What is forgotten |
| --- | --- |
| **A write** (`Write`, `Publish`) | What can change and could be the same place. For that, `Read` and `Write` have to say what they touch: a field of a type, the elements of a type, a global by its name, the state, the linear memory, or memory of C. Two of these with different names are never the same place. The same field of two objects is, unless both are known to be the same value. A field that a type has from its parent counts as the parent's. |
| **A call** | All that can change. No callee is looked into. |
| **A `Check`,** where the task can stop and others run | All that can change. |
| **`ReadCell`, `WriteCell` and `Swap`** | All that can change. They promise an order: whoever sees the value also sees what was written before it, and a number that was loaded earlier would break that. They themselves are never left out and never remembered. |
| **The start of a loop** | All that can change, if the loop has any of the points above. Otherwise nothing. |
| **Where ways meet** | What one of the ways has forgotten since they parted. |
| **A call or `Check`, for an address inside of an object** | That address, even if the object cannot change. See below. |

**Other threads write at any time, not only at a `Check`.** For a field that is written `WhileRead`, each value that it ever had is a right answer, and the order only counts from one point to the next. So a value that is remembered between two points is one that the program could have read. The same is true for clang with our C today. `BeforeShared` is only written while nobody else has the object, which is then a write or a call of the same task.

### Where it was checked that something never changes

`Never` is only as good as everybody who writes. These are all reads that have it, and who could write there:

| What | Who writes it, and where that was looked up |
| --- | --- |
| **The length of an array,** in the upper half of the header | Only whoever makes the array: `tw_allocate` in `twinkle.h`, and `new_array` in `twinkle_machine_code.h`, which goes through it. No C and no instruction makes an array longer or shorter. **A vector with spare room is not an exception:** its array has the length of the room, and how much of that is in use is `len` of the vector, which is `BeforeShared` (`owned_tail.tw`, `flat_vec.tw`) and always read. The same goes for strings with spare room, and `tail` of `PVec` may be longer than `tail_len` says. |
| **The type,** in the lower half of the header | The same. The 8 bits between type and length are for the collector, but it does not use them: its marks are in tables of their own (`bits.tw`, `lines.tw`), and `tw_check_object` wants zeros there. |
| **The header while objects move** | `move_block` in `boot/collector/move.tw` writes the new address over the header of the old place, and `put_headers_back` undoes that. Both only for blocks without a pin, and nobody else runs then. Whoever still has the reference has it in a register or on the stack, and that is a pin. |
| **Fields and elements** | Nobody but `struct.new` and `array.new`. In Wasm such a field cannot be written, so V8 refuses a program that does. That says nothing of programs that are only compiled natively, so `can_write` in `references.tw` refuses it for us too, also for swaps and as the target of a copy. |
| **Two types with one id** | An object can be used as each of them (`type_ids.tw`). Whether a field can change is part of what is compared there, so a field that never changes is never the same as one that does. |
| **Fields that C writes** | The runtime fills objects of the compiler only right after it has made them (`twinkle_host.h`: strings, vectors, `Variant`). What tasks and channels change is in types of their own, which our code does not read. |
| **Globals** | The start of the program, before anybody else runs, and each before those whose values need it. |
| **References in all of these** | The collector writes the new address of an object into each field and global. It does not move an object that somebody has in a register or on the stack, so what was remembered stays the same. |
| **Where a variable of the runtime is** (`tw_memory`, `tw_memory_size`) | Whoever puts the code into memory. What is in the variable is `Sometimes`. |

And while programs run: the evaluator stops if a place is written that was read this way, and `make_whole_program ENTRY OUT known` makes code that does everything again that was left out, and stops if it gets another value. `machine_code_programs.py` runs all its programs and the compiler like that.

### Objects that move

The collector looks for whatever is an address in registers and on the stack, also one inside of an object, and leaves such an object where it is. So today an address inside of an object would stay right over a call. **We do not build on that:** an address that was calculated from a reference is forgotten at each call and `Check`, and calculated again behind it from the reference. That is one instruction, and it leaves the collector free to become exact later. References themselves are values like before: the collector finds them, and an exact one would have to change them where they are.

- **"Address" follows from how it was made:** the result of `AsAddress`, and all sums with one. The evaluator stops if such a value is made before a call or `Check` and used behind it.
- **Room for a new object** is taken from the state without a call. Such a place moves nothing, but it writes to the state, which forgets what is known of that.

### What it can cost

- **A value that is remembered lives longer** and needs a register for that time. That is why calls end it.
- **Constants stay out at first.** They are 4% and 2% of the gap, but each of them would live long. Making a constant again is as cheap as keeping it, so this is a question for the allocator: give up its register without saving it, and make it again.
- **The table has to forget quickly.** All that can change gets a number that a point increases, and an entry counts only with the number that it was made with. So a point is one addition, and not a walk through the table.

### How mistakes would be noticed

A stale value gives a wrong result without a trap, and often a right one. So the tests must not depend on seeing the result:

1. **All that was left out is done again in tests.** The pass also returns a list of what it has left out, with the place and the known value. `boot/tests/helpers/left_out.tw` puts these steps back, with a comparison behind each. So the evaluator checks each remembered value of all programs and random functions, each time it is used. Machine code can do it as well (`make_whole_program ENTRY OUT known`), and so the whole compiler does.
2. **The evaluator knows when others could have changed something.** The design was to give all memory other values at each such point. But another number in a field that is a length or an index makes a program trap that is right. So each value that was read has a mark instead, which says at which point that was. If it is used in place of a read behind a later point, the evaluator stops, also if the two values are equal.
3. **A place that was read as one that never changes** cannot be written any more: the evaluator stops there.
4. **Machine code with a collection at each allocation and objects that move,** as today, and the search for addresses inside of objects from above.
5. **Mistakes for each row of the second table:** a write, a call, a `Check`, a cell, the start of a loop and a meeting of ways that forget nothing. And two fields that are taken for different ones although one is that of the parent type.

### In which order

Each step gets its own count, and stays only if it gains something:

1. Calculations, comparisons and the ways that questions went.
2. What nobody can change.
3. What can change, with the names of places in `Read` and `Write`.
4. What was just written.

The first two need no knowledge of writes at all, so they are the safest, and they have all checks in them.

**Decided:** no address inside of an object stays over a call or `Check`, and all elements of an array count as one place.

**What the first two gave,** in our own functions, and in the cycles of the whole program on one thread:

| | Instructions, compiler | `awfy` | Cycles, compiler | `awfy` |
| --- | --- | --- | --- | --- |
| 1. Calculations and answers | -1.7% | -5.0% | -0.8% | -8.7% |
| 2. What nobody can change | -2.0% | -7.2% | -0.7% | in the noise |

The code of the compiler is 4% smaller. A comparison without a known answer is made again, since comparing and jumping is as cheap as jumping by a remembered answer. To remember it changed nothing.

## What mostly happens goes straight on

January 1, 2027. Two rules for the order of the code, in place of one for each kind of check.

**1. Failures are behind the rest** (`failures.tw`). A failure is a block from which every way ends with an error: a trap, or a call that never comes back. These blocks go to the end of the function, and `encode` turns the conditions around, which it could do already.
The rule does not ask what was checked, so `error(..)` in the source is the same as a wrong index. It is the last step on SSA, so the evaluator and the register allocator see the new order.

**2. A loop asks at its end** (`arm64/encode.tw`). Where a round ends with a jump to a question whether to go on, and that is short, the question is written there a second time. So each round has one jump, and not one back and one that is not taken. This happens when registers are given out already, so nothing else changes.

**To count again:** `tools/native/machine_code_cycles.py --each NAME NAME` compares each program and each case of `awfy`, for versions that `--keep NAME` has made.

**The guess about `bubble` was right.** With the first rule alone it has the same instructions as before and needs 41% to 54% less cycles, from one series of runs to the next. That is about what clang needed without merging functions, in the table further above, which was counted on another day.

Cycles of the whole process against the version before, the least of 5 to 15 runs on a busy machine. Each rule on top of the one before:

| | Failures behind | and loops | Instructions, both |
| --- | --- | --- | --- |
| `vector_updates` | -20% | -19% | -0.7% |
| `dict_updates_int` | -9% | -14% | -0.8% |
| `dict_updates_string` | -10% | -12% | -0.9% |
| `records` | -1% | 0% | -1.4% |
| `number_loops` | -21% | -25% | -3.3% |
| `sorting` | -14% | -16% | -1.5% |
| `dicts` | -14% | -16% | -1.1% |
| `parser` | -28% | -25% | -2.3% |
| `tail_calls` | -15% | -17% | -1.0% |
| `calls` | -29% | -26% | -0.9% |
| `strings` | -15% | -20% | -1.9% |
| `string_search` | -16% | -16% | -0.8% |
| `awfy`: `bubble` | -41% | -48% | -2.2% |
| `awfy`: `mandelbrot` | +1% | -5% | -5.1% |
| `awfy`: `sieve` | -21% | -22% | -3.3% |
| `awfy`: `list` | 0% | +1% | -3.1% |
| `awfy`: `queens` | -7% | -8% | -0.9% |
| `awfy`: `permute` | -21% | -27% | -1.0% |
| `awfy`: `towers` | -5% | -8% | +0.0% |
| `awfy`: `bounce` | -24% | -25% | -0.4% |
| `awfy`: `storage` | -10% | -5% | -0.8% |
| `awfy`: `nbody` | -1% | -2% | -0.6% |
| `awfy`: `json` | -19% | -21% | -1.5% |
| the compiler checks its source | -7% | -7% | -0.2% |

- **Instructions say nothing about the first rule:** they stay the same within 0.5% nearly everywhere, and within 1% in all programs. A jump that is taken costs a processor more than several that are not.
- **The second rule is smaller.** A question of up to six instructions is written twice. With three it saves less, and with twelve the code gets 1.4% longer and nothing faster. The rule shows clearly in `bubble` and `number_loops`, and in most others it is within the noise of 4%. In `bubble` it was compared at two places in memory, with the same result. It also saves instructions in every program.
- **The compiler gains 7% when it checks its source,** all of it from the first rule. When it writes itself as Wasm the noise was up to 10% on that day. Four series gave 0.4%, 4%, 5% and 7% less for the first rule, and nothing certain for the second one. That has to be counted again on a quiet machine.
- **The register allocator is not disturbed.** The code of the compiler has as many saves to the stack as before, and 0.3% more loads. Lifetimes have holes, so a value that only a failure needs does not keep its register on the way there.
- **The code is as long as before** (0.1% more). The tables for stack traces are about 7% larger, 70 KB for the compiler: probably because the places in the source no longer come in their order.
- **Making the code costs the same.** Our generator needs 82,576 M instructions for the whole compiler before and 81,896 M after, which is the same within what collections add by chance. Of these, writing the bytes needs 4% more than before.

**Jumps reach any distance.** A jump by one bit reaches 32 KB and one with another condition 1 MB, and a trap behind a long function can be further away. Such a jump becomes the opposite one over a jump without a condition, which reaches 128 MB. It is one mechanism for all kinds, in place of another instruction that was only for single bits.
To find out which ones are too far, distances are measured as if all of them were. Code only gets shorter from there, so one look is enough.

**Built, counted and dropped:** one trap for all checks that have the same reason and the same place in the source, which stack traces allow. That saves 200 instructions in all of the compiler. Traps of different places cannot be one, since the trace has to tell them apart.

**Open:** which ordinary blocks are unlikely? [Which way a branch goes](branch-layout.md) explores one possible offline estimate.

## Plain things that were missing

January 2, 2027, on `plain-machine-code` over `left-out-results`. Each step was made and counted alone. `fib` is the `fib` case of `examples/performance/native/calls.tw`, in instructions for one call through `machine_code_gap.py`. The cycles and instructions of the compiler and `awfy` are the whole process on one thread, the least of seven runs with the versions taking turns, through `machine_code_cycles.py`.

| Step | `fib` instructions | Compiler cycles | Compiler instructions | `awfy` cycles | `awfy` instructions |
| --- | --- | --- | --- | --- | --- |
| Before | 18.0 | 18,735 M | 54,686 M | 2,584 M | 10,227 M |
| Registers saved and loaded in pairs | 16.0 | 18,579 M (-0.8%) | 52,651 M (-3.7%) | 2,537 M (-1.8%) | 9,932 M (-2.9%) |
| A constant on the right of a comparison, also `cbz` for zero on the left | 16.0 | -2.6% | -0.0% | +0.4% | +0.0% |
| A shift for a product with a power of two | 16.0 | -0.3% | -0.3% | +0.2% | -0.0% |
| A call of the function itself at its end | 16.0 | +0.2% | -0.1% | +0.1% | -0.1% |
| No saved registers in a function that never gives them back | 16.0 | -0.0% | +0.1% | +0.3% | +0.0% |
| Float constants moved out of loops | 16.0 | -0.2% | -0.8% | -0.4% | -4.3% |
| Saved registers take the whole frame with one pair | 14.0 | -0.6% | -2.5% | -0.4% | -1.2% |
| One saved register takes the frame the same way | 14.0 | -0.0% | -0.3% | -0.1% | -0.0% |
| A return copied into each way in | 13.5 | -0.6% | -0.2% | -0.6% | -0.2% |

What was not kept:
- Saving a value at its definition only when its stack slot is read anywhere: every value that the allocator puts on the stack is read back from it on some path, so no code changed. The price is on the ways that never take the register away, which would need the save moved to where the register is given up, not removed.
- Trying fixed registers before wanted registers for moves: `fib` stayed at 16.0 instructions, compiler instructions rose 0.2% and cycles fell 0.2%, awfy instructions fell 0.2% and cycles rose 0.2%, within noise.
- Making pure constants and calculations before a call they follow: `fib` fell from 13.5 to 13.0 instructions by moving `n - 2` before the first call, but compiler cycles rose 0.2% and awfy cycles rose 1.5% with 0.8% more instructions.
- Duplicating every block that only returns into every way in: it raised the compiler's code by 170 KB and awfy cycles by 0.8%, though instructions fell 0.5% in the compiler and 0.2% in awfy. Only return blocks with parameters and at most two ways in stay, which shrank code growth to 35 KB in the compiler and 1 KB in awfy and lowered cycles in both.
- Moving every constant out of loops: register pressure added 1.8% instructions to the compiler and 3.4% cycles to awfy. Moving only numbers that take more than one instruction also raised cycles (compiler +0.3%, awfy +0.9%). Float constants alone helped, so only those stay.
- Functions that never give back saved registers are 136 bytes shorter in the compiler's code and 48 bytes shorter in `awfy`; their cycles and instructions do not change, since they only run on the ways out.

## Merging small functions into their callers

**Built on SSA, see [Inlining for our own machine code](inlining.md)** for how it chooses, what it brings and what it costs. This section is from before, and says what clang wins. All "ours" in it are without it.

Clang does this for the C backend. For `strings` and `tail_calls` it explains a third of the gap between ours and `-O2`, for the compiler about a fifth. This is what it would take, and what each kind of function is worth.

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
function for each task is in use, and besides the small functions that can go in place of calls and those that wait for somebody who still calls them. For the compiler these make the highest point 2.2 GB in place of 1.9 GB. Tests give `whole_program` a function that changes nothing and get the SSA form of all. An error in one function does not keep the others from being tried, so all problems are still said at once.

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
