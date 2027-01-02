# Boundaries between the parts of the native backend

The remaining work goes on in parallel. Parts meet only at the boundaries below. Each boundary has a simple version for one thread, which lands first,
so that both sides build and test without the other. The names are proposals until that version lands; the rules are what counts.

## 1. The check: generated code and scheduler

Generated code calls `tw_check()` in loops and in functions that call each other in a circle, and nothing in a program that never spawns.

- **Generated code promises:** at a check, every reference that is still needed is on the stack or in a register, and no object is half made. It keeps
  nothing across the check that another task may change.
- **The runtime may** give the turn to another task, or hold the thread until a collection is over. It returns on the same stack, maybe on another thread.
- **No C code, generated or in the runtime, keeps an address in the state of a stack across a check.** `TW_STATE` and the free ranges in it belong to the stack and thread
  before it, and a task may go on elsewhere. They are looked up again afterwards.
- **Simple version:** counts, and gives up the turn as `TW_TASK_SEED` says.

Steps 4 and 7 of [several cores](parallel-tasks.md) meet here.

## 2. Threads: collector, scheduler and C libraries

| Call | Meaning |
| --- | --- |
| `tw_thread_begins`, `tw_thread_ends` | This thread runs Twinkle code from now on, or no longer |
| `tw_stop_others`, `tw_go_on` | After the first, every other thread stands at a check, at an allocation or is outside |
| `tw_call` | A call that may wait, of the system or a C library. It runs on the stack of the thread, and sees one struct (`twinkle_on_thread.h`). When it is over, it waits while a collection runs |
| `tw_outside_begin`, `tw_outside_end` | The same around something that the loop of a thread does itself |
| `tw_lock_tasks`, `tw_unlock_tasks` | Around all that threads share to give turns to tasks, also in `twinkle_wait.c`, `twinkle_net.c` and `twinkle_process.c` |
| `tw_only_one_ends` | Whoever ends the program goes on, and all others that try wait for ever. With `-DTW_CHECK_ENDS=N`, N of them meet there first, see `twinkle_end_check.h` |

The calls are in `twinkle_threads.h`, and `tw_take_along` there is for a thread that goes on with another stack.

- `tw_stop_others` says false if another thread stopped all in the meantime. That one is done by then, and there may be room again.
- **While outside,** a thread makes and changes no object, and keeps no new reference anywhere. What the call reads or writes was copied, or is memory that is not on the heap. It may write numbers into its own frame, which the collector
  searches meanwhile: any value of them does no harm. That is for the loop: a function that runs with `tw_call` has nothing but its struct.
- **The bytes of an object may be read outside** if nobody changes them, as with a text or bytes to write to a file. No object moves. But the compiler may have only an address in the middle left, in a register that the call uses for something
  else. So such an address is handed over with `tw_call_with`, and the collector looks at it. There is one for each thread.
- **Files, starting programs and calls of C libraries** are outside, each with `tw_call` (`TW_CALL_C` in `twinkle_calls.h` for those of C libraries). In a program without tasks there is nobody to hold up, so its calls of C cost nothing for this.
- **New files, sockets and pipes** are marked, so that no program gets them that starts at the same moment. `twinkle_files.c` makes all that POSIX cannot open with the mark, under one lock that is also around the start of a program.
  Nobody who has it waits for anything else, and nobody takes it who has the lock of the scheduler.
- **The collector** asks for all stacks through one function. It does not know what a task is.
- **The scheduler** does not know how marking works. The free ranges for new objects belong to the thread, and it carries them from the stack that stops to the one that goes on.
- **`errno` is read in the call itself,** since the task may go on in another thread.
- **Who waits for another thread is outside,** or cannot be asked to stand still. For a lock that is too much work. So nobody who has a lock makes an object, passes a check, or waits for something else.
- `tw_outside_begin` and `tw_outside_end` are called by the same function, since the registers and the stack are noted there. The frames of the calls in between are not searched.
- **What needs the lock of the scheduler says so** with `tw_check_tasks`, at the start of each function that changes a queue or a list.
- **Tests** are built with `-DTW_CHECK_STOPS`. Then the program ends with a message when a thread waits for something that cannot come any more, runs when it should stand still,
  makes an object, passes a check or goes outside while it has the lock of the scheduler, changes something of the scheduler without it, or uses a stack without what belongs to the thread.

Steps 6 and 7 meet here, and calls of C libraries.

## 3. Traces: errors and everything that has a stack

- When an error happens, only addresses are kept. Finding lines and printing come later, and never happen while an object is half made.
- A stack is walked from a position that is handed over, never from "the current thread". So it works for a task that waits, for an overflow and in a callback.
  After an overflow the handler runs on a stack of its own, where `TW_STATE` is not the one of the task: it starts from the context that was interrupted.
- Frames of C libraries are skipped and do not end the walk.
- A trace is a `struct tw_trace` on the stack of whoever makes it, and that of an overflow is at the start of the stack that ran out. So nothing about an error is shared between
  threads until it ends the program. For a deadlock, each task has the number of its last stop, and the trace is the one of whoever stopped last among those that still wait.
  One thing exists once: `tw_report`, the error that ends the program. The first thread that wants to end the program takes it (`tw_only_one_ends`), together with
  the lock of the output, and gives neither back. The others may go on until the end, as in Go, but print nothing any more. The one that ends the program needs no lock that others can have:
  a thread that comes too late gives back that of the output, if it was printing.

