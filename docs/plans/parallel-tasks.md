# Tasks on several cores: steps

**Status:** steps 1 to 7 are built. Step 8 is a list of what may come, each only if measured. The reasons are in [the design](../design/parallel-tasks.md), and the
[decisions](../design/parallel-tasks.md#decisions) are made.

**Goal:** native programs run tasks on several cores. A program without tasks costs what it does today.

Steps 1 to 5 ran on one thread. Each is worth having even if there is never a second one. The compiler has to build itself, and all native checks have to pass, after each step.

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

**Built.** How it works is in [the design](../design/parallel-tasks.md#how-it-is-built), and [cells](../design/parallel-tasks.md#cells) have their own part there.

- `tools/native/shared_check.py` runs suites whose tests hold in every order (`boot/tests/in_any_order.tw`) with many seeds and with `TW_TASK_CHECK`, and puts mistakes into the C.
- `tools/native/forms_check.py` runs the functions of the runtime from several threads with the thread sanitizer: room behind strings and vectors, new keys, cells, literals, module variables, buffers.
- `tools/shared_by_tasks_mistakes.py` puts mistakes into the compiler, and `shared_by_tasks_suite.tw` has to notice them.
- `tools/native/lsp_check.py` types quickly at the language server, whose turns end anywhere. One task owns the state of `boot/commands/lsp.tw`.
- The lint rule is `lost-update`.
- Programs without tasks have the same C as before, and Wasm programs are the same.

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

Built. How it works is in [the design](../design/parallel-tasks.md#5-scheduler), and what the parts promise each other in [native-boundaries.md](native-boundaries.md).

- **What a program may rely on** is in the specification now. Our own programs relied on little, but tests did: on `yield`, and on the order in which tasks were started.
- **Rules about the lock are looked at where they are broken**, in builds of tests: `-DTW_CHECK_STOPS` ends a program that makes an object, passes a check, goes outside or waits for the system
  while it has the lock, or that uses something of the scheduler without it. `direct_check.py` makes each of these mistakes.
- `parallel_check.py` runs real programs with one, three, eight and all threads, and with the thread sanitizer: calculations and channels, everything that waits outside, all ways to end, far more tasks than
  there is memory for, and random programs. The tests of the compiler run beside each other on all processors (`suite_check.py`).
- **Once in some hundred runs the web server's tests hung,** also in a build without any checks: `close` waited, with the lock, for the thread in `poll`. `wait_check.py` has this as a fixed order of two real threads, and builds with
  `-DTW_CHECK_WAITS` end the program as soon as a number is closed that the system is asked about.
- `wake_model.py` tries all orders in which up to three threads can call each other, in a model of the loop and of waiting for the system. It found a thread that would have waited for ever: the last wait
  ended while that thread made its pipe, without the lock. `wait_check.py` forces the same order on the real code. The model is a copy by hand, so it fails when the C functions change that it copies.
- **One thread costs hardly more than before** where tasks calculate: a third of a percent more instructions in the benchmarks. A send or a receive has about 130 more, for taking and giving back the lock.
- A short call of a C library costs about 245 more instructions in a program with tasks. [calling-c.md](../design/calling-c.md) has a proposal.
- **Not measured yet:** the time. `tools/native/parallel_bench.py` does it, alone on the machine.

## Step 8: only if measured

| What | When |
| --- | --- |
| Queues for each thread, stealing, a lock for each channel | Real programs spend a tenth of their time at the lock. `-DTW_COUNT_TURNS` counts how often it is taken and how long threads wait for it |
| A lock of our own with one compare-and-swap when nobody else has it | Programs that send very small pieces |
| Another thread takes over while one is in a long call of the system or of a C library | A program has more such calls at once than processors |
| Several threads mark | Pauses, or the share of the time that all stand still, are what limits a program |
| Search for tasks that nobody can wake | Wanted for servers. Step 1 makes it possible |
