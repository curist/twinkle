# Native tasks and channels

**Status:** planned. Starts when the native tests run on Linux, because switching stacks and waiting for input depend on the system.

**Goal:** programs with `Task` and `Channel` run natively and print the same as on Wasm, errors and deadlocks included. The design is in
[Tasks](../design/native-backend.md#tasks), the rules of the language in [spec.md](../spec.md).

## Rules to match

They come from `createTaskScheduler` in `tools/js_runtime/runtime.mjs`. A program can see all of them:

- `spawn` puts the task at the end of the queue and goes on. The task starts when the current one waits or ends.
- An `await`, send or receive that has its answer at once does not switch.
- `yield` goes to the end of the queue. Every few milliseconds timers and input get a chance, also if tasks never stop yielding.
- Whoever is woken goes to the end of the queue, in the order in which it started to wait.
- The top level is a task too. When it has ended the others run to their end.
- An error at the top level ends the program at once. An error in a task goes to those that wait for it. If nobody ever does, it ends the program
  after all others are done, and of several the task that was started first counts.
- `try_await` gives the message of the error, without a trace.
- If nothing can run and nothing from outside is awaited, the program ends with one of the two messages about a deadlock.
- A closed channel gives what is still in it. Those that wait to send into it learn that it is closed.
- Results and channels that nobody can ask for any more take no memory where the JavaScript scheduler takes none.

## How

**Stacks.** Each task has its own, reserved with a page below it that cannot be touched. Stacks of tasks that ended are used again.
Many tasks must be possible, so the size reserved is less than for the top level. How much is to be measured: the deepest recursion that works in a task on
V8 has to work here.

**Switching** saves the registers that a call preserves and changes the stack pointer: a few lines of assembly each for arm64 and x86-64.
`ucontext` is not used, as it is missing in musl and makes a system call for each switch.

**Collector.** The stack of each waiting task is searched from where it stopped, with the registers saved there. What the scheduler holds itself
are roots too: functions not yet started, results, values in channels and with waiting senders.

**Errors.** `tw_trap` in a task that is not the top level keeps the message, marks the task as failed and switches away for good. No code of the program runs
after that, not even `defer`, as on Wasm.

**Stack overflow** in a task has to be told apart from other faults by the address, and is an error of that task like any other. The handler may not
do much itself, so it lets the program continue in a function that does.

**Waiting.** `time.sleep` and reading from the terminal or a pipe let other tasks run: `kqueue` on macOS, `epoll` on Linux, in the one file for
differences between systems. If no task can run the program sleeps there.

**Where the scheduler is written.** In C, beside the rest of `tools/native`. It is mostly stacks, registers and system calls, and small. The queues
could move to Twinkle later, like the collector.

## Steps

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
- A program that starts and ends very many tasks keeps its memory.
- Nothing depends on the clock: what waits for time is checked by order, not by how long it took.

## Done when

The boot test suite passes as a native program on macOS and Linux, except for the cases that run Wasm themselves, since native programs have no
engine for it. Those need a way to be left out that names them, so that no other case can disappear unnoticed.
