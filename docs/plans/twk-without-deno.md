# `twk` without Deno

`twk`, compiled natively, becomes a complete tool: one program that needs neither Deno nor a script. It does everything but run Wasm, and with a C compiler on
the machine it builds native programs. The design is in [native-backend.md](../design/native-backend.md), the boundaries to other parts in
[native-boundaries.md](native-boundaries.md).

**Status:** steps 1 to 5 are built, with traces. What is left are the [open questions](#open-questions), and C libraries, for which there is a place in `boot/lib/native`.

## What was missing

Found by reading. The test of step 1 shows that the list was complete.

| | What happens natively | Step |
| --- | --- | --- |
| Arguments | `twk fmt a.tw` takes `a.tw` for the path of the program, and what follows for the command. So far tests give the program a name that ends with `.tw` | 1 |
| `twk version` | `dev`, because the wrapper in JavaScript passes the version in a variable. Generated projects name that version too | 1 |
| Building the compiler | Only with a variable that allows calls without a version in C, because of `run_wasm` | 1 |
| `twk run`, `twk test` | Compile everything, and then end with a message about a host function | 2 |
| Starting other programs | `@std.proc` cannot | 3 |
| Replacing and removing files | `@std.fs` cannot | 3 |
| Building a native program | Needs `build.sh`, with bash and about ten tools | 4 |

`check`, `fmt`, `lint`, `ir`, `wat`, `parse`, `new`, `init` and `lsp` need no function that is missing in C.

## Steps

### 1. The same output from both versions

- The first argument is always the path of the program, on Wasm as well. Nothing looks for names that end with `.tw` any more.
- The version becomes a part of the compiler, generated from `tools/npm/package.json` together with the embedded library. `TWK_VERSION` still comes first.
- **Test:** `tools/native/twk_check.py` runs a list of command lines with both versions, each in a fresh copy of a folder, and compares output, messages, exit code and all files
  afterwards. The language server gets the same messages, and has to give the same answers.

### 2. `twk run` and `twk test`

The native version does not run Wasm. Two things make sense, one after the other:

1. **Now: a message, before anything is compiled.** It says that this `twk` runs no Wasm, and names the way out: `twk build app.tw --native -o app`, then `./app`.
   `@std.proc` gets `runs_wasm()`, which says whether `run_wasm` works. `run_wasm` in C ends the program with a message of the same kind, so no program needs the
   variable for missing host functions because of it.
2. **Proposed, after step 4: `twk run` builds natively and runs that,** with `-O0`, through the same store. The runtime is compiled once, so a small program costs one
   or two short runs of clang. `twk test` does the same for each entry. That needs a program that is started with the input and output of `twk` itself, which is one more option of
   `proc.run`. The author decides, because the same command then behaves differently in details: an `extern` for JavaScript is an error there.

### 3. Additions to the library

As few as possible, and useful to other programs as they are:

| | |
| --- | --- |
| `proc.run(command, options)` | Starts a program, without a shell, and waits for its end. Gives the exit code, and what it printed, as text. Options: the folder, and variables of the environment. An error if there is no such program |
| `fs.rename(from, to)` | Replaces what is there, in one step |
| `fs.remove(path)` | A file, a link or an empty folder |
| `fs.info(path)` | Kind, size, and time of the last change |
| `fs.touch(path)` | Sets that time to now |

**Hashing** is there: `crypto.sha256`.

**Several at once** needs nothing new. `proc.run` lets other tasks go on, like `time.sleep`. So a few tasks that take work from one list are all it takes, and the
same code works on both sides:

- **On Wasm** the call is a function that waits, as `sleep` is, over `spawn` of Node. The Deno version needs `--allow-run` for that. In a browser there is an error.
- **Natively** tasks run on one thread, and the loop that gives turns waits for input and time in `poll`. When a process ends, the system sends a signal. Its handler writes a byte into a pipe, and
  `poll` looks at that pipe as well. The loop then asks for each process that a task waits for whether it has ended. Never for "any process", which could belong to somebody else.
  Output goes to files that have no name, so nobody has to read pipes in time, and a process that prints much cannot block.
  With threads, later, the process belongs to the scheduler like every other wait. It is one more kind of waiting, and stays in a file of its own (`twinkle_process.c`).

### 4. `twk build app.tw --native -o app`

- **Name.** `--native`, because it says what comes out. `-o` names the program. Without `-o`: beside the source, without its extension, and in a project `target/native/NAME`, since `target/NAME` can be the folder of
  a library.
- **Options.** `--system x86_64-linux-musl` for another system (`--target` chooses an entry of the project already), `--c-options "-O0 -g"` for clang, `--verbose` says what was compiled.
- **The C compiler,** in the order of `build.sh`: `CC`, `zig cc`, `clang`. If there is none, an error that names all three.
- **The runtime** (`tools/native/twinkle*.c` and `.h`) is embedded like the library, by the same generator, and so in both versions. The files are about 140 KB, or 39 KB compressed. New files
  beside `twinkle.h` come along without being listed. `TWINKLE_C_RUNTIME` names a folder that is taken instead, for work on the runtime.
- **What clang reads** is in a folder of this build alone, which `twk` writes from memory. Nobody else can change it between the hash and the compiler. Clang runs in that folder and gets only relative paths,
  so its name is in no object.
- **The store** is one for all projects, in `~/.cache/twinkle/native` (`XDG_CACHE_HOME`, or `TWINKLE_STORE`), because the objects of the runtime and library are the same for all. The limit is as in `build.sh`
  (`TWINKLE_STORE_MB`).
- **The key** of an object is a SHA-256 of: the words of the compiler and all options; its path and version, and the system it compiles for; variables of the environment that compilers read; all headers;
  each step that is done with the file; and its text.
- **Builds at the same time.** An object is written under a name of its own and then renamed, so it is there completely or not at all. What a build takes from the store it copies into its own folder at once. If the file
  goes in between, it is compiled. Nothing is locked.
- **One code path** for both versions: all of it is Twinkle, on top of step 3.

**Traces.** Files with positions take three steps: assembly from clang, a table of the calls, which `twk` adds in the same process, then the object. The version of the tables is in the key of these files only.
The program that shows errors is 880 KB of C, too much to embed, and a build of the compiler would need the result of another one. So its sources in Twinkle are embedded, 53 KB or 16 KB compressed, and become C on each
build (`boot/compiler/native_renderer.tw`). Its objects are in the store like all others. `--strip-debug` leaves all of it out.

**What embedding costs:** boot.wasm is 6.4 MB, or 2.2 MB compressed. That is 320 KB more than without this plan, or 95 KB compressed. More than half of it are the files of the runtime and the sources of that program.

**A place for others:**

- **C libraries.** The build takes a list of further C files and a list of link options, empty so far. For a file from outside, the text that counts is what comes out of the preprocessor, because nobody knows which headers it reads.

### 5. `build.sh`

It becomes a thin caller of `twk`: it sets the runtime folder and the store of the repository, and turns `--check` into options. So the tests of the native backend all go through the new code. `twk build --native` therefore also takes a folder of
`--c-files`, and a single file of C, as the script does. An option for clang cannot have a space in it any more, which nothing needed so far.

## Tests

- `twk_check.py`: each command in both versions, and later the builds: both have to make the same program, byte for byte.
- `files_check.py`: the same checks as for the script, now for `twk`, with a real compiler.
- `proc.run` and the additions to `@std.fs`: one program that prints the same on Wasm and natively: many processes at once, much output, errors, signals, missing programs, and other tasks that go on in between.
- `native_build_suite.tw`: the store and the steps, with a script in place of the C compiler. It runs on Wasm and natively, and in a container, which has no compiler. `tools/native_store_mistakes.py`
  puts a mistake into each part of the key and into the store, and all have to be noticed.
- Linux: the same programs in a container. There is no compiler there, which shows the error for that.

## Open questions

1. `twk run` and `twk test` natively, as proposed in step 2?
2. Is one store for the whole user right, or one in `target/` of each project?
3. Making the C of the program that shows errors takes 1.4 billion instructions of the native `twk` on each build. A small program without traces takes 0.9 in total, and the compiler 65. The C could stay in the store, under a hash of the
   compiler itself. Proposal: do that when small programs are built often, as with `twk run` in question 1.
4. Should the version come only from the compiler, so that the wrappers for Deno and Node no longer pass it?
