# Less memory while a program waits

**Status:** built, and measured on macOS. Linux is not measured yet. It uses what [moving objects](moving-objects.md) has built.

**Why:** a language server mostly waits for the next key, and other servers for the next request. What the last work left behind stays all that time: nothing goes back to the system as long as the program is below its limit.

**The idea:** a program that has waited for a while collects, moves its objects together, and gives all empty blocks back. Work that arrives meanwhile ends this early. There is no setting.

## What it does

macOS, arm64, 2026-12-31, on a busy machine. The footprint of the language server in MB, with `boot/compiler/checker.tw` open. By then the server itself kept much less than in the measurements below. "Without" is the same program with no time to wait.

| | Without | While it works | After the idle time |
| --- | --- | --- | --- |
| After opening | 1020 | 1010 | **208** |
| After the first edit | 1020 | 400 | 253 |
| After the fourth edit | 1034 | 434 | **293** |

At most 163 MB are in use there. What is left above that are blocks that a move could not empty: it stops when a round wins less than a 16th.

**What an edit pays after it:** 8,000 to 12,000 page faults in place of nearly none, but no more instructions: 1.3 to 1.4 G, and 1.3 to 2.0 G without. As a first impression, the diagnostics come after 620 to 710 ms, once 1440 ms, in place of 450 to 500 ms.

**The longest step,** in ms of the processor:

| In use | Mark | Choose | Find the places | Copy and change | Give back |
| --- | --- | --- | --- | --- | --- |
| 100 MB | 6 | 3 | 2 | 11 | 2 |
| 500 MB | 6 | 10 | 6 | 12, and 23 in the first idle time | 4 |

So work that arrives waits about 10 ms at most, and about 20 ms in the first idle time of a large program. On a busy machine it is longer, as for any other work.

**What it costs:** 1.3 to 2.2 G instructions for each idle time here, or 0.25 to 0.5 s of a processor. With 500 MB in use it was 8 to 12 G the first time and about 3 G later. Programs that never wait need as many instructions as before. The first build of a small program needs about 4% more,
since there is one more C file and more of the collector.

## What was measured before

The language server opens `boot/compiler/checker.tw` and gets seven edits. A prototype in a copy of the runtime began after 1.5 s of waiting. macOS, arm64, 2026-12-31. The footprint is what the system counts for the process, in MB.

| | Today | Collect, give back | Collect, move, give back |
| --- | --- | --- | --- |
| After opening | 1596 | 1562 | **873** |
| After the first edit | 1691 | 1603 | 807 |
| After the third edit | 1986 | 1637 | 686 |
| After the last edit | 2188 | 1676 | **600** |
| In use then | | 588 | 519 |
| Most while it worked on the last edit | 2188 | 1791 | 894 |

- **Without moving it is not worth it.** 537 MB are in use after opening, and they are in 1488 MB of blocks. Only 31 MB of blocks are empty.
- **One move is not enough.** It left 799 MB of blocks, since it wanted twice the room that it needs. Repeated, it comes close to what is in use.

**What the next work pays** when everything empty went back, for one edit:

| | Today | After giving back all |
| --- | --- | --- |
| Page faults | 100 to 12,900 | 18,000 to 19,500 |
| Instructions | 2.5 to 2.6 G, or 4.1 G with a collection in it | 2.5 to 2.7 G |

So **nothing is kept**. The faults do not show in the instructions, and the edit does not run into a collection of its own any more. An allowance for the next work would be one more number to choose, and would only cost memory. On Linux pages are smaller, and there are about four times as many faults. That was not
measured yet.

**How long each part took** in the prototype, with 537 MB in use, on one thread:

| Part | ms |
| --- | --- |
| Roots | 0.6 |
| Mark | 160 to 190 |
| Sweep | 0.5 |
| Choose and copy | 40 to 85 |
| Correct all references | 120 to 160 |
| Give back 700 MB | 10 |

All together that is 0.8 ms for each MB in use, and 3 G instructions. The edit itself needs 2.6 G.

## When a program is idle

**The thread that asks the system waits in `poll`, all others are idle, and that has lasted for a while.** Then no task is ready, and only the system can bring work: a time, input, a connection, or the end of another program. The scheduler knows this already: `busy` is 1.

So nobody watches. The thread that waits comes back from `poll` by itself, once, and does the work. No other thread and no timer is needed. While others still work, it waits again.

- **A program that never waits pays nothing.** It never gets there. One that waits reads three numbers before each `poll`, with the lock of the heap.
- **Programs without tasks have the same rule.** Reading input, sleeping, and waiting for a program all go through the same `poll`.
- **A call into C or the system that waits** is no idle time. The thread counts as busy there, as nobody knows what the call does.

**A while is 1 second, and 10 ms more for each MB in use.** For the language server that is about 6 seconds. The work takes about 1 ms of a processor for each MB, and up to 4 ms the first time or when much is new. So
however the waits lie, it costs about a tenth of one processor, and it only comes again when a good part of the memory is new. A fixed time would not do: with 5 GB in use the work
takes 4 seconds, and a program that waits 5 seconds each time would nearly always collect. The number comes from what was in use after the last collection, and not from a clock, so a busy machine does not change it. The second is for small programs, for which the rest is nearly
nothing: a server with a request every 100 ms, or a task that sleeps for 1 ms, never gets there.

**What this does not catch:** a program with a task that does a little each second never waits long enough. It has as much memory as today.

## When it is worth it

