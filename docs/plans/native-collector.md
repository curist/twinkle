# Native programs that free memory

Stage 2 of [the native backend](../design/native-backend.md#stages). [The trial](archive/collector-trial.md) showed that a collector can be written in Twinkle. Now it is
connected to running programs. **At the end the compiler builds itself natively, with the same output and reasonable memory.**

Where we start (Apple M4):

| The compiler builds itself | Time | Largest memory |
| --- | --- | --- |
| On V8 | 3.65 s, on several threads | 1.2 GB |
| Native, nothing is freed | 2.9 s, on one thread | 9.0 GB |

**Now:** the bytes are the same, in 3.9 s with 2.3 GB on a quiet machine, next to 3.5 s and 1.3 GB on V8. The collector of the step before took 4.6 s. With records in variables and vectors that shrink in place, both described in the [design](../design/native-backend.md#optimizations-that-were-measured), and with the limit of free memory apart from the pointer to it, it is 3.4 s with 2.0 GB. So the goals for time and memory are met. See [below](#where-the-time-and-the-memory-go).

Files, printing and time already work natively. Of the host functions that the compiler uses, only tasks, channels and `run_wasm` are missing, and `build` and `check` do not call them.

## The design question: marks and starts of objects

A collection finds addresses on the stack that may be anything. For each it has to know whether it lies in an object that may still be in use, and where that object starts.

**Settled: no cost when an object is made.** This is built and tested in `boot/collector`.

- Two tables beside the heap have a bit for each 8 bytes, set where an object starts. `starts` has the objects that were alive in the last collection, `marks` those that the running one
  finds. Then they swap. So the old table is valid while the stack is searched, and each object is on the mark stack at most once.
- Two tables have a bit for each line of 16 bytes: `lines`, whether something in it is alive, and `ranges`, whether a range that allocation took since the last collection starts there.
  New objects lie in a range one after the other, and a word that is 0 follows the last one.
- When something on the stack leads into such a range, it is walked once, and its objects go into `starts`.
- An address just behind an object counts as well. The price: an address of an object also keeps the one directly before it alive.
- Large objects have blocks of their own, and the table of blocks says where they start.

So a dead object cannot look alive. The table costs time in marking: as much as the mark in the header for small objects in order, up to 1.5 times for large arrays and chains.
Twinkle is as fast as C with both. The header has 8 free bits now.

## Steps

1. Done. **Marks beside the heap**, and finding objects from any address inside them, with the random heaps of the trial. Measured against the trial.
2. Done. **Allocation from free lines.** The fast path stays as it is: add to a pointer, compare with a limit. The slow path is Twinkle: the next free range, the next block, a block for
   objects that do not fit into a range, large objects on their own, and the decision when to collect. Tested on Wasm against a model.
3. Done. **Connection to programs**, see [the design](../design/native-backend.md#written-in-twinkle). The contract with all code that makes objects is in `tools/native/twinkle.h`.
4. Done. **Finding mistakes.** The modes are described in `tools/native/twinkle_heap.c`: collect at every allocation or every n-th, fill free memory with a pattern, check all objects and
   globals. `make native-test` runs the programs, the library, the benchmarks and random programs in them. `connection_check.py` makes mistakes on purpose.
5. Done. **The compiler builds itself**, with the same bytes, also with a collection and a full check at every 500,000th allocation.
6. Done, but for the decision about sticky marks. **Less time and memory for collections**: smaller lines, a queue while marking, and a rule for when to collect that depends on the
   square root of what is alive.

7. Done. **A limit for memory and not for addresses**, so that a program does not run out of memory while much of it is empty. See
   [the design](../design/native-backend.md#memory-and-its-limit).

Not in this stage: sticky marks, tasks, marking on several threads, C libraries. The table of marks is chosen so that sticky marks fit later.

## Where the time and the memory go

In the benchmarks little is alive, and collections cost next to nothing. In the compiler much is, so it is the measure here. All of this is for one build of itself, with Wasm as output.

| Change, each on top of the ones before | Collections | For each marked object | Largest memory |
| --- | --- | --- | --- |
| Before: lines of 128 bytes with a byte each, as much again before the next collection | 19 in 1.70 s | 14.2 ns | 2.56 GB |
| Lines of 32 bytes, 1.8 times as much before the next collection | 18 in 1.65 s | 14.6 ns | 2.32 GB |
| A queue while marking, and no jump for each reference | 18 in 1.30 s | 11.5 ns | 2.32 GB |
| A bit for each line. This saves time in allocation, about 0.15 s | 18 in 1.33 s | 11.8 ns | 2.28 GB |
| The square root, and lines of 16 bytes | 13 in about 1.05 s | 12 ns | 2.3 GB |

- **Lines.** An object of 35 bytes on average keeps all lines that it is in. The same objects are in 1,290 MB of lines of 128 bytes, 930 MB of 64, 790 MB of 32 and 670 MB of 16. Small lines
  were slower at first, since a search through a byte for each took too long. With a bit for each, a word says enough about 64 lines, and even the smallest cost nothing.
- **Holes** between used lines are only taken if there is room for 128 bytes. A least length of 256 or 512 saves no time and takes more memory.
- **The queue.** An object from the stack is fetched and waits until 16 others are, as in OCaml. Without the wait, marking takes 1.8 times as long in the same collector. References go
  on the stack when they are marked: to test the mark only after the queue was slower.
- **No jumps.** Whether a reference is an object and whether it is new cannot be guessed well by the processor. Both are computed, and the place above the stack is written in any case.
- **When to collect.** For the same memory, an allowance that grows with the square root of what is alive needs less marking than one in proportion to it, since the collections with
  much alive are the expensive ones that also set the largest memory (Kirisame and others, 2022). With 3 GB in use a program may take the same again, with less in use more than that, up to
  four times. The first collection is after 32 MB.

What was tried and left out: to spare registers in the way from the program to the slow allocation (`preserve_most`), which made programs a little smaller and not faster.

**What sticky marks would add.** Over all collections of that build, about 78% of the marked objects had been marked by the collection before. So at most 0.8 s of the 1.05 s would go away, and in practice less: new
references in old objects have to be noted when they are written, some full collections remain, and what dies old stays longer. That is the only large piece left in the collector. A missed
write would be a silent wrong result, so before that the writes into objects that exist already have to be listed: `Cell`, updates in place of owned vectors and dicts,
builders, closures that are filled later, host functions.

## How to decide

The programs in `examples/performance/native` and the compiler, in alternating runs against V8 and against the build that never frees:

- **Good:** level with V8 or faster over all programs, and the compiler builds itself in at most the time and about twice the memory of V8.
- **Worse:** find out where the time goes: allocation, marking, sweeping, or cache misses. Too many whole collections speak for sticky marks, which are then
  measured before we give up on anything.
- **Longest pause** is reported as well. It is not a goal yet.

A wrong result, however rare, is not acceptable. A failure that shows once is looked into until it is understood.
