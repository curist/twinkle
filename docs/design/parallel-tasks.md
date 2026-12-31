# Tasks on several cores

**Status:** built, except for what [the plan](../plans/parallel-tasks.md) has in step 8. [Tasks and channels as objects](#tasks-and-channels-as-objects), the state at the end of the stack, [the two forms of a shared value](#changing-the-form-of-a-shared-value), the [checks](#checks), and all that [tasks share](#1-what-the-runtime-changes) came first, then the collector and the scheduler for several threads. It continues
"Several threads" in [native-backend.md](native-backend.md#several-threads), where the goal was decided: native programs run tasks truly
at the same time, as Go does. Wasm keeps one core, and the language promises neither.

## Summary

- **Share values, do not copy them.** All threads have one heap, and any task can run on any thread.
- **Freezing needs no walk.** The compiler already takes ownership away from a value at the moment it is stored anywhere but in a local
  variable. So all that can reach another task is frozen before it gets there. Module variables were a gap, and in programs with tasks
  they now do the same.
- **Ownership that names its task is not needed.** It would not even be enough: it stops two writers, but not a writer and a reader.
- **The hard part is something else:** the runtime changes *shared* values too, when it gives them another form. A reader on another thread would then
  see half of it. New rule: **a shared object never changes, except that an empty field gets its value once, or a pointer is swapped for
  one with equal content.** Reading costs the same as today.
- **Threads stop at checks, not by a signal.** A signal can come while an object is half made. Checks are free where a counted loop looks
  only every few thousand rounds, and cost something in short recursive functions.
- **What a thread needs all the time is at the end of the stack in use**, found from the stack pointer. No thread-local variables, so nothing
  to go wrong when a task moves.
- **First version simple:** one queue and one lock. A collection stops all threads, and in a large heap they help to mark, see [parallel-marking.md](parallel-marking.md).
- **`Task` and `Channel` hold their state themselves**, no tables by number. This frees what nobody can reach, works with one thread now, and
  stays as it is with several.
- A program that never spawns a task pays nothing: no checks and no atomic operations are compiled into it.

## Alternatives

| | A heap for each thread, channels copy | One heap, a walk freezes what is sent | One heap, owner named in the object | **One heap, frozen when stored** |
| --- | --- | --- | --- | --- |
| Sending a million records | Copies all of them, every time: 8 ms at best | 4 to 18 ms the first time, nothing if the top is marked already | Nothing | Nothing |
| Memory | One copy for each task | Shared | Shared | Shared |
| A task moves to another core | Only with a heap for each *task*, or by copying | Yes | Yes | Yes |
| Collections | Each thread alone, no stop. **The great advantage** | All threads stop | All threads stop | All threads stop |
| Update in place | As today | As today | Compares with a loaded number | As today |
| Module variables and cells | Need copies too, or a shared heap besides | A walk at each store | Nothing | Nothing for cells, one field for module variables |
| Changes of form of shared values | None are shared | Have to be made safe | Have to be made safe | Have to be made safe |
| New rules for programmers | A captured value becomes a copy, `Cell` cannot be shared | None | None | None |

The copying design is the simplest runtime, and right for programs whose tasks exchange little. It does not fit here: a `Cell` is one place
that several tasks see, a spawned function captures what it likes, and values that cannot change are made for sharing. A walk is what Koka does. It would be
our choice if the compiler did not know where values escape.

## 1. What the runtime changes

Found by reading `boot/compiler/codegen/runtime`, `runtime_ownership.tw`, the emitted C and `tools/native`.

### Values

| What | What goes wrong with two threads | What makes it right |
| --- | --- | --- |
| `own` in vectors and dicts, set to 0 by `retire` | Nothing, if it is 0 before the value is shared. Two threads that both write 0 only slow each other down | `retire` writes only if it is not 0 |
| `own` of a value in a **module variable** | The variable keeps the mark. `Dict.entries` of one task can write it again after another task took it away. Then both update in place | Take ownership away when the variable is stored, in programs with tasks |
| **Flat vector of numbers, shared, gets written:** `to_tree` puts another form into the shared header (`shift`, `root`, `tail`) | A reader sees the old `root` and the new short `tail`, and reads a wrong element or fails. **Shown in an experiment** | Set `root` once and leave the flat `tail`. See [below](#changing-the-form-of-a-shared-value) |
| **Flat dict, shared, gets written:** the same, and `slots` and `entries` become null | A reader follows a null | The same |
| `cut_room`, `exact_tail`: a shared vector gets a shorter array with the same content | A reader with a weak memory order sees an array without content | Store with release. Each operation loads the field once, or can live with either |
| Free slot behind the tail of a boxed vector: the first who appends takes it | Two tasks both find it empty, and one value replaces the other | Compare and swap on the slot |
| Free bytes behind a string, marked by the byte 255 | The same: mixed text | Compare and swap on that byte |
| `updates` in a dict, which decides when to change the form | A lost count | Nothing. It is only a hint, but a relaxed atomic access |
| Order and removed entries of a dict, hashes that it keeps | Written only by an owner or when the form changes | See the forms |
| `Cell` | Lost updates, contents not visible yet | Atomic operations, see [Cells](#cells) |
| Records, enums, closures, iterators, tuples, ranges | Never written after they were made | Only the order of memory |
| Builders and flat storage inside a function | Only one task can have them | Nothing |
| Bytes that `String.from_utf8` shares with its vector | The vector was frozen before | Nothing |
| `Buffer` | Races on its content are the programmer's matter | Only its memory: see below |

### Caches and variables of the runtime

| What | What goes wrong | What makes it right |
| --- | --- | --- |
| String literals, tables for dense `case`, strings of one byte: made at first use | Two are made, and one is kept. Harmless, but the pointer may arrive before the content | Store with release |
| `was_replace`, `dict_order_index`, `dict_removed_index`: second results of functions, in global variables | Another thread's answer | Into the state of the thread |
| Free list and end of the memory of `Buffer`, growing it | Two get the same piece | A lock. `tw_memory_size` atomic |
| Secrets for hashing | Set before the program starts | Nothing |
| Module variables | Only the top level stores them, but tasks read them meanwhile | Store with release. A loop at the top level keeps some in locals (`opt/module_vars.tw`) and stores them before anything that can tell another task how far it is: waiting, a cell, a channel, a task that starts |
| C: random bytes kept for later, `tw_open_file` between two calls, `tw_input_ended` | Another thread's bytes or file | The state of the thread, or the lock of the scheduler |
| C: `println` is two writes | Lines get mixed | One lock around both |
| C: all of `twinkle_tasks.c`, `tw_heap` | Everything | Sections 4 and 5 |

### Changing the form of a shared value

This change exists so that a program that updates a shared value many times pays for the copy only once. It has to stay. The safe way, for a vector:

1. Make the tree from the flat array, completely. The last elements are not cut off: the flat `tail` stays what it is.
2. Compare and swap `root` from null to the tree, with release. If someone else was faster, use his. Two may do the work, only one result stays.
3. A reader with `root` null reads the flat array as today: it is still there and still right. If `root` is set, he goes the slow way as today. There he
   looks at the length of the tail. A flat one is as long as the vector, one of a tree has at most 32 elements.
4. `shift` follows from the length and is not read from a header that is changing.

The fast way to read stays byte for byte the same. Dicts work the same way: `root` is set once, after everything it needs, and `slots` and `entries` stay for readers.
Only one version of a value keeps both forms, and only while somebody holds that version.

**Built**, with one difference: the vector stays flat for its readers also when `root` is set. `root` leads to a node with one child, and that is a complete vector of its own, as a tree. Only who
writes looks there. Whether a vector is flat is told by `shift`, which is 0 then and never changes, and in a dict by `entries`. So an old version that somebody still reads stays as fast as before the change, where until now
it became slower, and no reader has to look at the length of a tail. Nothing is compared and swapped either: if two threads make the tree at the same time, both are right, and one is kept. A store with release is enough.
A field of its own for the tree was tried. It made each vector 8 bytes larger, and the compiler, which has millions of short ones, needed 6% more memory and 2.7% more instructions. In `root` it needs no more of
either, since few values ever get a second form.

Every definition of a field or global says when it is written (`FieldWrites` and `GlobalWrites` in `wasm_ir.tw`), and the C backend chooses the macro for it from that. `tools/native/forms_check.py` runs the code that the compiler writes in real threads under the thread sanitizer.

A model of this in C, made before, with four readers and two threads that convert: as today, thousands of wrong reads in some ten million. Set once, none, and
the thread sanitizer reports nothing.

## 2. Freezing

**Why no walk is needed.** `runtime_ownership.tw` knows who owns a value only while it is in a local variable, or in a field of a record that is in one.
Its rule is: "Anything stored elsewhere (containers, enums, cells, closures, host calls) is retired as it is stored, and stays so." Every way to another task
goes through one of these:

| Way | Where ownership ends |
| --- | --- |
| Function that is spawned, and what it captures | When the closure is made |
| Value sent | At the call of the host function. Parts of it when they were stored into it |
| Result of a task | At the end of the function, which the runtime calls through a closure |
| Stored in a cell, or returned by the function for `update` | At the call, and at the end of that function |
| Module variable | When it is stored, in programs with tasks. In others not at all: each update looks at it instead |

So the cost is bounded by the number of fields that the compiler follows, whatever the size of the value, and sending again costs nothing. A program that
changes the value afterwards finds it frozen and copies.

**Checked by an experiment.** A copy of the runtime walked through everything that a task got, at every spawn, send and result, and looked for a mark of an owner. In
the programs for tasks in `tools/native/programs`, and in one written to break the claim (nested records, dicts in vectors, values changed before and after
sending, results of tasks, cells), there was none. A walk from the module variables found many, as expected. With `retire` made to do nothing, the same walk
found them everywhere, so it does look. The walk is now a permanent check, `TW_TASK_CHECK` in `twinkle_task_check.h`, see [Tests](#10-tests).

A vector or a dict of a type that nothing in the program ever updates keeps its owner, as nobody will ever look at it. The walk cannot tell that from a mistake, since a dict does not know its
type at run time. Taking the ownership away from these too would make it right everywhere, but it made the compiler do about 2% more work for nothing. So the compiler does it only if
`TWINKLE_TASK_CHECK=1` is in the environment, and C that was written without that refuses to be compiled with the check.

**Ownership that names its task**, worked out as asked:

- *What it would save* is the walk, and there is none.
- *What it does not solve:* task A sends a vector and goes on updating it. A is still the owner by name, so it writes in place while B reads. Taking the mark away
  when sending is needed in any case. After that the name says nothing new.
- *A task that ends* leaves marks that nobody matches any more, which is harmless. *A task that moves* takes its number along. *Numbers run out* in 32 bits after four billion tasks,
  and then an old value could match a new task. It takes 64 bits, or another walk.
- *The check* needs the number of the task that runs. In a tight loop of updates 0.55 instead of 0.44 ns for each, about a quarter more, if it is made each time. Today
  clang takes the comparison with a constant out of the loop, and could do that here as well.

A **flag in each object that new ones do not have** is the same as our `own`, only turned around, and needs a walk to set it. Our mark says "owned" and is on
few objects, so frozen is what is normal.

## 3. Memory order

On arm64 another thread can see a pointer before what it points to. The rule: **who makes an object visible to others stores the pointer with release.**

| Place | How |
| --- | --- |
| Channel, spawn, result | The lock of the scheduler does it |
| Cell | Sequentially consistent operations |
| Module variable, lazily made values, forms and tails | Store with release |
| Slot or byte behind a tail | Compare and swap, then the new header travels by one of the other ways |
| Collection | Stopping and going on synchronizes with every thread |

**Is that enough for readers?** Whoever follows the pointer depends on it for the address, and arm64 keeps that order, as does x86-64. So no barrier is needed for reading *through* a
new pointer. It is not enough for reading *two* fields of one header that is changing. That is why `root` is read with acquire on the slow way, and `shift` not at all.

C promises less than the processor here. Clang could in theory break such a dependency, and reads of a field that another thread writes are a race by the rules of C. So these few fields get
a macro: an ordinary load, and a relaxed atomic one when built for the thread sanitizer. What must hold everywhere: each value that a field ever has is a right answer, also if it is read twice.

**These are read without a lock while another thread may write them:** `root`, `tail` and `own` of vectors, `root`, `own` and `updates` of dicts, the table of short strings that are made when they are first needed, module variables that
change or are made late, and the size of the memory for buffers. Cells are read and written with atomic operations.

**Relaxed atomics everywhere** would follow the rules of C, and what the sanitizer tests would be what users run. They are not free, since clang does not take them out of loops and does not join two of them. Counted in programs with
tasks: 0.3% more instructions over all benchmarks, 3 to 6% for appending to vectors whose old versions are kept, 4% for `to_hex`, and 6% less for appending to an owned vector. Not done yet.

## Cells

- `get` and `set` are atomic loads and stores, `update` is compare and swap in a loop. Numbers are compared by their bits, references by address. An old value cannot come back as another object,
  because the one that waits still holds it.
- **All cells of a program with tasks, not only those that are shared.** To know that a cell became shared, one would have to look for cells inside of each value sent:
  the walk that we just got rid of. This corrects what native-backend.md assumed. The price is about one nanosecond for each operation. In a program
  without tasks they stay ordinary loads and stores.
- What is stored is frozen, as today.
- **A cell in a cell** needs nothing more: both are atomic, each for itself. Freezing ends at a cell, as what it holds was frozen when it was stored. There is no step over both, so a reader can
  see the new inner value with the old outer one.
- **A buffer in a cell:** the cell protects which buffer it is, not what is in it. A task that got the buffer keeps it when the cell gets another one, and if that one is freed, it uses memory that may belong to somebody else.
- **`update` is built**, on both backends (`emit/cell_update.tw`). In programs with tasks it compares after the call, and calls the function again if somebody else changed the cell. Before, updates of
  other tasks were lost if the function waited (tried: 1 instead of 11). Wasm cannot compare the objects of the host, so a host function does that. In a program without tasks nobody else can change the
  cell, so nothing is compared.
- **A function for `update` that changes the same cell is an error**, in every program. With tasks it would be called again for ever, and without them the inner change would be lost. There is a list of the
  cells that are being updated, innermost first. `set` and `update` look at whether it is empty, which it nearly always is, and only else go through it. So the answer does not depend on how often something
  was tried, and a change by another task is no error. With one update the list is just the cell, and only an update inside of another one makes an object. The start of the list belongs to the task: in C it is in
  its state, on Wasm it is a global that the scheduler changes at a switch. A mark in the cell would be no simpler: it would have to name the task, and several tasks can update one cell at the same time.
- **An error in a call of a library** leaves the cells that this call was updating. The host may catch it and go on, so the runtime for JavaScript puts the list back as it was before the call. That is the
  same with and without tasks (`asExport` in `runtime.mjs`).
- Two things nobody can notice: a function that waits for another task that changes the same cell is called for ever, and a function that sends or prints does so each time.
- Many threads that count in one cell get in each other's way. That is so with every method, and faster than a mutex only with few threads.

### How it is built

- A program that starts tasks (also through a value: that is a closure with the call inside) is compiled with `Switches.Anywhere` (`anf.tw`), any other with `.AtWaits`. All that differs asks for this, with a `case`. Wasm programs are always `.AtWaits`.
- What is shared says so where it is defined: `writes` of `FieldDef` and `GlobalDef` in `wasm_ir.tw`. The C for it are the macros in `twinkle_shared.h`.
- Taking room is another version of the function that appends, only for these programs (`runtime/shared_room.tw`). It looks at the tail once, and the new tail is complete before a header has it.
- The memory for buffers is behind a lock (`runtime/locked_memory.tw`), which waits by trying again, as the one who has it never waits. A task that fails in there gives it back.
- The benchmarks in a program with a task take 0.1% more instructions in the mean. Of single ones, those that nearly only append single elements take the most: 8% for `towers`, 4% for `to_hex`.

## 4. Collector

**Making objects.** A thread takes a whole block of 32 KB under a lock, and then its holes and its free room without one. Blocks have to be the unit, since the table
`ranges` has a word for 64 lines that neighbouring holes share. A block has whole words of its own.

**Built.** What a thread has is a `Thread` in `heap.tw`: its two ranges, where the search for holes goes on in its block, and what it took there.

| In `boot/collector` | Who may call it |
| --- | --- |
| `allocate.from_own`: the rest of a range, the next hole of the own block | Each thread for itself, without a lock. It reads and writes only words of that block |
| `allocate.allocate`: another block, long holes, large objects, new memory and giving it back | With the lock |
| `allocate.close_ranges` | Once for each thread, while all stand still, or for a thread that ends |
| `mark.trace_some` | While all stand still, by several threads at once, each with its own marker |
| The rest of `mark`, `find`, `sweep`, `bits`, `check` | While all stand still, by one thread |

- **Medium objects that need a hole** all come from one place behind the lock, as there is rarely one that is long enough. Only their empty blocks belong to a thread.
- **What was taken** is added up when a thread wants another block, so each can be up to a block over the allowance. The first hole of a block is added at once. So the sum is 0 only if nobody has
  taken anything since the last collection. That is how the collector knows that another one would not help, and it must not say "out of memory" while a thread has something that was not added.
- **The thread that collects gets its room before the others go on.** Otherwise they could take all of it, again and again.

**Stopping: check or signal.**

| | Signal | Check |
| --- | --- | --- |
| Cost while nothing happens | None | Free in counted loops that look every 4096 rounds. Up to 5 times the time of the tightest loops if it is in every round. A tiny recursive function up to 1.3, tail calls up to 2 |
| Until all stand still | Some 15 to 40 µs | Below 1 µs, plus the time to the next check |
| Half-made objects | **Possible anywhere.** Making objects is inlined, and clang may delay writing the header, a field, or the end of the free room | Impossible, it is the same promise as for allocations today |
| Changes to the collector | It has to search open ranges by guessing, leave them open, and not mark into them | None |
| Registers | All, with those for vectors. The addresses that a loop keeps may lie outside of the object | As at each call today |
| Ending the turn of a task | It would go on from a signal handler, maybe on another thread. POSIX does not promise that this works | An ordinary switch |

**Recommendation: checks.** Go added signals because of loops without calls. It can, since its compiler describes every place where a goroutine may be interrupted. Clang tells us nothing.
OCaml 5 has checks in loops and functions. Where they go:

- An allocation that needs a new range looks at the word too. A thread that asks for a stop never touches the free room of others, only this word.
- **A counted loop** (`for i in a..b`, over a vector, a string) runs in pieces of a few thousand rounds, with the check between them. Clang still vectorizes the inner loop.
  Measured on the two loops that suffer most: no difference to no check at all. A counter that is simply added to every loop did not help, since clang then no longer sees a simple loop.
- Any other loop: a check in each round.
- Functions that can call themselves, in a circle or directly, tail calls included: a check at the start. Others need none.
- Long work in the runtime (copying an array) is not interrupted.

The word lies in the state of the thread, so one load and one jump that is never taken. It has a bit for the end of a turn and one for a stop, and nobody clears what somebody else has asked for.

**How a stop works** (`twinkle_threads.c`). One lock, the one for blocks, is for all of it, so nothing is decided from two words that change at different times:

- Each thread runs, stands or is outside. Who wants to collect asks the stacks that all others use, and waits until none of them runs. Nobody counts them: it is looked up each time.
- Whoever stands or goes outside writes its registers and where its stack ends into its `tw_thread`. The one that collects does the same. So the collector treats all alike.
- A thread that goes on with another stack takes the question along: it first says which stack it uses, and then looks whether somebody stops all.
- The loop has no check, but it either gives a turn, makes an object, or waits for the system.

**A thread that waits in a system call** says before that it is *outside*, with its stack pointer and registers saved. The collector searches its stack and does not wait for it. When it comes
back during a collection it waits until that is over. This has to be decided under one lock, or each could miss the other. It must not touch any object while outside: bytes for `write` are
copied before, or belong to an object that its stack holds, which therefore [does not move](moving-objects.md).

**Who marks:** the thread that ran out of its allowance. It takes the lock, asks for the stop, waits, and begins alone. In a large heap those that stand still help, see [parallel-marking.md](parallel-marking.md).
If two threads want to collect, the second one stands still and then tries again.

**A thread may stand still late,** when the system lets other programs run instead of it. On the busy machine stopping took up to 100 ms, with both methods. More threads
than free cores make this worse. No design with a stop avoids it, only a collector that marks while the program runs.

## 5. Scheduler

**One queue and one lock first**, for queues, sleepers, readers, channels and results. Go began the same way. Measured: a turn costs about 0.1 to 0.15 µs of locking when eight threads do
nothing else. From 10 µs of work for each turn on eight threads do the work of six to seven. With turns of 1 µs more threads bring nothing at all. Queues for each thread with stealing come if real programs
show that. Counting switches is easy, so we will know.

**The trap with thread-local variables.** Clang may compute the address of a thread-local variable once and use it after a switch, when the task is on another thread. `errno` is one of these: `tw_read_input` uses it
before and after waiting. Answer:

- Stacks start at a multiple of 1 GB. **The state is at a fixed place at the end of the stack**, so its address is the stack pointer with some bits cleared. It is constant for a task, and clang may keep
  it as long as it likes. The loop copies the contents in and out at each switch. Measured on all native benchmarks: 1.00, with less than 1% more instructions.
- `_Thread_local` is not used anywhere. A register that is kept free was not tried, as every library would have to know. A further parameter costs in every call.
- `errno` is only read in small functions that do not wait and are not inlined.

What is in it: free room for objects, the word for the check, the number of the thread, second results of dict functions. The handler of faults finds it from the stack pointer that was interrupted.

**Built** as `tw_state` in `twinkle.h`. Only the free room is copied at a switch. Second results and the open file belong to the task, so they stay with its stack, also when that is copied aside. Random
bytes in reserve belong to the thread (`tw_thread`). The loop has such a stack too, since it makes objects.

| Question | Answer |
| --- | --- |
| A task is woken before it has left its stack | It goes to the loop *with* the lock. The loop releases it when all registers are saved |
| Threads | The first spawn starts one, further ones when something is ready and nobody idle, up to the limit. They are never ended. Each has its own small stack for signals |
| Idle threads | Wait on a condition variable. One of them asks the system about time, input, connections and programs for all, and a pipe wakes it |
| A connection is closed while a thread waits for the system | That thread may still ask about its number. On macOS `close` then does not come back before the other thread has stopped asking, and on Linux the number could be that of another connection meanwhile. So it is told, closes the number when it has come back, and wakes the task that closes. Nothing that can wait is called with the lock |
| End of a turn | A **watcher** thread looks every 10 ms whether something has waited so long while all are busy, and sets the word of whoever runs longest. Like `sysmon` in Go. It sleeps when nothing waits |
| Long calls | A call into C or the system keeps its thread, and the stack of its task. [Long calls](long-calls.md) is the design for another thread to take over |
| Time and connections while somebody is always ready | A thread asks the system when nobody is ready. If that did not happen for a whole round of the watcher, everything goes on that is due by then, at once and behind the tasks that are ready. So sleepers do not wait until tasks with short turns are done with each other, and those do not wait longer than for one such look. A yield lets only one go on, as on Wasm |
| Deadlock | With the lock: nobody runs, is ready, sleeps, reads or is outside. The same two messages. The trace is the one of the task that stopped last among those that still wait |
| Error at the top level, `proc.exit` in any task | Ends the program at once, also in the middle of other tasks. The first thread that wants to end the program does, and nobody else prints from then on. The others are not stopped |
| Error in a task | If nobody asked, it is reported at the end, and the first *started* counts |
| End | When the top level has ended, the others run to their end |
| Stacks | Who has which range is behind the lock. Copies are made without it, by the thread that uses the range (`twinkle_ranges.c`) |
| Order | Woken tasks go to the end of the queue. No `runnext`, until measured |
| Objects | Whoever has the lock makes none, and passes no check: who waits for the lock counts as running, so a stop would never come. The failure of a task is made before the lock is taken |
| Files, programs, C libraries | The thread is "outside" during the call, so it does not hold up a collection. It still counts as one of the threads that run tasks: if all of them are in long calls, other tasks wait, and Go would start one more |
| Files that a program inherits | New files are closed at `exec`. Where the system cannot do that in one step, making such a file and starting a program have a lock of their own |

**Number of threads:** always the number of processors that the process may use, and the limit of the container, as with memory. There is no flag and no variable for it, so there is one way in which programs run.

**Tests** can build a program with `-DTW_THREADS=N`. No program that `twk` makes otherwise has this. One thread takes turns in the same order as Wasm, and a build with
`-DTW_TASK_SEED` never ends a turn by time. So tests that compare the order with Wasm stay as they are. All of them also run with all processors, where only what does not depend on the order is compared.

### Known limits

- **Long calls.** While all threads are in calls into the system or of C functions, no other task runs. If one of these calls can only end after another task has done something, the program waits for ever. With one processor two tasks at both ends
  of a named pipe are enough. This is no deadlock for the runtime, since the threads are busy. Go gives the processor to another thread when a call takes long. For this the watcher would have to start one more thread, and `worker_count`
  would have to leave out those that are outside.
- **`Cell.update` with a long function** can lose again and again against short ones. One of them always gets on, but that need not be this one.
- **Trees of tasks run level by level,** since a new task goes to the end of the queue. If each task starts two and awaits them, all tasks of a level have a stack at the same time: 4096 with 12 levels, where depth first would need
  some for each thread. A queue for each thread that takes the newest first would change this, and also the order that programs see.
- **A look at the outside while others are ready** happens with the lock, and `poll` gets all questions each time. With thousands of connections the others wait for that. `kqueue` and `epoll` would not need it.

**For `select` and timeouts on channels:** a task is in one queue at most, and is linked there itself (`task.next`, `tw_wait`). Whoever waits for several things needs a record for each, as in Go, with what it waits for and who was first.
Then the others have to be taken out of the middle of their queues. The same records would say what a task waits for, which the search for tasks that nobody can wake needs too.

### Checks

**Built.** A check looks at one word of the state of the thread, `asked`, and calls `tw_stop_here` if it is not 0. The end of a turn and a stop for the collector each have a bit in it.

| Where | Check |
| --- | --- |
| A loop that only counts up to an end, with a short body | It runs in pieces of 4096 rounds, with the check between two pieces |
| The same with less than 8192 rounds for sure | None |
| A loop whose rounds all pass a check of a loop inside | None of its own |
| Any other loop | In each round |
| A circle of calls | In at least one of its functions, before the first call that goes on in the circle. With tail calls at the start of the function |
| The runtime | None. Its loops end after as many rounds as a value is long, and some change what tasks share |

- **A function value** can lead to every function of its type that is used as a value. This is coarse, but needs no analysis of values, and finds every circle.
- **Which functions of a circle:** those that call themselves, those that a function value leads to, and then the one that most ways go through, until no circle is left.
- **A loop in pieces** compares with the end of the piece. Clang then makes the same of the inner loop as before, if it is told that the counter stays between where the loop began and its end.
- **A turn** takes 10 to 20 ms if others wait: a second thread looks every 10 ms whether the same task still has the turn. It runs no code of the program, and sleeps while the program waits for the system.
- Programs without tasks have none of this, not even in their C.

**A seed for tests:** `-DTW_TASK_SEED` lets such a build read `TW_TASK_SEED=N`. It runs one thread, ends turns after a random number of checks, and gives the next one to any of those that are ready. It finds code that relies on running undisturbed, and does the same again with the same seed.
Without the variable, such a build takes turns in the order of Wasm, and none ends by time. All tests that compare the order are built that way.

## Tasks and channels as objects

**Built.** Before, `Task` and `Channel` were objects that held a number, and the runtime had tables by that number, which held everything until the program ended.

| | Tables that the collector clears | **State in the object** |
| --- | --- | --- |
| How | After marking, delete entries whose object is not marked | The object holds the result, or the queue and the values. Ordinary references |
| A value in a channel that leads to a channel or a task | An entry may be a root only if its object is marked. So: mark, look through the tables, mark more, again, until nothing is new | Nothing special, cycles too |
| Between making the entry and its object | A collection could delete it | There is no between |
| Several cores | A table and its lock at each send and `await`. Marking with several threads gets hard | The lock can move into the object later. A result that is there is read without any |
| Numbers | Run out or are used again | None |

**Recommendation: state in the object.** Programs cannot see the number: there is no field, no interpolation, no use as a key, and `==` compares the objects (tried).

How it is:

- `Task` and `Channel` have one field of type `anyref`, and the functions in `task_abi.tw` take and give `anyref`, for both backends.
- **Native:** types that only `twinkle.h` knows. A task: result, failure, its record in C memory until it ends. A channel: capacity, closed, a ring that is an array of the heap, first and count. Those that wait are records in C
  memory, and their queue is a plain address that the collector does not follow.
- **What stays a root:** each task that has not ended, with its stack, the value it sends, and the state object it will write to. A blocked task has the channel on its stack, so the channel lives.
- **Never allocate with the lock held.** The ring grows by: release, make a larger one, take the lock, look again. The code has this order already, without the lock.

**Failures that nobody asked for** are objects too, and in a list of their own, so they survive their `Task`. Of those whose
`Task` is gone nobody can ask any more, so only the one that was started first can ever be reported, and the others leave the list. That takes one look after marking whether each state is marked, without a second round,
because a failure holds only text. Their memory is free after the next collection.

**A task that fails may have little stack left**, too little for a collection. So it leaves only a copy of the message in C memory, and the loop makes the object.

**A task that nobody can wake** stays, with its stack, and counts for the deadlock message. Go's search for leaks becomes possible: mark without the stacks of blocked tasks, then add those whose channel or
task was reached, until nothing is new. For this the record of a waiting task would have to name what it waits for, which it does not yet. What to do with those that are left is not decided here.

**Wasm** needs no `WeakRef`. JavaScript can put its own object into an `anyref` field, and V8 has one collector for both sides. So the state is an ordinary object in `runtime.mjs`, and there are no maps any more.
Failures stay in a list there, as [the host ABI](../internals/host-abi.md) says. **Programs that an older compiler wrote** expect a number. When V8 turns the new object into one, the object throws an error that says to compile again. This costs
nothing, and an older compiler can still build a newer one, because it makes no tasks for that.

**Tests** must not count exactly, since a stack may hold an address longer than the program does. Instead: a program that makes far more results or channels than fit runs in a small `TW_HEAP_MB`.

## 6. What the language promises

These texts are in the specification and in API.md now. They came with the scheduler. Section 15:

> Twinkle provides concurrency through two compiler-recognized prelude types, `Task<T>` and `Channel<T>`. Tasks may run at the same time on several cores, or take turns on one. **A program must not rely on
> either.** Native programs use several cores, Wasm programs use one.
>
> What holds everywhere:
>
> - Values cannot change, so every task can use any value without a lock and never sees one half-made.
> - What a task did before it sent a value, stored it in a cell or ended is visible to the task that received the value, read it from the cell or awaited the result.
> - Values that one task sends into a channel are received in the order in which they were sent. Between tasks there is no order, except the one they make by waiting for each other.
> - One call of `println` prints its text and the line break in one piece. Lines of different tasks may come in any order.
> - An `await`, a send or a receive that does not have to wait may go on without giving others a turn.
>
> What does not hold:
>
> - Another task may run between any two operations, also where nothing waits. `if c.get() == 0 { c.set(1) }` can happen in two tasks at once. Use `c.update(..)`, or let one task own the data and
>   send it requests.
> - A loop that waits for another task by looking at a cell may never end: where tasks take turns, the others never get one. Wait with a channel or `await`. If it has to be a loop, call `Task.yield()` in it.
> - `Task.yield()` does not mean that all others have run when it returns, or that any of them has come to a certain place.
> - Which tasks run first, and how long, is not defined, and can differ each time.

Section 13.6:

> A cell can be shared between tasks. `get` and `set` read and write the whole value. `update(f)` replaces the value by `f(value)` in one step: if another task changed the cell meanwhile, `f` is called
> again with the new value. **So `f` can run more than once**, and should only calculate: no output, no waiting, no change to another cell or a buffer, which would happen again each time. It is an error if `f` changes the same cell. `update` returns the value
> that it stored. A `get` followed by a `set` is two steps, and a change between them is lost. There is no step over two cells. What has to change together goes into one record in one cell.

`Buffer` in API.md: "Two tasks that use the same buffer at the same time have to agree on who writes where. Nothing protects its content. Making and freeing buffers is safe."

**Wasm** follows the text as well, since step 5.

## 7. Code of ours that relies on running undisturbed

| Where | What |
| --- | --- |
| `boot/commands/lsp.tw` | **The only real case, done.** Two loops and tasks that wait shared the state in cells, read it, worked on it for long, and set it, so edits could get lost. Now one task owns the state and all that the server writes. The reader, the timers and the worker that checks send it events over one channel. `tools/native/lsp_check.py` types quickly at a server whose turns end anywhere |
| `boot/commands/lint.tw`, `lib/source/registry.tw`, `compiler/cursor.tw`, `base_env.tw`, `backend/context.tw`, `runtime_ownership.tw`, `opt/{inline,module_vars,defer_elim,value_at_end}` | Counters and caches in cells, one for each run and with one task. Fine until the compiler itself runs its passes in parallel |
| `runtime/str.tw`, room behind a string | Relied on one thread. **Done**, with compare and swap in programs with tasks |
| Module-level cells in `boot`, cells in the standard library | None found |
| Tests | `task_suite`, `top_level_capture_suite`, `never_completes_suite` and some fixtures with tasks have `c.set(c.get() …)`. **Done**, they use `update`, since they also run on all processors |
| Tests that took a yield, or the order in which tasks were started, for a promise | `task_suite`, `stdlib_net_suite`, `value_discarding_suite`, `many_tasks.tw`. **Done**: they wait with a channel or `await`, or compare what does not depend on the order |

The linter reports `c.set(… c.get() …)` as `lost-update` (`lost_updates.tw`), with `update` as the fix. It offers the fix only if the value shows that it can be computed twice and does not change the cell. For a value that goes through a variable (`i := c.get()`, later `c.set(i + 1)`) it only reports the first change of the cell after the `get`, in the same block.

## 8. A program with one task

Nothing measurable, for these reasons: without `Task.spawn` in the whole program, the compiler emits no checks and ordinary loads and stores for cells and claims of room. The runtime starts no thread. What
stays is finding the state from the stack pointer, measured as 1.00. The compiler already knows whether a program has tasks, and uses it for module variables. A program with tasks that uses only one of them at a
time pays the checks, and about a nanosecond for each operation on a cell and half of one for each append that takes room.

## 9. C libraries

A blocking call is the same as a system call that waits: the thread says that it is outside. Then another thread may take over the queue, so the limit counts threads that run Twinkle code, not all. What it
needs besides, and only when C libraries come: a function that is marked as blocking, and what it gets must be copied or held by the stack. Functions that must run on the main thread (windows on macOS) need a way to
bind a task to it. Do not decide this now, but leave the loop on the main thread free to be such a one.

## 10. Tests

| What | How |
| --- | --- |
| Frozen values | **Built:** the walk of the experiment, in a build with `-DTW_TASK_CHECK`. Nothing that a task, a cell or a module variable gets has an owner. A variable of the environment was planned, but then every program would carry the walk. `shared_check.py` builds with it |
| Races | Thread sanitizer with the system's clang, not `zig cc`, which ignores it silently. It has to be told about switches (`__tsan_switch_to_fiber`). The stops of the collector need no annotations, as it understands the lock |
| Order | A build for one thread against Wasm, as today. `TW_TASK_SEED` for many seeds, same result expected |
| Random programs | Those of `tools/program_fuzz/tasks.py` with real values, and written so that the result does not depend on the order: sums, sorted lines |
| Collections | `TW_GC_EVERY` with several threads, so that all are stopped all the time |
| Forms of shared values | Many readers and writers of one vector, dict and string, checked against a plain copy |
| Deliberate mistakes | Leave out: the release of `root`, `retire` for module variables, compare and swap for room, closing the ranges of one thread, saving registers when going outside. Some test must fail for each |
| No checks forgotten | A loop of each kind and a recursion, each endless, while another task forces a collection |
| Linux | All of it on arm64 and x86-64. x86-64 hides missing barriers, arm64 on Linux and macOS shows them |

No test has a limit in seconds or expects an exact count of freed objects.

## Measurements

Apple M4 with 4 fast and 6 slow cores, December 30, 2026. **The machine was shared with other work**, with a load between 5 and 24. Values are the median of 9 runs with the least and the most.
Small differences mean nothing, and what more than four threads do is uncertain.

| Question | Result |
| --- | --- |
| Update in place, asking for the owner each time | A constant, as today: 0.44 ns [0.44–0.52]. A number from the state at the stack: 0.55 [0.54–0.57], from a thread-local variable 0.57 [0.54–0.85] |
| Freezing walk, a million records with a string each, 3 million objects | 3.7 ms [3.7–4.6] in the order in which they were made, 17 ms [17–19] scattered. Again: nothing |
| Copying the same | 8.4 ms [7.6–19], in order, without the collections that it causes |
| Objects of 40 bytes, own blocks | Million each second: 460 with 1 thread, 644 with 2, 816 with 4, 1067 with 8 [988–1104] |
| The same, one shared pointer with atomic addition | 456 with 1, 61 with 2, 23 with 8 |
| Stopping 7 threads | Signal 42 µs, 9 of 10 below 56. Check 1 µs, but 9 of 10 below 768. With more threads than free cores milliseconds for both, up to 100 |
| Counter in a cell, for each update | 4 ns with 1 thread, 8 with 2, 37 with 4 [31–41], 114 with 8 [69–166], 4.7 to 5.4 tries. Mutex: 4, 12, 14, 17 |
| `get` and `set`, one thread | Atomic 1.8 to 2.2 ns, ordinary 1.0 to 1.3 |
| Taking room for an element | Look 0.4 ns, compare and swap 0.9, number of the thread in the header 0.7 |
| Queue with a lock, nothing to do | 20 ns for each turn with 1 thread, 95 with 4, 143 with 8 |

A compare and swap for room was preferred to a number in the header. It saves the 8 bits, sets no limit for the number of threads, and a string that grows in a task that moves is not copied each time.

Checks in the native benchmarks, time against today, best of 5 runs taken in turn:

| | State at the stack | and a check in each round of each loop | and in each function |
| --- | --- | --- | --- |
| Geometric mean of all cases | 1.00 | 1.11 | 1.20 |
| `int_read_by_index`, the tightest loop | 1.0 | 4.9, **in pieces of 4096 rounds 1.0** | |
| `count_words` | 1.0 | 3.1, **in pieces 1.0** | 5.1 |
| `float_write_in_order` | 1.0 | 3.0 | |
| `fib`, `tak` | 1.0 | 1.0 | 1.3 |
| `scanner_states`, tail calls | 1.0 | 1.0 | 2.2 |
| `parser`, all steps | 1.0 | 1.0 | 1.0 |

Pieces were written by hand into the C code of those two loops only. The last column has a check in every function, also in those that need none, so it is an upper bound.

**As built**, instructions of the same benchmarks in a program that also starts a task, against the same without checks. Geometric mean 1.049. The largest:

| | Instructions | Why |
| --- | --- | --- |
| `float_write_in_order` | 3.70 | Clang no longer does several rounds at once |
| `same_parameters`, `different_parameters` | 1.56 | Tail calls that do almost nothing. In time 1.00 and 1.04 |
| `sum_numbers`, `bubble` | 1.40, 1.32 | Short inner loops |
| `tak`, `fib` | 1.27, 1.21 | Calls that do almost nothing |
| `function_in_record`, `json`, `append_pieces` | 1.19, 1.16, 1.16 | Many small calls or rounds |
| The compiler compiles itself | 1.02 | |

**Not measured:** real programs on several cores, Linux and x86-64.

## Decisions

Made by the author on December 30, 2026:

1. **Checks, not a signal.** Programs with tasks pay for them in short recursive functions and in loops that are not counted. A signal costs nothing there, but needs a
   different collector and has cases that cannot be tested.
2. **All cells of a program with tasks are atomic**, not only shared ones.
3. **`update` on Wasm compares after the call too, and tries again.** Then a function that waits loses no update of another task there either.
4. **Always all processors, without a flag.** So the scheduler comes into the main branch of the backend only when it is right, together with the change of the specification. (At first the decision was one thread by default, and it was changed the same day.)
5. **Turns of 10 ms**, if others wait, so that long calculations do not starve them.

Follow from these, and are done as recommended above:

- A function for `update` that changes the same cell is an error (December 31), in every program. It is the same mistake with and without tasks, and a program should not behave in another way
  because a task was added somewhere.
- Of the failures whose task is gone, only the one that was started first is kept.
- The language server is made right in step 5, before there is a second thread. It is our own program that would break.

## What was read

- **This repository:** the runtime in `boot/compiler/codegen/runtime` for vectors, dicts, strings, `runtime_ownership.tw`, `module_vars.tw`, `boot/collector`, `twinkle_tasks.c`, `twinkle_heap.c`, `twinkle.h`, `twinkle.c`, the scheduler part of `runtime.mjs` in part, the design documents.
- **Go:** in `proc.go` the comment at the start, part of stopping, `checkdead` and part of `retake`. The start of `preempt.go` and `chan.go`. In `mgc.go` only the fields for finding leaks. Not `signal_unix.go`.
- **OCaml:** the comment at the start of `domain.c`, the start of `polling.ml` and of `shared_heap.c`. Not the marking.
- **Koka:** `mark_shared` in `refcount.c`, and `ref.h`. **Lua** and **Cosmopolitan:** not read for this.

Ideas only, no code.

Papers that matter, **not read**, only their entries at Crossref were checked:

- Blumofe, Leiserson, [Scheduling multithreaded computations by work stealing](https://doi.org/10.1145/324133.324234), 1999
- Sivaramakrishnan and others, [Retrofitting parallelism onto OCaml](https://doi.org/10.1145/3408995), 2020
- Dolan and others, [Bounding data races in space and time](https://doi.org/10.1145/3192366.3192421), 2018
- Boehm, Adve, [Foundations of the C++ concurrency memory model](https://doi.org/10.1145/1375581.1375591), 2008
- [Stop and go: understanding yieldpoint behavior](https://doi.org/10.1145/2754169.2754187), 2015
- Blackburn, McKinley, [Immix](https://doi.org/10.1145/1375581.1375586), 2008
- [Fast conservative garbage collection](https://doi.org/10.1145/2660193.2660198), 2014
- Reinking and others, [Perceus: garbage free reference counting with reuse](https://doi.org/10.1145/3453483.3454032), 2021
- Westrick and others, [Entanglement detection with near-zero cost](https://doi.org/10.1145/3547646), 2022, for heaps of each task
