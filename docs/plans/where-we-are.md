# Where we are, and what comes next

To go on with the work at any time. January 1, 2027. Whoever finishes or begins something changes this page, and a row that is done goes away: the history is in git.

Work happens on branches, which are only on the computer of the author until they are merged and pushed. `round-7` collects what goes into `main` next. Nothing is pushed, published or released without the author's yes.

## This round: into `main`

| Branch | What | What is missing |
| --- | --- | --- |
| `round-7` | Names of arguments, defaults of fields, `\|` in patterns, quotes around strings in containers, code actions and `twk fix`, a list of slow tests, names of the library's parameters, faster `join` and comparison of strings | The checks as a whole: linter, tests of the boot compiler, npm package, then the native tests, Linux, and the costs |
| `pattern-choices` | `type X = { }` is an error: a type without variants can never have a value. And the language server finds the `_` arms for a variant only when somebody asks for its references: at each first check, that cost it nearly a third more | Both being finished, then merge |
| `test-limits` | A `test` is stopped after 10 s of work or 60 s by the clock. The report at the end shows the stacks of its tasks, and what they wait for | Its tests, then merge, in this round or the next |

After each merge, the Rust compiler has to build `boot/main.tw` directly, until it is retired. The linter and `make mistakes-test` find most of what two branches break together.

## Next round, in this order

1. **Integer overflow stops the program** (`int-overflow`, with `left-out-results` for our machine code). `+`, `-`, `*` and the unary `-` always check, and `wrapping_*` and `checked_*` say otherwise.
   - **The author decides on the costs first.** With all checks, the compiler needs 8% to 10% more instructions, natively. Leaving out checks that cannot fail makes it less.
   - To find out: why the compiler pays more than sorting, dicts and the parser do; and why `tail_calls` pays twice as much through clang as in our machine code.
   - Then one more table with everything merged, with cycles on a quiet machine. After the yes: raise the limits in `tools/native/costs.txt`, pin a new seed, merge.
2. **Plain things that are missing in our machine code** (a new branch, on top of `left-out-results`). `fib` needs 17.5 instructions for a call and clang 9.5. Each step is measured alone, and dropped if it gives nothing:
   - save registers in pairs, and move the stack pointer once
   - constants on the right of a comparison, `cbz` for zero
   - a shift for a product with a power of two, and divisors that are constants
   - save no registers before a way out that needs none
   - a call of the function itself at its end jumps behind the entry
   - needless moves, and constants made again in each round of a loop
3. **The native program becomes `twk`, and Deno goes** (`no-deno`). Built. Missing: all tests together, Linux, and a seed whose build needs no Deno.
4. **The release.** Notes with everything that users see. The author publishes the npm package and version 0.3.0 of the tree-sitter grammar, and only then `main` is pushed.
5. **The Rust compiler is retired.** It builds and checks that release one last time. From then on a build starts from a released npm package, named with its version and checksum. Programs in `tests/` that only Rust runs move to our own tests first.
6. **The clean-up,** when no other branches are open (`tidy-tools` has the list and the plan): `boot/` becomes `src/`, in a commit of its own. The runtimes in C and JavaScript leave `tools/`. All lists of mistakes share one engine and one `make mistakes NAME=...`. Scripts that answered a question once go away.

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
- **Threads:** should small programs use fewer, and the language server only as many as there are fast cores?
- **A `case` with a missing variant:** should the error stop proposing `_ => ...` for the program's own types?
- **SIMD** only inside of library functions, after the data layout?
- **Old worktrees** (`typecheck-speed`, `runtime-uniqueness`, `inherent-cleanup`) and branches that are merged: remove them? The three branches would stay.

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
