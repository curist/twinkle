# A native code generator: outline of a survey

**Status: outline, not started.** It starts after the C backend is merged into `main`, and only when the author says so. Its result is a decision, not a backend.

## What it is for

The whole way from source to a running program would be ours: no clang, no zig, no library in another language. `twk` would run programs and tests natively on a
machine without a C compiler ([`twk run`](../design/native-backend.md#twk-run) and `twk test` need one until then), and build in much less time. Most of the time of a complete native build is spent inside
clang, on optimizing and on producing machine code. No change of our C can make that part fast.

Our code will probably run slower than that of clang, above all because clang inlines the small functions of the runtime and cleans up after that. So clang stays for the fastest
final program. That means two native backends, and the survey has to show that this is worth it.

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

## Steps

1. **SSA in our own form.** `assign` becomes parameters of loops and branches. This is of use without machine code: passes of the optimizer no longer have to ask whether a variable changes later, and equal
   reads can be merged. Measure: is the optimizer simpler, are Wasm and C as fast as before, what does it cost to go back to variables for them?
2. **A small trial for arm64 on macOS, straight into memory.** Only numbers, comparisons, calls, loops and tail calls. With a simple register allocator. Measure: time to compile for each function, and
   speed against clang with `-O0` and `-O2`, and against V8.
3. **Records and allocation in the trial.** Reading fields, making objects, calling the compiled runtime, and a collection with references in our registers. What do calls cost where clang
   inlines a function of `twinkle.h`? Which of them do we have to write ourselves?
4. **Look at Cranelift and MIR with the same functions,** so that the decision is not made without a comparison. What is known of them is in the design.
5. **Write down what the rest would take:** x86-64, files for macOS (with their signature) and Linux, stack traces, `extern "c"`, stacks of tasks, turns of the scheduler.

Then the author decides: go on, go on for `twk run` and tests only, or stop.

## Settled so far

- **libc stays.** On macOS, only its functions are guaranteed to go on working, not direct system calls.
- **The runtime in C can stay.** `twk` would carry it compiled. Parts can move to Twinkle later, as the collector did.
- **C libraries** in source form still need a C compiler. Installed ones only have to be linked.

## Open

- What matters more: `twk run` without a C compiler, or program files in less time? The first needs only code in memory, the second needs the files of step 5.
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

## The first version

Agreed with the author as good enough for an early version. Each part is a known method, and the simple one of its kind:

1. **SSA in our optimizer,** with inlining and the simple cleanup measured above.
2. **Greedy instruction selection.** Take the largest pattern that fits, with a handful of patterns: a comparison with its branch, an address with its load or store, constants inside of instructions.
3. **Linear scan for registers, directly on SSA.** Most of the care goes here.

The guess is 50 to 70% of the speed of clang's `-O2`. No paper below measures this combination against LLVM, so step 2 of the survey has to.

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

Still to look up before it is relied on: ANF and SSA as the same thing, building SSA without dominance frontiers, and how Go, OCaml, Cranelift and MIR do it.
