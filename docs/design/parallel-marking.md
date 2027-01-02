# Marking with several threads

**Status:** built. How threads are stopped is in [parallel-tasks.md](parallel-tasks.md#4-collector), and the collector itself in [native-backend.md](native-backend.md#memory).

When a program collects, all its threads stand still, and one of them did all the work. With many tasks that limits everything: the compiler's own build spends a fifth of
its instructions in collections, so eight tasks could not make it more than 2.5 times as fast. Now the threads that stand still help.

## What a collection consists of

Measured on the compiler's own build, which has 12 collections with up to 540 MB in use after one:

| Part | One large collection |
| --- | --- |
| Marking | 1,500 million instructions, **more than 98% of the time** |
| Counting free lines (sweeping) | 20 million |
| Clearing the marks | 9 million |
| Globals, stacks, registers | Below 1 million |
| Stopping the others | Less than a millisecond with free cores |

So only marking is shared. All the rest stays with the thread that collects.

**The objects allow it.** We followed the real objects and computed what threads would do at each moment, if handing over work takes 0.2 µs:

| | 2 threads | 4 threads | 8 threads |
| --- | --- | --- | --- |
| Smallest heap (9 MB) | 2.0 | 3.9 | 7.8 |
| Largest (540 MB) | 2.0 | 4.0 | 8.0 |
| Largest, if it takes 5 µs | 2.0 | 3.9 | 7.7 |

There are no long chains. From the roots, no object is more than 384 steps away, and less than 0.1% are in steps with fewer than 64 objects. The threads hand over
work a few hundred times in 14 million objects. So how that is done hardly matters, and the simplest way is good enough.

## What it brought

The compiler's own build, with eight tasks on ten cores. The machine was busy with other work, so these are the best of four runs, and rough:

| | One thread marks | All that stand still |
| --- | --- | --- |
| All 12 collections | 1.7 s | 0.7 s |
| The whole build | 4.3 s | 3.8 s |

The largest heap alone is marked 4 times as fast with 4 threads and nearly 8 times with 8, see the table [below](#two-threads-find-the-same-object). A whole build has less, since at some collections only three to five
threads stand still. With one task the build needs about 1% fewer instructions than before.

## How it works

**One marker for each thread that marks** (`src/collector/marker.tw`): a stack of objects whose references nobody has followed yet, and a short queue of those that the processor is
fetching. Nobody else touches it. The roots go to the first one.

1. The thread that collects begins alone, with the first marker.
2. After some thousand objects, if it still has many, it looks for a thread that sleeps, moves the **older half** of its stack to the marker of that one, and wakes it. What is older is nearer to the
   roots, so it leads to more.
3. Everyone who marks looks after each 256 objects whether somebody sleeps, and does the same.
4. Who has nothing left sleeps again. **All is marked when no thread has objects.** Then the one that collects goes on with the rest.

A thread is only woken when there is work for it, and there is no busy waiting. All of this is behind the lock for stops, which is free while the threads mark. A thread that
comes back from a system call meanwhile sees that the others are stopped, and sleeps like today.

**Which threads help:** those that stand still. Idle ones of the scheduler and those in a system call do not, they are "outside". While the compiler works with eight tasks, all eight stand still in
nearly every collection. No thread is started for marking.

**Never more than there are places to run tasks.** A thread in a [long call](long-calls.md) loses its place to another one, so there can be more threads than processors. But whoever stands still had a place when the stop came,
and the others are outside. One that comes back from a call while the others mark sleeps until they go on, and is not counted as one that could help.

**When it is worth it** is not guessed. A small heap is marked before step 2, so it wakes nobody. A program with one thread has nobody to wake, so it stays in step 1 for good. It is the same code in both cases.

**At most 16 threads.** Each marker needs addresses for as many objects as the heap can have, so nobody has to look whether there is room. More threads would only wait for memory.

## Two threads find the same object

The bits in the tables `marks` and `lines` are set with an atomic instruction (`raw.set_bits`), which says what was there before. The one that set the bit takes the object.

- **It has to be atomic.** A word has the bits of 64 places. If two threads read it, add a bit and write it back, one bit is lost. In `marks` an object would then be marked twice, which does no harm, or it
  would lose the mark although it was followed, and its memory would be given away. A byte for each object in place of a bit has no such race, but the table is eight times as large.
- **Look first, and write only what is new.** Most references lead to an object that is marked already, and many to the same few. A write takes the word away from all other processors, even if it
  changes nothing. Marking used to write each time, which saved a jump. With several threads that is what limits it, on the largest heap of the build, in milliseconds (an Apple M4 with 4 fast and 6 slower cores, best of six, on a
  busy machine):

  | Threads | 1 | 2 | 4 | 8 | 10 |
  | --- | --- | --- | --- | --- | --- |
  | Write each time | 271 | 160 | 95 | 110 | 113 |
  | **Look first** | 275 | 151 | 81 | 45 | 40 |
  | Look first, and write to a word of its own if nothing is new, without a jump | 294 | 163 | 83 | 47 | 42 |

  Without atomic instructions one thread took 257.

  Looking first has a price for one thread in one case: many new objects that lie in order and do not fit in the cache. There an object takes some 3 ns more, about 1.7 times as long as in plain C
  (`tools/bench/native/collector_bench.py`, "small objects in order"). The heap of the compiler does not show it. What could mend it is in
  [native-speed.md](../plans/native-speed.md#slower-than-it-should-be).
- **x86-64 is not measured.** An atomic instruction costs more there, some 20 cycles, and one that says what was there before may become a loop. By estimate, marking with one thread could take up to a quarter longer.
  `tools/bench/native/collector_bench.py` has to say it on a real machine with such a processor, such as those that run our tests on GitHub. An emulated one says nothing about it.
- **No order is needed.** Threads only read objects, which nobody writes while all stand still. What moves from one marker to another goes through the lock.

## Alternatives

| | Why not |
| --- | --- |
| Stacks that others steal from without a lock (Chase and Lev) | Each access to the own stack gets more expensive, all the time. It pays if work is taken often, and here it is a few hundred times |
| A shared list of packets (Ossia and others, Go) | Also good. It wakes threads for a list, and somebody has to decide how many. Handing over directly needs no list |
| Marking all in steps from the roots, each step divided | Needs a barrier for each of up to 384 steps |
| Threads only for marking | They would need cores while the others stand still, and those have some |
| Sweeping with several threads | It takes about 1% |

## Tests

- **Without threads** (`src/tests/collector`): several markers take turns, in an order that a seed says, each for a few objects. They hand over work at random, and the result is compared with a model. So it is always the
  same, on Wasm and natively.
- **With threads** (`tools/checks/native/shared_heap_check.py`, `parallel_check.py`): the builds for tests share after a few objects, so small heaps do too. They collect all the time and check all objects. The thread sanitizer looks for races.
- **Nobody waits for ever.** Whenever a thread sleeps or gives back the lock, a build for tests looks whether one of those that sleep was forgotten, and ends with a message.
- **Deliberate mistakes:** objects are lost when they are handed over, a thread sleeps although it has some, marking ends too early, nobody is told that it has ended, bits are set without the atomic instruction.

## What to read

- Ossia, Ben-Yitzhak, Goft, Kolodner, Leikehman, Owshanko: *A parallel, incremental and concurrent GC for servers* (2002), work in packets.
- Flood, Detlefs, Shavit, Zhang: *Parallel garbage collection for shared memory multiprocessors* (2001), stealing, and how to find the end.
- Chase, Lev: *Dynamic circular work-stealing deque* (2005).
