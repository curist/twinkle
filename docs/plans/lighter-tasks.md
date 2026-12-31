# Tasks that wait cost little

**Status:** built on the branch `lighter-tasks`. `twinkle_ranges.c` says how it works, this says why, and what it costs.

**Purpose:** very many native tasks that wait at the same time, such as connections of a server, should need as little as in Go. There should be one way for
all tasks, no option, and calls may go as deep as before.

## Where the cost was

Each task had 1 GB of addresses for its stack. It used one page of that. The rest did not show in the usual numbers:

- **A page table of its own.** One table covers 32 MB of addresses on macOS and 2 MB on Linux, so two stacks never share one. That is 16 KB more on macOS (in
  `peak memory footprint`, not in the resident size), and 8 KB more on Linux (`VmPTE`), twice as much as the stack.
- **Giving a stack back.** `munmap` of a used one takes 13 to 22 µs on macOS, also for 64 at once. This was most of the time of a task that waited, not the calls that make a stack (about 4 µs) or
  its first use (about 3 µs). Only the memory without the addresses takes 1.3 µs, but the page table stays.
- **Limits.** macOS had no addresses left after 137,000 tasks.

## How it is now

There are 1024 ranges of addresses. A task gets one when it starts, and stays there until it ends. When another task needs the range, what is in use of the stack
there is copied to memory from `malloc`, of just that size. Before its task goes on, it is copied back **to the same addresses**. So all pointers into it are right again.
Go moves a stack instead, and has to know every pointer for that, which clang does not tell us. The idea is known as shared stacks, for example in libco.

**Which range a new task gets:**

1. one without any task,
2. a new one, as long as there are fewer than 1024 and the system has addresses,
3. of the eight that were left longest ago, the one with the least to copy,
4. if threads use all there are, one more. That needs more threads than ranges, so it happens in tests only.

Ranges come from the system in groups of 64, or one at a time where a limit leaves too few addresses for that.

So a new task never waits for a range. Nothing is copied before 1024 tasks exist at once, or if the same task goes on again.

**When the range of a ready task is in use,** the task goes to the end of the line of that range, and its thread takes the next ready one. The running task is asked to end its turn at its next check. If it was itself ended that way it is not asked
again before 10 ms are over, or two that calculate would only stop each other. When a range is left, the first of its line is the next one of all that are ready. So nobody can starve.

**Memory of a deep stack** beyond 256 KB goes back when its task ends, or when it is copied. The ranges themselves are never given back.

## Measurements

Apple M4, macOS, December 31, 2026. **The machine was busy, with a load of 25 to 80**, so times are rough, the least of several runs. Memory and cycles are steadier. A is only the
first commit: stacks reserved in groups of 64, and 1024 kept instead of 16.

| One thread | Before | A | Now | Go 1.26 |
| --- | --- | --- | --- | --- |
| 50,000 waiting, memory each | 33.5 KB | 33.8 KB | **1.8 KB** | 2.8 KB |
| the same, processor time each | 27 µs | 26 µs | **0.8 µs** | 1.4 µs |
| 1,000,000 waiting, memory each | not possible | not possible | 0.9 KB | 2.8 KB |
| 1000 waiting, again and again, processor time each | 27 µs | 0.6 µs | 0.5 µs | |
| Start a task and wait for it, cycles | 569 | 578 | 583 | |
| There and back over channels, cycles | 514 | 517 | 516 | |
| Server with 4000 idle connections, memory of the process | 146 MB | 146 MB | 51 MB | |
| Server with 200 | 9.6 MB | 9.6 MB | 9.6 MB | |

Linux on arm64 in a container, 50,000 waiting: 56 µs each before, 29 with A, 1.0 now, Go 2.2. Resident memory and page tables of the process: 625, 625, 62 and 138 MB.

**What is in use of a stack that waits**, with 160 bytes for registers:

| | `-O2` | `-O0` |
| --- | --- | --- |
| Waits for a channel | 0.3 KB | 1.3 KB |
| Handler of a server in `read`, two calls deep | 0.7 KB | 2.3 KB |
| 25 calls deep, each with a record | 3.2 KB | 20 KB |

## Who else looks at a stack

