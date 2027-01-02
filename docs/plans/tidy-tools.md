# One place for each tool

**Status:** step 1 (the Rust compiler goes) is done. Steps 2 and 3 are planned for after the next release, when no other branches are open.

`tools/` has grown with each piece of work: the runtimes of the product, what builds it, checks, measurements, and deliberate mistakes lie
beside each other. This plan says what each script is for, where it goes, and what goes away.

## The steps

1. **The Rust compiler goes** (`src/`, `tests/`, `Cargo.*`). A plan of its own. What it has to carry over is [below](#what-the-first-step-has-to-carry-over).
2. **`boot/` becomes `src/`** in one commit that only moves files and changes paths.
3. **`tools/` gets its folders** in one commit.
4. What merges, one commit each, as in the tables below. None of them has to happen on the same day.

A script does steps 2 and 3, so that they can be repeated on any later commit. It is not in the repository, since it is used once.

## Target layout

| Folder | What is in it | From |
| --- | --- | --- |
| `src/` | The compiler, the library and their tests | `boot/` |
| `src/runtime/c/` | The part of native programs that is written in C, and `build.sh`, which builds with the files beside it | `tools/native/twinkle*.[ch]`, `build.sh` |
| `src/runtime/js/` | The part of Wasm programs that is written in JavaScript, and `bridge.wasm` | `tools/js_runtime`, without its tests |
| `tools/build/` | What makes the compiler and the packages: the seed, `self_host.sh`, the generators, Deno, `npm/` | top of `tools/` |
| `tools/checks/` | What can fail: `native/`, `js/`, `library/`, `fmt_comments/`, `doc_examples.py`, `seed_test.py` | `tools/native`, `js_runtime/*.test.mjs`, `library_check` and others |
| `tools/mistakes/` | The engine, its test, and the three lists for the code generator | `*_mistakes.py`, `compiler_mistakes.py` |
| `tools/fuzz/` | Random input: `programs/`, `edits/`, `vectors/` | `program_fuzz`, `edit_fuzz`, `vector_fuzz` |
| `tools/bench/` | What only prints numbers, and `native/` with those for native programs | `*_bench.py`, `machine_code_times.py` and others |

**The rules.** What a user gets is in `src/`, and nothing in `src/` needs `tools/` to run. A check can fail, and `make` or CI starts it. A measurement
prints numbers for a person, and a document says what they decided. Tests are written in Twinkle, and Python is for what
a Twinkle program cannot do from inside. A new script is only right if no
existing one can get a case for the question. One that answers a question once stays out of the repository, and its answer goes into the document.

**Tests of the JavaScript runtime are not beside it.** `twk test` looks for test blocks in all of `src/`, and the fixtures of these tests have blocks
that fail, trap and never end. So they are in `tools/checks/js`.

**`build.sh` is beside the runtime**, because it means "build with the files in this folder". Checks copy the folder, put a mistake into the copy and use
the `build.sh` there.

## What depends on the present paths

| What | On which path | What changes |
| --- | --- | --- |
| `generate_core_lib.py` | Reads `tools/native/twinkle*.[ch]`, `tools/npm/package.json` and `boot/` | The paths, and how far up the root is. The compiler has other bytes afterwards, since paths are in traces and in the hash of its source |
| `TWINKLE_C_RUNTIME` | `build.sh` sets it to its own folder. Checks set it to theirs | `check.py` gets `C_RUNTIME`, and all checks use this instead of `HERE` |
| Checks that copy the runtime | `copy_of_runtime` takes a list of files. `forms_check.py` and `cost_check.py` copy all of `tools/native` | These two copy the runtime, and the drivers in C that they need |
| Drivers in C | `system/*.c` have `#include "../twinkle.h"` | `#include "twinkle.h"`. `twk build` tells the C compiler where the runtime is |
| `exit_check.py`, `slow_reader.test.mjs` | Copy `js_runtime` with its tests, and link `native` beside it | The copy gets the runtime, and the tests, at the same places as here |
| `seed.py`, `self_host.sh`, `gen_bridge_wasm.tw` | `tools/bridge.wasm`, `tools/js_runtime/bridge_bytes.mjs`, `tools/seed.pin` | Paths. An old seed still builds the new tree, and the commit in `seed.pin` is built with its own paths |
| The npm package | `build_npm_pkg.sh` copies the runtime flat, `npm/package.json` has the version | Paths. The package itself stays the same |
| `node_main.mjs`, `index.mjs`, `deno_main.mjs` | `../../target/boot.wasm` beside a checkout | One folder more |
| The playground | `vite.config.js` reads `tools/js_runtime` and `tools/npm/package.json`. `make playground-dev` puts `boot.wasm` beside `web.mjs` | Paths, also in `.gitignore` |
| Workflows | `test.yml` starts make targets, `native.yml` has a hash of `install_zig.sh`, the action `seed` one of `seed.pin` | Paths, and one target |
| Examples | `examples/performance` uses `build.sh`, `run_wasm_file.mjs` and the runtime | Paths |
| Names in compiled programs | Symbols have the path of their module: `connection_check.py` looks for `tools_native_programs_globals` | The name |
| `twinkle.toml` | `entries` and `[test]` name `boot` | The name. `boot/twinkle.toml` moves along |
| Documents, `AGENTS.md` | Paths | The script changes paths and lists sentences that a person has to read. Archives keep the names of their time |

## Inventory

"By hand" means that no target and no other script starts it. `run_all.py` is `make test TEST=native`, which CI runs on Linux.

### Product and build

| Script | What it does | Started by | Proposal |
| --- | --- | --- | --- |
| `native/twinkle*.[ch]`, `native/build.sh` | The runtime in C | The compiler, all native checks | `src/runtime/c` |
| `js_runtime/*.mjs` without tests, `bridge.wasm` | The runtime in JavaScript | All ways to run Wasm | `src/runtime/js` |
| `js_runtime/run_wasm_file.mjs` | Runs a Wasm file for `examples/performance/native/run.py` | The benchmarks | `bench`, it is not in any package |
| `seed.py`, `seed.pin`, `self_host.sh`, `generate_bridge_bytes.mjs`, `generate_core_lib.py`, `without_tests.py` | Build the compiler | `make`, CI | `build` |
| `build_deno_cli.sh`, `deno_v8_flags`, `build_npm_pkg.sh`, `npm/` | Build the packages | `make` | `build`. What is for Deno goes with [twk without Deno](twk-without-deno.md), and `twk_on_node.sh` and `twk_for_suites.sh`, which come with that work, go to `build` too |

### Checks that are not about native programs

| Script | Which question it answers | Started by | Proposal |
| --- | --- | --- | --- |
| `check_doc_examples.py` | Do the examples in the documents compile | `make test TEST=docs`, CI | Stays, `checks/doc_examples.py` |
| `check_api_names.py` | Do the tables of `docs/API.md` have the names of parameters that the library has | `make test TEST=docs`, CI | Stays, `checks/api_names.py` |
| `seed_test.py` | Do builds start as they should, with small stand-ins for the compilers | `make test TEST=seed`, CI | Stays. Its stand-in for Rust has to change in step 1 |
| `js_runtime/*.test.mjs` | The runtime in JavaScript, the command line and the package | `make test TEST=npm`, CI, and some by native checks | Stays, `checks/js` |
| `library_check/` | Does each function of `docs/API.md` do what a model in Python does | `make test TEST=library`, nightly, `run_all.py` | Stays, `checks/library` |
| `fmt_comments/check.py` | Does the formatter keep a comment at every place of a program | Nightly | Stays |

### Random input

| Script | Which question it answers | Started by | Proposal |
| --- | --- | --- | --- |
| `program_fuzz/run.py` and its generators | Do random programs print what their models say | `make test TEST=fuzz`, nightly, `run_all.py` and others | Stays, `fuzz/programs` |
| `program_fuzz/object_counts.py`, `count_objects.mjs` | Do two compilers make the same number of objects on Wasm | By hand | Stays. `allocation_check.py` counts only natively and only fixed programs |
| `edit_fuzz/` | Does the language server say the same after edits as a new one | Nightly | Stays, `fuzz/edits` |
| `vector_fuzz/` | Do vectors behave like lists, compared with lists in Python, with copies at each update, and with a second compiler | Nightly, with the same compiler twice. By hand with two | Stays, `fuzz/vectors` |

`vector_fuzz` shares much with the generators `vectors`, `vector_flows`, `vector_versions` and `large_vectors`. Only it has vectors that come from
JavaScript (`host.py`), strings (`strings.py`), conversions, and the comparison with a compiler that always copies. So nothing of it is deleted here.
`growing.py`, `resizing.py`, `loops.py`, `containers.py` and `aliasing.py` are candidates, after somebody has put known mistakes in front of both.

### Checks of native programs

All are parts of `run_all.py` and stay in `checks/native`, except where the last column says something else.

| Scripts | Which question they answer | Proposal |
| --- | --- | --- |
| `check.py`, `benchmark_check.py`, `self_build.py`, `suite_check.py`, `twk_check.py`, `library_check.py` | Do programs, the benchmarks, the compiler, its tests, its commands and the library do the same as on Wasm | Stay |
| `collector_check.py`, `connection_check.py`, `places_check.py`, `moving_check.py`, `shared_heap_check.py`, `idle_check.py` | Does the collector know all objects, also while threads make more, objects move and memory is given back | Stay |
| `task_check.py`, `turn_check.py`, `stack_check.py`, `parallel_check.py`, `shared_check.py`, `forms_check.py`, `long_call_check.py`, `no_threads_check.py`, `wait_check.py`, `wake_model.py`, `outside_model.py` | Tasks: switching, turns, stacks, threads, what tasks share, and the order in which they go on | Stay, see [below](#pairs-that-look-alike) |
| `parts_check.py`, `lsp_check.py` | Do the compiler and the language server do the same whoever has its turn when | Stay |
| `text_check.py`, `direct_check.py`, `output_check.py`, `exit_check.py`, `net_check.py`, `temporary_check.py`, `system_check.py`, `systems_check.py`, `limit_check.py`, `trace_check.py` | One part of the runtime each | Stay |
| `calls_check.py`, `call_stack_check.py`, `sqlite_check.py` | Calls of functions of C | Stay |
| `files_check.py`, `agree_check.py`, `run_check.py`, `tests_check.py`, `run_from_memory_check.py`, `code_after_fork.py` | Building, `twk run` and `twk test` of the native compiler | Stay |
| `machine_code_check.py`, `_programs`, `_tasks`, `_traces`, `_image` | Our own machine code: functions, programs, tasks, traces, damaged images | Stay |
| `allocation_check.py` | Does a program make more objects than `limits.txt` allows | Stays |
| `one_field_check.py` | Does a record with one field make as many objects as a number | Merges into `allocation_check.py`, see below |
| `cost_check.py`, `machine_code_cost.py --only-growth` | Does something need more instructions, files or memory than before. Does the work grow faster than the source | Stay |
| `linux_check.sh`, `in_container.sh`, `install_zig.sh`, `twk`, `machine_code/twk` | How the checks run elsewhere, and a `twk` that runs natively | Stay |

Many of these checks put mistakes into the runtime in C. These stay with their check. What notices them is the check itself, with its own drivers and
its own way to choose the moment, so a common engine would only move the lists away from what they are about.

### Measurements

All are started by hand, and none is a part of `run_all.py`. They go to `tools/bench`.

| Script | What it measures | Who uses the numbers | Proposal |
| --- | --- | --- | --- |
| `machine_code_times.py` | Whole programs, the compiler and the start, in time, against C and V8 | [machine-code.md](machine-code.md) | Stays |
| `machine_code_speed.py` | Single functions with records, in cycles and instructions, against C | [machine-code.md](machine-code.md), once | Merges into `machine_code_gap.py`, see below |
| `machine_code_cycles.py` | The same programs by several versions of our code generator | [machine-code.md](machine-code.md) | Stays |
| `machine_code_gap.py` | Where our code needs more instructions than C, block by block | [machine-code.md](machine-code.md) | Stays |
| `machine_code_profile.py` | Where a program spends its time | [native-speed.md](native-speed.md) | Stays |
| `known_facts.py`, `machine_code/ssa_facts.py` | What the code generator could still leave out | [known-facts.md](known-facts.md), whose next step waits for a decision | Stays until then |
| `inlining_limits.py`, `known_values_limits.py` | What other limits of the optimizer would give | [inlining.md](inlining.md), [known-facts.md](known-facts.md) | Merge into one |
| `phase_count.py` | What each phase of a build costs, and what several tasks would give | [parallel-compiler.md](parallel-compiler.md) | Stays |
| `parallel_bench.py`, `shared_heap_bench.py` | Do several threads calculate, and make objects, faster | [parallel-tasks.md](parallel-tasks.md), where both are still open | Stay until measured |
| `turn_bench.py` | What the checks in loops cost, against another checkout | [parallel-tasks.md](parallel-tasks.md) | Stays |
| `collector_bench.py` with its two files in C | The collector against the same in C | [native-backend.md](../design/native-backend.md), [parallel-marking.md](../design/parallel-marking.md) | Stays |
| `net_bench.py` | What connections and their bytes cost | No document | Stays, with a line in the document about `@std.net` |
| `check_vector_scaling.py` | Do vectors of the library slow down with their size. It compares times, so a busy machine can fail it | `make bench BENCH=guard` | Stays, as a measurement |
| `bench_persistent_compare.py` | Collections against those of Clojure | `make bench BENCH=compare` | Stays |

### What is deleted

| Script | Why | What else covers it |
| --- | --- | --- |
| `analyze_vector_wat.py` | Counted calls in WAT for the work on typed vectors. Nothing starts or names it | It cannot fail. `twk wat FILE --func NAME --calls` shows the calls |
| `native/fresh_build_time.py` | Was made to choose how many files clang compiles at once. Chosen, and ticked off in [native-speed.md](native-speed.md) | It cannot fail. `cost_check.py` has the files and instructions of a first build |
| `native/trials/hand_over.c`, `open_library.c`, `code_in_memory.c`, `image_in_memory.c` | Trials before the work on [running from memory](../design/running-from-memory.md), which has their answers | `run_from_memory_check.py`, `machine_code_image.py` and `code_after_fork.py` check what was built after them |

The documents that name them get the commit in which they were, in place of the path. `native/trials/program_file/` stays until program files are made
without a C compiler, which is the next use of it.

## Pairs that look alike

| Scripts | What we found |
| --- | --- |
| `cost_check.py`, `allocation_check.py`, `benchmark_check.py` | Three questions. Work against a limit, objects against a limit, and, whatever its name says, whether the benchmarks are right with many collections. All stay |
| `allocation_check.py`, `one_field_check.py` | The same way to count. The second compares a program with itself after a change of its first lines. It becomes a second kind of case of the first: "as many as with these lines instead". All its programs stay, and so does the comparison, which is stricter than a limit |
| `inlining_limits.py`, `known_values_limits.py` | The second imports most of the first. One has limits that the program reads from its environment, the other changes the source. One script with two kinds of ways is enough |
| `machine_code_times.py`, `_speed`, `_cycles`, `_gap` | Time against other backends, cycles between two versions of ours, and the reason for a difference. `_speed` compares single functions against C, which `_gap` does better. Its programs (`speed_programs.tw`) become one more source for `_gap` |
| `machine_code_cost.py`, `machine_code_times.py` | The cost of the code generator, and the speed of its code. Both stay |
| `shared_check.py`, `shared_heap_check.py`, `forms_check.py`, `parallel_check.py` | Ownership of what tasks share, the collector with threads, two forms of one value, and whole programs on several threads. Each has mistakes that the others do not see |
| `parallel_bench.py`, `shared_heap_bench.py` | Calculating and making objects. Two gates of one plan. They can become one script after both are measured |
| `library_check.py` in `native/`, `library_check/` | The first only chooses the compiler and the options for the second |

## Mistakes on purpose

The author decided that lists of deliberate mistakes are not kept. Whoever writes a test puts a mistake into the code by hand, sees that the test notices
it, and takes it out again. What the mistake taught becomes one more case in Twinkle. So all scripts `*_mistakes.py` go, except three for our code generator:

| List | Why it stays |
| --- | --- |
| `native_codegen_mistakes.py` | Most of its mistakes give wrong machine code for a few programs only. The tests look at single functions, and the list says whether they look at the right ones |
| `native_known_values_mistakes.py` | A check that is left out wrongly shows only in a program that would have failed there |
| `inlining_mistakes.py` | The same for what goes in place of a call |

`make test TEST=mistakes` runs them, and `make test TEST=mistakes NAME=inlining` one of them. The nightly run has all three. `make test TEST=mistakes-test` tests the engine, and whether each
text to change is still there, since a formatter or a merge can take one away without notice.

**What the other lists checked themselves.** Nearly all were only data: every mistake in them was noticed by a test in Twinkle, and these tests stay.

| List | What it did beyond that | Now |
| --- | --- | --- |
| `file_errors` | Failed if a function of `@std.fs` that returns an error had no test for the path in it | The test "no operation is left out" in `file_errors.tw` |
| `dates` | The models in Python had to notice each mistake too, not only the tests | Nothing. `make test TEST=library` still compares these functions with the models |
| `record_results` | Two parts of the compiler find out whether a returned record is new, and each hides mistakes of the other. The list switched one of them off | Nothing. In the real compiler a wrong walk shows only when the quick look is wrong too |
| `record_mistakes.py`, `seed_test.py --mistakes` | Put mistakes into a model, and into the scripts of the build. They tested only the tests | Nothing. The random programs and the tests of the seed stay |

The checks of native programs keep their mistakes in the C of the runtime for now.

### After the release: checks that could be written in Twinkle

To go through all checks of native programs is a piece of work of its own. These look like good candidates:

| Check | Why |
| --- | --- |
| `trace_check.py` | The programs and their traces can be files that a suite compares, as `native_trace` does |
| `agree_check.py` | It asks whether something is written in two places. A test can compare the texts of the compiler and of the C |
| `files_check.py` | Which files are compiled again is the question of the suite `native_store`. Only that clang makes the same program needs the script |
| `one_field_check.py`, `allocation_check.py` | If a program could ask how many objects it made, each would be a test with a number |
| `calls_check.py` | What the compiler says about a declaration that does not fit is text. Programs with sanitizers stay |
| `machine_code_traces.py`, `machine_code_tasks.py` | The programs can become tests that run natively. Their mistakes belong to the lists above, or go |

## What the first step has to carry over

Tests of the compiler in `boot/` read files that belong to the Rust tests today. They have to move to `boot/tests` before `tests/` goes:

| Folder | Who reads it |
| --- | --- |
| `tests/run` | `codegen_harness.tw` and several suites, `native/check.py` |
| `tests/typecheck/pass` | `programs/dce_funcs.tw` |
| `tests/parser_errors` with its `.boot.expected` files | `parser_suite.tw` |

Also: `seed_test.py` has a stand-in for the Rust compiler with files in `src/`, `seed.py` makes a seed through Rust, `test.yml` has its steps, and `.githooks`
formats it. After that, a **new seed needs another origin**: `make pin-seed` cannot build one without Rust. Builds themselves go on with a seed that is
already there. Comments such as "Mirrors stage0 `src/…rs`" name files that are gone. The script lists them.

## Broken, or never run today

| What | What is wrong |
| --- | --- |
| `vector_fuzz/` | Not broken, but the scripts do not check their arguments, and have no `--help` |
| `object_counts.py`, `net_bench.py` | Nothing starts them, and for `net_bench.py` no document has its numbers |
| `machine_code/arrays.c` | Named in a comment of `codegen/native/arrays.tw`, and not there |

## Tried

The steps were done by the script in a copy of the repository, in which the Rust compiler had been taken away first. All of this was on macOS with arm64.

- **After step 2 alone:** the compiler builds itself, and `twk fmt` changes some lines because paths are shorter, so it belongs to the same commit.
  `twk test` has the same results as before the rename.
- **After step 3:** the compiler builds itself, and the linter, `twk test`, the examples of the documents, the tests of the JavaScript runtime, of the
  seed and of the engine pass. So do the npm package, short runs of everything in `fuzz/` and of `fmt_comments`, and a measurement. `library_check`
  has the same differences as before the move.
- **Native checks:** a part for each rule of the move, among them those that copy the runtime, build drivers in C, or run JavaScript with mistakes.

- **One check failed on a newer commit:** `run_from_memory_check.py` had got a new call that takes the folder of the runtime. The script has a rule
  for it now and lists such calls, but the check did not run again after that.

**Not tried:** a complete `make test TEST=native`, Linux and its container, the workflows, the playground, and most measurements. A new commit brings new files. The script stops if one of its exact changes does not fit, and it names files and
sentences that it cannot decide. So the day of the move needs one complete run of everything.

## Decided

| Question | Decision |
| --- | --- |
| Where do the test programs of the Rust compiler go? | Into `boot/tests`, as the first commit of step 1, so that the rename finds no `tests/` any more |
| Where do new seeds come from without Rust? | A part of step 1, not of this plan |
| Do tests of the JavaScript runtime stay beside it? | No, `tools/checks/js`, because of `twk test` in `src/` |
| Is `build.sh` a part of the runtime? | It lies beside it, and no package has it |
| Do trials with an answer go away? | Yes, except `program_file/`. The documents keep what they found |
| Are lists of deliberate mistakes kept? | Only the three for the code generator, and the nightly run has them |
| Do `edit_fuzz`, `vector_fuzz` and `fmt_comments` run by themselves? | Yes, nightly and short |
| Do `boot/bench` and `boot/repros` stay in `src/`? | A clean-up of their own, later |