The calls are in `twinkle_trace.c`. Tasks and C libraries only use them:

| Call | Meaning |
| --- | --- |
| `tw_trace_calls`, `tw_trace_overflow` | Note the addresses, from a frame on the stack that is handed over, or from where a signal came |
| `tw_end_with` | Shows a message with such a trace, and ends the program |

## 4. C functions: compiler and runtime

- Each `extern "c"` function gets one generated function that turns arguments and results into C and back. All that is special about C is in there.
- Generated code around it sees an ordinary call that may collect and may switch tasks.
- C never gets the address of an object. It gets numbers, copies, raw memory or a handle.

The syntax is in [Calling C](../design/calling-c.md). The calls are in `codegen/c/c_calls.tw`, one line each, in a function of its own that `TW_CALL_C` runs.

## Who changes what

| Part | Its own files | Shared files it may touch |
| --- | --- | --- |
| Traces | `src/lib/debug`, its own file in `tools/checks/native`, `positions.c` in the C of a program | `twinkle.c`, `c/module.tw` |
| Checks (step 4) | `codegen/c/checks.tw`, `counted_loops.tw` and `call_graph.tw`, `twinkle_turns.c` | `c/module.tw`, `c/versions.tw`, `twinkle.h` for the check itself, `twinkle_loop.c` where turns begin and end |
| Cells and shared things (step 5) | `src/commands/lsp.tw`, the parts of the runtime for cells and buffers | `c/instructions.tw` |
| Collector (step 6) | `src/collector`, `twinkle_heap.c`, `twinkle_threads.c` | `twinkle.h` |
| Scheduler (step 7) | `twinkle_scheduler.h` with `twinkle_stacks.c`, `twinkle_tasks.c` and `twinkle_loop.c`, and `twinkle_wait.c` where tasks wait for the system | `twinkle.h` |
| Connections | `twinkle_net.c`, `twinkle_host_net.h` | `twinkle_host.h`, `codegen/c/host.tw`, `build.sh` |
| C libraries | parser, checker, its own files in `codegen/c` and `tools/checks/native` | `c/module.tw` |
| `twk` as a native program | `src/commands`, `src/lib/native`, `twinkle_host.h`, `twinkle_process.c` | `twinkle_wait.c`: waiting for a process |

- A new thing gets a new file. A shared file gets only the lines that call it.
- Whoever has to change a boundary says so first, and changes this file in the same commit.
- Branches merge into `native-c-backend` one at a time, and the others take that in before they go on.

### Files to split

Each of these does several things that different parts change. Code is moved and not changed, and the C output stays the same, byte for byte.

| File | Into |
| --- | --- |
| `codegen/c/instructions.tw` | Calls and tail calls (traces, C libraries), blocks and loops (checks), structs and arrays (shared fields), casts and tests. What is left hands each instruction to one of them |
| `codegen/c/module.tw` | The order of the files, types and shapes, functions, start of the program with the collector |
| `twinkle_tasks.c` | **Done:** `twinkle_stacks.c` (stacks and overflow), `twinkle_tasks.c` (tasks, channels, errors), `twinkle_loop.c` (who has the next turn). `twinkle_scheduler.h` has what they share |
| `twinkle.h` | Traps, objects and allocation, numbers, memory, tasks. `twinkle.h` includes them |

## Tests before the parts meet

- The simple version on the other side is as unkind as it can be: it switches tasks or collects at every check, from a fixed seed.
- Whoever builds a part also writes the whole programs that cannot run yet, and lists them as waiting for step 7. Step 7 is done when none waits.
- Mistakes that need two cores at the same moment, in two parts, only show in step 7: long runs, the thread sanitizer, and Linux on both processors.

## Building without a script

`twk build --native` makes a program with nothing but a C compiler. All of it is in `src/lib/native`. `src/runtime/c/build.sh` only calls it, with the runtime of this folder.

- **A step between C and object,** goes into `make_object`, as the tables for traces do, in `build.tw`. Its options and version belong to the key in the store.
- **More files of C and options for the linker,** such as those from `[c]` in `twinkle.toml`, go into `more_c` and `link_options` of the request (`request.tw`). Nothing else has to know about them. With `--c-files` they are in `outside.txt` (`outside.tw`).
- **C that includes headers which `twk` does not know,** such as the calls of C libraries, goes through the preprocessor first, and the key has what comes out. `project` in the request is where such headers are.
- **A new file `twinkle*.c` or `.h`** in `tools/checks/native` is taken along without a list.
- **A change that compiler and runtime have to make together** needs no number to go up: `twk` refuses C that another version of it has written. What each side may
  rely on is under "What compiler and runtime agree on" in the [design](../design/native-backend.md#what-compiler-and-runtime-agree-on). Write a new such thing in one place, and add a line there.

## Order

1. In progress: traces, steps 2 and 3, C files that stay the same.
2. When these are merged: the split below, in commits that only move code.
3. The simple versions of boundaries 1 and 2, in one small commit.
4. Then in parallel: step 4, step 5, step 6, C libraries once the syntax is decided, and `twk` as a native program.
5. Step 7 after steps 4, 5 and 6. It joins them, and nothing before it can show that they fit together under real load.
