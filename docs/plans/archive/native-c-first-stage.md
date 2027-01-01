# C backend: the first stage

Done. The results are in [the design](../../design/native-backend.md#what-the-first-stage-showed).

The experiment that [the design](../../design/native-backend.md#the-first-stage) asks for: C for the
`LinkedModule`, no collector, just enough of a host to run benchmarks. It answers one question, before
anyone writes a collector: **can calls, casts and allocation be as fast as on V8?**

It may be thrown away. What is learned from it goes into the design document.

## What is built

`twk build prog.tw -o prog.c` writes C, as `-o prog.wat` writes WAT. A script compiles it with clang.
`twk` does not call clang itself in this stage.

| Part | Where | Notes |
| --- | --- | --- |
| Emitter | `boot/compiler/codegen/c/` | From the `LinkedModule`, after linking. Files are named by what they do |
| Runtime header and host functions | `boot/compiler/codegen/c/` or `tools/native/`, one place | Object header, macros, allocation, checks, traps, `println`, `error`, `now`, printing floats |
| Script | `tools/native/` | Builds a program and runs it, with flags for the checking build |
| Tests | `boot/tests/suites/` for the text of the C, `tools/native/` for running programs | Output and exit code are the same as with `target/twk run` |

An instruction or import that is not covered ends the build with an error that names it. It must never be
left out in silence.

## Rules

These come from the design and keep later choices open.

- Every object starts with the 8-byte header with its type id. All reads, writes and references go through macros.
- References are plain pointers, `i31` has the low bit set.
- Allocation adds to a pointer, in line, and never frees.
- **All checks that Wasm makes are made**: null, bounds, casts, division, unreachable. Without them the numbers mean nothing.
- Integers wrap, shifts are masked, floats are not fused (`-ffp-contract=off`), conversions trap or saturate like the instruction.
- `swiftcall` for functions with several results.
- `musttail` where the parameters agree. A function that calls itself is a loop. In a cycle of functions
  called by name or through function values the parameters are padded.
  [Spec 7.9](../../spec.md#79-calls-that-give-up-the-frame) holds at `-O0` too.
- Order of evaluation is that of the Wasm code: a value on the stack that a later instruction could change is stored first.

The checking build adds `-fsanitize=address,undefined` as far as it works with the allocator, and assertions that a pointer
leads to an object with the expected header.

## Steps

1. **Emitter for the instructions of small programs**, tested one group at a time against `target/twk run`.
2. **AWFY** gives the same checksums.
3. **Random programs and the library check** run natively, as far as their host functions exist. Both compare with known results,
   so they find wrong C better than examples do.
4. **The compiler itself as C**: it only has to compile. That shows the time of clang and the size on real code, and whether the
   output has to be split into several files.
5. **Expressions as a small tree** instead of strings, once the steps above pass. The emitter has to know which locals an
   operand reads, to store it before one of them changes. Kept beside a string, that can be forgotten, and the C is silently
   wrong. Derived from a tree, it cannot, and one printer places all parentheses. Statements and declarations stay text.
   This is no place for optimizations: they belong into the shared IR, where Wasm may gain as well.
6. **Measurements**, and a section with the results in the design document.

The programs to measure are written at the same time, independently of the emitter: `examples/performance/native/`.

## What is measured

Against `target/twk run` on a quiet machine, in alternating runs, after warm-up, `-O2`:

- AWFY.
- Updates with one owner, and with a version kept after every 1, 10 and 100, for vectors and dicts.
- Small records through calls and recursion, records in records.
- Loops over vectors of numbers, in order and at random, sorting.
- Dicts: insert, update, look up, go through all.
- A program that works like a parser.
- Calls that give up the frame, by name and through function values.

For each: time, largest memory, allocations, size of the program. Also start-up, and the time of clang.

Fresh memory from the system is slower than memory that a collector would give back, so the time for touching new pages is measured apart.

Two variants are measured because they decide what comes next:

- **Without checks**: the most that removing repeated checks could gain.
- **`malloc` in place of our allocation**, for programs with short-lived records: whether clang removes them.

## How to decide

The mark is the time of V8 over all of AWFY, and no program more than 1.5 times slower. What misses it is looked into, and
[the cause decides](../../design/native-backend.md#decisions).

## Not in this stage

A collector, tasks, externs, `Buffer` beyond what the runtime itself needs, traces, other systems than macOS on arm64, and a `twk run` that uses C.
