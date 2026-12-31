# Tests of the native backend: quick, and the same on every machine

**Status:** in progress. Two reviews looked at how the tests in `tools/native` work, one by a subagent (**S**) and one by Codex
(**C**), without knowing of each other. Every finding of both is in the tables below, and each needs an outcome: done, or
decided against with the reason. Nothing leaves this list without one.

## What has to be true at the end

1. No single test takes extremely long. If one does, the reason is found, not the limit raised.
2. Nothing sleeps, spins or asks again and again to wait for something. It waits for the event itself, or a driver says what
   happens next.
3. Reaching a time limit is always a failure. It never counts as a mistake that was noticed.
4. A mistake is looked for where it happens, not where its damage shows by chance.
5. The result does not depend on how busy the machine is.

No test is skipped, run less often, or answered from a cache to get there. The one exception is decided: T2.

For each change, the list of mistakes and how each is noticed is compared before and after. The runs without a mistake
have to pass, all mistakes have to be noticed, and none by a limit.

## Single programs that take extremely long

| | Finding | From | What to do | State |
| --- | --- | --- | --- | --- |
| T1 | The collector is compiled without optimization in programs that are, and then checks the whole heap at every allocation | S | Always compile `collector.c` with `-O2`, with all other options of the program. `twinkle_heap.c` keeps the options of the program, since it looks at stacks and registers | Done |
| T2 | After T1, the collector's own tests at `-O0` test something that is no longer built | S, C | **Decided by the author, both reviewers agree:** drop these runs. `-O2` and the sanitizers stay, and so do all whole programs at `-O0`. The deliberate mistakes stay at `-O0`, because clang takes less time | Done |
| T3 | The controls without a mistake are not built like the mistakes (`TW_TASK_SEED` is missing there) | C | Run each of the three programs without a mistake, with the same options and arguments | Done |
| T4 | A deep recursion had its whole stack searched again after every few objects | S, C | Stacks count when deciding how soon to collect again. That was a fault of the collector, not of the test, so the test keeps its real stack | Done |
| T5 | The tests of the compiler with every collection checked are one long process | S, C | The checks look at many words at once: done. One process for each suite (S) would be quicker still, but only hides that one program uses one core. With tasks on several cores the suites run side by side in one process | Part done, rest with the scheduler |
| T6 | Nobody knows which tests of the compiler are the expensive ones | C | Let the test runner say how much each test did, then look at the most expensive | Done. `TWK_TEST_REPORT=costs` lists the suites and the tests that took longest, by the clock and only when asked. Nothing that both Wasm and native programs could count says how much a test did, and a second way to measure for one of them would be a second list. The tests that did work again for nothing were made cheaper. The list is [below](#the-most-expensive-tests-of-the-compiler) |
| T7 | `little_memory` and `room` build large vectors and dicts again and again to check the collector (`boot/tests/collector/model.tw`) | C | Go through the numbers without building vectors, and keep the state of blocks in a compact form. The same addresses are looked at | Done. Most of the time went into dicts and lists of addresses that were made anew for every question. The model now has them in vectors with one place for each block or object, and reads the bits of a line as one word. Every load, store and clear inside of the heap is the same as before, compared one by one for all tests. `little_memory` needs about half of the instructions, and an eighth of the memory with sanitizers. About half of what `room` still does is a copy that the compiler makes, see [below](#what-is-left-in-room) |
| T8 | The programs of `library` have all inputs as code, which clang has to optimize. Building them is most of the work of that part | S, C | Inputs as data that the program reads. Find out first how much that saves | Done. Of the 18 to 21 s of processor time that clang needed for one of the programs, 14 were for functions full of values, and most of the rest for parts of the library. Now each function reads its inputs from a file of its own. The programs are the same for every seed, so the store has them the next time. The whole part went from 350 s to 98 s the first time and 29 s after that. As text inside the program the inputs were no help: they stayed alive as constants, and every checked collection looked at them. All cases have the same inputs, expected answers and results as before, also with a mistake built into the runtime |
| T9 | The same question for the random programs | S, C | Measure them one by one before changing anything | Measured, and nothing to change. In two seeds of every kind, no program needed more than about 2.5 s of clang, and running them costs next to nothing. Clang works on the C of functions there, not on inputs. Compiling many small programs is what this part is |
| T10 | `traces` compiles the same program for Wasm again for each case and each build | S, C | Compile it once, and ask once for each case | Done. `traces/cases.tw` runs what was compiled once for each case. The part went from 167 s to 76 s, with the same answers |
| T11 | Each mistake in `text` builds a whole program to test one function | S, C | A driver in C like `system/switching.c`, against a simple loop. `strings.tw` stays as a whole program, and so do the two mistakes that clang has to reject | Done. `system/text.c` asks for all short lengths and positions and compares with loops. Each mistake builds only that and has to give its message. The part needs about a fifth of the processor time |
| T12 | `files` builds a large program many times, one after the other | S | A smaller program proves the same. Real clang stays | Done. The program is made by the test: a few modules, and so many functions that they need more than one file. Real clang stays. The part went from 220 s to about 150 s |
| T13 | `allocations` runs each program twice to read two things | C | Read both from one run | Done, from 50 s to 28 s. The counts are the same |
| T14 | Making the C of the collector's mistakes takes longer than running them | C | Find out why | Done. Each mistake is somewhere else, so the collector and its tests are compiled as a whole for each, by a compiler that starts on V8. No single step stands out: half is linking and writing C, a third optimizing, the rest analyzing. Two things were made again for nothing: the collector of the program itself, which is the same for all, and the positions for traces |
| T15 | The 15 mistakes that the compiler rejects are tried in the boot suite and again here | S | Only in the boot suite, after a look that it has all of them | Done. The boot suite has all of them, tried with the same function, and they are no longer written here |
| T16 | `turns` runs every kind of loop with the real clock, though counting proves the same for each | S, C | One kind with the real clock, and the thread that watches it. All kinds by counting | Done, from 54 s to 25 s. One kind of loop has the real clock. A thread that does not watch, and one that ends no turn, are among the mistakes for it |

## Mistakes that nobody notices in time

| | Finding | From | What to do | State |
| --- | --- | --- | --- | --- |
| M1 | `connection` leaves out a run that reached the limit if another one noticed the mistake | S, C | The first run that notices ends the others. Reaching a limit fails | Done |
| M2 | Filling and checking are two switches, and a run with filling only depends on luck | S | One switch for both, everywhere. The check comes first | Done |
| M3 | `fill_dead` goes on forever at an object of size 0 | S | It stops with a reason if a size is not sound | Done |
| M4 | A new array that was not cleared is found after many collections | C | Look at the array directly: start with dirty memory, call the real macro, look at every slot | Done, `system/memory.c`: memory is made dirty, then the real macro and the host function make arrays of each kind, and every slot is looked at, with what is next to it. The ring of a channel is in `system/scheduler.c`. A new part, `direct`, has all drivers for M4 to M7 and M13 |
| M5 | A root that is left out is found by its damage, and the check uses the same list of roots as the collector | C | Compare the roots that are visited with a list that was made in another way | Done, `system/scheduler.c`: tasks in every state, of which the test knows what they have. `tw_each_task_root` has to name exactly that, and each stack from the saved registers to its end |
| M6 | Mistakes in the order of tasks need many whole programs | C | Look at the queue right after waking, awaiting and sending. Also when the queue grows and goes around its end | Done, `system/scheduler.c`: the names in each queue after each step. The ring of a channel is compared with a list after every send and receive, while it grows with its first value at different places and goes around its end |
| M7 | "A reference is hidden" is noticed by one path in one program only | S | A test of its own | Done, `system/memory.c`: `tw_new_result` and `tw_new_string` get something that nobody else has, with a collection at every allocation. It showed why the mistake was so hard to notice: a copy on the unused part of the stack, or the place behind the last object, keeps it alive |
| M8 | `text` took the limit for a different answer | C | It asks for the answers of some searches first, and a limit is a failure | Done |
| M9 | Each script has to remember that a limit is no success. `net` can take a run on Node that timed out for a good one, and lost runs on Wasm | S, C | In one place: `check.outcome` ends the test with an error. Before and after, a program that never ends has to make each part fail | Part done: `check.outcome` and `check.not_killed`. Scripts with their own limits: W19 |
| M10 | Some parts take any other exit code or output for a noticed mistake: `collector`, `calls`, `output`, `turns`, `tasks`, `forms` | C | Say for each mistake which failure it must give | Done for `collector` and `tasks`: each mistake has its message, and the drivers stop at the first thing that is wrong. A switch now says which registers it does not keep. Before, one of these mistakes only crashed. Done for `calls`, `output`, `turns` and `forms` too: each mistake has the error, the exit code or the message of the race that it is for. One mistake in `calls` freed a copy too early, and what came of that was luck. Now it writes over the copy |
| M11 | Searches in the collector's tests could go on forever: `lines.tw` without its end, `make_room` with nothing left to forget, `room.tw` | C | Each has an end that follows from the size of the heap, and an error behind it | Done. `make_room` ends when nothing is left to forget, and `room.tw` when more was taken without a collection than the heap allows. Each says so, and was tried with a mistake. `lines.tw` cannot go on forever: its search ends at the end of a table, at the latest with a fault, and the model notices the mistake before |
| M12 | The check of the lists of tasks that wait goes through them without an end of its own | C | Count, and stop with an error | Done. No walk is longer than the number of those that wait, which is counted apart from the lists. Two lists that lead into themselves are among the mistakes |
| M13 | Switches between stacks, and errors while an error is shown, could go around forever | C | Count switches in `switching.c`, and look that a broken renderer is tried once | Done. `switching.c` knows how many switches there have to be and stops at one more. `system/broken_renderer.c` fails in four ways while an error is shown: it has to be started once, and the first error has to be there |
| M14 | Found with T3: a correct collector failed with the few random programs that the mistakes with several threads use, because these say nothing about how often memory is used again. Two of the mistakes were only noticed by that | T3 | The model looks at what the threads took itself: it never gets less before a collection, and is 0 after one. The comparison needs enough programs | Done |

## Tests that say nothing when something is missing

| | Finding | From | What to do | State |
| --- | --- | --- | --- | --- |
| H1 | `check.py` can count a program that does not compile as one that cannot run natively | C | A list of those that cannot, as `suite_check.py` has | Done, without a list: there is no program that cannot run natively, so one that does not compile is a failure. `limit_check.py` tries that |
| H2 | `tools/native/twk` runs a program on Wasm if the C backend cannot build it | C | Say which backend ran, and compare with the list | Done, without a list, for the same reason. `tools/native/twk` never uses Wasm in place of the C backend. The part of random programs has none that needs it |
| H3 | `library` takes the expected answer where a host function is missing | C | The same list | Done, for the same reason: a build that fails is an error |

## The most expensive tests of the compiler

By `TWK_TEST_REPORT=costs`, for the whole suite on Wasm. About twenty tests take half of the time. Nearly all of it is compiling.

| Test | Why |
| --- | --- |
| `collector`: mistakes in the collector are noticed | Compiles the collector with its tests once for each mistake (T14), and runs each on Wasm. The most expensive one |
| `value_alias`: a collected vector of any type | The program compiles quickly and then calculates. It made texts of all elements to compare them, for the same numbers again and again. Now it compares the elements themselves and makes a text only for the message. The same mistakes in the ownership pass and in the loops that fill arrays are noticed, with the same messages. One that no test noticed came up on the way: a loop is looked at again until nothing new is in use, because a value can go from name to name over some rounds. The program `alias_over_rounds.tw` is for that |
| `unused values`, `cyclic_aliases` | Very many small programs, because every place or order of declarations is a case. Each also analyzed the prelude again. They take what is known of it from `helpers/programs.tw` now, as other suites do: a fifth and a half of the time |
| Other suites with many small programs or files for the language server: `cyclic_results`, `lsp move type`, `lsp quick fixes`, `case coverage` and more | The same cause and the same change. Suites about what a store keeps still start with an empty one |
| `stale results`: outdated checks | Stops a check of the language server at every place where it can stop, and then does two whole ones, which has to give the same errors. The prelude is part of that, so this one still starts with nothing |
| `open_results`, `value_alias`: grows without a builder | Many small programs, each compiled as a whole, and most of them run |
| `collector`: the limit of memory, raw memory, a program that holds too much | Compiled the same program again for each list of arguments. It is compiled once now, and each case still runs on its own |
| `collector`: what is forbidden | The collector as a whole for each mistake, as above |

## What is left in `room`

The model of the heap is a record in a `Result`. The compiler takes what is stored in an enum for shared, so each `try w.make()` loses the ownership of the dicts in it, and the
next change of one copies a path. The test is written as anybody would write it. That the compiler keeps the ownership through `.Ok(x)` and `try` would
help every program of this kind, and is a question for the optimizer.

## Waiting, sleeping and spinning

One driver replaces most of these: it contains the real `twinkle_wait.c`, with a clock and answers of `poll` that a list in the test
gives. It is of the same kind as `net_checks.h`, `stacks.c` and `switching.c`, which exist. It looks at which descriptors and what time
the runtime asks for before it answers, and a question that the list does not expect ends the test at once.

**Built:** `system/waits.c`, run by `wait_check.py`, the part `waits`. The scheduler, the connections and the start of programs are the
real ones too, so tasks in C wait as those of a program do. One list for each case has all that happens: questions with their answers, and what the tasks say.

| | Where | From | What to do | State |
| --- | --- | --- | --- | --- |
| W1 | `tw_yield` looks at a clock of 4 ms, also with `TW_TASK_SEED` | S, C | With a seed it counts yields | Done. With `TW_TASK_SEED` every 64th yield gives the outside a turn. The 4 ms of the product are tried in the driver, where time only passes when the list says so |
| W2 | `system/net_cases.tw`: times of 1 ms against each other, 10 and 60 ms of spinning, trying again if the machine was slow | S, C | The driver | Done. `busy` and `closed after the time` are cases of the driver. What stays needs real sockets: names, too many files, no output, many connections |
| W3 | `system/reads.tw`: two tasks spin 5 ms each | S, C | The driver. One conversation through a real pipe stays | Done. The other conversations stay, since nothing in them depends on how long something takes |
| W4 | `programs/time_and_input.tw`: sleeps of up to 500 ms for an order, yielding until time is over | S, C | The driver. Here only that a wait comes to its end | Done. The lists about time also hold for Wasm, see W25 |
| W5 | `programs/processes.tw`: shell loops that sleep, 0.1 s in the hope that all have ended, spinning on a file | S, C | Pipes and `wait`. Several ended programs in one answer: the driver | Done. Programs wait for each other at pipes with names |
| W6 | `system/net_checks.h`: asks every millisecond whether a file is there | S, C | A named pipe | Done. One thread opens the pipe, and the others wait for that thread |
| W7 | `stdlib_net_suite.tw`: five sleeps so that others wait by then, short times, writing until it fails | S, C | Each task says on a channel that it starts. Times and failed writes: the driver. What only a real socket can show stays | Done. A writer that waits gets the error when the other side has gone, so nobody has to try again. That found a wrong answer on Deno: `ECANCELED` in place of "closed" |
| W8 | `stdlib_net_suite.tw`, `programs/net.tw`: reading a fixed length never ends if the other side stops early | C | An empty read before the end is an error | Done, for the reads of a fixed length in both files |
| W9 | `task_suite.tw`: spins for 60 ms and wants a sleeper to wake, and similar for 5 ms | S, C | Yield until it woke, with a fixed number of yields as the end. The order of time: the driver | Done. The order of time is in the driver. `task_suite.tw` yields until the sleeper woke, at most far more often than fits into its time. A runtime whose timers never get a turn is noticed that way on Deno |
| W10 | `native_build_suite.tw`: a sleep so that one job ends later. `files`: two builds that only start together | S, C | Named pipes: both say that they are there, then go on | Done. The commands of the test meet at named pipes. A build that ends too early ends the test at once |
| W11 | Yielding until a flag is set: `overflows.tw`, `many_tasks.tw`, `tasks.tw`, `channels.tw`, `tasks_as_values.tw`, `failures_of_lost_tasks.tw`, and programs inside `operand_order`, `nested_update`, `top_level_function_reads`, `top_level_capture` and `module_loops_tasks` | S, C | A channel. Yields stay where yielding is the subject | Done where a flag was asked: each task says on a channel that it is there, and waits at another one. That the updates come while a task waits was tried by reading only after the wait, which each of the tests notices. The other yields stay, in `many_tasks.tw`, `tasks.tw`, `channels.tw`, `tasks_as_values.tw` and `failures_of_lost_tasks.tw`: there are a fixed number of them, and with tasks that run in order one yield gives each of the others its turn. That order is what these programs show, and `task_check.py` counts the stacks of those that wait at once. In `reads.tw` and `net_cases.tw` the yields that are left are the subject too: a task that never waits, while others read |
| W12 | `program_fuzz/order.py`: both sides yield on flags, and a failed task leaves the other waiting forever | C | Channels, also for the failure | Done. The end of the job closes the channel, also after an error. So these programs can divide by zero now, which they could not before |
| W13 | Random choices that try again: `small_helpers.py`, `patterns.py`, `keys.py` | C | Choose among what is possible, or end with the seed after a fixed number | Done. `small_helpers.py` takes out what was not possible, `patterns.py` only draws what fits, and in `keys.py` a type grows a fixed number of times at most |
| W14 | `turns/works.tw` and `outside.tw` go on forever if turns are broken | S, C | First the runs that have an end, and stop there if they fail | Done. The mode of `works.tw` that never ended is gone, and every run has an end of its own, however turns are given |
| W15 | `library_check/outside.py`: a sleep must take less than 5 s | S, C | Only that it is not too short | Done. Only too short is wrong |
| W16 | `examples/web`: limits of 0.5 to 600 s for the end of a connection | C | Say the end explicitly. Requests that stop in the middle: answers from a list | Done. The server takes a record with `read` and `write`, and tests give it a list of answers: stops in the middle, silence, a broken connection, a client that never stops talking. Through the socket the client closes when it has its answer, so the server no longer waits for half a second of silence |
| W17 | `limit_check.py`: burns a second twice to reach a limit | S, C | A script sends itself the signal. That the system counts is not our test | Done. One script says which limit it got, and one sends itself the signal |
| W18 | `task_check.py`: a limit of 60 s on the clock, and a second try with another stack on Rosetta | S, C | The usual limit. Choose the stack by the system, as `system_check.py` does | Done but for the choice by the system. The mistake with the readers is in the driver, and the limit of the conversations is an error like any other. `system_check.py` tries both starts too, and nobody can choose before: which one Rosetta cannot take follows from the build. The outcome is the same each time, so this is no luck. The second start is now only for the one signal with which Rosetta ends the program |
| W19 | `forms_check.py`, `twk_check.py`, `library_check/run.py`, `program_fuzz/run.py`: limits on the clock for programs that calculate | S, C | `limited` from `check.py`, with one value in one place | Done. All use `limited` with `LIMIT` from `check.py` and `not_killed`. `program_fuzz/run.py` keeps its option for the value, but counts in the same way, also when it formats. The limit by the clock behind it is only for a program that waits, and is an error |
| W20 | `twk_check.py`: reads until an answer comes, without any end | S, C | Ask something that is always answered, as `lsp_check.py` does. The answer has to belong to the right version of the file | Done. The client asks for reports about checks. After each change it saves, so that the check starts at once, and asks two questions that are always answered: by then the check has to have begun. When it ends, the diagnostics for this version of the file have to be there. Four small servers with mistakes show the messages: no check, nothing about the file, an old version, and an end in the middle |
| W21 | `boot/commands/lsp.tw`: asks for input every millisecond, and sleeps until messages are due | C | This is the product. The tests of `server_core` give the time themselves. Whether the server should wait for both at once is a question for the scheduler | Nothing to wait for differently, since the server has tasks by now: one waits for input, and one for each time at which messages are due. What looked like asking every millisecond is one look at the input between two messages, only if more of them wait and 5 ms have passed, so that a request can still be cancelled. Done: a function that was left from the time when it did ask is gone, and a test in `server_core` says that a check waits for its time |
| W22 | `output_check.py`: writes until a small disk is full | C | It has to be the error for a full disk, and writing ends at the size of the disk | Done. The size of the disk is known, and writing more than that without an error is a failure. It has to be the error for a full disk |
| W23 | `library_check.py`: looks for a failing function by building halves again | C | The program says which function it is in | Done with T8. The program says on stderr which case it starts, and goes on after the function that ended it. The check has a wrong answer and a function that ends the program built in |
| W24 | The retries in `twinkle_host.h` and `twinkle_net.c` after interrupted calls and lost addresses | C | The driver gives these answers one after another, and looks that a repeated wait keeps its end | Done. A read of the input that another process was faster with had its whole time again. Now it keeps its end and its place. `read` of a whole file and `pread` in `twinkle_host.h` only go on after a signal: they have no time to keep, and are not in the driver |
| W25 | The runtime for Wasm has the same rules with timers of JavaScript | C | The same lists of events for both, where the interface allows it | Done for time: `system/times.tw` runs on Node with timers that are made up (`waits.mjs`) and has to give the lists of `waits.c`. Not for input, connections and programs: there the runtime does not ask for events, but calls streams of Node that keep their own lists, so a list would be about Node. The tests with real sockets stay for that |

## Decided against

| Finding | From | Why |
| --- | --- | --- |
| One build with many mistakes, chosen when it runs | C for some, S against | Building is a small part of the time. The product would contain its mistakes, and a branch changes registers and stacks, which many of these mistakes depend on. C also wants it last and only where it pays |
| Mocks of the collector, the scheduler, the generated code, the stack switch or the optimizer | S and C against | These are what is tested. A list of roots written by hand would always be right |
| A clock that jumps ahead in whole programs | S against | With real sockets nobody knows whether data is still on its way |
| Sleeps of a few milliseconds in `deadlocks.tw`, `programs/tasks` and `output.tw` | C | Nothing depends on how long they take. They are there because somebody has to be asleep |
| The waits in `run_all.py`, `collector_check.py`, `self_build.py` and `second_forms.c` | C lists them as fine | They wait for the end of a program or thread, which is the event itself |
| A limit in the search of a dict for a free slot | S against | It is on a hot path, and M2 and M4 notice the mistake before |
| The thread that looks at the clock every 10 ms (`twinkle_turns.c`) | S and C list it as fine | This is the product. With a seed it is not there |

## Order

1. T1 to T3, M1 to M3 and M9: the extreme runs, and limits that hide something. At the same time the driver with a clock and answers of
   `poll`, because most of the waits (W) need it.
2. In parallel, since they change different files: the waits (W), the checks right where a mistake happens (M4 to M7,
   M10 to M13, H), and the large single parts (T7 to T16).
3. T5 and W21 with the scheduler.

Then everything runs once on macOS and Linux, and the times of the longest programs are written down here.
