# Tasks on several cores: steps

**Status:** step 1 is built, natively and on Wasm, and so are steps 2 to 4 and 6. The reasons are in [the design](../design/parallel-tasks.md), and the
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
| 7. Scheduler with several threads | The goal. Every program with tasks uses all processors, and there is no flag | Everything under "Tests" in the design, on macOS and Linux, arm64 and x86-64, for hours. Four independent calculations take not much more than the time of one. The specification says what may run at the same time | A failure that cannot be explained. Then it stays on its branch until it is |
| 8. Only if measured | | See below | |

## Step 1: tasks and channels as objects

Built. How it works is in [the design](../design/parallel-tasks.md#tasks-and-channels-as-objects), and the tests are `many_tasks.tw`, `tasks_as_values.tw`, `failures_of_lost_tasks.tw` and the mistakes in
`task_check.py` and `connection_check.py`.

## Step 2: state of the thread

Built, see "What code needs all the time" in [native-backend.md](../design/native-backend.md#tasks). `tw_state` in `twinkle.h` is what is there, `tw_new_stack` in `twinkle_stacks.c` makes the stacks, and the tests are
`tools/native/system/stacks.c` and the mistakes in `task_check.py` and `connection_check.py`.

- A stack ends 1 MB before the end of its range, because of large pages. That costs no memory, but one more instruction where the state is looked up.
- The loop needs such a stack as well, since it makes objects.
- `tw_input_ended` stays a variable: it is a fact about the program. It comes under the lock of the scheduler.

## Step 3: shared values keep their form

Built. How it works is in [the design](../design/parallel-tasks.md#changing-the-form-of-a-shared-value), and the tests are `second_forms_suite.tw` and `tools/native/forms_check.py`.

- The sanitizer also finds the free slot behind the tail of a boxed vector, which step 5 is about: two tasks that add new keys to the same dict both take it, in the order of the keys. The test leaves that out until then.

## Step 4: checks

**Built** on one thread: `codegen/c/checks.tw` decides where they are, `counted_loops.tw` makes the pieces, `call_graph.tw` finds the circles, `twinkle_turns.c` ends turns. How it works is in the
[design](../design/parallel-tasks.md#checks), and what it costs too.

- The gate is met, but not by much: the benchmarks lose 4.9% of instructions in the mean. The compiler itself loses 1.9%, and its file is 1.4% larger.
- A program without tasks has the same C as before.
- `tools/native/turn_check.py` runs every kind of loop and circle, `tools/task_checks_mistakes.py` puts mistakes into the pass, `tools/native/turn_bench.py` counts the instructions.
- The specification still says that control switches only at task points, and so does API.md. Both change with step 7, see the decisions.

Not done, each only if a real program needs it:

- `float_write_in_order` takes 3.7 times the instructions. Clang does several of its rounds at once if it knows that the loop runs as a whole, and does not see that with a loop around it. It did when the C read the length of the vector once for each piece.
- Loops up to and with the end (`i <= n`) check in each round. In pieces, the number after the largest `Int` needs care.
- Loops with more conditions than the end check in each round. Pieces cost more there, as such loops mostly have few rounds.

## Step 5: what is shared

`tools/native/shared_check.py` runs suites whose tests hold in every order (`boot/tests/in_any_order.tw`) with many seeds, and puts mistakes into the C.

- `Cell.update`: **built**, see [the design](../design/parallel-tasks.md#cells). It compares and stores without a check in between, which is enough for one thread.
- The language server: **built**. One task owns its state, see `boot/commands/lsp.tw`.
- `Cell`: atomic, `update` with compare and swap. Room behind strings and vectors: compare and swap. Then `second_forms.tw` can add new keys and append strings. Lazily made values: release.
- Module variables: take ownership away when stored, in programs with tasks. A loop at the top level keeps some in locals, where other tasks see an old value. `retire` writes only if needed.
- `TW_TASK_CHECK`: the walk from the design.
- `lsp.tw`: one task owns the state. A lint rule for `c.set(… c.get() …)`.
- The memory of `Buffer` behind a lock.

## Step 6: collector

**Built**, and tested from C without the scheduler: `twinkle_threads.c` stops the threads, `twinkle_heap.c` collects, `boot/collector/allocate.tw` gives each thread its blocks. How
it works is in the [design](../design/parallel-tasks.md#4-collector).

- `tools/native/shared_heap_check.py` runs threads that make, change, swap and drop objects, also with the thread sanitizer, and makes the mistakes. The model of the collector has several
  threads too, which take turns, so its mistakes are found on Wasm.
- One thread is as fast as before: every benchmark needs less than 1% more instructions, and most of that is the start of the program. The holes of an own block need no lock.
- **Still open:** whether making objects gets faster with more threads. `tools/native/shared_heap_bench.py` measures it, alone on the machine.
- The runtime has no checks. So a hash or a copy of a huge value makes everybody wait for it.
- A thread that is asked while the system runs another program holds up all others. Nothing here can help that.

## Step 7: scheduler

- One lock, a loop for each thread, the watcher, idle threads. The lock goes over the switch with the task.
- **Nobody makes an object or passes a check while they have this lock.** Who waits for the lock counts as running. So if its owner stopped all others, both would wait for ever. Today `finish` makes
  the failure of a task in the middle of its work on the queues (`tw_make_failure`), and tasks and channels make objects too. That has to come before the lock. With `-DTW_CHECK_STOPS` one more line can test it.
- Each thread calls `tw_thread_begins` and `tw_handle_faults`. An idle one is outside. So is one that waits for the end of another one.
- Signals for a stack that is full, on each thread. The state is found from the stack pointer that was interrupted.
- An error that ends the program while others run: see the last point of boundary 3 in [native-boundaries.md](native-boundaries.md).
- Thread sanitizer with the calls that tell it about switches.
- Count switches and time spent waiting for the lock, for step 8.

**The boot suite is a real test for it**: it is large, makes many objects, and it is known what it has to print. With `TWK_TEST_IN_TASKS` each suite is a task already. It
has to pass with one thread and with many, many times in a row, and with forced collections.

## Step 8: only if measured

| What | When |
| --- | --- |
| Queues for each thread, stealing, a lock for each channel | Real programs spend a tenth of their time at the lock |
| Several threads mark | Pauses, or the share of the time that all stand still, are what limits a program |
| Blocking calls of C libraries | With C libraries |
| Search for tasks that nobody can wake | Wanted for servers. Step 1 makes it possible |
