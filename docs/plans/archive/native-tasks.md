# Native tasks and channels

**Status:** built, on macOS and Linux. How it works now is in [the design](../../design/native-backend.md#tasks), and what was decided or found on the way [below](#what-building-it-showed).

**Goal:** programs with `Task` and `Channel` run natively and print the same as on Wasm, errors and deadlocks included. The design is in
[Tasks](../../design/native-backend.md#tasks), the rules of the language in [spec.md](../../spec.md).

## Rules to match

They come from `createTaskScheduler` in `tools/js_runtime/runtime.mjs`. A program can see all of them:

- `spawn` puts the task at the end of the queue and goes on. The task starts when the current one waits or ends.
- An `await`, send or receive that has its answer at once does not switch.
- `yield` goes to the end of the queue. Every few milliseconds timers and input get a chance, also if tasks never stop yielding.
- Whoever is woken goes to the end of the queue, in the order in which it started to wait.
- The top level is a task too. When it has ended the others run to their end.
- An error at the top level ends the program at once. An error in a task goes to those that wait for it. If nobody ever does, it ends the program
  after all others are done, and of several the task that was started first counts.
- `proc.exit` at the top level ends the program at once. In a task it is an error of the task, with a message such as `host.exit(1)`. If nobody waits for that task, the
  program ends with this code after all others are done.
- `try_await` gives the message of the error, without a trace.
- If nothing can run and nothing from outside is awaited, the program ends with one of the two messages about a deadlock.
- A closed channel gives what is still in it. Those that wait to send into it learn that it is closed.
- Results and channels that nobody can ask for any more take no memory where the JavaScript scheduler takes none.

## How

**One way for all.** No second mechanism for some systems, sizes or kinds of tasks. What differs between systems is only how the same thing is asked for.

**Stacks.** Each task has its own. All are of one size, on every system, with a page below that cannot be touched. The system gives memory when a page
is first used. Stacks of tasks that ended are used again. If the system refuses another stack, that is an error with a clear message, like running out of memory,
and there is no other way to get one. The deepest recursion that works in a task on V8 has to work here, also without optimization. That takes 1 GB.

**Switching** saves the registers that a call preserves and changes the stack pointer: a few lines of assembly each for arm64 and x86-64.
`ucontext` is not used, as it is missing in musl and makes a system call for each switch.

**Collector.** The stack of each waiting task is searched from where it stopped, with the registers saved there. What the scheduler holds itself
are roots too: functions not yet started, results, values in channels and with waiting senders.

**Errors.** `tw_trap` in a task that is not the top level keeps the message, marks the task as failed and switches away for good. No code of the program runs
after that, not even `defer`, as on Wasm.

**C code is never interrupted by an overflow.** The collector, the C library and the scheduler change data that others need, and some hold locks. If the stack ended in the middle
of that, the next task would find it half done. So such code asks for room when it is entered (`tw_need_room`), and the overflow happens there. Only generated code
runs into the guard, and nothing in it is half done.

**Stack overflow** in a task has to be told apart from other faults by the address, and is an error of that task like any other. The handler may not
do much itself, so it lets the program continue in a function that does: it changes the saved stack pointer and program counter, and **returns**.
Never jump out of the handler with our own code for switching. macOS then takes the thread to be still in the handler, and the next overflow ends the
program. Linux forgives it, so tests there do not show it. Tried on macOS with arm64, and on Linux with arm64 and x86-64. Only the names of the two fields differ between systems.

**Waiting.** `time.sleep` and reading from the terminal or a pipe let other tasks run. `poll` does it on every system. If no task can run the program
sleeps there until the next time or input. Any answer about an input means that it can be read, also `POLLNVAL`, which macOS gives for `/dev/null`: reading tells what is the
matter. `epoll` and `kqueue` pay only with very many inputs at once, and differ between systems.

**Where the scheduler is written.** In C, beside the rest of `tools/native`. It is mostly stacks, registers and system calls, and small. The queues
could move to Twinkle later, like the collector.

## What others have found

| Ways to give a task a stack | Who | For us |
| --- | --- | --- |
| Reserve much address space, and let the system give memory when it is touched | libmprompt, threads of the system | **Yes.** Nothing moves, C code can run on it, and frames need no check |
| Pieces that are added when one is full | Go until 2013, Rust at first, Capriccio | No. A loop that calls across the end of a piece adds and removes one in each round, and every function needs a check |
| Copy what is in use aside, and back to the same addresses | libco | **Yes**, since December 31, beyond 1024 tasks |
| Copy to a larger stack | Go today, OCaml 5 | No. All pointers into the stack have to be found exactly, and clang does not tell us where they are |
| No stack: turn functions into state machines | C++, Rust | No. It would have to be done to each function that may wait, also through function values |

- (No longer so, see [lighter-tasks.md](../lighter-tasks.md).) **A stack takes at least one page** as soon as it is used: 4 KB on most Linux systems, 16 KB on macOS with arm64. That, and not switching, limits how many tasks fit in memory.
- **Reserving can be refused on Linux** where overcommit is off, and the number of mappings has a limit there, so that the number of waiting tasks has one too. libmprompt has
  a second way for the first case: a signal handler gives memory page by page. We do without. A system call that writes to a page not given yet fails
  instead of calling the handler, so it would be a second set of errors that hardly anybody runs into, or tests.
- **Stacks that are free are kept for the next task**, as OCaml does in `runtime/fiber.c`. With one size there is no sorting.
- **A system thread for each task**, of which only one may run, would need no assembly and would work with every processor. But each switch goes through the system, and
  the number of threads is limited to a few thousand.
- Fibers have a bad name in C++, see "Fibers under the magnifying glass". Its reasons are blocking calls, thread-local data, moving between threads, and collectors that do not know the stacks.
  We have one thread and our own collector, so the first is left: **a C function that blocks stops all tasks**. That matters for C libraries.

From the source of [Cosmopolitan](https://github.com/jart/cosmopolitan), which has to know such differences between systems:

- The note about leaving a handler (`libc/calls/sigenter-xnu.c`).
- Keep the top 16 bytes of a stack free, and ask for it as a stack where a system wants that (`libc/intrin/stack.c`). Only OpenBSD does.
- Few free stacks are kept there, and the others are given back. For us too: a program that once had many tasks should not hold their memory for ever.
- The space for a handler grows with the registers of the processor on x86-64 (`libc/intrin/getminsigstksz.c`). Ours is far larger than needed.
- `poll` on macOS reports errors only for inputs that are asked for reading or writing (`libc/calls/ppoll.c`). We always ask for reading.

Reading:

- [Retrofitting effect handlers onto OCaml](https://doi.org/10.1145/3453483.3454039) (2021), stacks for tasks in a language that had none, and a collector that searches them.
- [Fast conservative garbage collection](https://doi.org/10.1145/2660193.2660198) (2014), stacks searched by guessing, with a collector of the kind we have.
- [Fibers under the magnifying glass](https://www.open-std.org/jtc1/sc22/wg21/docs/papers/2018/p1364r0.pdf) (2018), and [libmprompt](https://github.com/koka-lang/libmprompt), stacks in C by the authors of Koka.
- [Capriccio](https://doi.org/10.1145/945445.945471) (2003), very many tasks, and how large their stacks have to be.
- [Representing control in the presence of one-shot continuations](https://doi.org/10.1145/231379.231395) (1996), why it is cheap if a stopped task goes on only once, as ours do.
- [Continuing WebAssembly with effect handlers](https://doi.org/10.1145/3622814) (2023), switching stacks inside Wasm. It may one day replace JSPI there.

## What building it showed

- **The loop that chooses the next task runs on the stack that the system gave us**, and the top level has a stack like any other task. Each wait is two switches. In return nobody
  runs on a stack that is given back, and there are no special cases for the top level.
- **Large pages.** Linux may give 2 MB at once where so much fits. Each stack would then take 2 MB as soon as it is used. So a stack ends in the middle between two such places. That needs
  no call that only Linux has.
- **Values of a waiting task are in one place**, whether it waits to send, for a result, or has not started. One line in the collector covers them all, and the
  deliberate mistakes tell the cases apart by the state of the task.
- **A stack that was used deeply is given back** when its task ends, and only others are kept. Otherwise a few deep recursions would hold their memory for ever.
- **Since December 31 tasks share stacks** beyond 1024, so the page for each, the mappings and the address space are no limit any more: [lighter-tasks.md](../lighter-tasks.md). What follows is how it was.
- **A limit on Linux is the number of mappings** (`vm.max_map_count`), and each stack needs two. With the usual setting that allows some thirty thousand tasks that wait at the same time. Those that have not started need no stack.
  On processors with a small address space, as on some small boards with arm64, it is some hundred.
- **Two tasks that read input at once**: on Wasm the second one never got its input, because it stopped to listen after the first one had been faster. That was a mistake in `tools/js_runtime/node_host.mjs`.

Open:

- The message of a stack overflow is `stack overflow` here, and `Maximum call stack size exceeded` on Wasm, which is the text of V8. A program can see it with `try_await`.
- Results, failures and open channels that nobody can use any more stay, as in JavaScript. Here `Task` and `Channel` are objects of our own heap, so the collector could find out.
- `time.sleep` with more than about 24 days really waits here. On Wasm it ends at once, because the timers of JavaScript have this limit.

## Steps

All done.

1. Stacks and switching, tested alone in C: many switches, deep calls on both sides, and registers for whole numbers and for floating point.
2. Tasks and channels without time and input. The collector searches all stacks.
3. Errors, `try_await`, deadlocks, stack overflow.
4. Time and input.
5. Then remove what says that native programs have no tasks: the tests that are skipped, and the way around it in `library_check.py`.

## Tests

- The suites for tasks and channels, `tools/program_fuzz/tasks.py`, and the fixtures with deadlocks and errors, on macOS and Linux, all compared with Wasm.
- All of it with a collection at every allocation, freed memory overwritten and the heap checked.
- Deliberate mistakes that must be noticed: a waiting stack is not searched, or searched from the wrong end; its registers are left out; a result, a value in a channel, a
  waiting sender or a function not yet started is no root; a stack is used again too early; a woken task goes to the front of the queue.
- Several stack overflows in one program, in different tasks, each caught by `try_await`.
- A program that starts and ends very many tasks keeps its memory.
- Nothing depends on the clock: what waits for time is checked by order, not by how long it took.

## Done when

The boot test suite passes as a native program on macOS and Linux, except for the cases that run Wasm themselves, since native programs have no
engine for it. `tools/native/suite_check.py` does this. Each test runs in a task and goes on after an error. The cases that need Wasm are named in `tests_that_run_wasm.txt`, and each has to
stop at exactly that call, so that no other case can disappear unnoticed.
