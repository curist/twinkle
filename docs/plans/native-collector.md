# Native programs that free memory

Stage 2 of [the native backend](../design/native-backend.md#stages). [The trial](archive/collector-trial.md) showed that a collector can be written in Twinkle. Now it is
connected to running programs. **At the end the compiler builds itself natively, with the same output and reasonable memory.**

Where we start (Apple M4):

| The compiler builds itself | Time | Largest memory |
| --- | --- | --- |
| On V8 | 3.65 s, on several threads | 1.2 GB |
| Native, nothing is freed | 2.9 s, on one thread | 9.0 GB |

Files, printing and time already work natively. Of the host functions that the compiler uses, only tasks, channels and `run_wasm` are missing, and `build` and `check` do not call them.

## The design question: marks and starts of objects

A collection finds addresses on the stack that may be anything. For each it has to know whether it lies in an object that may still be in use, and where that object starts.

**Settled: no cost when an object is made.** This is built and tested in `boot/collector`, and not connected to programs yet.

- Two tables beside the heap have a bit for each 8 bytes, set where an object starts. `starts` has the objects that were alive in the last collection, `marks` those that the running one
  finds. Then they swap. So the old table is valid while the stack is searched, and each object is on the mark stack at most once.
- A table with a byte for each line says whether it is free, used, or part of a range that allocation took since the last collection. New objects lie in a range one after the
  other, and a word that is 0 follows the last one.
- When something on the stack leads into such a range, it is walked once, and its objects go into `starts`.
- An address just behind an object counts as well. The price: an address of an object also keeps the one directly before it alive.
- Large objects have blocks of their own, and the table of blocks says where they start.

So a dead object cannot look alive. The table costs time in marking: as much as the mark in the header for small objects in order, up to 1.5 times for large arrays and chains.
Twinkle is as fast as C with both. The header has 8 free bits now.

What one collection and allocation cost is in the range of what was hoped for. One number is not: when objects die at random, the heap takes 3.4 to 4.5 times what is alive.
Whether real programs do that shows when the compiler runs with it. Two known causes: the rule for the next collection counts used lines and not live bytes, and objects larger than a line
do not go into holes.

## Steps

1. Done. **Marks beside the heap**, and finding objects from any address inside them, with the random heaps of the trial. Measured against the trial.
2. Done. **Allocation from free lines.** The fast path stays as it is: add to a pointer, compare with a limit. The slow path is Twinkle: the next free range, the next block, a block for
   objects that do not fit into a range, large objects on their own, and the decision when to collect. Tested on Wasm against a model.
3. **Connection to programs.**
   - The compiler embeds `boot/collector` and links it into native programs only. Wasm programs do not change by a byte.
   - The emitter writes the table of types: where references are in each type.
   - Roots: globals, registers, and the stack from the current frame to the start of the program. This part is C.
   - The contract from the design holds for generated code, `twinkle.h` and the host functions: a new object is complete before the next allocation, and references are
     never hidden.
   - `Buffer` and memory from `malloc` hold no references.
4. **Finding mistakes**, built together with step 3:
   - A mode that collects at every allocation, or at every n-th.
   - A mode that fills free lines with a pattern, so that use of a dead object is noticed.
   - A check of the heap after each collection: every reference leads to the start of a marked object.
   - All programs in `tools/native/programs`, the library check and random programs run in these modes, at `-O0` and `-O2`.
5. **The compiler builds itself**, with the same bytes, also in the mode with many collections as far as time allows.
6. **When to collect.** First a simple rule: when as much was allocated as was alive after the last collection, with a lower limit. Then measured, on the compiler and
   on programs with little and much that stays alive.

Not in this stage: sticky marks, tasks, marking on several threads, giving memory back to the system, C libraries. The table of marks is chosen so that sticky marks fit later.

## How to decide

The programs in `examples/performance/native` and the compiler, in alternating runs against V8 and against the build that never frees:

- **Good:** level with V8 or faster over all programs, and the compiler builds itself in at most the time and about twice the memory of V8.
- **Worse:** find out where the time goes: allocation, marking, sweeping, or cache misses. Too many whole collections speak for sticky marks, which are then
  measured before we give up on anything.
- **Longest pause** is reported as well. It is not a goal yet.

A wrong result, however rare, is not acceptable. A failure that shows once is looked into until it is understood.
