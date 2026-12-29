# Native programs that free memory

Stage 2 of [the native backend](../design/native-backend.md#stages). [The trial](archive/collector-trial.md) showed that a collector can be written in Twinkle. Now it is
connected to running programs. **At the end the compiler builds itself natively, with the same output and reasonable memory.**

Where we start (Apple M4):

| The compiler builds itself | Time | Largest memory |
| --- | --- | --- |
| On V8 | 3.65 s, on several threads | 1.2 GB |
| Native, nothing is freed | 2.9 s, on one thread | 9.0 GB |

**Now:** the bytes are the same, in 4.9 s with 2.6 GB, measured next to 4.0 s and 1.2 GB on V8, and 3.2 s and 9.0 GB without collections. See [below](#where-the-time-and-the-memory-go).

Files, printing and time already work natively. Of the host functions that the compiler uses, only tasks, channels and `run_wasm` are missing, and `build` and `check` do not call them.

## The design question: marks and starts of objects

A collection finds addresses on the stack that may be anything. For each it has to know whether it lies in an object that may still be in use, and where that object starts.

**Settled: no cost when an object is made.** This is built and tested in `boot/collector`.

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
3. Done. **Connection to programs**, see [the design](../design/native-backend.md#written-in-twinkle). The contract with all code that makes objects is in `tools/native/twinkle.h`.
4. Done. **Finding mistakes.** The modes are described in `tools/native/twinkle_heap.c`: collect at every allocation or every n-th, fill free memory with a pattern, check all objects and
   globals. `make native-test` runs the programs, the library, the benchmarks and random programs in them. `connection_check.py` makes mistakes on purpose.
5. Done. **The compiler builds itself**, with the same bytes, also with a collection and a full check at every 500,000th allocation.
6. **When to collect.** First a simple rule: when as much was allocated as was alive after the last collection, with a lower limit. Then measured, on the compiler and
   on programs with little and much that stays alive.

Not in this stage: sticky marks, tasks, marking on several threads, giving memory back to the system, C libraries. The table of marks is chosen so that sticky marks fit later.

## Where the time and the memory go

Benchmarks: level with the build that never frees, over all programs as well as for nearly every case, and with less memory than V8 in most. There, little is alive. In the compiler much is:

- **Memory.** At the last collection 600 MB are alive, in lines of together 1,280 MB. An object has 35 bytes on average and a line 128, and those that survive lie between others that
  do not. With lines of 64 bytes it would be 980 MB, with 32 it would be 780 MB. The next collection comes after as many bytes again, so the heap grows to twice the lines and not twice the objects.
- **Time.** 19 collections take 1.7 s, the longest 0.26 s. Nearly all of that is marking. Without them, the program takes 3.0 s and not 2.65 s: free lines are found in short
  pieces, 5 lines on average, and objects lie less close together. A build that never frees loses more than that to the system, for fresh memory.

What was tried, for step 6, at a time when the first line took 4.7 s:

| | Time | Memory |
| --- | --- | --- |
| As it is: collect when as much was taken as was in use | 4.7 s | 2.6 GB |
| After half as much | 6.5 s | 2.1 GB |
| After 1.5 times as much | 4.3 s | 2.9 GB |
| After twice as much | 3.9 s | 3.3 GB |
| After three times as much | 3.5 s | 4.2 GB |
| The first collection after 128 MB and not 32 | 4.7 s | 2.6 GB |
| A queue of 16 objects between fetching and marking, as in OCaml | 14% less in collections, 5% in all | The same |

A queue of 64 is no better than one of 16. It needs a function for raw memory that fetches ahead. The rule alone cannot reach both goals, so what is left is less marking: **sticky marks**, since most
of what is alive stays alive from one collection to the next, and smaller lines.

## How to decide

The programs in `examples/performance/native` and the compiler, in alternating runs against V8 and against the build that never frees:

- **Good:** level with V8 or faster over all programs, and the compiler builds itself in at most the time and about twice the memory of V8.
- **Worse:** find out where the time goes: allocation, marking, sweeping, or cache misses. Too many whole collections speak for sticky marks, which are then
  measured before we give up on anything.
- **Longest pause** is reported as well. It is not a goal yet.

A wrong result, however rare, is not acceptable. A failure that shows once is looked into until it is understood.
