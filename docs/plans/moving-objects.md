# Moving objects out of nearly empty blocks

**Status: agreed, but not built.** It is built after marking with several threads is there, and at first only runs where a program would end today. It is for the [collector](native-collector.md) of native programs.

**Why:** a program can end with `out of memory` although most of its memory is free. Objects never move, so a block with one small object
that is alive stays in use. Sooner or later there is one in nearly every block, and nothing is left for an object that needs several blocks in a row.

## What was measured

The compiler builds itself to Wasm, on one core, 2026-12-31, in MB. Counted in a copy of `twinkle_heap.c` from the tables of the heap.

| | Limit 1400, at the end | Limit 1000, at the end | No limit, collection 8 |
| --- | --- | --- | --- |
| The object that found no room | 0.06 to 0.25 | 0.25 | |
| Small objects that are alive | 367 | 483 | 462 |
| The lines they are in | 406 | 530 | 507 |
| Holes under 128 bytes | 165 | 228 | 194 |
| Longer holes | 823 | 206 | 767 |
| **Blocks with something alive** | **1394** | **964** | **1468** |
| Blocks of large objects | 6 | 36 | 35 |
| Empty blocks | 0 | 0 | 399 |

**Without a limit there is no mistake:** 507 of lines, 194 of short holes, 35 of large objects and the allowance of 1290 give 2026 of the 2061 that the blocks reach. The
allowance is a choice of time against memory. With half of it the build takes 1675 instead of 2180 from the system, and 18% more instructions.

**What moving does not do.** A program that stays below its limit gains nothing: no object is moved there, and it takes as much memory as today. So a normal build of the compiler still takes 2.3 GB, because of the allowance.
Moving only decides how close to its limit a program can come.

**What moving would do**, calculated from the same tables, nothing was copied:

| | Limit 1400, at the end | Limit 1000, at the end | No limit, last collection |
| --- | --- | --- | --- |
| Moved | 97 | 47 | 106 |
| Blocks that are empty then | 795 | 194 | 1067 |
| Blocks that the stack points into | 35 of 44,623 | 25 of 30,866 | 37 of 53,627 |
| Instructions of marking | 1170 M | 1560 M | 1200 M |
| Of a pass over all references | 530 M | 680 M | 550 M |

## What was tried without moving

| | Without a limit | 1400 | 1200 | 1000 |
| --- | --- | --- | --- | --- |
| As it is | 47.1 G instructions | fails | fails | fails |
| Long holes first for medium objects | 2% more | works | fails | fails |
| Never more than half of what is free as the allowance | the same | works | fails | fails |
| Both | not run | works | works | fails |

They move the point where the program fails, and do not take the cause away. None of them is in the collector.

- **Immix's rule for medium objects is what we have.** An object of any size goes to the current range if it fits (`tw_allocate` in `twinkle.h`), and otherwise a medium one goes to an empty block.
  Only the search for a long hole when memory is used up is our own.
