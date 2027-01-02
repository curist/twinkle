# `twk run` and `twk test` without a C compiler

The native `twk run` and `twk test` use [our own machine code](../plans/machine-code.md) on macOS arm64 and Linux (x86-64 and arm64).

## Standalone executables

When building the native compiler through C, the linker also builds a small launcher from the runtime,
collector, trace renderer and image loader. The compiler carries this launcher as data.
For a pure Twinkle program, `twk build` writes the launcher and the same machine-code image that
`twk run` would use. A record in the launcher gives the offset and length of the image. Linux accepts
the trailing data in the ELF file. On macOS the writer extends `__LINKEDIT` and replaces the ad hoc
signature. The writer renames the completed temporary file into place.

At startup the launcher opens its own executable and checks the image bounds and runtime fingerprint.
Only programs that start other images recognize the private argument for handing off an open file.
A compiler built this way reuses its launcher prefix when building another executable, so repeated
builds of the compiler do not accumulate old program images.

## Linux x86-64

The x86-64 encoder takes the same SSA functions as the arm64 backend. Each value has a slot relative to the frame pointer. The runtime can find live references there when a call or a scheduler check stops a task. This first implementation trades stack space for a simple calling convention.

Arguments follow the System V integer and floating-point register sequences. Generated callees remove stack arguments on return so a tail call can replace the argument area with a larger or smaller one. Calls into C use normal caller cleanup. Calls and references to data use signed 32-bit displacements relative to the next instruction.

## Linux arm64

Linux uses the same arm64 encoder and register allocator as macOS. The assembly wrapper at a collector check calls the ELF symbol `tw_stop_here`. After writing the instructions, the loader synchronizes the data and instruction caches before running the program.

## Linux image loading

The loader copies the validated image into a writable mapping, fills the runtime addresses and changes the code pages to read-only and executable with `mprotect`. Mutable globals and runtime addresses start on their own writable pages. The process handover uses the sealed Linux memory file described below.

## Original design and trials

