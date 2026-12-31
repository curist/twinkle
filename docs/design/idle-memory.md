# Less memory while a program waits

**Status:** design, being built on the branch `idle-memory`. It uses what [moving objects](moving-objects.md) has built.

**Why:** a language server mostly waits for the next key, and other servers for the next request. What the last work left behind stays all that time: nothing goes back to the system as long as the program is below its limit.

**The idea:** a program that has waited for a while collects, moves its objects together, and gives all empty blocks back. Work that arrives meanwhile ends this early. There is no setting.

## What was measured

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
- **One move is not enough.** It leaves 799 MB of blocks, since it wants twice the room that it needs. Repeated, it comes close to what is in use.

**What the next work pays** when everything empty went back, for one edit:

| | Today | After giving back all |
| --- | --- | --- |
| Page faults | 100 to 12,900 | 18,000 to 19,500 |
| Instructions | 2.5 to 2.6 G, or 4.1 G with a collection in it | 2.5 to 2.7 G |

So **nothing is kept**. The faults do not show in the instructions, and the edit does not run into a collection of its own any more. An allowance for the next work would be one more number to choose, and would only cost memory. On Linux pages are smaller, and there are about four times as many faults. That was not
measured yet.

**How long each part takes**, with 537 MB in use, on one thread:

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

- **A program that never waits pays nothing.** It never gets there. One that waits pays one comparison before each `poll`.
- **Programs without tasks have the same rule.** Reading input, sleeping, and waiting for a program all go through the same `poll`.
- **A call into C or the system that waits** is no idle time. The thread counts as busy there, as nobody knows what the call does.

**A while is 1 second, and 10 ms more for each MB in use.** For the language server that is about 6 seconds. The work takes up to 0.9 ms for each MB. So however the waits lie, it costs at most a tenth of one processor. A fixed time would not do: with 5 GB in use the work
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

Between two steps of the work the thread asks `poll` without waiting, about the same sources. If there is an answer, or somebody's time has come, it stops there and gives turns. No other thread can bring work, since all are idle.

| Part | Steps | What happens to it |
| --- | --- | --- |
| Mark | Some thousand objects, below 1 ms | Is given up. The next idle time begins again |
| Choose, and find the places | The same | Is given up |
| Copy and change these places | **One step**, see below | Is finished |
| Give back | 8 MB, about 0.1 ms | The rest stays for the next time |

**A mark can only be given up if it has changed nothing.** The table of the objects that are alive is a new one already, and the old one is still there. But the table of used lines and that of new ranges are cleared at the start. So the lines get a second table, as the objects have,
and both are exchanged at the end. This costs 1/128 of the memory of the heap, and no instructions.

**Correcting all references is too long for one step:** 150 ms here, and more than a second with 5 GB. It cannot be given up half way either, as some references would lead to the old object and some to the new one, and a change of one would not show in the other. So the
order becomes another one:

1. **Choose** the emptiest blocks, but only so many that their objects have at most 16 MB, or a sixteenth of what is in use if that is more.
2. **Find the places:** go through all objects, and write down where a reference leads into one of these blocks. That changes nothing and can be given up. The list goes where the stack of a marker is, which is empty then and always has enough room: an address for every 8
   bytes of the heap.
3. **In one step:** copy the objects, change the places in the list, and those of the runtime.
4. Give the blocks back, and begin with 1 again, as long as that wins at least as much as a pass costs.

Now the longest wait depends on 16 MB and not on the heap. From the table above that is about 10 ms for the copies and as much for the places, so **about 20 ms**. That is an estimate. It has to be measured when it is built.

The same order also serves when a program is out of memory, with no limit in 1 and no question in between. So there is still one way to move, and the pass that corrects everything is gone.

**It is repeated,** so it gets near to what is in use at the first time, and not only after some edits.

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

The other threads are not woken to help. It would be faster, but nobody waits, and they would have to sleep again.

## Tests

No test depends on a time. A build for tests has no while: it begins as soon as `poll` without waiting finds nothing. It counts the collections, moves and blocks given back in this way, and it calls a function between two steps. There a test writes into the pipe that the program reads from, so work
arrives at exactly this step.

| Mistake | Who notices |
| --- | --- |
| It collects although a task is ready or another thread works | The scheduler has to be idle at every step, or the build for tests ends the program |
| It collects twice in one idle time, or again when nothing has changed | The counts |
| It gives back a block that is in use | `TW_GC_CHECK`, which looks at all objects afterwards |
| It goes on although work has arrived | After the answer of the system no step may begin |
| A mark that was given up leaves something behind | `TW_GC_CHECK` in the next collection, at every step that can be given up |
| It forgets a place | As with every move: `TW_GC_CHECK`, and `places_check.py` |
| It does not wait again afterwards, or not until the right time | The books of `twinkle_wait_check.h`, and a task that sleeps longer than the idle time |

## Order of the work

1. The second table of lines, and marks that can be given up. Useful for nothing else, but small.
2. The new order of a move. It can be tested alone, with what `moving_check.py` and the tests on Wasm have.
3. The idle time itself, with stacks.
4. Measure again: footprint, faults and instructions on macOS and Linux, and the longest step.