- **Giving back free pages inside of blocks** would bring 16 MB at the limit of 1400 with the pages of 16 KB on macOS, and 91 MB with 4 KB.
- **[Mesh](https://doi.org/10.1145/3314221.3314582)** lets two pages whose objects do not overlap share memory. In a simulation with these heaps it would save up to 158 MB with pages of 16 KB. Its authors place objects at
  random for that, and we place them one after the other.

## The design

After marking and before anything new is made, while all threads stand still:

1. **Choose.** Blocks without a pin, the emptiest first, as long as the holes of the other blocks have room. If that empties too few blocks, nothing is moved.
2. **Copy**, block by block, into holes of blocks that stay. The new address goes where the header was. If one object of a block finds no hole, the block stays as it was: the
   copies have the headers.
3. **Correct** every reference: in all objects that are alive, in globals, and in what the runtime holds. A table with a bit for each block says whether an address leads to a
   block that was emptied. Only then is the old header read.
4. **Correct the tables** `starts`, `lines` and `blocks` for the blocks that changed.

**A pin** is a block that a word on a stack or in a register leads into. `add_words` finds these objects already. It also has to note the block when the object is marked before.

**When:** only where the program would end today, after a collection that did not make enough room. So a program that stays below its limit pays nothing, and there is no choice by size. Whether it
should come earlier is a question of its own, see [below](#moving-earlier).

**No reserve is needed.** [Immix](https://doi.org/10.1145/1375581.1375586) keeps 2.5% free to copy into. Here the holes have eight times the room that is needed.

### After marking, and not while marking

Immix moves while it marks, which saves the second pass. We should not:

- The choice can use what is alive now. Immix has to guess from the last collection, and can run out of room halfway.
- The marking loop stays as it is. Otherwise it would have to look for a new address at each reference, in every collection or in a second version of the loop.
- Marking with several threads stays as it is. Otherwise two threads could move the same object.

The price is the pass over the references, about half of a marking, and only when it is needed.

A second review of the collector came to the same order independently. It would first plan all places and then copy, and keep a small reserve. Copying one block at a time needs no list of places.

## Who may hold an address

**Today a forgotten place does no harm if something else keeps the object alive.** With moving it does. So the list has to have every place with an address, and not only those that keep something alive. It is from the code of
`native-c-backend`, `scheduler`, `lighter-tasks` and `parallel-marking`, compared with a second review of the collector, and with [a search in memory](#a-search-for-forgotten-places).

**Pins: the object stays.** Any word can be such an address, also of its middle or its end.

| Where | What to know |
| --- | --- |
| Stack and registers of each thread that stands still or is outside | From `place` up to the state, and `registers`. C functions of ours and of libraries are on it too: `tw_string_bytes` is an address in the middle, and stays in use over an allocation |
| Stacks of waiting tasks | From where they stopped, with the registers that a switch puts there |
| A stack that was copied aside (`copy`, on `lighter-tasks`) | The copy counts. At its addresses is the stack of another task, which counts for that one alone. No copy is made during a collection |
| `reads` of a thread: the bytes that a call outside reads (`scheduler`, `lighter-tasks`) | Perhaps the only place that leads to them |

**Exact: the place gets the new address.**

| Where | What to know |
| --- | --- |
| Fields and elements of objects | By the table of types. Also in objects with a pin, in large ones, and in the copies themselves. What is no object stays: null, small numbers in place of an address, and what is outside of the heap, such as `no_value` in `twinkle_tasks.c` |
| Globals | `tw_globals`. In the C of the compiler no reference in a variable is missing there |
| `value`, `failure`, `seen_as` of each `struct task`, also of the top level | `tw_each_task_place` gives the places. The value of one task can be in several: who waits gets it too |
| `failure` in `unasked` | The same |
| `of` in `unasked` | Keeps nothing alive, so no list of roots has it. `tw_forget_failures` clears it if the task is gone, and after that it has to be corrected |
| `cells_in_update` in the state of a stack | Each state has one: of threads, waiting tasks, and copies. The code around it keeps the object on the stack too, but the place is corrected in any case |

**No address, or not at that time.**

| Where | Why |
| --- | --- |
| Stack of a scheduler loop while a task runs on its thread | It is **not** searched, on any branch. In `give_turn` only a `struct task` is on it then, which is not an object. A reference there would be lost already today if it were the only one, and with moving in any case. A note at `give_turn` says so, and the search below would find one |
| Room for new objects (`next`, `limit`) of each thread | Closed before a collection. No thread may keep a room in a block that is emptied |
| Queues of tasks, waits, sources, connections, processes, `late` | They have a `struct task` and other memory from `malloc`, also those in a channel. What a connection writes was copied |
| The way from a `Task` to its `struct task` (`runs`) | The same. `seen_as` is the way back |
| Memory of C libraries | Strings are copied for a call and back. A library that keeps an address of ours is not allowed today either. `Pointer` holds an address of the library |
| `Buffer` | Its bytes are in other memory, and a program cannot store a reference there |
| Hashes and comparisons | Dicts hash contents. What compares two references gets the same answer, if all places are corrected before anybody runs |
| A cell that another thread changes at the same moment | Both threads stand still. The old value that one compares with is on its stack, and has a pin |
| `twinkle_task_check.h` | A table by address, only for one look. It makes no object, and there is no check for a stop in it. It stays full of old addresses afterwards, which nobody reads |
| Report of an error (`tw_report`), and `message` of a failure that ends the program | Points into an object. No other thread may start a collection after that |
| Threads for looking up names, and the one that waits for the system | They have no object. The second is outside, with its stack searched like all others |

**The collector itself.** `starts`, `marks`, `lines` and `blocks` belong to a place and are corrected in step 4. The numbers of owners in vectors and dicts go along with the bytes, and the old object is not used again, so there are never two. The stacks
of the markers (`parallel-marking`) have to be empty before anything moves.

"C may use the memory of our objects during a call" does not speak against moving: what C uses is on its stack or in a register, and stays.

### A search for forgotten places

A build for tests can find every place in a second way: it goes through all memory of the program that can be written, and names each word that is the address of an object that is alive. After a move there must be none that leads to an old place.

**It is a test already**, before anything moves: `tools/native/places_check.py`, with the search in `tools/native/system/forgotten_places.h`. In each collection, after marking, it compares what it finds with `each_place` in
`twinkle_heap.c`, the same list that a move corrects. Anything else ends the program. A program of its own has something of each kind, and the test leaves out one kind after the other to see that the search finds it. It also runs other native
programs, with few ranges for stacks so that copies are made, and with several threads that mark together.

Besides the places in the tables above there are only old values, which the search has in a list: behind the end of `unasked`, in the parts of stacks that are not in use, and `room` in the state of stacks without a turn, which is
written before its next use.

What it needs, and what it cannot see:

- Free memory has old addresses. So a build with the search overwrites what goes back to `malloc`. The part of a stack below its place is left out, as well as the tables of the collector.
- It finds only what a program does in the test.
- It does not find an address **outside** of its object. For that, moved objects are overwritten, so that a use of the old place shows.
- **A number can look like an address.** A library of macOS that every program has in its memory contains a table with the number `0x9000000000`, twice, in memory that can be written. Once in about ten runs macOS reserves the heap at exactly this address, and then
  the number is the address of the first object. No program reads this table, and nobody would change it in a move. For the test it was a mistake by chance. It does not leave out that memory, because a real address could be there too. Instead its heap begins at an address that is not
  round, a fixed distance behind what the system gives, and no table has such a number.
- `reads` of a thread is a pin, so the search does not ask for it. `shared_heap_check.py` has a case in which nothing else leads to the object.

**With the newer branches.** Marking by several threads adds no place: a thread that helps does it on its own stack, below the place where it stopped, so nothing there counts, and the stacks of the markers are empty afterwards. The copy of
a stack is shown to the collector in place of the stack, with the state at its end, by `tw_look_at_stack`. So both its words and its `cells_in_update` are covered.

## Risks

- **A forgotten place.** This is the main risk, see above.
- **Clang keeps an address outside of the object**, for example for a loop that reads `a[i + 2]`. The [contract](../design/native-backend.md#finding-the-roots) forbids it already, but today nobody notices as long as the object is alive for
  another reason. With moving it is a wrong read. Only programs that move at every collection show it.
- **Rarely used code.** It only runs near the limit, so tests have to force it.
- **Later:** collections of new objects only (sticky marks) need the same tables. Moving would stay a part of complete collections.

## Tests

- A variable like `TW_GC_EVERY` that moves in every collection, as many blocks as possible, for all programs of the native tests, together with `TW_GC_CHECK`.
- What was moved away is overwritten, and no reference may lead there.
- The random programs of `boot/tests/collector` compare with a model, which has to allow new addresses.
- Mistakes that have to be noticed: a pin that is not noted, one kind of place that is not corrected, a block with a pin that is moved, half a block that is moved.
- `gaps` in `tools/native/limit_check.py` has to run with 64 MB. It ends with `out of memory` today, with 15 MB in use.

## Steps

| | Step | Gate |
| --- | --- | --- |
| [x] | 1. The [search](#a-search-for-forgotten-places) as a test, on macOS and Linux. `tw_each_task_place` gives places, with `of` and `cells_in_update` | The search finds nothing outside of the table, and names a place that was left out on purpose |
| [ ] | 2. Note pins, and choose blocks without moving | The numbers above |
| [ ] | 3. Copy and correct, forced in tests | No mistake in random programs, each mistake above noticed |
| [ ] | 4. Use it before a program ends | `gaps`, and the build of the compiler with 1000 MB |
| [ ] | 5. Look at [doing it earlier](#moving-earlier) near the limit | Fewer instructions with 1400 MB |

### Moving earlier

An estimate from the tables above and from the collections before and after them. Nothing of this was run.

**Without a limit, at most 194 of 2026 MB, and probably less than half of that.** The most memory is needed after collection 8. Moving 82 MB there would empty 744 MB of blocks, and after the last collection it is 1067. But that is not what a program
would save. The allowance is 1290 MB, and new objects go into the long holes first, so the 767 MB of these are used again before the next collection. What nobody uses are the short holes, 194 MB in all blocks together, and
most of them are in the fuller blocks, which stay as they are. For less memory the allowance has to be smaller. Half of it saves 500 MB and costs 18% more instructions, without moving anything.

**Near the limit it can save time.** With 1400 MB there are 10 to 14 collections more than without a limit, and each marks for about 1.2 G instructions. That is 12 to 17 G, on top of the 47 G of the whole build. Moving once takes at least 0.5 G for the
references, and the copies. So it is worth it if it saves more than one collection.

## What was read

- **Immix**, 2008: the parts about allocation, choosing blocks, moving, pins, and the section with the measurements of each part. Without moving it needs 45% more memory on average, and up to 361%.
- **[Fast conservative garbage collection](https://doi.org/10.1145/2660193.2660198)**, 2014: the parts about finding objects from the stack, pins and Immix. 0.03% of the objects were pinned in their programs.
- **Mesh**, 2019: the idea, the search for pairs, and what random places are worth.
