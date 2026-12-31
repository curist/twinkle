# Moving objects out of nearly empty blocks

**Status: a design, nothing is built.** It is for the [collector](native-collector.md) of native programs.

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
should come earlier near the limit, to save collections, is to be measured then: with 1400 there are 22 to 26 instead of 12.

**No reserve is needed.** [Immix](https://doi.org/10.1145/1375581.1375586) keeps 2.5% free to copy into. Here the holes have eight times the room that is needed.

### After marking, and not while marking

Immix moves while it marks, which saves the second pass. We should not:

- The choice can use what is alive now. Immix has to guess from the last collection, and can run out of room halfway.
- The marking loop stays as it is. Otherwise it would have to look for a new address at each reference, in every collection or in a second version of the loop.
- Marking with several threads stays as it is. Otherwise two threads could move the same object.

The price is the pass over the references, about half of a marking, and only when it is needed.

A second review of the collector came to the same order independently. It would first plan all places and then copy, and keep a small reserve. Copying one block at a time needs no list of places.

## Who may hold an address

| Where | Today | With moving |
| --- | --- | --- |
| Stacks and registers of all threads, also inside of a function of C | Every word is looked at | Pins |
| Waiting tasks | The same, from where they stopped | Pins. On the branch `lighter-tasks` stacks can be copied aside: the copy counts, and is never changed |
| A call outside of the program that reads bytes of an object (`reads` on `lighter-tasks`) | Looked at like a stack | Pin until the call is over |
| Objects | The table of types is exact | Corrected, also in objects that stay |
| Globals | `tw_globals` has their places | Corrected |
| `value`, `failure` and `seen_as` of a task, and errors nobody asked for | `tw_each_task_root` gives the **values** | It has to give the places. `of` in `unasked` is not a root and has to be corrected too, after `tw_forget_failures` |
| `cells_in_update` in the state of a stack | Not looked at. The code keeps a second reference on the stack | The second reference pins it. Better to correct this place as well |
| Memory of a C library | Nothing: strings are copied for a call and back | The same. A library that keeps an address of ours is not allowed today either |
| `Buffer` | Its bytes are in other memory | Not moved |
| Dicts and hashes | They use contents, not addresses | Nothing to do |
| `twinkle_task_check.h` | A table by address, for one look at a time | No collection may come in between |
| The report of an error (`tw_report`) | Points into an object | No collection comes after it. That has to stay so |

So "C may use the memory of our objects during a call" does not speak against moving: what C uses is on its stack or in a register, and stays.

## Risks

- **An address that only one place knew, and that is not in this table.** Today such a place does no harm as long as another one keeps the object alive. With moving it does. This is the main risk.
- **Clang keeps an address outside of the object.** The [contract](../design/native-backend.md#finding-the-roots) forbids it already.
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
| [ ] | 1. `tw_each_task_root` gives places, and all places are written once with their own value | All native tests |
| [ ] | 2. Note pins, and choose blocks without moving | The numbers above |
| [ ] | 3. Copy and correct, forced in tests | No mistake in random programs, each mistake above noticed |
| [ ] | 4. Use it before a program ends | `gaps`, and the build of the compiler with 1000 MB |
| [ ] | 5. Look at doing it earlier near the limit | Fewer instructions with 1400 MB |

## What was read

- **Immix**, 2008: the parts about allocation, choosing blocks, moving, pins, and the section with the measurements of each part. Without moving it needs 45% more memory on average, and up to 361%.
- **[Fast conservative garbage collection](https://doi.org/10.1145/2660193.2660198)**, 2014: the parts about finding objects from the stack, pins and Immix. 0.03% of the objects were pinned in their programs.
- **Mesh**, 2019: the idea, the search for pairs, and what random places are worth.