| Who | Answer |
| --- | --- |
| Lists of those that wait for time, input or connections (`tw_wait`), a program that is waited for, two kinds of sources in `twinkle_net.c` | Were on the stack, are in memory of their own. A test build ends with a message if one of these is on a stack |
| Queues of tasks and channels, sleeping name lookups | Were never on a stack |
| `tw_state` at the end of the stack | The part of the task is copied, the part of the thread stays. Random bytes in reserve belong to the thread now, or two tasks could get the same ones |
| A thread that stops all others for a collection | May write its question to a stack that its thread has just left. That word is not copied, and the next user of the range stands still once in vain |
| The collector | Searches the copy by the same rules. The registers are in it, since a switch puts them on the stack. Nobody copies during a collection: who copies counts as running |
| Traces | The deadlock message brings the stack back first |
| Overflow of the stack | Belongs to the task that runs, whose stack is there. The guard is the same |
| Address sanitizer | Notes about addresses are copied too. Thread sanitizer: nothing to do |
| C libraries | A call runs, so its stack stays. Callbacks do not exist yet, see [Calling C](../design/calling-c.md#order) |

Nothing that exists today needs its stack kept.

## What it costs

- **Two tasks of one range do not run at the same time.** With more than 1024 tasks, one that wakes up may have to wait although a processor is free: until the next check of the other one, or
  **until a long call of a C library or the system ends**. For a task that wakes up while 6 others are busy the chance is about 6 in 1024. The worst case is that all ready tasks have the same range. Then they take turns, as with one processor.
- **A program can hang because of it**, although processors are free: A and B share a range, A is in a call that only ends when B has done something, and B cannot run as long as the call lasts. It
  takes more than 1024 tasks and bad luck, or the same with a system that has few addresses. See [below](#calls-that-wait-for-another-task).
- With 20,000 waiting and 6 calculating, the median answer took as long as before, and 99.9% took 3 to 17 ms instead of 0.01 to 1.5. With 4096 ranges 0.1 to 0.2 ms. This has to be measured again on a quiet machine.
- More ranges make it rarer, and cost up to 32 KB each on macOS and 12 KB on Linux.
- **A deep stack that shares its range with one that is awake too** is copied at each change: 64 KB took about 3 to 6 µs both ways.

## Calls that wait for another task

**Which calls can do that:**

| Call | |
| --- | --- |
| C libraries | Any. The likely one is a database that waits until another task has ended its transaction. Usually it gives up after some time |
| Reading, writing or opening a file | Only a named pipe whose other end is a task of the same program, or a file or drive that this program serves. Ordinary files end by themselves |
| Writing to the output | Only if its reader waits for this program |
| Starting a program, making connections and pipes | No, only for the disk |
| Reading the input, waiting for a program that was started, looking up a name, connections, time, channels, tasks | No. The task leaves its thread and its range |

**It is not excluded.** The call has its data on the stack of A, and B can only be at the same addresses. Which range a task gets does not help either: a new one never gets a range that is in use, but both may have shared it for long when one of them makes the call.
A hang of this kind exists without shared ranges too, and more easily: when as many tasks are in such calls as there are threads, with one processor a single one. So a program must not rely on it in any case.

**It is not silent.** When a task has been ready for about 10 s and its range is in use by one that is in a single call all the time, the program says so on the error output, once. It cannot tell a call that takes long from one that never ends, so it goes on.

**What would exclude it:** the thread makes the call on its own stack, and A gives up its range before and waits for it afterwards, like after any other wait. Then nothing that such a call uses may be on the stack of A: results, buffers, arguments. That
changes each function around a call of C and of the system, also the generated ones. It belongs together with letting another thread take over when all are in long calls ([Calling C](../design/calling-c.md#calls-that-take-long)), which has the same hang and
needs the same places in the code.

## Instead of this

**Only give memory back at a collection, for stacks that have waited for long**, as Go shrinks them. The page with the bytes in use has to stay, and the page table too. That is all that most tasks have, so nothing would be gained.

## Open

- Whether 1024 is right: measure the times above on a quiet machine, also with 4096.
- The way to exclude the hang above, with threads that take over.
- One lock is around all queues. With all processors, 50,000 tasks that are woken at once need more processor time than in Go (about 10 µs against 4 each, on the busy machine).
- With thousands of connections `poll` takes nearly all of the time, before and now ([speed](native-speed.md)).