**The blocks have at least 32 MB more memory than after the last time, and at least an eighth more.** 32 MB is also what a program may always take before its first collection.

This one number answers all of it:

- Once for each idle time: afterwards there is nothing more.
- Never again while nothing happens: a hover takes 6 MB, and they fit into what is there.
- If what a program holds has really grown, it tries once, gains little, and does not try again before the next growth.
- A small program never does it.

If it is not worth it, the thread waits in `poll` without an end, as today.

## Work that arrives

Between two steps of the work the thread asks `poll` without waiting, about the same sources, and looks whether a thread that was outside wants to come back. If so, or if somebody's time has come, it stops there and gives turns.

| Part | One step | If it ends early |
| --- | --- | --- |
| Mark | 32,768 objects | It is as if there had been no collection. The next idle time begins again |
| Choose | 4096 blocks | Nothing has changed |
| Find the places | 32,768 objects | Nothing has changed |
| Copy, and change these places | 2 MB | What has moved stays there. The rest stays where it is |
| Give back | 8 MB | The rest stays for the next time |

**A mark can only end early if it has changed nothing.** The table of the objects that are alive is a new one already, and the old one is still there. But the table of used lines and that of new ranges were cleared at the start. So the lines have a second table, as the objects have,
and both are exchanged at the end. This costs 1/128 of the memory of the blocks, and no instructions. For a program with 1 MB that is 8 KB, or one page.

**Correcting all references is too long for one step:** 150 ms here, and more than a second with 5 GB. It cannot end half way either, as some references would lead to the old object and some to the new one, and a change of one would not show in the other. So the
order is another one:

1. **Choose** the emptiest blocks, and put them into **parts** of 2 MB. A block counts 1 KB more than what is in it, because looking at it takes time too.
2. **Find the places:** go through all objects once, and write down for each part where a reference leads into one of its blocks.
3. **For each part, in one step:** copy its objects, and change the places of its list, those of the runtime, and those in the copies. If a copy also leads to an object of a later part, its new place goes into the list of that part. Entries for the old place are left out then.
4. Give the blocks back when nothing more can be won.

So one pass over all objects serves for as many parts as there are, and a part takes as long as what moves in it, however large the heap is. After each part the program could go on.

This is done again as long as the last time has really won a 16th of what is in use. `choose` can only hope: objects may also go to empty blocks, and then nothing is won.

**The same steps serve when a program is out of memory,** with all in one part and nobody who asks. So there is one way to move, and the pass that corrects everything is gone.

What still grows with the heap in one step: counting the lines of all blocks at the end, and clearing the tables at the start. That is about 2 ms for 1.5 GB.

A single object is never divided. An array with ten million references is one step, and so is an object to which ten million references lead.

## Stacks

- A range that no task uses keeps up to 256 KB, and there can be 1024 of them. They go back too, but for the page with the state at the end.
- The stack of a task that waits stays as it is.
- What C got from `malloc` is not touched. POSIX has no call for that.

## Where it goes

| File | What |
| --- | --- |
| `twinkle_idle.c`, `.h`, new | When, whether it is worth it, and the steps |
| `twinkle_wait.c` | `wait_for_system` asks how long to wait at first, and calls it when nothing came |
| `twinkle_loop.c` | Says whether all others are idle |
| `twinkle_marking.c`, `twinkle_heap.c` | A mark that asks between two steps, and can be given up |
| `boot/collector` | The second table of lines, the new order of a move, and giving back in pieces |

Only plain POSIX calls, as before: `poll`, and `mmap` with `MAP_FIXED`. Wasm has a collector of its own, and does not change.

**No thread is started for it,** neither at the start of a program nor for a collection. So a program without tasks can still `fork`, which keeps only the calling thread: a program with tests does that.

The other threads are not woken to help. It would be faster, but nobody waits, and they would have to sleep again.

## Tests

No test depends on a time. In `idle_check.py` the clock and `poll` are made up, and the scheduler and the collector are the real ones. The runtime calls a function of the test after each step, and the made-up `poll` answers that there is work at exactly this look: at each one, in one round after the other, as input and as a time
that has come. Then all objects are looked at, and the next collection checks the whole heap. `shared_heap_check.py` has the thread that comes back from outside.

| Mistake | Who notices |
| --- | --- |
| It collects although another thread works, or has just worked | `another_works`: at each step only one may be busy, and the number of waits |
| It collects twice in one idle time, or again when nothing has changed, or never again | `once` |
| It keeps memory, or does not move | `once`: how much more than what is in use is left |
| A step does too much | `once` counts the looks for work, for each kind of step |
| It goes on although work or a time has come | `stopping`, `time_comes`: no step may follow |
| A place is forgotten | As with every move, `moving_check.py` and `places_check.py` |
| A mark that ended early leaves something behind | The tests of the collector, `sequences` |
| It does not wait again afterwards, or not until the right time | `sleeping`, with the books of `twinkle_wait_check.h` |
| A thread that comes back has to wait for the end | `idle` of `shared_heap_check.py` |
| A part forgets what a copy has of a later one, writes to old places, or is too large | The tests of the collector, `moves` and `sequences`: they end after some objects or some parts, and look at everything after each part |

## What is left

- Measure on Linux: footprint, faults, and the longest step. Its pages are smaller, so there are more faults.
- The first idle time after opening a project does two or three rounds, each with a pass over all objects. Fewer rounds would do if `choose` knew better how much room objects of medium size find.
- One step can take longer than the others if a single object is huge, or if very many places lead to it.
