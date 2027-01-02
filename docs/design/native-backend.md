# A native backend through C

**Status: built and in use, January 2027.** `twk build --native`, and `run` and `test` of a native `twk`, work on macOS and Linux, on arm64 and x86-64. The compiler builds itself this way. Native code is
reached by generating C. Machine code of our own is a separate [plan](../plans/machine-code.md), which takes over `twk run` and the work on C libraries. The C backend only gets fixes from here on.

This document began as an exploration. Some parts still read like one, and say at their place what was decided. This is a map of the whole area: what the first version needs, what could follow, and how the
pieces depend on each other. Each stage gets its own plan in `docs/plans/` when it starts.

- [Why](#why)
- [Where we are](#where-we-are)
- [What immutable values give us](#what-immutable-values-give-us)
- [Where C is generated from](#where-c-is-generated-from)
- [From Wasm to C](#from-wasm-to-c)
- [Objects](#objects)
- [Garbage collection](#garbage-collection)
- [Ownership](#ownership)
- [Host functions](#host-functions)
- [Tasks](#tasks)
- [Calling C](#calling-c)
- [Speed](#speed)
- [Building, running and shipping](#building-running-and-shipping)
- [Debugging](#debugging)
- [Testing](#testing)
- [Risks](#risks)
- [Stages](#stages)
- [Decisions](#decisions)
- [All ideas in one table](#all-ideas-in-one-table)

## Why

1. **Stand on our own.** `twk` was a Wasm module inside a JavaScript runtime, which was nearly all of the binary.
   As a native program it is small and needs nothing else at run time.
2. **Call C.** Native code can use any C library directly: SQLite, system calls, graphics.
   A Wasm program can only reach what a JavaScript host offers it.
3. **Control.** Stack size, collector, object layout and threads are V8's choices today.

Speed is a hope, not a reason. V8 is good at what Twinkle programs do, see [Speed](#speed). The question worth
asking there is: **how close can a program whose values never change come to native code that changes them?**

**Wasm stays.** The playground, the npm package and `twk build --lib` for JavaScript need it. The
native backend is a second way out of the same compiler, and both must give the same results.

## Where we are

```
ANF → prepared IR → emit → link → LinkedModule ─┬→ .wasm / .wat     today
                             ↑                  └→ .c files → clang new
              runtime modules (rt.arr, rt.dict, rt.str, …)
```

The runtime for vectors, dicts, strings and equality is not a Wasm file and not Rust. It is written in
Twinkle as values of `Instr` (`codegen/wasm_ir.tw`) and linked with the program. A backend that starts
at the `LinkedModule` gets it for free.

What helps us:

- The IR has few instructions, with structured control flow and no exceptions, SIMD or threads.
- Every struct and array type is declared with its fields, so a collector can learn which words are
  references from the module alone.
- Nearly all fields are immutable. That makes a generational collector and load elimination simpler
  than for most languages.
- `SpanMark` already carries source positions through to the end.
- `tools/program_fuzz` compares only what programs print, so it can test another backend unchanged.

What such a module contains, measured on the compiler itself:

| | What it means |
| --- | --- |
| Struct reads are the most common instruction, about as many as calls | Field access must be one load |
| Tens of thousands of casts, more than half to types of the program | A cast must be a compare of one word |
| No type is more than one level below its parent | Such a compare is possible |
| About one function in twelve returns 2 to 4 values, see [values-in-parts.md](values-in-parts.md) | Returns through memory would cost where that work gained |
| Tail calls are common, and about half go to a function with another number of parameters | Clang guarantees a tail call only between equal parameters, see [Tail calls](#tail-calls) |
| Only 2% of the instructions that access an existing array or struct write to it | Few places would need a write barrier |

## What immutable values give us

**That values never change is not only a promise to the programmer. It is knowledge that the backend can use**, and that a
C compiler cannot find out by itself:

| Knowledge | Use |
| --- | --- |
| A field that was read once has the same value for good | [Fewer reads, casts and checks](#what-clang-cannot-know) |
| An old object cannot refer to a newer one, but for a few places in the runtime | [A cheap write barrier](#which-collector) |
| Nobody can see where a record is stored | [Records without an object](#objects-that-are-never-made), or side by side in a vector |
| Constants stay constant | [Static data](#constants), also for whole tables |
| An old version that nobody has cannot be missed | [Updates in place](#ownership) |

Two limits need care.

**What the program sees never changes, but memory does.** Vectors and dicts are updated in place, and move between forms. So it has
to be known for each field whether it is stable. The module says so already: a field with `mutable: false` cannot be written, and the
Wasm engine rejects a module that tries. The length of an array and the type of an object are stable too. Elements of arrays are not. If
records are updated in place one day, their fields are no longer stable in this sense: a value that was read may
be used again, but a read may not be moved behind the update.

**A record can be told from its copy today,** as [contracts.md](../contracts.md) describes. `==` first asks whether both sides are the same object, and only then compares the fields. For a
record that holds a NaN, `p == p` is true and `p == copy` is false. The same goes for a part whose own `eq` does not make it equal to itself. `Option`, `Result`
and records with one field are always compared by content for this reason, see [values-in-parts.md](values-in-parts.md). Records that are taken apart, copied or stored in line
must either follow that rule too, or be left alone where the difference would show, as `opt/record_vars.tw` does.

## Where C is generated from

| Start | For | Against |
| --- | --- | --- |
| **`LinkedModule`** (recommended) | Runtime and emitter are reused. The same input as the Wasm encoder, so differences between backends are easy to find | Types are lowered already: anyref, boxes and casts chosen for Wasm |
| Prepared IR | Knows Twinkle's types, could choose better layouts | Needs a second emitter and a second runtime |
| ANF | Most freedom | The same, and closure conversion and ownership again |

One can argue for the opposite: choose native layouts first, and do not imitate the object model of Wasm GC. The
layouts one would choose first exist already, though, and come along with the `LinkedModule`: generic
code is specialized, numbers in records are not boxed, vectors of `Int`, `Float`, `Bool` and `Byte` are flat, and
`Option` and `Result` travel without an object. What is left is erased types in containers of references and in closures.
Both backends gain if that is removed in the emitter, which
[backend-anyref-elimination.md](../plans/performance/backend-anyref-elimination.md) is about. The place to start from should be
looked at again if stage 1 shows that casts and boxes are what costs the time, or if records are to lie side by side in vectors.

Start with the `LinkedModule`. What Wasm forced on the emitter can later be changed piece by piece with a
target setting in the emitter. A second runtime is not planned at any stage. Single functions may get a
C version where that is measured to pay, see [Runtime functions in C](#runtime-functions-in-c).

## From Wasm to C

One C function per Wasm function. Operands become C temporaries, locals become C variables, `Block`,
`Loop` and `Br` become labels and `goto`.

Every value that has an effect or can trap gets its own statement, because C does not say in which order
operands are evaluated.

### Where C differs

C leaves undefined what Wasm defines, and clang uses that. Each row is a wrong result waiting to happen:

| Wasm | In C |
| --- | --- |
| Integers wrap | Calculate unsigned, or compile with `-fwrapv` |
| Shift counts are taken modulo the width | Mask them |
| Division by zero and smallest / -1 trap, smallest % -1 is 0 | Check. The machine itself does not trap on arm64 |
| `i64.trunc_f64_s` traps for NaN and what does not fit | Check the range first |
| `f64.min` and `f64.max` give NaN if one side is NaN, and know -0 | Not `fmin` and `fmax`, which ignore NaN |
| Each float operation rounds | `-ffp-contract=off`. By default clang turns `a * b + c` into one operation with another result. Checked on this machine |
| Reads of null and outside an array trap | Check. In C they are undefined, so the check cannot be left to the hardware without care |
| Objects are read through one of two types | `-fno-strict-aliasing`, or types that tell the truth |
| Locals start at zero | Initialize them |

### Types

V8 compares types by structure, native code will compare them by an id. If two structs of different names
are equal in Wasm, a cast between them passes today and would trap natively. No case is known. Ids should
first be given out by Wasm's rule, using the groups of `type_order.tw`, and made stricter later.

### Several results

C returns structs of more than 16 bytes through memory. An `Option<Int>` in parts is larger than that. Clang's
`swiftcall` convention returns up to four values in registers, and four is the most we have. Checked for
three integers or references, and for four with a float.

It exists only in clang. Behind a macro, other compilers get the slower form.

### Tail calls

A tail call gives up the frame of the caller, so that a loop made of calls runs in constant stack. For a language this is a **promise or it is
nothing**: a program that needs it crashes where it is only an optimization.

#### What the language promises

[The specification](../spec.md#79-calls-that-give-up-the-frame) says it: `return f(x)` gives up the frame, for names, methods and function values, with and without a result. So does a function whose last
expression is a call of itself. A `defer` that is still to run, `try`, functions of the runtime and externs are the exceptions. A call of another function without `return` keeps its caller, for the trace of an error.

#### What others promise

| | Promise | How one sees it in the source |
| --- | --- | --- |
| Scheme | Every call in tail position | Not at all |
| WebAssembly, since 3.0 | `return_call` and its forms, also with other parameters. Same results | Own instructions |
| Rust, unstable | `become f(x)`, with the same parameters, result and convention | Own keyword. The compiler rejects what it cannot do |
| Clang, GCC 15 | `musttail` on a `return`. Clang wants the same parameters | Attribute, an error if impossible |
| Safari's JavaScript | Every tail call in strict code. The other engines do not, although the standard asks for it | Not at all |
| Scala, Kotlin, Clojure | Only calls of itself, made into a loop | `@tailrec`, `tailrec`, `recur` |
| Python | None, on purpose | Traces were a main reason |

Two lessons. **Traces are the usual objection.** Safari answers it with a log that keeps the last 128 frames that were given up. And the newer
designs **make it visible in the source**, so that nobody loses frames or a guarantee by accident. Ours does the same: write `return`.

#### How to do it in C

Measured with two functions of 2 and 4 parameters that call each other, on an M4:

| | At `-O2` | At `-O0` | |
| --- | --- | --- | --- |
| Both in one function, with `goto` | 0.9 ns | | Only if all functions are known. Large functions slow clang down |
| Left to clang | 1.0 ns | overflows | No promise |
| **Same parameters by padding, `musttail`** | 1.0 ns | 1.7 to 2.7 ns | Unused parameters cost next to nothing |
| Parameters in memory, `musttail` | 2.9 ns | 3.0 ns | One signature for all, so it also works for function values of any type |
| Trampoline | 2.8 ns | 3.8 ns | Plain C, works with every compiler |

Other ways in use: `wasm2c`, which has the very same task, writes a second version of each function that is reached by a tail call. It takes its arguments in memory and is driven by a trampoline.
Chicken and Cyclone never return from C functions, and move what is alive off the stack when it is full. That needs a collector that moves objects. GHC once edited the assembly code of the C compiler.

**Padding fits us.** All references have one C type, so mostly only the number of parameters differs. In the compiler, functions connected by tail calls form about a thousand groups,
nearly all of them small and with at most 8 parameters, which fit in registers. The largest has 67 functions. **Only two groups are real cycles**, of 4 and 2 functions. Without a cycle, or a
function value, the depth is limited by the program text.

So:

1. A function that calls itself becomes a loop.
2. Cycles of functions called by name get the same parameters and `musttail`.
3. Other `return f(x)` by name: `musttail` if the parameters agree, otherwise left to clang. No depth can build up.
4. `return k(x)` through a function value can hide a cycle. If the caller has the same parameters, `musttail`. Otherwise the general form of the
   function value is called, which has the same signature for all, through a small trampoline. This should be rare, but has to be tested.

`musttail` also says that nobody holds the address of a local variable any more, which is true for code that we generate.

Sources: [Clang on `musttail`](https://clang.llvm.org/docs/AttributeReference.html#musttail),
[GCC](https://gcc.gnu.org/onlinedocs/gcc/Statement-Attributes.html), [Rust](https://doc.rust-lang.org/nightly/std/keyword.become.html),
[finished proposals of WebAssembly](https://github.com/WebAssembly/proposals/blob/main/finished-proposals.md), [`wasm2c`](https://github.com/WebAssembly/wabt/blob/main/src/c-writer.cc),
[WebKit](https://webkit.org/blog/6240/ecmascript-6-proper-tail-calls-in-webkit/), [Baker on Cheney on the M.T.A.](https://www.plover.com/misc/hbaker-archive/CheneyMTA.html),
[van Rossum on Python](https://neopythonic.blogspot.com/2009/04/final-words-on-tail-calls.html). The rows for Scheme, Scala, Kotlin and Clojure, and the remark on GHC, are common knowledge and were not looked up.

### Size of the output

The C for the compiler will be some tens of megabytes. A synthetic program with as many functions, reads, casts
and calls, in eight files compiled at once on an M4:

| | Time | CPU |
| --- | --- | --- |
| `-O0` | 1.0 s | 8 s |
| `-O1` | 4.4 s | 30 s |
| `-O2` | 5.4 s | 37 s |

Real code may be worse. For comparison, `twk` builds itself to Wasm in about 3.3 s. So C is bearable for a release and heavy for daily work.
The output must be split into files from the start, in a way that keeps most files
unchanged after a small edit.

## Objects

### Header

Every object needs its type, for casts and for the collector. Recommended is one word of 8 bytes:

```
| type id (24) | collector and sharing (8) | length of an array, or free (32) |
```

A table indexed by the type id holds size, positions of references, parent and name. A cast compares the
id, or the parent's id in the table. An enum with a tag of its own could drop it later, since the type id
tells the variant.

The mark bits can be in the header or in a table beside the heap. Beside it, marking does not touch the
objects, and constants can be in read-only memory. The bits for [sharing](#ownership) belong in the header,
where an update can test them with one load.

### References in general code

`anyref` holds a pointer or an `i31`. Pointers are aligned, so the lowest bit tells them apart. There are
three ways to go on from there:

| | Gains | Costs |
| --- | --- | --- |
| **As in Wasm:** 31 bits in the pointer, larger `Int`s boxed | Nothing to change | `Int` is boxed in every generic container |
| **63 bits in the pointer**, box only what does not fit | Nearly no `BoxedInt` any more | An extra test at each unboxing. Only possible with 64-bit slots |
| **References of 32 bits**, relative to the start of the heap | Half the memory for everything made of references | An addition at each read, heap limited to 16 GB with 8-byte alignment, since one bit still marks an `i31` |

V8 in Node uses slots of 8 bytes, as measured here, so plain pointers take no more memory than today. Chrome
uses 4 bytes. Start as in Wasm. The other two exclude each other mostly, and
the choice should follow measurements of memory. **Access to references must go through macros from the first day,** or it cannot be changed later.

### Constants

Strings, `.None` and other enum values without payload, and records of constants can be static data of the C
program, with a header that says they are always alive. They then cost nothing at start and are never
scanned, provided they are immutable or lead only to other constants.

### What we could change once the layout is ours

- **Bytes of short strings in the string itself.** Today each string is two objects.
- **A vector's elements in its own object**, for short vectors.
- **Closures with typed captures.** Captured values are now in an array of `anyref`, so numbers in it are
  boxed.
- **Records in vectors side by side**, without an object each. This is what Go does for `nbody` and
  `bounce`. It is the largest possible gain and the largest change, because generic code expects a
  reference.
- **Smaller fields.** Two `Bool`s and a tag fit in one word.

The first, third and fifth would also help the Wasm backend, or at least could be tried there.

## Garbage collection

### Finding the roots

The collector must know which locals hold references. C does not tell.

| | Speed | Work | Remarks |
| --- | --- | --- | --- |
| **Read the whole stack and guess** (conservative) | No cost while running | Small | Objects found this way cannot be moved, all others can. A number that looks like a pointer keeps garbage alive |
| Keep a list of roots in memory (shadow stack) | Each reference that lives across a call is stored | Medium | Exact, works with every C compiler |
| Stack maps | No cost while running | Not possible from C | Would come with a machine code backend |

Recommended is conservative for stacks and registers, exact for the heap. This is easier than it sounds
because collection can only start inside an allocation. Other threads stand still then, at an allocation too, or at a [check](parallel-tasks.md#checks), where the same holds, or are outside of Twinkle
code (`tools/native/twinkle_threads.h`).

**Generated code and collector need a contract**, and it matters more than which collector it is. A collection can start in a function that
allocates, and in any function that may lead to one, which includes C functions that call back. At each such call:

- A reference that is needed later is in a register or on the stack as an address in its object. It is never kept as a
  number, a compressed form, or a sum of two addresses.
- An object is complete: all fields are set, and an array has no slot with old memory in it.
- A reference that is only in memory outside of the heap is in a place that the collector knows: globals, handles, stacks of tasks.

We write the code that has to follow this, but clang may rearrange it. What follows from that:

- Clang may keep only a pointer into the middle of an object, so any address inside an object must
  find it. This happens in simple loops: in a test the start of an array was gone before the first call. An
  address just behind the end can occur as well.
- Where clang could go further than that, an empty `asm` statement that uses the reference keeps it alive. Whether it is needed, and where,
  shows in tests that collect at every allocation.
- Registers have to be saved before scanning, those of each thread that stands still too.
- The stack of every waiting task has to be scanned too, and all that the scheduler holds: functions that have not started, results, and values in channels or with waiting senders.
- References must not hide in memory of C, see [Calling C](#calling-c).

### Which collector

| | Allocation | Collection | Moves | Work |
| --- | --- | --- | --- | --- |
| Never free | Fastest | None | No | Tiny. For the first experiment, and an option for short programs |
| Boehm's collector, a library | Slow | Whole heap | No | Tiny. Useful to test the rest before our own is ready |
| Mark and sweep with size classes | Medium | Marks what is alive | No | Small |
| **Blocks with lines (Immix)** | Nearly as fast as never freeing | Marks what is alive | Optional | Medium |
| The same with old objects kept marked (sticky marks) | The same | Mostly only new objects | No | A write barrier on top |
| Copying young generation | Fastest | Only what is alive and young | Yes | Large, needs exact roots |
| Reference counting | Medium | None, but work at every copy | No | Large, see [Ownership](#ownership) |

Twinkle programs make many small objects that die at once. V8 copies the few that survive, so garbage is
almost free. A collector that does not move has to come close to that in another way. **Immix** does: the heap is
in blocks of lines, allocation runs through free lines by adding to a pointer, and a line is free when
nothing in it is marked. It fits conservative roots, since it can work without moving anything. That has [a price](#memory-and-its-limit) in memory, so
objects do move [before a program would run out of it](moving-objects.md).

Recommended order: never free, then mark in blocks with lines, then sticky marks. The second step should be
designed so that the third fits, which mainly means where mark bits are.

**Marks and conservative roots.** Marks are in a table beside the heap, not in the header, since any number on the stack has to be checked: is it an address in an object that may be in
use, and where does that start? [The plan](../plans/native-collector.md) says how this works without a cost when an object is made.

**The barrier is cheap for us.** Old objects can only refer to newer ones after a write to an existing
object. The language has no such writes, except in `Cell`. The runtime has a few more: vectors updated in
place, room in tails, dicts. These are few places, all in the runtime or the emitter. Updating records in
place would add more, see [Ownership](#ownership).

### Written in Twinkle

The collector is written in Twinkle and compiled to C with the program. That is the wish of the author, and it has practical sides:

- **It can be tested on Wasm.** Finding what is alive, freeing lines and choosing blocks only need a piece of memory. They can run against random
  heaps and a simple model before any native program needs them.
- It goes through clang like the rest and is as fast as C, see below.
- What it needs, raw memory, is also needed for [calling C](#calling-c).
- The runtime stays in one language.

**The trial was a success.** Marking, and finding free lines, exist in `boot/collector` as ordinary Twinkle, tested on Wasm and natively, there also on a heap of more than 4 GB.
Marking takes between 0.97 and 1.09 of the time of the same algorithm written by hand in C (`tools/native/collector_bench.py`).

**How it gets into a program.** The compiler carries the sources of the collector like those of the prelude. For a C file it compiles and links them as a module of its own
(`boot/compiler/native_collector.tw`) and writes the functions into the C of the program. So Wasm programs know nothing of it, and no optimization can move a part of it into
the program, where the check below would not look. Only `tools/native/twinkle_heap.c` calls it. That is another file for clang, which therefore has to finish every object before
the next call for memory.

- **Types and globals:** the emitter writes a list of the types with the names of the fields that are references, and a list of the globals with one. Clang makes a table for
  the collector from the first, with `sizeof` and `offsetof`, so the numbers cannot differ from what the program does.
- **Stack and registers:** a few lines of assembly store the registers that a function has to leave as they were. Then every word from there to the start of the program is
  looked at.
- **Without it:** `-DTW_NEVER_FREE` builds a program that never uses memory again, to compare.

- **Raw memory** is a module of the runtime, `twinkle_raw`, that the library reaches with `extern`. A program that tries gets an error. Natively each function is one plain
  load or store.
- **The check against allocation** (`boot/compiler/codegen/collector_check.tw`) looks at the finished program, after all optimizations. It follows every call from a function in
  `boot/collector` and rejects instructions that make an object, calls through function values, calls of the host, and reads of variables of a file. The error names the way
  there. So a harmless edit cannot break the collector unnoticed.
- **State is in raw memory**, with a named function for each word. `create` reserves it, so nobody else knows its size.
- Errors end the program with a number, since a message would be an object. The thread that has one may have the lock that all others wait for, and they stand still. So
  it first becomes the one that ends the program (`tw_die`), which takes no lock. It is never an error of the task that the thread runs. `stop_in_collector_check.py` stops at
  each place and in each way, and `system/never_waits.h` notices a thread that waits for itself, without a clock.

What is awkward in the language: no distinct type over `Int` that costs nothing, so an address and a heap can be mixed up; and constants of a file cannot be used, so
they are functions.

Marking spends its time on waiting for memory and on jumps that the processor guesses wrong. So objects wait in a short queue while they are fetched, and there is no jump for each reference.
`tools/native/collector_bench.py` compares it with the same in C. In a program with several threads, those that stand still help with a large heap, see [parallel-marking.md](parallel-marking.md).

In C remain: asking the system for memory, finding the stacks, saving registers, the order of the steps of a collection, and the fast path of allocation, which is in line.

**Addresses.** An `Int` has 64 bits, so an address fits in the source. Only the functions behind `Buffer` cut it to 32 bits, because linear memory
on Wasm has such addresses. So raw memory gets functions of its own, and [`Buffer`](#buffers) stays as it is:

| | Native | Wasm |
| --- | --- | --- |
| Raw memory | A real address with 64 bits | An offset in linear memory, for tests |
| `Buffer` | 32 bits in its own 4 GB | As today |

Code that loses the upper half of an address must not go unnoticed:

- In tests on Wasm, raw memory adds a large number such as 2^40 to every address it gives out, and checks and removes it on each access.
- On macOS with arm64, code, stack and heap lie above 4 GB and nothing can be mapped below. An address that was cut off ends the program at once.
  On other systems the heap can be reserved at a high address.

### Memory and its limit

A program has a limit for the memory of its objects: half of the memory of the machine, or `TW_HEAP_MB`. **Addresses and memory are two things.** The heap reserves many times more addresses than the limit,
which costs nothing, and the limit counts only blocks that have memory (`boot/collector/memory.tw`).

- A block gets memory when it is used for the first time. When it is empty it keeps it, because the next object can have it, and new memory costs the system time.
- When new blocks would need more than the limit leaves, empty blocks somewhere else give their memory back. As many as it takes and no more, the last ones in the heap first. A program that
  stays below its limit never gives anything back.
- Before that, an object goes to empty blocks that have memory.
- When there is no memory for another block, an object of up to a block goes into a hole between others that is long enough. Below the limit it gets an empty block, because that is faster.
- When a collection does not help either, [objects move](moving-objects.md) out of the emptiest blocks. Only if there is no room after that, the program ends.

Why this is needed: a few objects that stay alive are soon everywhere. When the heap had as many addresses as memory, a third of all blocks could be empty and an array of a few megabytes
still found no row of them that was long enough.

**How memory goes back.** Fresh memory is mapped over the old one (`mmap` with `MAP_FIXED`). That means the same on macOS and Linux: the bytes are 0, and the memory is gone at once. `madvise` differs in both. Neighbors
stay one mapping on Linux, so its limit for the number of mappings is not in the way.

**How many addresses.** Sixteen for each byte of the limit. The worst program for a heap that takes the first row that fits needs about as many times its memory as the number of blocks of the largest object has
bits. A program that was made to be bad needed three times its memory. With 47 bits for addresses this is enough for limits of several terabytes. The tables beside the heap are reserved for all addresses, but have
memory only up to the last block that was ever used, about a twentieth of what these blocks have. The limit does not count that.

**What was looked at instead:**

- **A range of its own for large objects.** It still needs more addresses than memory and a way to give memory back, since objects of different sizes leave gaps there too. And
  what a large object leaves behind could not be used for small ones without a detour through the system, also far below the limit.
- **Giving back all empty blocks after each collection.** The program touches most of them again soon, and pays for that each time.
- **Holes first for medium objects**, also below the limit. In the compiler this takes 2% more instructions. It builds itself with 1400 MB then, which fails otherwise, but not with 1200.

**Objects that move.** A block with one small object that is alive stays in use, and only holes in it can be used. Near its limit the compiler had something alive in nearly every block, while all of that together was about a quarter of the
memory. So before a program ends, the objects of the emptiest blocks go into the holes of others: [moving-objects.md](moving-objects.md). Conservative roots are no reason against it, since only the few objects that a stack leads to have to stay
where they are. C functions are none either, since what they use is on their stack.

**Libraries.** [Whippet](https://github.com/wingo/whippet) is a collector in C with the same design. It does not build on macOS without porting, so there is no comparison, and it
is not a quick way out either.

### Later

- Give memory back to other programs. Empty blocks do it only when the program itself needs it elsewhere, see [Memory and its limit](#memory-and-its-limit).
- Marking in small steps, for programs that need short pauses, such as a user interface. Needs a second kind of
  barrier.
- Regions: a compiler run frees nearly everything at once. Turning the collector off below a chosen heap
  size already gives most of that.
- Finalizers for handles of C, see [Calling C](#calling-c).

## Ownership

Whether an update may happen in place is asked at run time, see
[runtime-uniqueness.md](../plans/runtime-uniqueness.md). Vectors and dicts have an `own` word for that. It is
cleared when a second reference may exist, and never set again. An exact reference count would answer the
question better: 1 means that nobody else has the object. Counting could also free memory. **These are two
jobs, and they can be done by different means.**

### Which means

| | Frees memory | Knows the owner | Cost |
| --- | --- | --- | --- |
| **Tracing, and a hint about sharing** (recommended) | Tracing | Mostly | Marking when a second reference is made |
| Exact counts, tracing only for cycles (Python, Nim) | Counts | Always | Work at each copy and each end of a reference |
| Counts that leave out local variables (deferred) | Counts, after a look at the stack | **No.** A variable may hold another reference | Low |
| New objects traced, old ones counted (LXR) | Both | **No**, for the same reason | Low |
| Exact counts for some types only | Both | For these types | All code must count them, generic code too |

The third and fourth are known for their speed, but they get it by giving up what we would want counts for.

### A hint that may be wrong in one direction

If tracing alone frees memory, a mark or a count only has to be right when it says "not shared":

- Saying "shared" too often costs a copy. It never leaks and never frees too early.
- Missing a second reference corrupts a value. That is so today for a missed `retire`.
- Cycles do not matter.
- When an object dies, nothing has to be done for what it refers to.
- Counting down is optional. It can be done only where it is cheap and saves copies.

So it can grow in steps. Each is measured alone, and dropped if it does not pay:

1. **One bit in the header of every object**, set when a second reference may exist and never cleared. It is what
   `own` does, for records too. The header has room, so objects do not grow.
2. **A few bits as a small count**, with counting down at the end of local variables. A short alias, such as
   `t := v.append(i)` in a loop, then no longer costs a copy in each round. A full count stays full.
3. **Moving an element out of its container during an update**, so that `v[i].x = 1` finds a record with one
   owner. `bounce` and `nbody` keep their records in vectors, where the first two steps do not help.

What to look out for:

- Copying an object gives everything it refers to a second reference. Either each of these is marked, or
  the object keeps one bit per child, as tree nodes do now.
- Constants count as shared.
- Writing a reference to a new object into an old one needs the barrier of a generational collector.
- What a dead container referred to still looks shared. Only exact counts would know better.

**What the trial with records says.** Records were updated in place on V8 once, see
[Reuse of records in place](../plans/runtime-uniqueness.md#reuse-of-records-in-place). `permute` took about 0.65x of the time, and the
compiler gained nothing, although a quarter of its records could be reused. Most of the cost was that records
got 8 bytes larger, which does not apply here. So the first step is worth another trial, with modest
hopes for programs like the compiler.

### Exact counts

Koka and Lean show that immutable languages do well with them. They find every single owner, reuse the memory of an
object for the next one, need little memory, and need no look at the stack. Against them:

- Local variables must be counted, or 1 proves nothing. The compiler has to remove most of that again. The last
  uses and read-only parameters that `runtime_ownership.tw` knows are a beginning.
- Reading can become writing: a walk through a syntax tree counts up and down unless the compiler proves that it only borrows.
- Freeing a large tree takes time at once, unless it is spread out.
- Closures and cells can form cycles, so a tracing collector is needed as well, or cycles leak.
- Counting must be inserted before the `LinkedModule`, and the shared runtime has to do it everywhere. The
  backends would differ far more than now.
- With several threads, counts of shared objects need atomic operations.

A complete trial is therefore no quick experiment: a single forgotten count breaks the program. But the question
can be answered without one.

### Settling it early

What has to be known is how much exact counts could gain, and what they would cost at least. Both can be measured
without correct counting:

| | When | What | Answers |
| --- | --- | --- | --- |
| A | Done, on Wasm | Count in the runtime how often and how much an update copies because the value is not owned, and the share of the time. For the compiler, the formatter and AWFY | The most that *any* better knowledge of owners could save for vectors and dicts |
| B | With stage 1 | At some of these copies, search everything reachable for other references to the object | How many copies exact counts would really avoid. Variables that are no longer used can look like references, so this gives a lower bound |
| C | With stage 1 | Generate the counting up and down, but never act on it | What counting costs at least. Mistakes do no harm, since nothing is freed or updated because of a count |

#### Result of A

Measured on 2026-12-29. The last column is the time of all copies that exact counts could avoid at best.

| | Updates that copy though the old value may be unused | At most, of the run time |
| --- | --- | --- |
| The compiler building itself | 11% | 4 to 7% |
| `twk lint` on the compiler | 24% | 10 to 18% |
| `twk fmt` | 0.5% | below 0.5% |
| AWFY without `towers` | almost none | below 0.5% |
| `towers` | 98% | on paper a third to a half, in truth nothing, see below |

The ranges come from a CPU profile, from counts times measured costs, and from a compiler that always copies. The true
gain is lower, because some of these values are still shared. And counting itself is not subtracted.

**Most of it needs no counts.** In these two cases what is missing is an operation that works in place, not better knowledge of owners:

- **Dicts that have become trees.** After a dict was shared, an update copies a path of the tree, also when its header has one owner again. That is 44% of the bytes in
  the build and 81% in `lint`, mostly type environments. Marks in the nodes, as vectors have them, could avoid part of it.
- **`drop_last` on vectors of references** has no form that works in place. 19% of the bytes in the build.

**In `towers` counts would not help.** It updates a peg while the record still holds it, so the count would be 2. It needs
the field to be taken out of the record first, which is step 3 above for records.

**Conclusion: no exact counts for the sake of ownership.** The gain is bounded by a few percent for most programs, and the larger part of it can be had in
the runtime that exists, for both backends. `lint` is the exception in size, but not in cause. Measurements B and C are not needed for now. Reasons to come back
to them: the two cases above are fixed and much remains, or the collector disappoints in memory or pauses.

Not covered: records, enums, closures and strings, which have no marks today. For records there is only the trial above.

The answer matters for stage 2, where the collector is written. Stage 1 never frees memory and is the same
either way.

## Host functions

Each import of `twinkle_runtime` gets a C function. The compiler uses files, standard streams, arguments,
environment, time, exit and random numbers.

Details that need care:

| | |
| --- | --- |
| Float to string | Must give the digits of JavaScript: the shortest that read back as the same number, and its rules for exponents. Trying `%.*e` with growing precision is correct and slow; Ryu is fast |
| `Math` | The last digit of `sin` or `pow` can differ between V8 and the system's library. That is accepted, and `docs/API.md` has to say so. Tests compare such results with a tolerance, and everything else exactly. A program that needs the same digits everywhere could get functions of our own later |
| `f64` remainder, `parse_float` | `rt.core` has the first. The second needs JavaScript's rules for what a number looks like |
| Secrets of dicts | From the system's generator, at start, as in [dict-hash.md](dict-hash.md) |
| `run_wasm` | Has no native form, and does not need one, see [`twk run`](#twk-run) |
| Errors of files | The fixed words that `@std.fs` expects, and for all others the message that Node has |

`extern` blocks that name JavaScript objects (`console`, `canvas`) are an error at compile time for the native
target.

### When output is written

A terminal gets each piece of output at once, as on Wasm, also a line that is not complete. Otherwise a program that calculates for long would look dead. Files
and pipes get it when there is enough of it, when the program waits or prints an error, and at its end, since each write to the system costs much more than a copy.

### Output that cannot be written

All that a program prints goes through `tools/native/twinkle_output.c`, and so does every error of the system with it:

| | The program |
| --- | --- |
| Nobody reads the output or the errors any more, as with `prog \| head` | Ends at once, without a word, with the exit code 0 |
| Any other error, such as a full disk | Ends with `cannot write the output: No space left on device` and the exit code 1 |
| Somebody reads, but slower than the program prints | The task that prints waits, and others go on |
| It was started without output (`>&-`) | Goes on, and what it prints is lost |

This is what `twk run` does. The differences that remain:

- Natively, output is collected, so an error shows up when there is enough of it, when the program waits, or at its end. Nobody knows then which line it was. So the
  message has no place in the source, and a task cannot catch it with `try_await`, as it can on Wasm.
- A program that fails when nobody reads its errors any more ends with 1 natively. With `twk run` it ends with 0.
- With `twk run`, no other task goes on while the output waits.

**Who waits.** Usually the system does that. But a pipe or a terminal can be open in a way that gives the error `EAGAIN` instead (`O_NONBLOCK`). That belongs to the open file, so whoever shares
it can have done it: Node, ssh, a service that runs tests. A program cannot know it before, and must not change it back. So each place that writes waits by itself, with `poll`, and goes on where it
stopped.

The C library cannot do that. After this error, macOS keeps in the buffer of `stdout` what is not written yet, and glibc and musl throw it away. So `stdout` only collects, in a buffer of ours, and
`twinkle_output.c` writes that itself. What a C library prints is in the same buffer, and so in order. But when the buffer is full in the middle of a call, the C library writes it:

| | |
| --- | --- |
| macOS | It calls a function of ours, which waits |
| Linux | It does not wait, and the rest is lost. The program notices that after the call and ends with `cannot write the output: Resource temporarily unavailable`. This takes a pipe of the kind above, and a single call that prints more than 32 KB. What many calls print is written in between |

With an ordinary pipe the system lets the C library wait, and nothing of this matters.

`SIGPIPE` has a handler that does nothing, for connections as well. So writing gives an error, and other programs that this one starts still get the signal, as they
would not if it were ignored. `tools/native/output_check.py` tests all of this, with a disk that is really full.

### Buffers

`@std.buffer` addresses a linear memory with 32 bits, see [buffer.md](buffer.md). It promises that a mistake never reaches
other values. If the native program reserves 4 GB of address space and adds the 32-bit address to its
start, that promise holds without any check, and the memory never moves. Reserving costs no real memory.

`Buffer.address` is then a position in these 4 GB and not a pointer. A call of a C function has to add the start. The collector does not use `Buffer`, see [Written in Twinkle](#written-in-twinkle).

**Why not 64 bits for `Buffer` too?**

- On Wasm, an engine can reserve all that 32 bits reach and leave out the check of each access. With 64 bits it usually has to check. Newer
  engines would be needed, and JavaScript would get addresses as `BigInt`. The cost was not measured.
- In a native program, a real address can reach every value. Either each access is checked, or the promise above is gone.
- Memory of C libraries is better served by a type of its own, because other rules hold for it.

What remains is a buffer of more than about 2 GB, which nobody needs yet. That can come later without a change to programs, natively first, since the functions
of `Buffer` already take and return `Int`. Until then, no code should rely on small addresses.

## Tasks

On Wasm the scheduler is JavaScript and suspends with JSPI. Natively it is in C, and each task has its own stack. `tools/native/twinkle_scheduler.h` says how it works and has all that it changes in one struct, `twinkle_stacks.c`,
`twinkle_tasks.c` and `twinkle_loop.c` are its parts, and `twinkle_threads.h` has what belongs to a thread.
Tasks run on as many threads as the program may use processors ([Several threads](#several-threads)). The rules for deadlocks and for failures that nobody waits for are the same as in `runtime.mjs`,
and in a build with one thread the order of tasks is too. The programs in `tools/native/programs` and the `tasks` generator of `program_fuzz` check that.

- **Switching** is a few instructions of assembly for each processor, in `twinkle_processor.h`. It saves the registers that a call preserves and changes the stack pointer.
- **The loop** that chooses the next task has such a stack for each thread, and so has the top level of the program. The one that the system gave us is only used to start.
- **What code needs all the time is at the end of the stack in use** (`tw_state` in `twinkle.h`): the free room for objects, second results of functions, what C keeps between two calls, and which task it is. Each
  stack lies in a range of 1 GB that starts at a multiple of 1 GB, so its address follows from the stack pointer. For a task it never changes. A variable of the thread would not do once tasks
  move between threads, because clang may compute its address before a switch and use it after. The free room belongs to the thread, and is copied at each switch. `errno` is such a variable, so only one
  function reads it, which is not inlined.
- **Stacks** take 1 GB of address space each. That allows deeper recursion than a task on V8, also without optimization. The system gives memory when it is touched.
- **After 1024 of them tasks share these addresses** (`twinkle_ranges.c`). What is in use of the stack of a task that waits, some hundred bytes, is copied aside when another task needs the place, and
  copied back to the same addresses before it goes on. So nobody but the task itself may use an address in its stack while it waits. Why, and what it costs: [lighter-tasks.md](../plans/lighter-tasks.md).
- **Waiting** for time, input and sockets is in `tools/native/twinkle_wait.c`, one place for all of them, with `poll`, which every system has. The system gets the whole list each time that no task can go on,
  so with many idle connections each message costs more. The scheduler only knows whether anybody waits, and a program that never waits for the outside does not contain this file's code.
  With `-DTW_CHECK_WAITS`, which only tests use, a program looks at these lists before it asks the system, and ends with a message if they
  are wrong, since a mistake there would let it wait forever (`twinkle_wait_check.h`).
- **An error** in a task ends the task, and goes to those that wait for it. No code of the program runs after that, not even `defer`, so the stack can simply be dropped.
- **A stack overflow** is such an error too. In generated code it runs into the guard below the stack. The handler for that fault lets the program continue in a function that ends the
  task, and returns. Code in C that must not stop in the middle asks for room first (`tw_need_room`).
- **Results and values belong to objects.** `Task` and `Channel` have one field, for an object of the scheduler: `tw_task` has the result or the error, `tw_channel` the values. So the collector
  frees them when the program cannot reach them any more, also if they lead to each other. The types come before those of the program in the table for the collector, and
  only `twinkle.h` knows them. What stays is every task that has not ended, with its stack, also one that nobody can wake.
- **An error that nobody asked for** is reported at the end, although its `Task` may be gone by then. A list keeps these errors. At a collection it loses those that somebody asked for, and of the tasks that
  nobody can reach all but the one that was started first, since only that one can still be reported.
- **A turn ends after 10 ms** or a little later, if others wait: loops and circles of calls look again and again whether somebody asks for that ([Checks](parallel-tasks.md#checks)). On Wasm a task that never waits stops
  all others. Natively one thread is then busy, and the others go on.

How this was chosen, what others do and what is still open: [native-tasks.md](../plans/archive/native-tasks.md).

### Deep recursion

This gets much simpler. We choose the size of the stack: a gigabyte reserved costs nothing until it is used. A guard
and a handler on another stack turn an overflow into our own message, which `try_await` can catch. The transformation in
[stack-safety-transform.md](../plans/stack-safety-transform.md) is then needed for browsers only.

### Several threads

**The goal is what Go does.** Tasks and channels were made with goroutines in mind. The language does not promise that tasks run on several cores, and on Wasm they
take turns on one. Native programs run them truly at the same time, always on all processors that the process or its container may use. There is no flag for it.

Values cannot change, so tasks can share them. **The runtime does change them**, though:
the `own` word, vectors updated in place, and room in tails that versions share. None of that is safe with threads. Two ways out:

1. A heap for each thread, and channels that copy. Simple, but a large value is copied each time, and tasks could not move to another core.
2. Share, but take ownership away from everything a value reaches when another task gets it, so that it is **frozen**. From then on every thread reads it without a lock,
   and what a task makes itself is still updated in place without atomic operations. Tails with
   room need an atomic operation or an exact copy, dicts must not change their form,
   and the collector has to stop all threads and search their stacks.

The second fits the goal. **The design is in [parallel-tasks.md](parallel-tasks.md)**, and the steps in [the plan](../plans/parallel-tasks.md). Freezing turned out to need no walk through the
value: the compiler takes ownership away whenever something is stored outside of a local variable.

**What it means for the language.** The specification promised that a task runs without interruption between two points where it waits. That made a
`Cell` that two tasks share safe, and it could not stay with several cores. Agreed with the author on December 30:

- **A `Cell` works like an atom in Clojure.** `get` and `set` read and write one whole value. `update` reads the value, calls the function, and stores the result only if the
  value is still the same (one compare-and-swap), or else tries again. There is no lock, so no deadlock. Hence the function may run more than once, and
  must not do anything but calculate. The specification has to say so. On Wasm it never has to run twice.
- `c.set(c.get() + 1)` can lose an update, since it is two steps. That is something for the linter.
- **No transactions over several cells** (STM). What belongs together goes into one record in one `Cell`, or to a task that owns it and gets requests through a channel.
- What is stored in a `Cell` is frozen. In a program without tasks a `Cell` costs what it does today. Whether only the cells that are shared can be atomic was open. The design
  proposes [all of them](parallel-tasks.md#cells), since finding those that another task gets would need a walk.
- **A `Buffer` stays as it is**: memory without protection. Its documentation has to warn about tasks that use one at the same time. Getting and giving back its
  memory has to be safe, though.

### What others do

Read in the sources of Lua 5.5 and Go, December 2026.

| | How | For us |
| --- | --- | --- |
| Lua: a coroutine is an object | Its stack is searched only if something reaches it. If nothing does, it is freed | We search the stacks of all tasks that wait. Tasks and channels are real objects by now, so it could tell which of these nobody can reach. See [the design](parallel-tasks.md#tasks-and-channels-as-objects) |
| Lua: `coroutine.close` | Ends a coroutine that waits, and reports an error while cleaning up | A model for ending a task from outside |
| Go: finding goroutines that wait forever (`findGoroutineLeaks` in `mgc.go`) | Marking starts from those that can run. A stack is searched when the channel that it waits for was reached. Who is left can never go on. Only on request, and only reported, nothing is freed | Fits our collector: search the stacks of those that wait last. The record of a task would have to say what it waits for |
| Go: a system call that blocks | Others go on on another thread | Built only in part: a thread in such a call does not hold up the collector, but no other thread takes its place |
| Go: `runnext` | Whoever was just woken runs next | Not while tasks take turns: the order would differ from Wasm |
| Go: a turn ends after 10 ms | A signal interrupts it | Built, with checks in place of a signal |
| Go: `select` | Waits for several channels at once, and so makes time limits simple | Missing in the language. A proposal comes after the main parts |
| Go: a stack starts with 2 KB and moves when it grows | The compiler knows each pointer on it | Not possible, clang does not tell |

Papers, not read yet: [Dynamic partial deadlock detection and recovery via garbage collection](https://doi.org/10.1145/3676641.3715990) (2025, by an author of Go's search),
[Semantics of asynchronous JavaScript](https://doi.org/10.1145/3170472.3133846) (2017), [Revisiting coroutines](https://doi.org/10.1145/1462166.1462167) (2009).

## Calling C

The aim: declare a C function in Twinkle, call it at the cost of a call, and need C code of your own only for unusual
cases.

### Declaring

`extern` blocks name a JavaScript object today. C needs more: which library, which header, and which
types. So it gets a declaration of its own. One for both would promise that the two sides are alike, but they are not: C has
sizes of numbers, pointers, and memory that somebody must free, and JavaScript has promises and `null`. The words can still be
the same, and an `extern type` means the same in both. What is built looks a little different, see [Calling C](calling-c.md). The first sketch:

```text
extern "c" sqlite3 from "sqlite3.h" {
  type Db
  fn sqlite3_open(path: CString, out: Buffer) CInt
  fn sqlite3_close(db: Db) CInt
}
```

A program that reaches a C function cannot be built for Wasm, and one that reaches a function of JavaScript cannot be built natively.
The compiler says so and names the declaration. The functions of the standard library exist on both sides, so
most programs never see the difference. If a library wants to serve both targets, it needs a way to choose a module for each. That can wait
until there is such a library.

What to link belongs in `twinkle.toml`: libraries, frameworks, search paths, and C files of the project.

**Generating C has a large advantage here.** The generated file can include the real header. Clang
then checks our declaration against it, macros and `static inline` functions work, and calls with a variable
number of arguments follow the right convention, which is a special one on Apple's arm64. A backend for
machine code has none of this.

### Types

| C | Twinkle | Remarks |
| --- | --- | --- |
| `int64_t`, `double`, `bool`, `uint8_t` | `Int`, `Float`, `Bool`, `Byte` | Direct |
| `int`, `size_t`, `uint32_t`, `float`, … | Names for the boundary, `Int` or `Float` inside | Needs a rule for values that do not fit: trap |
| `T *` that we only hand around | `extern type` | Exists already. `Option` of it for null |
| `const char *` into C | `String` | Copied with a zero at the end, freed after the call. A zero inside is an error |
| `char *` from C | `String` | Copied. The declaration must say who frees it |
| Pointer and length | `Buffer`, or bytes during the call | |
| Pointer for a result | `Buffer`, or results of the function | Several results as a tuple would be pleasant |
| Structs | At first through `Buffer` or a C file | Later: records with C layout |
| Enums, flags, constants | `Int` | Generated from the header |

### Memory

- **During a call**, C may use the memory of our objects. Those that are found from its stack stay where they are, and
  only others [can move](moving-objects.md).
- **Staying alive is not enough.** The runtime may update a vector, dict or string in place while C still reads it. There are three
  separate promises: the object is not freed, it does not move, and it is **not changed**. The second holds for what a stack leads to. For the third, whatever C
  gets to see must count as shared, during the call and for as long as a handle exists. `runtime_ownership.tw` already
  gives up ownership of what is passed to the host, and handles must do the same.
- **After a call**, C must not keep such a pointer: the collector does not look into the memory of C. For that
  there has to be a handle that keeps an object alive until it is released.
- **Our strings may share an array**, see `string_layout.tw`. C must never write to them.
- **Handles of C** need closing. `defer` does this today. Finalizers could help as a last resort, but they run
  late or never, so they should not be the normal way.

### Calls back into Twinkle

C takes a function pointer and usually a `void *` for data. A generated C function can take the closure
from the `void *`, held by a handle. APIs without the `void *` need a fixed number of
prepared functions, or no support.

A callback may wait for a task. With a stack for each task this works, which JSPI cannot do through
JavaScript frames. A trap in a callback ends the program, or drops the C frames
inside `try_await`; C code may then leak or keep a lock.

### Blocking and threads

A C function that blocks holds up its thread, and tasks go on with the others. If all threads are in such calls, the rest waits, where Go would start one more. Callbacks from foreign threads are not allowed; they have to go through a queue.

### Errors

`errno` has to be read directly after the call, before the collector or the scheduler changes it. A form of
declaration that returns it as `Result` would be useful.

### The other direction

`twk build --lib` could make a C library with a header, so that programs in C, Swift or Rust can call Twinkle. Types and export
descriptions exist already for JavaScript, see [js-embedding.md](../js-embedding.md).

### Bindings from headers

Clang can print the declarations of a header as JSON. A tool in Twinkle could turn them into `extern`
blocks. Only worth it when hand-written ones become a burden.

### Safety

A Wasm program cannot touch anything its host does not give it. A native program can, and a wrong declaration corrupts
memory. Projects should have to turn C on in `twinkle.toml`, and `twk` should be able to say which dependencies use it.

## Speed

### What to expect

From the AWFY snapshot of 2026-12-29, in microseconds:

| | Twinkle | Node | Go | What limits it |
| --- | --- | --- | --- | --- |
| `list` | **4.7** | 5.8 | 9.6 | Allocation. V8 is hard to beat |
| `storage` | **16,364** | 20,534 | 21,899 | The same |
| `mandelbrot` | 17,213 | **16,932** | 23,243 | Float arithmetic, equal |
| `bubble` | 1,896 | 1,934 | **1,243** | Array access |
| `towers` | 37,913 | 7,029 | **3,079** | New records and vectors in each step |
| `bounce` | 11,760 | 3,550 | **2,862** | The same |

So **native code alone will not close the large gaps.** They come from what the program does, not from how the
instructions are translated. The compiler, `list` and `storage` could get slower, because they live from V8's
allocation.

What should improve in any case: the start of a program, short programs that end before V8 has optimized them, byte and
string work, and calls to the system.

### Objects that are never made

**Not making an object comes before making it cheaply, and before reusing it.** The trial with reuse of records and the
work on options both point there.

It is also where native code can lose by surprise. V8 removes a new object if it never leaves the function, after it has
inlined small calls. Clang does not know that our allocation is one: in a function that makes two records and only reads their
fields, it kept both. That came to 52 instructions, against 3 with the records as C variables. So what V8 does for
us today has to be replaced:

| | |
| --- | --- |
| **A pass before C is generated** | An object that is only read field by field becomes variables. It sees only what our own inliner has inlined, so that has to do more. `opt/record_vars.tw` does this today for records that a loop updates, and could be the start. Both backends gain |
| **Let clang do it** | Clang removes calls of `malloc` whose result is not needed, and did so in the same test. An attribute on a function of ours was not enough. Our allocator would have to carry that name, and then cannot run in line. To be tried in stage 1, since it costs little to try |

An object that lives only as long as the function but is passed to calls could be on the stack. That needs to know that
no callee keeps it, and the collector must recognize such objects. Later, if at all.

### Optimizations that were measured

Measured on 2026-12-30 on a quiet M4, each alone against the commit it starts from, then those that stay together. A number below 1 is
less time.

| Optimization | Benchmark programs | The compiler building itself | Decision |
|---|---|---|---|
| Records in variables ([plan](../plans/short-lived-records.md)) | Small records on V8 0.78, `storage` 0.93. Natively 0.32 to 0.79 for most | On V8 1.03 to 1.05 alone, as the pass takes time | Stays |
| Append and drop the last element of owned boxed vectors in place ([vector tails](vector-tails.md)) | A stack takes 0.37 of the time on V8, `pop` alone 1.13 | On V8 0.97 | Stays |
| `memcmp` and `memchr` for strings | Natively 0.05 to 0.6 where strings are compared or searched | Not visible | Stays |
| Repeated reads, casts and checks | Alone, small records on V8 0.88. On top of records in variables 0.95 to 1.06, average 1.00 on both sides | 1.04 on V8, 1.00 for the native code | Dropped. Branch `repeated-reads` |
| One check for room for several objects | `continuations` 0.65, `rays_and_spheres` 0.83, but `bounce` 1.20 | 1.01 | Dropped. Branch `shared-allocation-checks` |
| The limit of free memory apart from the pointer to it | `list` 0.68, `vec3_math` 0.50, `nested_particles` 0.55 natively | 0.94 natively | Stays |
| Small helpers with a match or an early return in place of their calls | All of them: no gain, as V8 and clang do that themselves. Only where it saves a record: such a loop takes 0.31 natively and 0.22 on V8, all others the same | All of them: 1.04. Only where it saves a record: 1.01 | Stays, where it saves a record |
| A second version of a function that takes the fields of a record | `permute` 0.62 natively, 0.65 on V8, all others the same | 1.00, after one look rules out most functions. 1.01 and 1.05 before | Stays |
| The same for a record that is only needed at the end of a recursion | Nothing | One function gained | Taken out |
| Functions return the fields of a new record instead of the record | `permute` 0.63 natively and 0.70 on V8, `storage` 0.83 and 0.90, `towers` 0.84 and 0.86, `bounce` 0.89 and 0.93, `bounds_recursion` 0.69 on V8. The slowest natively 1.07 | 0.99 natively, in cycles. 1.00 on V8, in processor time. A tenth fewer objects | Stays |
| **Together, those that stay** | Native programs take 0.67 of the time that V8 took before all of this, and 0.72 of what it takes with the same improvements | 0.99 on V8. Natively 3.54 s, the same as V8 | |

What was learnt:
- **A load must not overlap a recent store in part.** Clang loaded the pointer to free memory and its limit, which were next to each
  other, with one instruction, right after the pointer alone had been stored. That took 0.9 ns for every object. With another word
  between the two, making a small object went from 1.8 ns to 0.9. V8 needs 1.1.
- **Look for the case that a change is for.** No benchmark had a helper with an early return that takes a record, so the pass for
  these seemed to bring nothing. `records.tw` has two such loops now.
- **Ask first whether a function can gain at all.** Most of the time of second versions went into functions that pass records which exist
  already.
- **Fewer instructions are not less time.** Probably the removed reads and null checks were hits in the first cache and branches that never
  go the other way, which the processor does beside the real work.
- **Hiding addresses from clang has a price.** Shared checks need it, so that a collection finds every object. The addresses then take
  registers.
- `int_write_in_order` takes twice the time natively (1.9 ns instead of 0.9) although its loop has half the instructions. Each step needs
  what the step before has stored, and the M4 seems to pass that on faster in the longer loop.
- **A smaller loop can be slower on V8.** Adding pieces to a string takes 5 to 8% longer since the range of the loop is no object any more.
  V8 lets a function grow by a factor of its own size when it inlines, and the smaller loop has no room for the function that adds the piece.
- **The same machine code can take a tenth longer at another address.** Comparing short strings seemed to be 19% slower on V8, although the
  comparison was the same. What could be measured again of that, 7 to 10%, came and went with the address of the loop: V8 puts each function at a
  multiple of 32 bytes, and this loop was slow where that was one of 64 too. So such a difference in one small loop says little before
  another program shows it as well.

### What clang cannot know

Clang optimizes arithmetic, loops, registers and inlining. It does not know our rules:

| Fact | What we should do with it before C is generated |
| --- | --- |
| Fields with `mutable: false` never change | Read each once, also across calls. Clang must assume that any call changes all memory |
| The length of an array and the type of an object never change | The same for bounds checks and casts |
| A value that was cast once has that type | Remove later casts |
| A new object that never leaves the function | Do not make it, see above |
| Two objects made one after the other | One check for room for both |
| Null checks | Most are decided by the types |

**Built, measured and dropped**, see [above](#optimizations-that-were-measured). What was expected of it: a pass over the `LinkedModule` that removes repeated reads, casts and checks is the most valuable one. What it does for the Wasm backend
is to be measured too: V8 may do much of it already, but code that it has not optimized would profit.

### Runtime functions in C

`boot/compiler/codegen/c/versions.tw` lists the functions of the shared runtime that have a version in C. The emitter only declares these, so
clang rejects a version with other parameters and does not link without one. The compiler's tests see to it that the runtime still has each of them.

- Built: equality and order of strings, and search in them (`tools/native/twinkle_text.h`). `tools/native/text_check.py` compares them with simple loops, for all lengths and positions, and makes mistakes in them on purpose.
- Copying bytes becomes `memcpy`, instead of groups of eight.
- UTF-8 checks can use vector instructions.
- The hash of dicts can use instructions for wide multiplication or AES. It must keep the guarantees of [dict-hash.md](dict-hash.md).

Each such function needs a test against the version in `Instr`.

**Vector instructions are an advantage over Wasm here, and not only a gap that we could close there.**
Wasm loads its 128-bit vectors from linear memory only. The bytes of our strings are in an array of
the garbage collector, which it reads one element at a time. So `memcmp` and `memchr` have no
counterpart there without another place for strings. In C they are one call. In a loop on its own
they took a half to two thirds of the time for 8 bytes, and were 14 to 15 times as fast for 1024. What
programs gain is not measured.

**The methods of `String` search with two small functions of the runtime**, `find` and `same_at` in `runtime/text.tw`. The prelude reaches them as externs of the module
`twinkle_text`, which only the library may declare, as it does with raw memory. So there is one place to replace, and the linked module knows it by a fixed name. Functions of the prelude itself
have none: after linking they look like those of a program.

`find` in C compares the first and the last byte of what it looks for with 16 places at once. `memchr` for the first byte is as simple, but needs a call for nearly every place in a text that is full
of that byte. Texts of that kind still take a time of length times length, on both targets, as before. There are ways without this worst case,
but they first have to prepare what they look for, and most searches are short.

Clang also uses vector instructions for simple loops by itself. Ours run over tries with leaves of
32 elements, so they would have to go leaf by leaf for that.

### Papers that fit

From [a collection of papers on optimizations](https://github.com/FedericoBruzzone/papers-on-compiler-optimizations). Most of it is work that clang does for us, above all register allocation
and scheduling, or is about loops over dense arrays, which our vectors are not. What remains, and what our language makes simpler:

| Paper | For us |
| --- | --- |
| [Allocation folding based on dominance](https://doi.org/10.1145/2602988.2602994) (Clifford and others, 2014), done in V8 | Objects that are made one after the other share one check for room. We often make them in groups: a string and its bytes, an array and what refers to it. A group is complete before the next call of the collector, which its walk over new objects needs anyway. OCaml does the simple form, within straight code, in one short pass (`asmcomp/comballoc.ml`) |
| [Global value numbers and redundant computations](https://doi.org/10.1145/73560.73562) (Rosen and others, 1988), [Global code motion, global value numbering](https://doi.org/10.1145/207110.207154) (Click, 1995) | The usual way to remove repeated reads, casts and checks. In most languages the hard part is what a write or a call may have changed. Fields of our records never change, so a read is like an addition |
| [Partial redundancy elimination for access path expressions](https://doi.org/10.1002/spe.371) (Hosking and others, 2001) | The same for chains such as `a.b.c`, for Java. The authors report mixed success, partly because of aliasing and exact exceptions. We have no aliasing here, but traps have to stay in order too |
| [ABCD: eliminating array bounds checks on demand](https://doi.org/10.1145/349299.349342) (Bodík and others, 2000) | Which checks follow from comparisons before. Fits `for i in 0..xs.len()`. The length of a value never changes, which is what the method has to prove elsewhere |
| [An automatic object inlining optimization](https://doi.org/10.1145/358438.349344) (Dolby and Chien, 2000) | A record stored inside another one. Identity is what limits it in other languages, and ours is only visible with NaN |
| [With-loop fusion](https://doi.org/10.1007/11964681_11) (Grelck and others, 2006) | `map` after `filter` without the vector between them, for immutable arrays |

From compilers of languages close to ours:

- **MoonBit**, the part for Wasm GC (`moonbit-compiler`): small passes for objects that are never made. A record that is only read field by field becomes variables (`pass_stackalloc.ml`), and so does a record that a loop carries from round to round, if its fields never change (`pass_unbox_loop_params.ml`). A local function that is only called at the end becomes a jump (`pass_contification.ml`). Together a cheap first version of our own pass. The licence asks that works based on the code use the same licence, so we take ideas and no code. The native backend is not in the public source.
- **Koka** (Apache licence) compiles to C. `ParcReuse.hs` finds a dead object whose memory the next one can take, and `ParcReuseSpec.hs` writes only the fields that differ. Both rest on exact counts, which we decided against. `CTail.hs` turns recursion into a loop when the result goes straight into a new object, without being asked, unlike OCaml.

Not in the collection, and more important for us: the papers on Immix, and those on objects that are never made. [Our design](../plans/short-lived-records.md) for these starts from the papers, not from the code of another compiler:

- [Partial escape analysis and scalar replacement for Java](https://doi.org/10.1145/2544137.2544157) (Stadler and others, 2014): an object is only made on the paths where it is needed as one. Before it, [Escape analysis for Java](https://doi.org/10.1145/320384.320386) (Choi and others, 1999).
- [Call-pattern specialisation for Haskell programs](https://doi.org/10.1145/1291151.1291200) (Peyton Jones, 2007): a loop or recursive function gets the fields in place of the record.
- [Unboxed objects and polymorphic typing](https://doi.org/10.1145/143165.143205) (Leroy, 1992) and [Constructed product result analysis for Haskell](https://doi.org/10.1017/s0956796803004751) (Baker-Finch and others, 2004): records passed and returned as separate values.
- [Contification using dominators](https://doi.org/10.1145/507635.507639) (Fluet and Weeks, 2001) and [Compiling without continuations](https://doi.org/10.1145/3062341.3062380) (Maurer and others, 2017): local functions as jumps.

### Choices made for V8

Some code is the way it is because V8 was measured. These need to be measured again, and may need a setting for the target:

- `share_locals.tw` saves stack in unoptimized code. Clang does this itself.
- `byte_copy.tw` avoids eight reads in one round.
- `most_BYTES` in `owned_vec.tw` is V8's longest array.
- Growth of tails and strings, and the size of leaves.
- `Unlikely` becomes `__builtin_expect`.
- Which values travel in parts, see [values-in-parts.md](values-in-parts.md).

### From the C compiler

Profile-guided optimization fits the compiler well, since it has a perfect test load: building itself. Optimization across files, `-mcpu`,
and ordering functions by use come for nothing except build time.

## Building, running and shipping

### `twk build`

`twk build prog.tw --native -o prog` makes a native program. A C compiler is all that it needs, and `twk` itself does the rest, the same way as a native program and on Node (`boot/lib/native`):

- **The C compiler** is the one in `CC`, or else zig, or else clang. If there is none, the error names them.
- **The runtime** in C is a part of `twk`, like the library. So it always fits the compiler. `TWINKLE_C_RUNTIME` names a folder to take instead, for work on the runtime. See
  [What compiler and runtime agree on](#what-compiler-and-runtime-agree-on).
- **Options:** `--system x86_64-linux-musl` for another system, `--c-options "-O0 -g"` for clang, and `--verbose` says which files were compiled. An option for clang cannot have a space in it.
- **From C:** a folder that `twk build prog.tw --c-files DIR` has written, or one file of C written by hand, can take the place of `prog.tw`.

- **Functions of C:** the libraries and files in the section `[c]` of `twinkle.toml` become a part of the program, see [Calling C](calling-c.md).

Clang runs in a folder that only this build knows, and gets relative paths. So nobody can change a file between its hash and its compilation, and no place gets into the program.
Several compilers run at once (`TWINKLE_JOBS`, without it one for each processor and at least 8), one for each task of `twk`. `proc.run` lets other tasks go on, on V8 as well as natively.

`tools/native/build.sh` calls this command with the runtime from its own folder, a store in `target/native-store`, and short options such as `--check`.

### Zig as the C compiler

`twk` uses `zig cc`, if there is a zig, and otherwise the clang of the system. It is a clang that comes in one
download with a linker and the C libraries of other systems. So a user needs no tools from Apple, and one machine can build for others.

Compared on 2026-12-30, zig 0.17.1 (clang 22) with Apple's clang 21, both `-O2`:

| | |
| --- | --- |
| The compiler building itself | The same: 15.9 and 16.0 billion cycles |
| Benchmark programs | 1.00 on average, single cases 0.90 to 1.10 |
| Size of the compiler | 8.6 MB instead of 11.3 |
| Building a small program | 1.05 s instead of 0.7 with `-O2`, 0.42 instead of 0.27 with `-O0` |

What to know:

- **The address sanitizer does nothing.** Zig accepts the option, and a program that uses freed memory then runs without a message. So builds with
  it, or with the one for threads, use the clang of the system. The checks for undefined behaviour work with zig, and use it.
- `-O0` has checks for undefined behaviour of its own, which are switched off.
- Without `-mcpu=baseline` a program is made for the processor of this machine, and may not run on an older one.
- **For another system** there is `--target` of `build.sh`, `NATIVE_TARGET` in the environment, or `--system` of `twk build --native`. On a Linux machine
  musl is the default as well, see [Systems](#systems). There is no `--check` for another system.
- `tools/native/install_zig.sh` fetches the version that the tests are made with, and checks its hash. CI uses it.
- Zig keeps every object file without a limit. `twk` lets it do so only in a folder that goes at the end of the build. What zig has for all programs,
  such as the C libraries, stays in its global cache, which `build.sh` puts into `target/zig-cache`.

### Files that stay the same

Clang takes most of the time of a native build. So the C of a program is in many files, and only those are compiled whose text is new.

With `--c-files`, `twk` writes the files into a folder, with their names in `files.txt`. Only what is in that list belongs to the program. So `twk` never deletes a file, and
one that is left from an earlier build does no harm. The list is empty while `twk` writes, and an empty one is an error for `--native`. The folder has an
option of its own, `--c-files`, because `-o` names one file and its extension says what is in it.

**Which text a function gets** depends only on the function and on what it uses:

- A name in C comes from the name of the function, with a hash if C does not allow it. No number tells apart names that are alike.
- A type gets its id from a hash of its name. A type with subtypes gets more ids than it needs, and places its subtypes in them the same way. So a new type
  rarely moves another one, and a new subtype moves nothing outside of its family. Not every id has a type.
- A file declares what it uses and nothing else.
- What concerns all types is in the file `program.c`: the structs, the table for the collector, the globals, and `eq_record`, which finds the comparison for a type.

**Which file a function is in** depends on its name. All functions are in the order of their names, and a file ends where the hash of the next name says so. A new function
therefore changes the file that it is in, and at most the next one.

**Clang has to see small functions where they are called**, or loops get slower. There are two ways, and both are needed:

| | |
| --- | --- |
| A small function that only one other calls | is beside its caller, whatever its name. Clang puts it in place of the call and leaves it out |
| One of a few lines with several callers | has a copy in each file that calls it. The copy is only for that and never becomes code of its own |

Functions that no other file mentions are `static`. Constant strings have no copies: they are made once, and there are thousands.

**The store.** Each object file is under a hash of all that goes into it: text, headers, options, version of the compiler and system. The store is one for all programs of a user, in
`~/.cache/twinkle/native` (`TWINKLE_STORE`), since the runtime and much of the library are the same in all of them. What was not used for the longest time goes when it is larger than `TWINKLE_STORE_MB`. There is no other way to build: a first build is one that finds
nothing. The linker gets the objects under the names of their files. With the hashes as names, zig would put them in another order after each change. A file gets its name in the store only when it is complete, so builds at the same time do not disturb each other. What a build finds it copies at once, and what is gone by then it compiles. The program is the same, byte for
byte, whether its files were there or not, with the same C library: zig makes that for Linux, once for each cache folder. `tools/native/files_check.py` tests all of this with a real compiler, and
`native_build_suite.tw` each part of the key, with a script in its place.

The runtime, the collector and what shows errors are the same text in each build, and much longer than a small program. So a build knows these files by the hash of their text and reads them
only to compile them. Those of the runtime come from `tools/generate_core_lib.py`. The C that `twk` writes itself is in the store: a list of names and hashes under the hash of the compiler, and each text
under its own hash. A text is compared with its hash before clang gets it. If one is damaged or gone, all of them are made again, which only costs time.

**With traces**, a change that only moves lines of the source compiles `positions.c` and nothing else. The table of calls is a part of the object in the store. So the key of such a file also
has a hash of the code that decides what is in the tables, which is made when the library is embedded (`core_lib.call_tables`). Any
other new build of `twk` compiles nothing again. `traces.txt` beside the C says whether the program has traces, and is empty with `--strip-debug`.

**Cosmopolitan** ([jart/cosmopolitan](https://github.com/jart/cosmopolitan)) makes one file that runs on Linux, macOS, Windows and the BSDs, on x64 and arm64. It
is something for releases, not for everyday builds. Tried with version 5.1.0 on December 31, 2026, on a Mac with an Apple processor that was busy:

- The runtime and the C of the compiler build with `cosmocc -mclang`, with one change: a stack switch must not load `x28` on ARM, where Cosmopolitan has the
  address of the data of a thread. Its default compiler is GCC, which has neither `swiftcall` nor all tail calls that we need.
- The compiler built with it checks and builds itself on several cores, writes the same Wasm, and is about as fast as the one built with zig. The benchmarks are
  too, without a clear difference in this noise. It needs `-foptimize-sibling-calls -fpatchable-function-entry=0`, since `cosmocc` prepares each function for
  tracing.
- A hello world is 1.0 MB and not 0.2 MB, and the compiler 23 MB, with the code for both processors. On Apple's processors a small loader starts the program,
  which took a few ms.
- The same files run in a container for Linux on ARM: hello world, the benchmarks, and a program with tasks on two threads. Computing takes the same time there as on
  macOS. Tasks that wait for each other a lot took less processor time on Linux, but the container has fewer processors, so this is only a hint.
- Their code for x64 runs in QEMU, with the same results. Under Rosetta even plain C built with Cosmopolitan crashes, so that says nothing about our code.
- `waitid`, which one of our checks for test builds uses, is not declared there.

Not known yet: a real x64 processor; Windows and the BSDs; the native tests, above all those for tasks, faults, stack
overflow, connections and started programs; how the loader gets to a user; and C libraries, which have to be compiled with its tools or loaded at run time.

`twk` could fetch a pinned zig with a checksum when there is no C compiler, as it is planned for the seed.

### What compiler and runtime agree on

Each such thing is written in one place, and the other side gets it from there. No number is counted by hand on both sides:

| | Written in | How the other side gets it |
| --- | --- | --- |
| Types of the runtime: tasks, channels, pointers | `TW_TYPES_OF_RUNTIME` in `twinkle.h`, one line for each | The compiler does not know them. It counts the types of the program from 0, and `TW_ID` puts these behind. `twinkle_types.h` makes the names and the table for the collector from this list and the one of the program |
| Places of fields, sizes | The structs | Clang works them out |
| State of the collector, and what a thread has in it | `boot/collector/heap.tw`, which reserves the memory for both | The runtime gets two addresses, and knows nothing about what is there. `collector_bench.c` calls the functions of `heap.tw` |
| Where the free room for small objects is (`next` and `limit`) | `struct tw_room` in `twinkle.h`, as the code of programs uses it for each object | `twinkle_heap.c` says with each call where the two words are, see `use_range` in `heap.tw` |
| Functions of the collector | `boot/collector/program.tw` | `twinkle.h` declares them for `twinkle_heap.c`. The C of the collector includes that too, so clang refuses other parameters |
| Which compiler wrote the C in a folder | A hash of the code of the compiler, made when the library is embedded (`core_lib.sources`) | `--c-files` writes it into `version.txt`, and `twk build DIR --native` refuses any other |

Nothing about versions is in the C, since each version would then compile all files again. A program that is built at once needs no check, because the compiler and its
runtime are the same `twk`. With `TWINKLE_C_RUNTIME` the runtime is meant to be another one than that of `twk`. There clang notices what does not fit, as far as it is
declared or defined on both sides. `tools/native/agree_check.py` tests this with changes on one side only.

### `twk run`

**On macOS with arm64 most programs and tests run from memory, by our own machine code and without a C compiler,** see [Running from memory](running-from-memory.md). What follows is for the others: programs with functions, files or libraries of C, and all programs on other systems.

**They go through the C compiler (author, December 31, 2026).** `twk run` builds the program as `twk build --native` does, with the same options and the same store, and then the program takes the place of
`twk`: it has its input, output, signals and exit code. The program stays in the store, so a program that did not change starts without compiling or linking. [`twk test`](test-blocks.md) builds
in the same way. Without a C compiler both end with the same message as a build. An `extern` for JavaScript is an error, as in each native build. The compiler on Node, such as `twk` from npm, runs Wasm.

How it works:

- **What is kept.** A linked program is in the store as `KEY.program`. The key has the keys of all its objects, the compiler, the options, and what the linker gets after them. Twinkle and C of an unchanged program are
  made each time, since that is how `twk` finds the key, but clang is only asked for its version, and to read the headers of C functions, which can be other ones. Programs count for the limit of the store like objects.
- **C libraries.** A program that links one is linked each time: the file of the library can be another one, and only the linker knows which one it takes.
- **`exec`.** The program becomes the process that was `twk`. So whoever started `twk` has the terminal, signals and exit code of the program without anybody in between, and the memory of the compiler
  is free. `proc.args()` starts with the path of the source as on Wasm.
- **Several at once.** A program moves into the store when it is complete. If another build removes it before it starts, `twk` builds again. A program that runs needs its file no more, also not for a trace.
- **Variables for the runtime**, such as `TW_HEAP_MB`, count for `twk` as well as for the program.

`tools/native/run_check.py` checks this.

The price is the time after a change, which is mostly clang. Our own [code generator](../plans/machine-code.md) takes its place step by step, behind the same command. It keeps the runtime of native programs: collector, tasks on all cores, C libraries.

**Not taken** (author, December 31, 2026), with what was known of them then:

| | Fits | Speaks against it |
| --- | --- | --- |
| [Cranelift](https://github.com/bytecodealliance/wasmtime/blob/main/cranelift), [MIR](https://github.com/vnmakarov/mir), [QBE](https://c9x.me/compile/), [TPDE](https://github.com/tpde2/tpde) | Exist, and compile fast | Their own rules for calls and stacks, and no way to tell them all that we know of our values. Cranelift is a library in Rust, MIR has only tail calls without arguments, QBE writes assembly, TPDE no files for macOS |
| TinyCC | Compiles C at once | No `musttail` and no `swiftcall`. arm64 on macOS was not tried |
| A Wasm engine inside `twk` ([Wasmtime](https://docs.wasmtime.dev/stability-tiers.html) 52) | Runs our Wasm today, a small program starts in 0.02 s | Another runtime than that of native programs: no C libraries, tasks on one core, all host functions once more. Rust, and the program `wasmtime` has 46 MB |
| An interpreter for the `LinkedModule` | Also useful to check both backends | Slow programs |

To compare with, measured on a busy machine: `twk run` of a small program on V8 takes 0.3 s. Building it with zig and starting it takes 1.1 s after a change and 0.2 s when nothing changed. Three
small programs needed this much processor time:

| | Native, `-O2` | V8 | Wasmtime with its copying collector |
| --- | --- | --- | --- |
| Many calls | 0.6 s | 1.0 s | 1.3 s |
| Trees | 0.1 s | 0.6 s | 0.6 s |
| Vectors and strings | 0.03 s | 0.7 s | 0.2 s |

### Bootstrapping

The generated C of the compiler is a complete source of the compiler for any system with clang. It could take over the role of
the Rust stage0: `cc` builds `twk`, and `twk` builds itself. That would end the need to teach stage0 each language feature before
the compiler can use it, see [compiler-architecture.md](compiler-architecture.md).

Against it: generated C is not readable, so one has to trust the build that made it. It is large, and belongs with a release rather than in
the repository. The Rust compiler can stay as a second opinion for as long as it is useful.

### Systems

Programs run on macOS with arm64, and on Linux with arm64 and x86-64. Browsers stay with Wasm. Windows is a separate project, mostly because of host
functions. Tasks need code for each processor, to switch stacks. It is there for these two.

**There is one way for all systems, and no `#ifdef` for any of them.** What the runtime asks the system is POSIX, or a call that macOS and Linux share. If a system
refuses something, the program ends with a message and does not try a second way. This also keeps the way open for Cosmopolitan, which offers the same calls everywhere. Only processors differ, in `tools/native/twinkle_processor.h`: which registers a function has to leave as
they were, and how to switch between stacks. One exception could not be avoided: after a stack overflow the program continues in another function, and each system has its own names for the registers in the context of a signal. Where systems would show a difference, the runtime does the work itself:

| | What differs | What we do |
| --- | --- | --- |
| Stack | Each system has another function that says where it is, and other sizes of the guard behind it | Each stack is memory of our own, also that of the top level, with a guard that is larger than any frame. So the collector and the handler for faults know both ends |
| Large pages | Linux may give 2 MB at once, for a task that needs a few KB | Stacks end in the middle between two places where so much fits, 1 MB before the end of their range |
| Leaving the handler of a fault | On macOS a program that jumps out of it ends at the next fault | The handler changes where the program continues, and returns |
| `poll` | macOS answers for `/dev/null` that it cannot be asked | Every answer except "nothing yet" means: read, which tells what is the matter |
| A connection that one side has closed | macOS forgets it after 60 s and resets it. The other side can still read what came, and then gets `ECONNRESET` in place of the end. Linux forgets it too, and gives the end | `@std.net` passes on what the system says, `.Closed`. Nobody can tell afterwards whether the end had come. The tests of connections run alone, so that no turn of another one takes that long |
| Default size of the heap | A container can have far less memory than the machine, and is stopped without a message if it takes more | Half of what the machine has, or half of the limit of the container or service. No POSIX call tells that limit, so it is read from files (cgroup v2 and v1), which are not there on macOS |
| Errors of files | The texts of macOS, glibc and musl differ, and all of them from those on Wasm | The code, text and full path that programs see on Wasm. Paths are resolved first, as there: `""` is the current folder, and `missing/..` exists |
| Order of a folder | The system's own, different on each | By name |
| NaN | x86-64 sets the sign of a NaN that it calculates, arm64 does not, and clang gives one without if it calculates ahead | The compiler removes the sign in `Float.bits`, for Wasm too, which leaves it open. A NaN with other bits keeps them |
| `char` | Has no sign on Linux with arm64 | `-fsigned-char` |
| `memcmp` | One byte after the other in musl | A function of our own for strings |
| Standard output | musl ignores a wish for a larger buffer | We bring the buffer |
| `sin`, `pow` and others | Last digit | Accepted, see [Host functions](#host-functions) |

**Address space.** A program reserves far more than it uses, for the heap, the stack and buffers. For the heap it is about seventeen times its limit, see [Memory and its limit](#memory-and-its-limit). Linux allows that by default. If it is told to promise only the
memory that it has (`vm.overcommit_memory=2`), or if there is a limit for the address space (`ulimit -v`), the program ends at the start with a message.
A smaller `TW_HEAP_MB` helps then, as long as there is room for the stack, and the message says so. Each task that waits needs a stack as well. If the system gives no more, the program ends with a message that says so. On Linux
the number of mappings has a limit too (`vm.max_map_count`), and each stack takes two: the part that can be used, and what cannot be touched between it and the next one.

**Large pages of memory.** Only whole pages can go back to the system. Pages are smaller than a block of the collector on all systems but some Linux machines with arm64, which have pages of 64 KB. There a block that goes back alone keeps
its memory, so the program may take somewhat more than its limit.

**A program for Linux is one file** that needs no library of the system, because musl is linked into it. So it runs on every distribution, and in an empty container. A program with
glibc would need that version or a newer one on the other machine. What speaks for glibc, a fast `malloc`, does not matter here, since objects have a heap
of their own. `--target x86_64-linux-gnu` makes such a program all the same, which C libraries that only exist for glibc may need. With arm64 that is tested. With
x86-64 it is not: under the emulator of a Mac such programs of zig crash before `main` as soon as they have a larger array that starts with zeros, also without any code of ours. A real processor has to show whether
that is the emulator.

Clang on macOS comes with the command line tools of Xcode. The linker signs programs for use on the same machine; passing them on to
others needs a signature from Apple's program.

## Debugging

### Traces

An error prints the same text as on Wasm. The finished program has all it needs for that, and a program that does not fail
does no more work. The other ways that were looked at are in [the plan](../plans/archive/native-traces.md).

**While building:**

1. The C of a function starts with `#line 1 "twinkle/NAME"`, so clang counts its lines from there, and the text has nothing that depends on other functions.
   Which line comes from where in Twinkle is in one block of data, `tw_positions` in the file `positions.c`, apart from all functions (`boot/lib/debug/native_positions.tw`).
   A copy of a small function in the file of a caller counts the same lines under the same name. Only lines that contain a call have an entry, since nobody can ask for others.
2. Clang writes assembly, with the line of each instruction and all functions that were put into each other on the way there. `twk` puts a label behind each call and
   adds a table of them (`boot/compiler/codegen/c/call_table.tw`, read by `boot/lib/debug/native_calls.tw`). That works on the text, so there is no reader for object files or
   debug data, and nothing that differs between systems but how a section is called. A clang that does not write these calls is refused. A table is named after its file.
   The assembly then becomes an object as a part of a C file that has only one line, `.include`: clang reads that itself, and starts one more process
   for a file of assembly. The objects are the same.
3. The program that shows the error is linked in, made from `boot/native_trace_renderer.tw`. `twk` has the sources of it in itself, like those of the collector, and writes the C once
   (`boot/compiler/native_renderer.tw`): the store keeps it under a hash of the compiler, which `tools/generate_core_lib.py` takes. It is compiled without the options of the program, so all programs share its objects. It uses the modules that write the text for Wasm. It is a whole program of its own: the compiler puts a prefix in front of its names, and `twinkle.h` renames the few that are the same in all programs (`TW_RENDERER`).

Both blocks are small without having to be unpacked: names share their start with the one before, and positions and calls are steps from the one before
(`boot/lib/debug/steps.tw`), which mostly need one byte. The section `twinkle.debug` of a Wasm module has the same steps.

**When a program fails**, the addresses that the calls on the stack return to are noted by following the frame pointers. An error of a task keeps those of its own stack,
whoever waits for it. Then the renderer runs on a new stack with fresh memory, so it does not matter whether the program has any left. If it fails too, the message
comes alone.

**What the trace shows**, on both backends (`boot/lib/debug/repeated_calls.tw`): calls that repeat are there once, with how often, also if several functions call each other in turns.
Of a long list the middle is left out, so the innermost calls stay and the outermost ones, which say where it started. V8 gives at most the 1000 innermost calls, and natively
no more are noted. If there were more, nobody knows how many and where they started, and the trace says so.

**Names after our own inliner**, on both backends: a line of the trace has the name of the function that its place is in, and not of the one that the optimizer put the code into. That name comes
from the syntax tree (`boot/compiler/codegen/enclosing_function.tw`) and is stored with the file of the place. Code of the library that was put into a function of the program has the place of the
call (`boot/compiler/opt/inline.tw`), since a trace shows no places in the library. The function that the code was put into has no line of its own. What that would take is in
[the plan](../plans/archive/native-traces.md#a-line-for-each-call-that-our-inliner-removed).

**When the stack runs out**, the handler of the signal has the registers. The innermost function never counts, since it had not started. Its table says whether it had its frame already, and so
where the address of its caller is.

What clang may not do in a program with traces: make one call out of two (`TW_KEEP_CALLS_APART`, `TW_APART`), and give up a frame that the specification keeps (`TW_KEEPS_FRAME`). The
trampolines of closures keep theirs as well: clang puts the closure into them, and then the attribute of the trampoline decides.
A frame that it has to give up has no position, in case it stays.

`--strip-debug` leaves all of it out, and an error shows its message and a note, as in a build for Wasm.

`tools/native/trace_check.py` compares the text of many errors with the one on Wasm.

### Debuggers

- With `-g`, a debugger finds its data and shows the functions of the C. Lines count from the start of each function.
- Names in the debugger are the names in C. A script for `lldb` could show strings, vectors and dicts as values.
- `perf` and Instruments work without any help from us.

## Testing

Two backends for the same module are the best test we can have: **every program must behave the same in both.**

1. Fixtures and the boot suite, compiled natively. A few tests are about Wasm itself. They are named in a list, and `tools/native/suite_check.py` makes sure that they and no others stop at that.
2. `program_fuzz`, `vector_fuzz` and `library_check` with a choice of target.
3. The compiler, built natively, must write exactly the same Wasm for itself as it does on V8. This exercises almost everything at once.
4. Modes of the collector, chosen when a program starts (`tools/native/twinkle_heap.c`): collect at every allocation, or every n-th; fill freed memory with a pattern; check
   all objects before marking. Without them, missed roots show up as rare crashes far from the cause. The check looks at **all objects since the last collection, also
   those that are dead by now**: each was complete when the next one was made, and what it refers to was alive then. So a missing reference shows at the next collection, and does
   not depend on whether anybody uses it. `tools/native/connection_check.py` makes mistakes in the connection on purpose, and all have to be noticed.
   `tools/native/direct_check.py` looks at parts of the runtime by themselves: drivers in C call the real scheduler and the real functions, and compare what is written down
   after each step, such as the queue of tasks, the ring of a channel and the roots, with what has to be there.
5. Clang's checks for undefined behavior and wrong addresses. The second needs help with a conservative collector.
6. At `-O0` and `-O2`. A difference between them points to undefined behavior in our C. The collector is always built with `-O2`, so it is the sanitizers that look for that there.
7. The collector alone, on Wasm: random heaps against a model that finds what is alive in the simplest way.
8. The collector with several threads (`tools/native/shared_heap_check.py`), from C, with the thread sanitizer. A thread that waits for something that cannot come is found by looking who waits for what, never by a limit of time.
9. Objects that move after each collection (`TW_GC_MOVE=1`), and a search in all memory for places with an address that nobody knows: [tests of moving](moving-objects.md#tests).
10. The same program written as a loop, with recursion, with a helper, with a record field and with a closure. The times should be close to each other, on both
   targets, because speed must not depend on style. This is a measurement and not a test that can fail by chance.

**The outcome must not depend on luck or on what else the machine is doing.** Limits count processor time, `make test TEST=native` runs the same random
programs each time, and forced collections come exactly as often as a test says. A program for which every allocation is too often names its interval in its first lines. New random
programs are for `make test TEST=fuzz` and the nightly tests, which print the seed of a failure.

**On Linux** the same tests run. In CI (`.github/workflows/native.yml`) they do so on machines with each of the two processors. From another system, `tools/native/linux_check.sh` compiles there and
runs the programs in a container, with `--arch amd64` for the other processor if the container system can emulate it. `NATIVE_TARGET` and `NATIVE_RUN` in `check.py` are
what it is made of. What has no counterpart on Wasm is in `tools/native/system_check.py`: the size of the heap, the end of the stack, the registers, memory that goes back to the system, and NaN. For tasks it is `task_check.py`: switching, stacks that run out, very many tasks, and input that arrives in between. In which
order tasks go on that wait for something is in `tools/native/wait_check.py`, with a system that is made up: a list says what the runtime has to ask, and gives the answers. The
address sanitizer needs the clang of the system that the program runs on, so its builds are only for macOS and for Linux machines.

Rosetta, which emulates x86-64 on a Mac, also in containers, ends a program with an error of its own when the stack runs out between two pushes at the start of a function. A
few lines of C show it, and whether it happens depends only on where the stack starts. So a program for x86-64 can crash there instead of saying `stack overflow`, and
`task_check.py` tries another start if a program ends exactly like that. No start is right for all programs. CI has real processors.

[Wastrel](https://codeberg.org/andywingo/wastrel) compiles Wasm with garbage collection to C as well, and uses Whippet. It needs Linux, and GCC for tail calls, so it is nothing to build on, but
a good comparison: the same `.wasm`, with our host functions added, in a container.

## Risks

| Risk | What we do about it |
| --- | --- |
| Slower than V8 where much is allocated | The first stage measures the best case, before a collector is written |
| Objects stay that V8 removes today | Compare the number of allocations with V8, not only the time. See [Objects that are never made](#objects-that-are-never-made) |
| The collector in Twinkle is too slow, or the compiler gets in its way | The [trial](#written-in-twinkle) says no. C as the way out |
| The collector misses a reference, memory is corrupted | Collect at every allocation in tests, from its first day |
| Undefined behavior in C, wrong results only at `-O2` | The table under [Where C differs](#where-c-differs), sanitizers, both levels in tests |
| Building takes too long | Many files, a runtime compiled before, `-O0` for daily work |
| Two backends drift apart | They share everything up to the `LinkedModule`, and the same tests |
| Garbage kept alive by chance | Measure memory against V8. Usually small with 64-bit addresses |
| Tied to clang | Conventions behind macros; other compilers may be slower, not wrong |
| Work never ends | Each stage below is useful by itself, or tells us to stop |

## Worth the shift

The author's goal: the native `twk` has to feel truly worth the change. The same speed and abilities on another backend are not enough. So the main track does not end
when everything works natively, but when this holds, measured against the compiler on V8 on the same machine:

| What | On V8 | Native today | Goal (proposed) |
| --- | --- | --- | --- |
| The compiler builds itself | 4.1 s | 4.0 s | under 2 s, on several cores |
| The same after a small change | 4.1 s | 4.0 s | under 1 s, by reusing results |
| Start of an empty program | 23 ms | 2.5 ms | reached, keep it |
| Size of `twk` | 78 MB | 9 MB | keep it near 10 MB, with traces and the C runtime |
| `twk test` on the compiler's own suites | one core | several cores for running, but not the few tests about Wasm itself | several cores, for compiling and for running |
| Memory while the compiler builds itself | to measure | to measure | clearly less |
| Abilities | | | programs that stand alone, C libraries, tasks on all cores |

**Speed is a feature,** so it is tested like one. A change that makes a program slower needs a reason, just like one that breaks it. Time depends on what else runs, so the regular
tests count instructions and objects, against numbers that are kept in the repository. The numbers are in
`tools/native/costs.txt`. Time is measured before each merge, on a quiet machine. Averages hide things: each case is
looked at by itself, in all its runs.

An optimization is judged by two numbers that are kept apart: how much faster programs get, and what it costs the compiler, which has to run it on every build and is itself
more code to compile. The compiler building itself shows only the sum of both, so an optimization that brings nothing there can still be a good one for other programs. The reverse
also happens: the static ownership analysis made some programs faster and every build several times slower, and was removed.

The first two rows are where nothing is gained yet. V8 is as fast as clang's code on long runs, so better code alone will not get there: several cores and reuse will.
They follow step 7 directly (see [native-speed.md](../plans/native-speed.md)) and are part of the goal, not something for later.

## Stages

Sizes are relative to each other.

| | Stage | Size | Tells or gives us | Stop if |
| --- | --- | --- | --- | --- |
| 0 | **Count copies** in today's runtime, [measurement A](#settling-it-early). Done | S | Exact reference counts are not worth a trial for now | |
| 1 | **Experiment**, done, see [the results](#what-the-first-stage-showed). C for the `LinkedModule`, no collector, only printing. AWFY and some fixtures | M | Whether calling, casts and allocation can be fast | Calls, casts or allocation are clearly slower than on V8 even though nothing is ever freed, and no known remedy helps, see [Decisions](#decisions) |
| 1b | **Trial for the collector**, done, see [the result](#written-in-twinkle). Raw memory, the check against allocation, and a marking loop in Twinkle on a native heap of more than 4 GB, against the same loop in C. Whippet on macOS and Wastrel in a container for comparison | S | Whether the collector can be written in Twinkle | The loop is clearly slower than in C and the reason cannot be removed. Then the collector is a library or written in C |
| 2 | **Collector and host functions.** The compiler builds itself natively, with identical output | L | A real program, and a compiler without V8 for `build` and `check` | It needs much more time or memory than on V8, and sticky marks would not change that |
| 3 | **C interface.** Numbers, strings, handles, buffers, linking, C files | M | The first thing Wasm cannot do | |
| 4 | **Tasks**, stack overflow and traces, done | M | All programs work, except those that use JavaScript | |
| 5 | **Speed.** Objects that are never made, repeated reads and checks, sticky marks, constants | L | Each part measured alone, and dropped if it does not pay | |
| 6 | **`twk` as a native program**, for everything but running Wasm: language server, releases, Linux | M | The dream | |
| 7 | **Bootstrapping from C** | S | Rust is optional | |

### When it is complete

The native backend is complete when every program that uses no JavaScript of its own gives the same output as on Wasm, traps
included, on macOS and Linux. What does not work yet:

- `run_wasm`, and `extern` blocks for JavaScript. Both stay with Wasm.
- C libraries.

After stage 2:

1. **Linux early**, done. The native tests run there and in CI.
2. Tasks and channels, done, see [Tasks](#tasks).
3. Results and channels that nobody can reach are freed, done, on Wasm as well.
4. Traces, done, see [Traces](#traces).
5. C libraries. They are something that Wasm cannot do.
6. `twk` as a native program, done, then releases.

More speed waits in [a list](../plans/native-speed.md) until these are done.

Robustness is work of its own and not a by-product: a clear error for a stack overflow and for everything that is not supported, and programs that
run for hours without growing.

Callbacks, structs, generated bindings, threads and layouts come after stage 6, or when a program needs them.

### The first stage

It does not have to be complete, but must not make later choices impossible:

- `LinkedModule` in, C files out.
- All reads, writes and references through macros.
- The 8-byte header with a type id.
- `swiftcall` for functions with several results, `musttail` where signatures are equal.
- Allocation that adds to a pointer, in line, and never frees.
- Checks as in Wasm. Leaving them out would make the numbers meaningless.

Measure on a quiet machine, in alternating runs against `tools/twk_on_node.sh run`: AWFY after warm-up, start-up time, the time of clang, the largest
memory, and the share of time in allocation. Also measure with a small heap that is reused, because fresh memory from the system is slower than memory
a collector would give back.

AWFY says little about versions that are kept, and that is what the language is about. So these are measured too:

- Updates in a loop with one owner, and the same with a version kept after every 1, 10 and 100 updates, for vectors and dicts.
- Small records through calls and recursion, and records in records.
- Loops over vectors of numbers: reading and writing in order and at random, and sorting.
- Dicts: insert, update, look up, go through all.
- One real program, such as the parser.

For each: time, largest memory, number and size of allocations, size of the program. Comparisons with C, or with other languages
that compile immutable values to native code, such as Koka and MoonBit, are for later. They must do the same thing: an array that is changed in place is
no replacement for a vector whose old versions are kept.

### What the first stage showed

Measured on an Apple M4 on a quiet machine, `examples/performance/native/run.py`, five alternating runs. Time relative to V8, less is faster:

| | All cases | AWFY alone |
| --- | --- | --- |
| As it is: every object lies in fresh memory | 0.98 | 1.29 |
| **Memory touched before**, nearer to a collector that gives memory back | **0.85** | **1.07** |
| The same without null, bounds and cast checks | 0.76 | 1.00 |
| `malloc` for each object | 1.19 | 1.88 |

No collector is part of these numbers, and it will take some of the gain. An empty program starts in about 5 ms instead of 25.

The compiler runs natively and writes the same bytes as on V8. So calls, casts and allocation are fast enough, and **the answer is to go on**.
What is slower has causes that are known:

- **Short-lived small records**, up to 2.2 times slower. V8 removes them. With `malloc` clang does too, and the worst case goes from 2.2 to
  0.6, but all other allocations get slower. So this needs the pass of our own, see [Objects that are never made](#objects-that-are-never-made).
- **Branches that clang turns into a calculation.** That is better where a branch cannot be predicted and worse where it can, because each step
  then waits for the one before. Strings stepped over characters like that, although they are nearly always ASCII. With a loop of its own for ASCII, `json` takes
  less than half the time natively, and V8 gained as well. From 1.4 that leads to about 0.8, worked out and not measured side by side. Clang options against such calculations in general lose in sorting random numbers and in counting words, and nothing is left on average.
- **Checks** cost about a tenth. That is the most that removing repeated ones can gain.

`queens`, `list` and `bounce` are 1.1 to 1.2 times slower and were not looked into.

A lesson for measuring: sorting the same numbers in every round looked twice as slow as V8. The processor had learned the comparisons by heart, which only
helps code with branches. With other numbers each time, native is as fast or faster.

## Decisions

Decided:

- Native code through C.
- Wasm remains, for the browser and JavaScript.
- The native `twk` does not run Wasm. Its `run` and `test` build native programs, see [`twk run`](#twk-run).
- Tail calls are promised, see [the specification](../spec.md#79-calls-that-give-up-the-frame).
- C functions have a declaration of their own, apart from the `extern` for JavaScript, see [Declaring](#declaring).
- Functions such as `sin` and `pow` may differ in the last digit between the targets. Nothing else may: arithmetic,
  `sqrt`, rounding, and the way from text to `Float` and back give the same bits everywhere.

Recommended, to be confirmed before the stage that needs them:

| | Recommendation | Stage |
| --- | --- | --- |
| Start | `LinkedModule` | 1 |
| Compiler | Clang only at first | 1 |
| Tail calls | `musttail` between functions with the same parameters, by padding where a cycle needs it, also through function values. No trampoline is needed | 1, done |
| References | Plain pointers with a low bit for `i31`, behind macros | 1 |
| Moving objects | Never | 2 |
| Collector | Our own, [in Twinkle](#written-in-twinkle), blocks with lines, conservative for stacks | 2, the trial is done |
| Raw memory | Separate from `Buffer`, 64-bit addresses, only for the library | 1b, done |
| Knowing the owner | A hint in the header beside the tracing collector, no exact counts, see [measurement A](#result-of-a) | 2 |
| Linear memory | Reserve 4 GB, keep 32-bit addresses | 2 |
| Tasks | A stack for each | 4, done |

Open, and yours to decide:

1. Is the [result of stage 1](#what-the-first-stage-showed) good enough to go on? The mark was: level with V8 over all of AWFY, and no program more than 1.5x slower, **as a mark and not as a verdict**.
   What misses it is looked into, and the cause decides: objects that need not be made, and repeated reads and checks, have known remedies.
   Slow calls, casts or allocation do not, and would be a reason to stop. Even without a gain in speed there remain a `twk` that stands on its own and the use of C.
2. **Settled (author, 2026-12-31):** a native code generator replaces the C compiler for [`twk run`](#twk-run) and `twk test`, see [Running from memory](running-from-memory.md). On macOS with arm64 it does so for all programs that do not use C. **Settled (author, 2027-01-01):** the native `twk` is the canonical one, and `twk build` uses that generator by default once it covers macOS and Linux. The C compiler and Wasm are then behind flags.

## All ideas in one table

So that nothing gets lost. **Ideas for speed and memory** have a list of their own, with what is open: [native-speed.md](../plans/native-speed.md). "Both" means that the Wasm backend could gain too.

| Idea | Gain | Effort | Needs | Both |
| --- | --- | --- | --- | --- |
| Compare records by content only | Allows records without identity | S | Changes a documented rule, and `==` of an object with itself is no longer free | Yes |
| Large stack in place of the stack-safety transformation | Simplicity | S | Stage 4 | |
| C: numbers, strings, handles | Opens C libraries | M | Stage 2 | |
| C: callbacks | Most user interfaces | M | Handles that keep objects alive | |
| C: records with C layout | Comfort | M | | |
| C: blocking calls on threads | Tasks go on | M | Stage 4 | |
| C: bindings from headers | Comfort | M | | |
| C library from Twinkle | Use from Swift, Rust, C | M | Stage 2 | |
| Interpreter for the `LinkedModule` | `twk run`, checks both backends | M | | Yes |
| Threads with a heap each | Several cores | L | Collector state in one struct | |
| Shared values between threads | The same without copies | XL | Safe ownership | |
| Linux | More users of the binary. Done | M | Stage 4 | |
| Raw memory for user code | Structs of C without copies | S | A decision on safety | |
| Machine code without C | No clang, stack maps, any tail call | XL | Reuses collector and host functions | |
