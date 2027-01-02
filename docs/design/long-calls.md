# Long calls

**Status:** steps 1 to 3 of the [steps](#steps) are built: another thread takes over, and calls run on the stack of the thread. Threads that rest do not end yet. It belongs to [Tasks on several threads](parallel-tasks.md) and [Calling C](calling-c.md), and comes after shared stacks ([lighter-tasks.md](../plans/lighter-tasks.md)).

**A call** here is one into the system or a C library that may wait: files, output, starting a program, functions of C. Waiting for channels, tasks, time, input and connections is none: there the task leaves its thread already.

## The problem

This is how it was. While a call lasted, it kept two things that others may need:

1. **A thread.** If all are in calls, nobody runs the other tasks. If one of these calls waits for such a task, the program hangs. One processor and one call are enough: one task reads a named pipe, another one would write to it.
2. **A range of addresses.** With more than 1024 tasks, two can have the same one. The call has its data there, so the other task cannot run, even if processors are free.

## The idea

As in Go, two changes that fit together:

- **The call runs on the stack of the thread**, not on that of the task. So nothing in a call has an address on the stack of the task, and that stack can be copied aside at any time.
- **Only who needs something takes it away.** A call begins with one word that says "this task is in a call". A short one ends before anybody has looked, and changes the word back. If somebody has changed it meanwhile, the task has lost its place, and has to wait for its next turn.

Go does this with `entersyscall`, `exitsyscall` and `retake` (`runtime/proc.go`), and runs C on the stack `g0` of the thread (`asmcgocall`).

**A place** is the right to run code of tasks. There are as many as processors, or `TW_THREADS`. Today each thread that gives turns has one for ever. From now on a thread in a call can lose it, so there can be more threads than places.

### One word decides

Each thread has a word, `doing`, which exists today and is changed with a lock. It is changed with atomic operations instead:

| From | To | Who | When |
| --- | --- | --- | --- |
| Runs | In a call | The thread | Before the call, when its registers and its place on the stack are written down |
| In a call | Runs | The thread | After it, if nobody has taken the task away. No lock |
| In a call | Taken | Somebody else, with the lock of the scheduler | See below |
| Taken | Without a place | The thread, with the lock | After the call |

Both ways out of "in a call" are a compare and swap, so exactly one of them happens.

**This is the call without a lock that [Calling C](calling-c.md#calls-that-take-long) proposes, with one difference.** There the thread may simply write "runs" after the call, since only a collection looks at the word. Here somebody can have taken the place at the same moment. So it has to be a compare and swap, and if
that fails, the thread goes the way with the lock that step 1 has built. For whoever stops all threads, "taken" is the same as "in a call". So both are one change, step 3, and it needs nothing of step 2.

**Who takes a task out of its call,** always both its place and its range:

- **The watcher,** when it sees the same call in two rounds, so after 50 µs to 20 ms ([more](#how-soon-a-call-is-long)), and something is ready or nobody asks the system for those who wait for it. It gives the place to a thread that rests, or starts one.
- **A task that needs the range,** at once. This is new compared with Go, where stacks are not shared. It copies the stack aside like that of any task that waits.

**After the call,** a thread whose task was taken puts the task at the end of the queue of those that are ready. If a place is free, it takes that and gives turns. Otherwise it rests. The task goes on in whatever thread takes it, and finds its results in memory of its own.

A collection takes nothing away, see [below](#the-collector).

### What the call gets

```c
struct reading { const char *path; char **bytes; size_t length; int error; } r = {.path = name};
tw_call(read_file, &r);   // runs `read_file` with a copy of `r` on the stack of the thread, and copies it back
```

- **Arguments and results are in one struct, on the stack of the thread.** The function that is called sees only this struct. `errno` belongs in it, read by the function itself.
- `out` parameters of C point into it.
- If the task was taken, `tw_call` copies the struct into memory from `malloc` before the task becomes ready, and from there back to where it came from when the task goes on.
- The address of any other variable may not go into a call. **A test build notices it:** it takes each task away at once and fills its stack with a pattern, as today with stacks that are copied.
- The loop itself also makes calls, for example to write output before it rests. It is on its own stack already and has no task, so it calls directly.

This is one rule for all calls. Nobody has to mark one as long.

**The stack of a thread** is as large as that of a task, so C has as much room as today, and always all of it. `tw_need_room` is not needed before calls any more.

### Which functions change

| Where | What |
| --- | --- |
| `twinkle_threads.c/.h` | `tw_outside_begin` and `tw_outside_end` stay for a thread that waits in the loop. `tw_call` is for tasks |
| `twinkle_processor.h` | Call a function on another stack and come back. Few instructions beside the switch that is there |
| `twinkle_host.h` (`TW_OUTSIDE`) | Reading and writing files, folders, `stat`, `rename`. Each gets a small struct |
| `twinkle_files.c`, `twinkle_process.c`, `twinkle_wait.c` (`read_outside`) | The same |
| `twinkle_output.c` | The same. The lock of `stdout` is taken and given back within one call, so always by the same thread |
| `codegen/c/c_calls.tw` | For each C function a second small one, which takes the struct, calls and stores the results. Checks before and after stay where they are |
| `twinkle_loop.c`, `twinkle_turns.c`, `twinkle_ranges.c` | Places, taking away, and a mate that takes |

A program without tasks calls directly, as today.

## What a short call costs

Nearly all calls are short, so this decides whether the design is right.

| | With the lock, before step 1 | Calls on the stack of the task | On the stack of the thread |
| --- | --- | --- | --- |
| To begin and end a call that does nothing | 245 instructions | 79, about 4 ns | 83, about 5 ns |
| A whole call of C from Twinkle, in a program with tasks | | 102 | 96, about 4.7 ns |
| The same without tasks | 27 | 27 | 27 |

A whole call got cheaper although its stack is switched: the function in between passes one address instead of all arguments, and there is no look any more whether the stack of the task has enough room. Measured on arm64, with a busy Mac.
Files, starting programs and output pay the same, beside thousands of instructions in the system. `costs.txt` watches a whole call of C from Twinkle.

## The collector

- **A stop does not wait for a call.** Whoever stops all others first writes that it does, and then looks at each word. A thread that comes back first writes "runs", and then looks whether somebody stops all. Both in this order and sequentially consistent, so at least one sees the other. If the thread sees a stop, it stands still
  before it touches anything. That is what Go does, and the proposal in [Calling C](calling-c.md#calls-that-take-long).
- **The stack of the task** is searched from where it stopped, with the registers that were saved there, whether it is in its place or aside. The stack of the thread below its loop is not searched: only C is there.
- **What a call reads of an object** (the bytes of a string that is written) is named, one address for each call, as today with `reads`. It moves from the thread to the struct of the call. Everything else is copied before.
- **When objects may move,** the object named there must stay. It is exactly one, and known by name, so it can be pinned. Objects that are found on a stack must stay as well, since we only guess there. So calls bring no new rule.
- **The room for new objects** belongs to the thread. It is taken along to the loop's state before the call, or the next user of the range would write over it.

## Threads

- **How many.** Threads that run tasks: as many as places. Those in calls come on top. **At most 1000 in all**, with a clear rule: beyond that nobody starts another one, and tasks wait until a call ends, as they do today. The program says so once on the error output. Go ends the program at 10,000.
  We go on, because the calls may still end by themselves.
- **What one costs:** a range for its loop (32 KB on macOS, 12 on Linux, once touched), a small stack of the system, a block for new objects.
- **When one ends.** Threads that rest are used again first. When a thread comes back from a call, has no place, and as many as there are places rest already, it ends. Its range goes to the unused ones, and its `tw_thread` is kept for the next, since the handler of faults may read it. No clock is needed for this.
- **When the program ends,** nobody waits for calls of tasks after an error at the top level or `proc.exit`, as today. A program whose top level has ended waits for them, since these tasks have not ended.
- **The deadlock message** needs that nobody is in a call. A call that waits for something that never comes is not noticed. Go does not notice it either.

## C libraries that want one thread

**Today nothing is promised.** A task can go on in another thread after each wait, and after each turn. So two calls of C can already be made by different threads.

**After this it is the same,** but it happens at more places: also between two calls without a wait in between, if the first one was long. What this means:

| Library | |
| --- | --- |
| Results that `errno` or a function like `last_error` keeps for each thread | Has to be read in the same call. `errno` is. For others, a small C function that does both |
| SQLite | Fine as it is usually built: a connection may be used by several threads, one after the other |
| Locks of C that the same thread has to give back | Not across two calls |
| UI libraries, graphics | Need one certain thread, on macOS the first one. **Not possible today**, and not after this |

Go has `LockOSThread` for the last two. We could have a task that is tied to a thread: only that thread runs it, and it runs nothing else. The design leaves room for it: the task is a field of the thread, and it does not go to the common queue. **Not to be built before a library needs it**, together with callbacks.

**Callbacks** get easier in one way. C is then on the stack of the thread, so a task that waits inside of a callback can be copied aside like any other. But its thread has frames of C, and can do nothing else until the callback returns. So the rule for callbacks becomes: the *thread* is kept, not the range.

## Order, and tests without a clock

- **With one place, still only one task runs at a time.** A second thread runs only while the first one is in a call and has lost its place.
- **As long as no call is long, the order is that of Wasm,** as today: without a take-over nothing goes through the queue.
- After a long call the order can differ. A program may not rely on it, says the specification.
- **Builds with `-DTW_TASK_SEED`** have no watcher, so no call is ever long there. With a seed, some calls are chosen by chance to be long: the task is taken away before the call begins. When it comes back is up to the system, so the loop only looks for it when nothing else is ready, and then waits for it. So the
  same seed gives the same order, also if the call waits for another task.
- **`-DTW_LONG_CALLS`**, for tests only: each call is long at once. All programs of the tests should give the same results with it.

Wasm has one thread and no such calls, and stays as it is.

## What remains of the note

The note about a task that is held up is gone: a call keeps neither place nor range. Two cases are left:

- The limit of threads, with a message of its own.
- Tasks tied to a thread, if they ever come. Then two that wait for each other's thread are a mistake of the program.

## Steps

Each one is useful alone, and has its tests first.

| | Step | Tests | Mistakes that must be noticed |
| --- | --- | --- | --- |
| 1 | **Another thread takes over.** Calls stay on the stack of the task and keep their range. The watcher takes the place away. Limit of threads. This removes the easy hang | Both ends of a named pipe with one place; the same with as many calls as places; tasks that calculate go on during a long call; never more tasks at once than places (counted); a collection during it; `-DTW_LONG_CALLS` with all tests of tasks | The place is not given on; a thread comes back and runs without a place; the task is lost, or ready twice; a deadlock is reported while somebody is in a call |
| 2 | **Calls run on the stack of the thread,** with a struct. A task that needs the range takes it. The note goes | Two tasks of one range at both ends of a pipe; C with `out`, strings and long results, taken away each time; an overflow and a fault in C; the sanitizers | A result lies on the stack of the task; the struct is not copied; the room for objects stays behind; the registers are not searched |
| 3 | **No lock for a short call.** The word is changed with compare and swap | Many short calls beside many collections; the thread sanitizer; a model of the word with all orders of steps | "Runs" is written after the look at the stop; both sides win |
| 4 | **Threads end** when many rest | A thousand long calls at once, then none: threads and memory go back | One ends while it is called |
| 5 | A task tied to a thread, callbacks | When a library needs them | |

**Step 1 is built.** `tools/checks/native/long_call_check.py` has its tests and mistakes, and `wake_model.py` tries all orders of the steps for a few places, threads and tasks. What is different from above, or not said there:

- `tw_thread.lost_place` says that a thread is back from a call and may not run tasks. Nobody else reads it. That the place was taken is in the word `doing`.
- The watcher deletes the name of the function around the call when it has seen it. Each call writes it anew. So it knows the same call from the next one, and a call needs no number.
- Whoever comes back always gives the task to the queue, also if a place is free. So there is one way back, not two.
- If the system gives no more threads, that number is the limit from then on, with the same message as for 1000. A program that could run so far does not end because of a long call.
- With `-DTW_TASK_SEED` no call is long yet. To choose some by chance needs an order for those that come back while others wait for a time, and that is not solved.

**Step 3 is built too,** before step 2, since it does not depend on it. The word is `doing`. When a call begins, the thread writes that it is outside. When it ends, it changes that back with a compare and swap, which fails if the
watcher has taken the place. After both it looks whether somebody stops all. Only then is the lock needed. `outside_model.py` tries all orders of these steps for a few threads.

- **What it costs** is in [What a short call costs](#what-a-short-call-costs).
- **Whoever comes back during a collection** and still has its place stands still like the others, and helps to mark. Without a place it only sleeps. So never more threads mark than there are places.
- **Nobody hears of a call that begins during a stop** unless the thread says so. It looks for that after it has written the word, and only then takes the lock.

**Step 2 is built,** in `twinkle_on_thread.c`. `long_call_check.py` and `stack_check.py` have the cases of the scheduler, and `call_stack_check.py` those of C from Twinkle: an overflow, a fault, an end of the program and long texts, with the stack of the task in its place and
aside. What is different from above, or not said there:

- **A short call moves nothing but the stack.** The room for new objects, and the note which stack the thread uses, stay those of the task. Only whoever takes the task out of the call changes them, with the lock of the heap. Doing it at each call took half as much time again.
- **Taking a task out has several steps, and the call can end in the middle.** Whoever does it has the lock of the scheduler until all is done, and a thread that has lost its place waits for that lock before it goes on. If somebody waits for all threads to stand still
  meanwhile, the stack that the thread uses from then on is asked as well.
- **The caller keeps its struct.** `tw_call` copies it to the thread and back, so no code has to use another address after the call.
- **A task that needs the range takes it at once** if nobody waited for it before. If others were in its line already, it is behind them, and the watcher takes the range for the first one, after 20 ms at the latest.
- **An overflow in C** happens on the stack of the thread. The handler of faults sees that a call runs there, and the *task* fails with `stack overflow`, as when C ran on its own stack. What C held at that moment, such as a lock, stays as it is. That was so before too.
- **A trace** of an error inside a call has the calls of the thread first and those of the task behind them, also if the stack of the task is aside.
- **C may use much of the stack of a thread once.** The thread gives that memory back when it has nothing to do.
- **The thread sanitizer and the address sanitizer** are told of both changes of the stack, like for tasks.
- **C that calls back into Twinkle does not exist yet,** so nothing can test it. The place for it is ready: the task would leave the call, and the thread would keep its frames of C.

### How soon a call is long

The watcher looks at turns every 10 ms. That is too seldom for calls: with 400 tasks that make two calls each, ten of them kept ten processors idle for 10 to 20 ms before the next ten could begin. So **it looks at calls more often while they are in the way**, as Go does:

- A task is ready, all places are taken, and at least one of them by a call: it looks again after 50 µs.
- It has found a call that was there at the last look too: that one loses its place, and the next look is again after 50 µs.
- It has found none: the pause doubles, up to 10 ms.

Turns keep their 10 ms. When no task is ready it does not begin to look more often, and in a program without tasks there is no watcher.

10 processors, on a busy Mac, the shortest of several runs, in seconds:

| One call takes | Before long calls | Every 10 ms | From 50 µs on | Go 1.27 |
| --- | --- | --- | --- | --- |
| 1 ms | 0.15 | 0.10 | 0.04 | 0.02 |
| 5 ms | 0.49 | 0.47 | 0.05 | 0.03 |
| 50 ms | 4.28 | 1.89 | 0.16 | 0.12 |

**What it costs programs that read files.** Reads of small files mostly take some µs, but on a busy machine some take longer, and then another thread comes:

| Program | Instructions, every 10 ms | From 50 µs on | Threads before | After |
| --- | --- | --- | --- | --- |
| 8 tasks that only read, 20,000 files each | 30,600 M | 30,900 M | 8 | 8 |
| 100 tasks that only read, 2,000 each | 38,160 M | 38,240 M | 11 | 31 |
| 100 tasks that read and calculate, 1,000 each | 21,450 M | 21,310 M | 16 to 20 | 21 to 25 |

So the instructions stay the same within what differs from run to run, and there are some more threads, which rest afterwards. The time did not differ more than from run to run either.

## Decided against

- **Hand each call to other threads,** as for name lookups. It would solve both, but each call needs two threads to wake, some 10 µs. Good for a lookup, far too much for a C function that takes 100 ns.
- **Only mark calls that can take long.** Somebody has to know that, also for libraries of others, and a wrong mark is a hang that hardly ever shows.
- **Start more threads from the beginning.** It makes the hang rarer, and more tasks at once than processors cost time.
- **Copy the stack of the task aside while a call runs on it.** C would have its data there. That is why calls run on the stack of the thread.

## Decided

1. **At the limit of 1000 threads the program goes on,** with one message. Go ends the program, but here the calls may still end by themselves.
2. **A call is long when the watcher sees it twice.** After 50 to 100 µs if calls have kept tasks waiting just before, and after 10 to 20 ms at the latest, see [there](#how-soon-a-call-is-long).
3. **No tasks tied to a thread** until a library needs one.
