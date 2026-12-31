# `twk run` without a C compiler

**Status: a draft, not built.** It says how the native `twk` runs a program with [our own machine code](../plans/machine-code.md). The generator exists and runs whole programs, but only with a loader for tests that clang builds.

## What it is for

`twk run app.tw` compiles in memory and runs. It needs no C compiler and leaves no file behind. For whoever uses it, nothing else changes: arguments, input, output, signals, exit code and errors are those of `twk run` today.

**Settled by the author:**

- It runs from memory and compiles each time.
- `twk build --native` keeps clang or zig with `-O2`, for the fastest program. A program file of our own machine code is postponed.
- Until our code can do all that is needed, some programs go through the C compiler as today, see "What still goes through C".
- The `twk` from npm stays on V8.

## The way of a program

1. `twk` compiles the source to a `LinkedModule` and makes the machine code, on all processors.
2. It writes one block of bytes, the **image**, into memory that has no name in the file system.
3. It becomes itself: `exec` of its own program file, with the image as an open file. The memory of the compiler is gone, and the process is still the one that was started.
4. The new `twk` sees at its very start, before there is a heap, a thread or anything in Twinkle, that it has an image. It puts the code in place, gives the tables to the runtime, and calls `tw_main` as each native program does.

### Why `exec`, and not two halves

The first proposal was to split at the start: one half compiles, the other waits and becomes the program.

| | `exec` of itself | Two halves (`fork` at the start) |
| --- | --- | --- |
| The process that was started becomes the program | Yes | Yes |
| Memory of the compiler | Gone before the program starts | Gone when the other half has ended |
| Ctrl-C, or `kill`, while it compiles | One process, nothing to do | The other half has to notice that nobody waits any more |
| A program that waits for its children | Has none | Would find the compiler among them |
| When to decide | After compiling, in Twinkle | Before anything runs, so C would have to understand the arguments |
| Costs | The start of `twk` once more, a few milliseconds | A `fork` before there is memory to copy |
| Code that exists | `become_program`, which `twk run` uses today | None |

**Proposal: `exec`.** To measure first: how long the second start takes, also the first time after `twk` was built.

### How the image gets there

- **Linux:** `memfd_create`. **macOS:** `shm_open` with a random name that is removed at once. Both are read by mapping them. The file descriptor survives `exec`, and is closed as soon as the code is in place, so the program does not see it.
- **How the new `twk` knows:** by its first argument, a word that no command has, with the number of the descriptor. The arguments of the program follow, so there is no variable in the environment that programs would inherit.
- **`twk` could be another file by then,** if somebody installs a new one meanwhile. So the image starts with the version (`core_lib.sources`, a hash of the compiler with its runtime), and another one is an error that says so.

## The image

One block, with everything at a distance from its start, so that it can be anywhere:

- a head: the version, the size of each part
- the machine code, with its constants and the tables for stack traces behind it, as today
- the variables, with their first values
- the table of types: size, references, and names
- where the globals with references are
- **the functions of the runtime that the code calls, as numbers.** The loader puts their addresses into the table that the code reads them from
- where to start, how tasks run, the size of the linear memory

Today this is a text, the "plan", which the test loader reads line by line. A block with numbers needs no reading, and cannot be read in two ways. One module in Twinkle writes it, and one file in C reads it. Both follow one list, as the layouts of types do now, and clang checks the C side when `twk` is built.

## The runtime inside of `twk`

`twk` is a native program and has the runtime and the collector already. Three things are missing:

1. **The tables of the program.** The runtime knows types, globals and trace tables by names that the linker connects. Few places read them, and none of these often. **Proposal: one struct `tw_program` with all of them, and one pointer to it,** which `main` sets. A program from C has its struct as a constant, and `twk` sets the pointer to one that it made from the image.
2. **The functions that machine code calls:** arrays, host functions, strings, tasks, Dict helpers. For tests, a script finds their names in the output of clang. In `twk` the list comes from the compiler, which already decides which functions have a version in C. A name without a function is then an error when `twk` is built, not when a program runs.
3. **The file that does it,** `tools/native/twinkle_machine_code.c`. Like the file for `twk test`, it is only linked into programs that use it, so into `twk` and no other.

The runtime for tests with its calls of single functions, counters and profiles stays a tool, and uses the same file to read the image.

## macOS

- Memory for code needs `MAP_JIT`, and `pthread_jit_write_protect_np` while it is written.
- **A release needs two entitlements:** `com.apple.security.cs.allow-jit`, which was tried, and for libraries that others have signed `com.apple.security.cs.disable-library-validation`, which was not.
- A `twk` that was built on the machine needs none.

## What still goes through C

| | Until |
| --- | --- |
| A program that uses C libraries | our code can call C, see below |
| Linux on arm64 | the loader has been tried there |
| x86-64 | there is a second processor |

**A rule, not an attempt.** One function in Twinkle looks at the system and at whether the linked program uses a C library, and says which way it takes. Nothing is tried first and repeated in another way after an error. If our generator refuses anything else, that is a mistake in it, and shown as one. When the table is empty, the function goes away together with the way through C.

## C libraries

- **Installed libraries** are opened with `dlopen`, by the names in `twinkle.toml`, and functions found with `dlsym`. A missing library or function is an error before the program starts, with the place of its declaration.
- **Calls** go through `tw_call`, as from C, since the library runs on the stack of the thread. Our code writes the arguments into a struct, and a small piece of code for each signature takes them from there.
- **Whether the declarations are right** is in the file with clang's answers, see [Calling C](calling-c.md). Running needs no C compiler as long as they match.
- **C files of the project** need a C compiler. They become a shared library in the store, and only a change in them asks for the compiler again.

## `twk test`

The same image, with the tests in it. The process that has the image makes the values of the modules once and splits for each test, as the native test program does today. So the file for tests is linked into `twk` as well.

## In which order

Each step works on its own and leaves `twk run` as it is until step 4.

1. **`struct tw_program`** in the runtime, for the C backend. No behaviour changes, and costs are compared.
2. **The image,** written by the compiler and read by the test loader in place of the plan. All tests of the machine code go on.
3. **The loader in `twk`,** and `exec`. Not used by any command yet: a hidden one, for tests.
4. **`twk run` takes it,** by the rule above. All tests of `twk run` run both ways, as do the fuzzer and the traces.
5. **`twk test`.**
6. **C libraries.** 7. **Linux on arm64.** 8. **x86-64.** After these the way through C is removed from `twk run` and `twk test`.

## Tests

- `run_check.py` for all that `twk run` promises: arguments, input, terminal, Ctrl-C while it compiles and while the program runs, exit codes, errors of the compiler, several at once.
- New: the program sees no additional file descriptor, no additional variable and no child. The image of another version is refused. No file is left, also after `kill -9`.
- A release build with the hardened runtime, signed on this machine.
- Deliberate mistakes for each: the descriptor stays open, the version is not compared, a table is one entry short, the code can still be written while it runs.

## Open

1. Does the second start of `twk` cost little enough? A small program takes 29 ms now from the source to its first line.
2. Are there options of the runtime that a program from C sets when it is compiled, such as for programs without tasks, and that `twk` would have to offer in both forms?
3. Which variables such as `TW_HEAP_MB` count for compiling, and which for the program?
4. The most memory while compiling is about 2 GB for the compiler itself. Does `twk run` need a limit of its own?
