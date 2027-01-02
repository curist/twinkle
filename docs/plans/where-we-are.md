# Where we are, and what comes next

To go on with the work at any time. January 2, 2027. Whoever finishes or begins something changes this page, and a row that is done goes away: the history is in git.

Work happens on branches, which are only on the computer of the author until they are merged and pushed. Nothing is pushed, published or released without the author's yes.

## Where it stopped

`no-deno` is the next state of `main`, which it contains. It has all of this round: names of arguments, defaults of fields, `\|` in patterns, quotes around strings in containers, code actions and `twk fix`, a list of slow tests, names of the library's parameters, faster strings, types without variants as an error, time limits for tests, and the native program as `twk`, without Deno.

Its complete run was stopped before the end. The linter, the examples in the documentation, the boot tests, the npm package and most native parts passed. What is open:

| What | State |
| --- | --- |
| Random programs, and the mistake "an error of the library has no text" | The tests were wrong. Fixed on `no-deno`, and these two were tried again |
| `costs` | 10 rows are above their limits, and one more passed narrowly. The causes are known: the source grew, and round-7 features cost more for each unit of source, above all the arguments of calls that the compiler and the language server keep, the scans of a completion, and other work on each node. The rows of the language server also move with the length of the temporary path of the check. Fix the regressions first, then raise the limits for what is growth |
| Not run | `suite`, `make check-stage0`, `make seed-test`, Linux |

## Next, in this order

1. **The rows above**, each with only the parts that it touches.
2. **The Rust compiler goes** (`retire-rust`). A build then starts from one released npm package, named with version and checksum. Until 0.24.0 is published, that is a package made here. Before the removal, a build that starts with Rust and one that starts with the package have to give the same bytes, and both checksums are written down. The tests have moved. The new way to start is written, but has not built anything yet, and `tools/seed.pin` there is still in the old form. `README.md` gets a line that pins the commit where the Rust stage0 compiler was retired, by its hash, and says that builds have started from the npm release since then. Routine compiler iteration builds a candidate with the existing native `target/twk`, runs the checks and tests with it, and promotes it to `target/twk` only when they pass; if anything goes wrong, the seed bootstrap path is still there. The full seed self-host stays for CI, releases, merges and a new seed.
3. **The clean-up of `tools/`** (`tidy-tools`). Of the lists of deliberate mistakes, only the three for the code generator stay (`make mistakes NAME=...`). The scripts of the old lists are still there, but nothing starts them any more. `tools/compiler_mistakes.py` and `tools/seed_test.py` conflict with `retire-rust`. Then the script that moves everything runs: `boot/` becomes `src/`, and after that `tools/` gets its folders, each in commits of its own.
4. **One complete run** over all of it, with Linux. Then `main` moves there.
5. **Integer overflow stops the program** (`int-overflow`, with `left-out-results`). `+`, `-`, `*` and the unary `-` always check, and `wrapping_*` and `checked_*` say otherwise. Ready, but the author decides on the costs first, and the table with everything merged is missing. Without what our machine code leaves out, the compiler needs 1% more instructions on V8, 4% to 5% more through clang, and 4% to 5% more with our own code. It can be part of 0.24.0. Not run on the merged state: `suite`, `random`, `stop_in_collector`, `turns`, `benchmarks`, both lists of mistakes for machine code, and Linux.
6. **Plain things that are missing in our machine code** (`plain-machine-code`, on top of `left-out-results`). `fib` needs 17.5 instructions for a call and clang 9.5. Each step is measured alone, and dropped if it gives nothing: registers saved in pairs, constants on the right of a comparison, `cbz` for zero, shifts for products with a power of two, no saving before a way out that needs none, a call of the function itself at its end, needless moves, and constants made again in each round of a loop.
7. **The Python checks in `tools/native`** (`native-checks-as-tests`): which of them can be `test` blocks in Twinkle, now that `twk test` runs natively.
8. **The release 0.24.0.** Notes with everything that users see. The author publishes the npm package and version 0.3.0 of the tree-sitter grammar. Then `tools/seed.pin` gets the published version and checksum, and only then `main` is pushed: a fresh clone needs the published package.

New tests are written in Twinkle, as `test` blocks. Python is only for what a Twinkle program cannot do from inside.

## After that

| What | Where it is described |
| --- | --- |
| A debugger for running programs, for any editor, through the Debug Adapter Protocol. Before live reload | `docs/design/debugger.md` on `app-blocks` |
| Linux without a C compiler, then `twk build` without one | [machine-code.md](machine-code.md) |
| C libraries with `@std.cffi`, and `twk c check` and `twk c suggest`. First one thin way through everything | `docs/design/c-libraries.md` on `c-libraries` |
| Tests that run tasks in every possible order | agreed, no design yet |
| Live reload, and building blocks for web apps. Our own tools use them first | `docs/design/app-blocks.md` on `app-blocks` |
| Where values lie in memory, and SIMD inside of library functions after it | [data-layout.md](data-layout.md) |

The branches `app-blocks` and `c-libraries` only have designs. They can be merged at any time.

## For the author to decide

- **Overflow:** are the costs all right? The table comes with the next round.
- **Strings with an escape that does not exist,** such as `"\x"`: our compiler keeps them as they are, and the specification refuses them. Should they be errors?
- **`AGENTS.md`** still describes the Rust compiler. A new text is proposed.
- **Threads:** should small programs use fewer, and the language server only as many as there are fast cores?
- **A `case` with a missing variant:** should the error stop proposing `_ => ...` for the program's own types?
- **SIMD** only inside of library functions, after the data layout?
- **Branches that are merged:** remove them? Their worktrees are gone already.

## Known and small

- A bound that itself has arguments refuses every use.
- `store.clean` looks at the whole store, and the keys of the store do not know the SDK or the settings of clang.
- `http.start` with port 0 fails on Wasm.
- Waking 50,000 tasks takes longer than in Go.
- Threads wait for the lock of the heap for a good part of a long run, since each visit gives only one small block. Larger ones were not measured yet.
- Functions of `extern Math` that a program declares itself do not exist natively.
- `tools/native/linux_check.sh suite` runs out of memory unless `NATIVE_MEMORY` and `TW_HEAP_MB` are set. The script should do that.
- `==` of strings on V8 with the loop of `<`: faster from 8 bytes on, slower for shorter ones and for those that differ at once. Not taken over. [native-speed.md](native-speed.md) has the numbers.
- Adding pieces to a string is 5% to 8% slower on V8 than in 0.23.0, since V8 no longer puts one function in place. Left as it is: a fix would depend on limits inside of V8.
- A lint for a `Bool` argument without its name could follow, once our own code uses names.
