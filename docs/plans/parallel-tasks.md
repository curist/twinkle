# Tasks on several cores: steps

**Status:** step 1 is being built. The reasons are in [the design](../design/parallel-tasks.md), and the
[decisions](../design/parallel-tasks.md#decisions) are made.

**Goal:** native programs run tasks on several cores. A program without tasks costs what it does today.

Steps 1 to 5 run on one thread. Each is worth having even if there is never a second one. The compiler has to build itself, and all native checks have to pass, after each step.

| Step | Useful by itself because | Gate | Stop if |
| --- | --- | --- | --- |
| 1. State in `Task` and `Channel` | Memory of results and channels is freed | A server-like program runs in a small heap for ever, natively and on Wasm. Errors and deadlocks print the same as before | Wasm gets clearly slower with channels. Then only native changes, and the reason is written down |
| 2. State of the thread at the end of the stack | `errno` and second results of functions are no longer a trap | No benchmark differs beyond the noise, no more than 1% instructions | It costs. Then compare with a parameter |
| 3. Shared values keep their form | Simpler to reason about, readers need no luck | Model with threads and the thread sanitizer. Today's benchmarks with versions of vectors and dicts do not get slower | Both forms together need much more memory in the compiler. Then swap one pointer to a small object with the form |
| 4. Checks, and `TW_TASK_SEED` | Finds code that relies on running undisturbed. A stop is possible | Random programs give the same with many seeds. Programs without tasks have the same C code as before | Programs with tasks lose more than 5% in the mean after counted loops run in pieces. Then look at which functions really need one |
| 5. Cells, room, module variables, own code | The language server is right, whatever the order | `TW_TASK_CHECK` finds no owner. The language server passes its tests with many seeds | |
| 6. Collector with several threads | Tested alone, from C, without the scheduler | Threads that make and drop objects while others collect at every range, with `TW_GC_CHECK`. One thread as fast as before | Making objects does not get faster with a second thread |
| 7. Scheduler with several threads | The goal, behind `TW_THREADS` | Everything under "Tests" in the design, on macOS and Linux, arm64 and x86-64, for hours. Four independent calculations take not much more than the time of one | A failure that cannot be explained. The default stays one thread |
| 8. Specification, documents, default | Programs get it without asking | Steps before it have been in use for some time | |
| 9. Only if measured | | See below | |

## Step 1: tasks and channels as objects

The first one to build, before traces.

- `types.tw`: `Task` and `Channel` hold an `anyref`. Two struct types for the state in native programs. `task_abi.tw`, `emit.tw`, `c/host.tw`: `anyref` for the number. Stage 0 in `src/` needs the same change,
  since the compiler that it builds runs with the same `runtime.mjs`.
- `twinkle_tasks.c`: no tables `results` and `channels`. A list of tasks that have not ended, whose records are roots. A list of failures.
- Write it so that a lock can be added: all access to a state in a few functions, and no allocation between looking and changing.
- `runtime.mjs`: objects instead of the maps.
- Failures whose task is gone: delete all but the one started first, after marking.
- Tests: more results than the heap has room for; channels that are dropped open and with values; a channel whose value leads to itself; a failure whose `Task` is gone is still reported; the first of several counts; a blocked
  task keeps its channel. With `TW_GC_EVERY=1`. None counts exactly.
- Deliberate mistakes: the state is not a root of its running task; the failure is only in the state.

## Step 2: state of the thread

- Reserve twice 1 GB and give back what is not aligned. The state goes at the end, the guard page stays at the start, and large pages have to be looked at again, since they decided where a stack ends today.
- `tw_heap.next` and `limit`, and `was_replace`, `dict_order_index`, `dict_removed_index` move there. So does what C keeps between two calls.
- `errno` only in functions that do not switch and are not inlined.

## Step 3: shared values keep their form

- `to_tree` of vectors and dicts: `root` once, the rest stays. Readers on the slow way look at the length of the tail.
- `cut_room` and `exact_tail` store with release. One macro for fields that others may change.
- A test that keeps an old version, converts it in the middle of a loop that reads it, and compares.

## Step 4: checks

- Counted loops in pieces, in the C backend. Look at what clang makes of them: the inner loop has to stay as it was.
- Other loops, functions in a circle of calls. Nothing in a program that never spawns.
- `TW_TASK_SEED`. A loop of each kind that never ends, and another task that has to get a turn with the seed.

## Step 5: what is shared

- `Cell`: atomic, `update` with compare and swap. On Wasm `update` compares after the call and tries again. Room behind strings and vectors: compare and swap. Lazily made values: release.
- Module variables: take ownership away when stored, in programs with tasks. `retire` writes only if needed.
- `TW_TASK_CHECK`: the walk from the design.
- `lsp.tw`: one task owns the state. A lint rule for `c.set(… c.get() …)`.
- The memory of `Buffer` behind a lock.

## Step 6: collector

- A thread takes blocks, `close_ranges` for all threads, `taken` added up. Stop, outside, go on.
- A test in C like `collector_bench.c` that uses it from several threads.

## Step 7: scheduler

- One lock, a loop for each thread, the watcher, idle threads. The lock goes over the switch with the task.
- Signals for a stack that is full, on each thread. The state is found from the stack pointer that was interrupted.
- Thread sanitizer with the calls that tell it about switches.
- Count switches and time spent waiting for the lock, for step 9.

## Step 9: only if measured

| What | When |
| --- | --- |
| Queues for each thread, stealing, a lock for each channel | Real programs spend a tenth of their time at the lock |
| Several threads mark | Pauses, or the share of the time that all stand still, are what limits a program |
| Blocking calls of C libraries | With C libraries |
| Search for tasks that nobody can wake | Wanted for servers. Step 1 makes it possible |
