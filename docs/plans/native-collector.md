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

**Proposal: no cost when an object is made.**

- Marks are in a table beside the heap, one bit for each 8 bytes. A set bit is the start of an object that survived the last collection.
- The allocator notes each free range that it takes from a block. Objects made since the last collection lie there one after the other without gaps, so
  their starts are found by walking the range from its beginning. Only ranges that something on the stack points into are walked, and none is longer than a block.
- A collection first finds the objects that the stack refers to, with the old table and these ranges. Then it clears the table and marks.
- Large objects have a list of their own.

So a dead object cannot look alive: it is neither in the table nor in a new range. The alternative is a bit that is set for each new object, which is simpler and costs
a little at every allocation. It is the way out if walking gets complicated.

The trial measured marks in the header. Marks in a table are measured the same way before anything is built on them.

## Steps

1. **Marks beside the heap**, and finding objects from any address inside them, with the random heaps of the trial. Measured against the trial.
2. **Allocation from free lines.** The fast path stays as it is: add to a pointer, compare with a limit. The slow path is Twinkle: the next free range, the next block, a block for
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