What is said here about systems was tried, on macOS 27 with arm64 and in a Linux container with arm64, unless it says "not tried". The programs for that are [listed below](#trials).

## What it is for

**The goal behind it: one file `twk` that runs, tests and builds programs, with nothing else to install.** A C compiler is then an extra, for the fastest and smallest programs and for projects with C files of their own.

`twk run app.tw` compiles in memory and runs. It needs no C compiler and leaves no file behind. For whoever uses it, nothing else changes: arguments, input, output, signals, exit code and errors are those of `twk run` through the C compiler.

**Settled by the author:**

- It runs from memory and compiles each time. The image never goes through a file on a disk.
- Linux on arm64 comes before C libraries.
- `twk build --native` keeps clang or zig with `-O2`, for the fastest program.
- A program file of our own machine code comes [right after](#a-program-file-without-a-c-compiler) `twk run` and `twk test` on macOS.
- Until our code can do all that is needed, some programs go through the C compiler as today, see [What still goes through C](#what-still-goes-through-c).
- The `twk` from npm stays on V8.

**What it costs:** a program starts sooner and runs slower than today, 1.7 times the time of `-O2` on average [so far](../plans/machine-code.md#first-numbers). Who runs something for long uses `twk build --native`.

## The way of a program

1. `twk` compiles the source to a `LinkedModule` and makes the machine code, on all processors.
2. It writes one block of bytes, the **image**, into memory that the next program can open and that has no name any more.
3. It becomes itself: `exec` of its own program file, with that memory as an open file number. The memory of the compiler is gone, and the process is still the one that was started.
4. The new `twk` sees at the start of `main`, before there is a heap, a thread or anything in Twinkle, that it has an image. It puts the code in place, closes the file, and calls `tw_main` with the tables of the program, as each native program does.

### Why `exec`, and not two halves

The other proposal was to split at the start: one half compiles, the other waits and becomes the program.

| | `exec` of itself | Two halves (`fork` at the start) |
| --- | --- | --- |
| The process that was started becomes the program | Yes | Yes |
| **`twk test`** | The same way, only that `twk` starts itself as another process | Another mechanism: `twk` goes on after compiling, may need several test programs, and has threads by then, so it cannot split |
| When to decide | After compiling, in Twinkle, when it is known whether the program goes through C | Before anything runs, in C, which would have to understand the arguments |
| `kill` while it compiles | One process, nothing to do | The other half goes on. It has to notice that nobody waits any more |
| How the code gets there | Through an open file | Through memory that both share. Nothing to open, nothing that could be left |
| `twk` is replaced or deleted while it compiles | Has to be noticed, see below | Does not matter |
| Costs | More, see the table | Less |
| Code that exists | `become_program`, which `twk run` uses today | None |

**`exec`, because one mechanism does for `run` and `test`,** and no part of `twk` has to know before the start what will happen. The two halves have real advantages in three rows, but the price is small.

From the end of the work until the program can begin, in milliseconds. The least of 25 runs and the median, on a busy machine, with a program as large as `twk`. "In use" is what the compiler still holds when it is done:

| Image | In use | `exec`: `main` begins | the code has run | processor time | `fork`: the code has run | processor time |
| --- | --- | --- | --- | --- | --- | --- |
| 1 MB | nothing | 2.7, 4.8 | 3.3, 5.7 | 2.3, 3.9 | 0.5, 0.6 | 0.5, 0.6 |
| 13 MB, as for the compiler | nothing | 4.0, 6.9 | 10.6, 14.1 | 7.7, 10.5 | 5.6, 6.7 | 5.5, 6.6 |
| 1 MB | 1 GB | 11.9, 16.0 | 12.8, 17.0 | 3.9, 10.7 | 0.4, 0.6 | 0.4, 0.6 |
| 13 MB | 1 GB | 14.6, 17.4 | 21.1, 25.5 | 10.9, 18.9 | 6.5, 7.8 | 5.8, 7.5 |

- **A second start costs about 3 ms, and 10 ms more for each GB in use,** which the system takes back before it goes on. A small program needs about 50 MB to compile, so this is no matter there. The compiler itself needs about 3 GB, where it is 30 ms of more than 2 s.
- **The whole start of `twk`,** with all values of its modules, takes 4 ms (median 8). The second start does not even make those.
- **The first start of a new program file takes about 90 ms,** since macOS looks at it. The second start here is never that one: `twk` is running already. Today each changed program is such a new file.
- In the Linux container giving back 1 GB took 55 to 135 ms, in a virtual machine and with musl. To be measured again on a real machine.

**From Enter to the first output,** in milliseconds, for a program of one line. The least of 15 runs and the median, on a machine with other work:

| | Least | Median |
| --- | --- | --- |
| From memory | 22 | 24 |
| of it compiling, until the image is ready | 18 | 20 |
| of it starting | 4 | 4 |
| Through the C compiler, changed | 719 | 755 |
| Through the C compiler, the same again | 181 | 192 |
| `twk` on V8 | 161 | 170 |
| A program file that clang has made before | 3 | 3 |

The two through C are for a program that also calls a function of C, since only such a one goes that way. The runtime was compiled before.

### How the image gets there

Tried with images of 1 MB to 4 GB on macOS and up to 100 MB on Linux. All three survive `exec` when their name is gone:

| | A file, removed at once | `shm_open`, removed at once | `memfd_create` |
| --- | --- | --- | --- |
| Where | macOS and Linux | macOS. On Linux a container has 64 MB for it by default, and a larger image ends with `SIGBUS` | Linux only, musl has it |
| Code that exists | `tw_new_file_without_name`, for all that a running program needs for a moment | None | None |
| Needs | A folder that can be written, `TMPDIR` or `/tmp` | Nothing | Nothing |
| A sandbox can forbid it | Yes | Yes | Not tried |
| Left if `kill -9` hits between making and removing the name | An empty file, that everybody sees and the system clears away | An empty object that nothing lists, until the machine starts again | Nothing, it never has a name |
| Left at any later moment | Nothing | Nothing | Nothing |
| Time, against the others | 1 to 3 ms more | | |

**Decided by the author: purely in memory,** `shm_open` on macOS and `memfd_create` on Linux. It needs no folder that can be written and no room on a disk, and is a little faster. Only making it differs between the two systems, in one function of the runtime. Writing, handing over and reading are the same.

- **macOS:** a short random name that must not exist yet, no rights for anybody (mode 0), and the name removed before the size is set or anything is written. Our own number for it still works, and no other process can open it in between (both tried). A name that cannot be removed is an error.
  If `kill -9` hits exactly between these two calls, an empty object stays until the machine starts again. The new program maps it with `MAP_SHARED`, since macOS refuses `MAP_PRIVATE` here, and only for reading. The system rounds its size up, so the length is in the image.
- **Linux:** there never is a name, but the system gives rights to everybody, so they are taken away as on macOS. Before the handover the memory is sealed (`F_SEAL_WRITE` and the others), so that nobody can change it any more. After that neither writing, mapping for writing nor shortening works (tried, also in a container that is read-only).
- **Another program of the same user that wants to do harm** can do so anyway, since it can replace `twk` itself. So there is no second hash against that.

Both are made with the mark "not for other programs" (`FD_CLOEXEC`), which also closes them at `exec`. So it has to go, but only after the image is written. The mark goes under the lock for new files (`twinkle_files.h`), so that no program that starts at the same time gets the image too.

### How the new `twk` knows

By its first argument: `exec` gets the path of the source, then one word with the number of the open file, `(image 5)`, then the arguments of the program. The new `main` takes the word out before anybody else looks. Compared:

| | The word as first argument | A variable in the environment |
| --- | --- | --- |
| `proc.args()`, and the environment of the program and of what it starts | As today | As today, if `main` removes the variable first |
| `ps` | `app.tw (image 5) a b`, today `app.tw a b` | As today. The variable shows in `ps -E` |
| An older `twk` is there by now | "unknown command" | It takes the first argument of the **program** as its command: `twk run app.tw -- build x` would build |

- The last row decides. That the word is seen in `ps` harms nobody.
- **A C library that asks the system for the arguments** (`_NSGetArgv`) sees the word too.
- **The name of the program is `twk`** in Activity Monitor and for `killall`, today it is the name of a file in the store. On Linux it is `exe`, since `twk` starts `/proc/self/exe`. One more call could set that back (not tried).
- **Who types such a word by hand** gets the error that there is no image.
- `proc` has no function for the path of the program, so no program in Twinkle can meet `twk` there. A C library that looks for files beside the program finds `twk`. Today it finds the store.

### Which `twk` may read it

An image fits the runtime that it was made for. Two things can go wrong:

- **`twk` was replaced while it compiled.** On macOS `exec` takes what is at the path then, and if nothing is there, it fails. Linux takes the old one through `/proc/self/exe`, also if it was deleted.
- **The code generator and the runtime in one `twk` do not fit.** The generator comes from `src/`. The runtime, the list of its functions and the ids of types in it were compiled into `twk` by **the compiler that built it**, which can be an older one.

So both sides have a hash of [what they agree on](#the-functions-that-machine-code-calls), and the image begins with that of the generator. If the runtime has another one, there is an error: this `twk` was built by another version, or replaced meanwhile, with what to do.
`core_lib.sources` is not right for this: it is the hash of `src/` alone, without the runtime in C, it changes with every line of the type checker, and it does not say who built `twk`.

`twk run src/main.tw -- run x.tw` starts a compiler from memory, which then wants to start itself: the file of the `twk` that runs it. That works if both agree on the same, and otherwise gives this error.

## The image

One block, with everything at a distance from its start:

- a head: the hash, and the place and size of each part
- the machine code, with its constants and the tables for stack traces behind it, as today
- how much room the variables need. They begin with 0, and the program itself gives them their values
- the table of types: size, references, and names
- where the globals with references are, and where the tables of calls are
- the functions and variables of the runtime that the code uses, as numbers. Their addresses go into a table among the variables, and the code calls through it. So the code itself never changes, see [A program file](#a-program-file-without-a-c-compiler)
- where to start, how tasks run, the size of the linear memory, and how many tests there are

Today this is a text, the "plan", which the test loader reads line by line. One module in Twinkle writes the block, and one file in C reads it. The loader still has something to do: the runtime wants addresses and not distances for globals, names and tables, and its own types come first in the table of types.
**What it checks,** before it asks for any memory: the hash, that the image is as long as it says, that each part is inside of it and none lies on another, and that no sum runs over. The length is in the head, since the system may round up that of the file. A wrong image gives one line and exit code 1, and nothing of it runs.
That the instructions themselves are right is not checked, and could not be.

**The order in which it is put in place,** with one thread only:

1. Check the image.
2. Ask for memory for the code, with the variables on pages of their own behind it.
3. Copy the code, and fill in the table of addresses.
4. Take away the right to write, and clear the instruction cache.
5. Finish the tables, close the file.
6. Call `tw_main`. Only now there are other threads, and they never see code that is half done.

## The runtime inside of `twk`

`twk` is a native program and has the runtime and the collector already.

### The tables of the program

The runtime knows types, globals and trace tables by names that the linker connects. **One struct `tw_program` gets all of them, and `tw_main` gets its address as an argument.** Who reads them:

| | Where | How often |
| --- | --- | --- |
| `tw_types`, `tw_type_count` | `twinkle_heap.c`, when it makes the collector, which keeps the address | Once |
| `tw_globals`, `tw_global_count` | `twinkle_heap.c` | Once for each collection |
| `tw_type_names` | Messages about broken objects | At the end |
| `tw_call_tables`, `tw_positions`, `tw_positions_size` | `twinkle_trace.c` | At the end |
| All types, for each access or each shared object | `-DTW_DEBUG` and `-DTW_TASK_CHECK` | Often, but only in builds for tests |
| Linear memory, the program, how a task is called, the number of tests | Part of the struct | At the start |

So one more pointer costs nothing that could be measured. Two things have to be right, because the program that shows errors is a second program inside of each one:

- **`main` must not set a global pointer itself.** The renderer has a `main` too, and starts when the program has failed. It would replace the tables that it is about to read. As an argument, its struct goes to `tw_run_renderer`, which only takes the program from it. The renamed names for types (`tw_renderer_type_names`) are then not needed.
- **The struct has the same fields with all options,** and null for what is not there. The renderer is compiled with `TW_NEVER_FREE` and without `TW_TRACES`. If fields depended on that, it would have another struct than the runtime.

`tw_positions` stays in a file of its own, so that moving a line compiles nothing else. The programs in C in `tools/checks/native/system` and the benchmarks of the collector call `tw_main` too, and change with it.

### The functions that machine code calls

Arrays, host functions, strings, tasks, traps. For tests, a script finds their names in the output of clang. **For `twk`, one module of the compiler has all that the generator and the runtime agree on,** and both sides take it from there:

- the functions, in an order, **each with the types of its arguments and results and the way it is called.** A name is not enough: `has_c_version` lets a program declare `Math.pow` with one number, and the code would call it with whatever is in the second register. `parse_float` returns in another way than most, and `stop_here` keeps all registers.
  A declaration that does not fit is an error before any code is made. The C side gets the same types, so that clang checks them
- what is an address and no function, such as the linear memory and its size
- The names come from the lists that exist: `codegen/c/host.tw`, `codegen/c/versions.tw`, the traps in `codegen/native/symbols.tw`, and those for arrays in `codegen/native/calls.tw`. Without `trace_part`, which only the renderer has
- the fields in the state of a task that the code reads, and where they are
- the first id for types of a program, and the types that the headers of the runtime use, `types_of_headers`
- the form of the image

The hash is made from this list. A function that is not there is an error of clang when `twk` is built, and so is a field in another place, where the test loader only looks when it starts.

### The files in C

- **All files `twinkle*.c` are linked into every program,** also the one for `twk test`. So a file for machine code there would bring all host functions into every program.
- **Instead the C backend writes one more file into a program that uses the new host function `start_image`,** as it writes files for C libraries. It has the list of functions and the few types, and includes `twinkle_machine_code.h` with the loader and the functions for arrays. In the same programs `main` first asks whether there is an image. Only `twk` uses that function, and the program for tests below.
- **The loader for tests** (`tools/checks/native/machine_code`) keeps calls of single functions, counters and profiles, and uses the same header.

### Options

`twk` has one compiled runtime. Nothing that a program needs is fixed when that is compiled:

| | Fixed when compiled? | In `twk` |
| --- | --- | --- |
| Programs with and without tasks | No. Whether `tw_program` has a function for tasks says it | The same for both |
| Linear memory | No, two numbers | From the image |
| Tests | No, another start | The number of tests in the image |
| `--strip-debug` (`TW_TRACES`) | **Yes** | The renderer has to be in `twk`. A `twk` that was built with `--strip-debug` shows errors of programs without places too. `twk run` has no such option, so releases are built with traces |
| Collector (`TW_COLLECTOR`) | Yes, but on in all normal builds | On |
| `-O2`, `-g` and other `--c-options` | Yes | Those of `twk`. `twk run` has no such option |
| `-DTW_CHECK_STOPS`, `TW_TASK_SEED`, `TW_DEBUG`, sanitizers and the like | Yes | Only for tests. Those of machine code go on with the loader for tests |

## How `twk` is built

There is one compiler with one path. The same source also makes the `twk` of npm, which runs on Node:

- **On Node** nothing changes. `proc.runs_wasm()` leads to `run_wasm`, as today. The new host function gets a line in `src/runtime/js/runtime.mjs` that gives an error, like `become_program`.
- **The native `twk`** is built with the C compiler as before, once by whoever makes the release: the seed builds the new compiler as Wasm, and that one builds the native program. The last step is done by a compiler of the same source, so both sides agree.
- **While working on the compiler,** `make build` does the same, so `target/twk` always fits. Who builds `src/main.tw` with an old `target/twk` instead gets a `twk` whose `twk run` can give the error above. No wrong function is ever called.

## What stays the same for programs

| | |
| --- | --- |
| Ctrl-C, Ctrl-Z, `kill`, terminal | One process with one number the whole time, in the same group. Whoever started it notices nothing |
| Signals that are ignored or held back | Stay so through `exec`, as with `nohup`. `twk` itself must not change any of these in its own process while it compiles. It does not today |
| Input | `twk` never reads it before it hands over |
| Output | What the compiler has to say is written before `exec`, which `become_program` does already |
| Open files | Those from outside stay. The image is closed before the program begins |
| Limits (`ulimit`) | Count for compiling as well, as today |
| `TW_HEAP_MB`, `TW_GC_CHECK` and the like | Count for `twk` as well as for the program, as today. So a very small `TW_HEAP_MB` already ends the compiler. To try such things with a program alone, there is `twk build --native` |
| `TWINKLE_STORE`, `TWINKLE_JOBS`, `CC` | No longer matter, but for programs that go through C |
| Several at once | Share nothing |
| `twk` without permission to be read, only to be executed | Works |
| Memory | The compiler has what every program may have, half of the machine, and gives it back before the program starts. It needs no limit of its own |

**What gets worse:**

- **A debugger** finds no names for the code in memory. With the hardened runtime of a release it cannot attach at all, unless there is one more entitlement, `com.apple.security.get-task-allow`. Apple does not accept that one for a release (not tried). For a debugger there is `twk build --native --c-options "-O0 -g"`.
- **Reports of a crash**, and `sample`, show addresses for the code of the program. Errors of Twinkle have their trace as always.

## macOS

- Memory for code needs `MAP_JIT`, and `pthread_jit_write_protect_np` while it is written. The variables are ordinary memory on pages behind it. A child after `fork` can run the code, which `twk test` needs. All of this was tried with and without the hardened runtime.
- **A child of `fork` has to close the code again.** Whether a thread may write such memory or run it is in a register of the processor. The child does not get what is in there now, but what macOS kept when it last took the processor from the thread. If that was while the image was being copied, and the fork came soon after, the child could write the code but not run it, and ended with a bus error (signal 10). That needs a busy machine, so it was rare. `tw_open_code` makes every child close the code before `fork` returns there, and `tools/checks/native/code_after_fork.py` forces that state. Apple's documents say nothing about it; PyPy [found the same](https://github.com/pypy/pypy/pull/5875). `twk run` alone never forks, and neither a new thread nor a new program (`posix_spawn`) takes over that state.
- **A release needs entitlements,** and a `twk` that was built on the machine needs none. Tried with copies that were signed on this machine, not with a notarized release:

| | Without | With |
| --- | --- | --- |
| `com.apple.security.cs.allow-jit` | `mmap` refuses memory for code | It works |
| `com.apple.security.cs.disable-library-validation` | Only libraries of the system open. Those of Homebrew and our own do not | All open |

- With the hardened runtime `DYLD_LIBRARY_PATH` has no effect, and a relative path of a library is refused.

## What still goes through C

| | Until |
| --- | --- |
| A program that calls a C library | there is a [design](#c-libraries) for it and it is built |
| Linux on arm64 | the loader and the tables are there |
| x86-64 | there is a second processor |

**A rule, not an attempt.** One function in Twinkle gets the linked program and says which way it takes. Nothing is tried first and repeated in another way after an error. If our generator refuses anything else, that is a mistake in it, and shown as one.

- **The program:** through C if it calls a C function, or if the project has C files or libraries for functions that it declares (`outside_of` in `src/commands/c_libraries.tw`). The second half matters for a C file that does something when it is loaded: it is part of the program today, also if nothing calls it.
- **The system:** `twk` cannot ask for it in Twinkle today. The C compiler says it. So the runtime gets a function that says whether it can run images, beside `start_image`: the file in C knows for which processor and system it is compiled.
- An `extern` for JavaScript and other host functions without a version in C are an error as today, with the same words for both ways.

## C libraries

**Too large for one step here. It needs a design of its own,** together with callbacks and structs, which are [planned for the generator](calling-c.md#order). What is known:

- **Finding a library.** `dlopen("libsqlite3.dylib")` finds those of the system, but not those in `/opt/homebrew/lib`: the linker looks there, and nothing at run time does. `LIBRARY_PATH`, which [the guide](../calling-c.md#building) names, means nothing to `dlopen`. So `twk` needs a rule for folders. `twinkle.toml` only has names, and no word for a framework of macOS.
- **Static libraries** (`.a`) cannot be opened, and some are only there in this form.
- **Linux:** `twk` is one file without a loader for libraries. `dlopen` in it always fails: "Dynamic loading not supported". Either `twk` for Linux needs the C library of the distribution, or such programs go on through the C compiler.
- **C files of the project** always need a C compiler. They could become a shared library in the store.
- **A call** is more than a jump. Today a function in generated C [does the rest](calling-c.md#how-it-works): sizes and signs of numbers, copies of strings, `out`, null, and messages with the names of C types. And `tw_call` is put into its caller by clang, which knows the size of the struct. Our code needs a form of it that is a function, and code for each signature that takes the arguments from the struct.
- **macOS packs arguments on the stack,** and passes those of functions like `printf` in another way than all others. What a function expects has to come from [the file with the answers of clang](calling-c.md#without-generated-c), which is decided and not built.
- **A mistake in the declarations** is noticed by clang today. Without that file it would crash the program.
- **Permissions** such as microphone or camera may need further entitlements in a release (not tried).

## A program file without a C compiler

**Tried in small: it works, without compiler, linker or `codesign`.** `twk build --native` stays on clang or zig, which make faster and smaller programs. In the end our own code is the default, see [the commands](#the-commands-in-the-end).

**How:** `twk` brings along the runtime as a finished program that only misses its code, the **base**. To build is to copy it and add the image.

| | macOS | Linux |
| --- | --- | --- |
| Where the image goes | The base has a segment for code and one for variables. They grow, and what is behind them moves | Behind the end of the program, which finds it through `/proc/self/exe` |
| What else | A signature, which every program on an Apple processor needs. We write it ourselves: one hash for each 4 KB | Nothing |
| Tried | Starts, also with 13 MB of code. `codesign --verify --strict` accepts it, `strip` leaves it working, and a changed byte ends it at once | Starts in a container that is read-only. It was put together on the Mac |

- **No right to run code from memory is needed,** since the code is an ordinary signed part of the file. It also starts with the hardened runtime and no entitlements.
- **Size:** the code of the program and the base. A small program with the runtime it needs and its traces is 240 KB today, and 120 KB without traces. A base for all programs has the whole runtime, so it is larger, and has to be measured.
- **Start:** under 2 ms, also with 13 MB. The very first start of a new file took 220 to 300 ms, since macOS looks at it.
- **Programs for other systems** need only their base. `twk` on a Mac can put together one for Linux as soon as the generator can write code for it.

**What it asks of the image:** the code cannot be changed when it is loaded. So the addresses of runtime functions have to be in a table among the variables and not between the instructions. We do that from the start, and then `twk run` and a program file use the same image.

**Not tried:** a real image with the real runtime, a file that was downloaded, notarization, and x86-64.

## `twk test`

The same image, with the tests in it, and the same [rule](#what-still-goes-through-c) for what goes through C. All test blocks of a project are one program. `twk` compiles it once and starts itself as another process, with the image and the connection for the results. That
process makes the values of the modules, and splits for each test [before the first thing that reaches outside](test-blocks.md#native-tests). Choosing files and tests, the report, and several tests at a time are the same as through C.

**The machine code is the same as that of a program.** The C backend writes a question before each call that others can notice (`TW_OUTSIDE_CALL`). Ours does not need it: it takes the addresses of runtime functions from a table, and for a program with tests the loader fills in others. Behind
such an address the program splits if it has not yet, and then does what was asked for. So running programs pays nothing, and the generator cannot forget a place.

- Which functions these are comes from the same list as for C, `harmless` in `codegen/c/host.tw`. `agreed.tw` keeps it with the other things that both sides agree on, so it is part of the hash.
- The image says what it is: a program, test blocks and how many, or a test program. The code between runtime and program calls `tw_tests_begin`, as in C.
- **What each test prints** goes to a file without a name, so `twk test` needs a folder that can be written, `TMPDIR` or `/tmp`. `twk run` does not.

**From Enter to the first result and to the end,** in milliseconds. The least of 7 runs and the median, on a machine with other work. At the time of this measurement the library was `src/tests/library` without the files that run Wasm:

| | One small file, first | One small file, end | Library, first | Library, end |
| --- | --- | --- | --- | --- |
| **From memory** | 22, 23 | 24, 25 | 2695, 2817 | 5348, 5387 |
| of it until the image is ready | 18, 18 | | 2646, 2824 | |
| Through the C compiler, changed | 668, 677 | 669, 684 | 16316, 16767 | 18344, 18821 |
| Through the C compiler, the same again | 158, 159 | 160, 161 | 1754, 1841 | 3815, 4092 |
| `twk` on V8 | 168, 189 | 170, 191 | 3252, 3306 | 15826, 16016 |

- **After a change it is three times as fast as clang at least,** and after a small one 30 times.
- **Without a change, clang wins for a large project.** Its program is still there, and is the faster one. From memory all is compiled each time, and most of the time goes into that. Keeping images was not wanted, and would also have to check whether anything changed.
- The library in this measurement included the compiler. In `make iterate`, tests that compile programs now run with the compiler tests, so the library and language tests can start with a smaller image.

**With C libraries it splits before it opens them.** A library can start threads or write something as soon as it is opened, and then a split is no longer safe. Such programs make the values of their modules for each test. Until there is a way for C libraries, such projects go through the C compiler, which does the same.

**Tests that compile a program and run it** start it from memory too, as another process (`twinkle_runtime.run_image`, which is only for them). So nearly all tests of this repository run natively, and test our own generator. The few about Wasm itself
need V8, see [there](test-blocks.md#native-tests).

## In which order

Each step works on its own.

| | Step | Tested by |
| --- | --- | --- |
| 1, done | **`struct tw_program`,** for the C backend | The native tests, traces, broken renderer, and the costs, which stay the same |
| 2, done | **One list of what generator and runtime agree on.** The test loader uses it in place of the script | All tests of machine code. A function that is missing is an error of clang |
| 3, done | **The image** in place of the plan | The same tests, and images that are damaged |
| 4, done | **The loader in a program that uses `start_image`,** and the hash. Tests have a small program of that kind, `tools/checks/native/machine_code/start_image.tw`, so that settings of the collector do not count for a compiler as well | `run_from_memory_check.py`, and `machine_code_programs.py` and the fuzzer with that program |
| 5, done on macOS | **`twk run`,** by the rule above, in `src/commands/way_to_run.tw` | `run_check.py` and the tests below |
| 6, done on macOS | **`twk test`,** by the same rule | `tests_check.py`, from memory and through C |
| 7 | **A program file without a C compiler,** on macOS | The native tests with such files. Our signature against `codesign --verify`, a changed byte, `strip` |
| 8 | **Linux on arm64,** in memory and as a file | The same tests in the container. Until then the workflow `Native` runs all test blocks on Linux through the C compiler. After that none does by itself, so one file with C has to be among them |
| 9 | **C libraries and callbacks,** after their own design. **x86-64** independently of it | |

Linux comes before C libraries, since it is smaller. One thing has to be decided there: our code for tasks uses an instruction (`casal`) that every Apple processor has, but not every older one for Linux, such as the one in a Raspberry Pi 4. Either we demand it and say so when `twk` starts, or we write the longer form for all.
Otherwise nothing is unclear: memory is written first and then made executable with `mprotect`, which worked in the container. A system with stricter rules, such as SELinux, was not tried.
When the table under [What still goes through C](#what-still-goes-through-c) is empty, the rule goes away together with the way through C, but for C files of a project.

## Tests

There is no switch between the two ways, so nothing can run "both ways" with `twk run`. What is compared is `twk run` with a program from `twk build --native`.

**`run_check.py`** keeps what it checks about arguments, input, a terminal, signals, exit codes, errors, projects and several at once. Changed:

- What it says about the store and the C compiler (nothing is compiled again, the store is emptied) is only true for programs that go through C. A program with a C library takes that part, and keeps its mistakes.
- "No C compiler" becomes a program that runs: with an empty `PATH`, and without `HOME` and a store.

**New:**

- The program sees no open file, no variable and no child that it does not see today, and `proc.args()` is the same.
- Ctrl-C and `kill` while it compiles. Until now only the program that runs gets them.
- `nohup`: a signal that was ignored stays ignored. Input that waits is still all there for the program.
- Another hash is refused, before anything runs. `twk` is replaced, and deleted, while it compiles.
- No file is left, also after `kill -9` at any moment once the name is removed. A script holds `twk` there, not a clock.
- It runs where no folder can be written, and with a full disk.
- No memory for the image is a clear error.
- The rule: a C library that is only declared, one that is called, and what a system without images does.
- A copy with the hardened runtime, signed on this machine: `run`, `test`, tasks, a trace.
- `twk` that runs from memory and runs a program.
- No program but `twk` has the loader in it.

- No way back to C: our generator refuses a program, the image is damaged, memory for code is refused, `exec` fails. Each time the error is shown, and a C compiler that notes each call was never called.
- It compiles each time: two runs of the same source are counted in the generator. That the store is empty does not say it.
- A C file that nobody calls but that does something when it is loaded.
- A host function that is declared with other types.
- Code runs on several threads, and writing to it ends the program.

**Deliberate mistakes:** the file stays open, the word stays in the arguments, the hash is not compared, a table is one entry short, the renderer replaces the tables, code can still be written while it runs.

## Trials

- `tools/checks/native/trials/program_file/`: a program file without compiler, linker and `codesign`.

The other trials that decided the steps above were removed once their answers were here: `hand_over.c` tried `exec` and `fork` with their times, the three ways for the image, limits, code after `fork`, and what is left; `image_in_memory.c` tried the handover on macOS and Linux; `open_library.c` asked which libraries can be opened, with which signature; `code_in_memory.c` tried `MAP_JIT`, with and without the entitlement.

By hand, and to become tests with the steps above: `ps` and the arguments, `twk` replaced and deleted, a sandbox, a file without permission to be read, a debugger.

## The commands in the end

The native CLI on Linux x86-64, Linux arm64 and macOS arm64 uses the same generator for
`run`, `test` and `build` when the program has no C dependencies.

| Command | Output |
| --- | --- |
| `twk build app.tw` | A standalone program named `app` |
| `twk build app.tw --wasm` or `twk build app.tw -o app.wasm` | WebAssembly binary |
| `twk build app.tw -o app.wat` | WebAssembly text |
| `twk build app.tw --clang` or `twk build app.tw --native` | A program built through the C compiler |

The Node CLI keeps the WebAssembly defaults for files and projects. C files, libraries and
C functions select the C backend automatically for native programs.
