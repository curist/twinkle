# Plan: the compiler works in several tasks

The compiler divides its work into about as many parts as tasks can run at once. A native `twk` uses all
cores that it may use, and on Wasm all is done in one part. The reasons are in [native-speed.md](native-speed.md#the-compiler-and-the-test-runner).

## Rules

- **One compiler with one path.** Nothing asks whether it runs natively or on V8. How many tasks can run at once is one number in `boot/compiler/parts.tw`. It comes from
  `Task.parallelism()`, and tests set another one. With 1 no task is started, and all is done in one part.
- **The output does not depend on the number,** nor on which task finishes first: the same bytes, and the same messages in the same order.
- **What is done for a function depends on that function and on tables that are finished.** It gives out no numbers of the whole program. Whoever puts the parts together does that, in the order of the
  functions. The same is needed to keep results for each function from one build to the next ([per-module-compilation.md](per-module-compilation.md)).
- **Tests say what they need, and do not rely on `Task.yield`.** Tasks run on several cores in a native program. A test that wants several at work at the same time uses `boot/tests/helpers/meeting.tw`, and one
  that wants an order uses a channel. `parts.with_tasks` is a setting of the whole program, so the suites that use it are in the list `alone` in `boot/tests/main.tw`.

## How work is divided

`boot/compiler/parts.tw` is the only place that starts tasks. It cuts a list, mostly the functions of a program, into runs that follow each other:

| | |
| --- | --- |
| `parts.map` | The result for each thing, in order |
| `parts.first` | The first fault in order, not the one that is found first |
| `parts.gather` | What each run found, put together in order. For tables of what is seen first, and for caches that may last for a run |
| `parts.runs` | The results of the runs themselves |
| `parts.after` | For things of which some need others: the result of each, which gets those of the things that it needs |
| `parts.after_with_rest` | The same for work of which others need only the first part: they go on while the task does the rest. The compiler checks modules so, and lowers each one as the rest. What only the rest needs is never among the results, so there is no more of it than there are tasks |

There are many more runs than tasks, since functions differ a lot in size, and large ones are often beside each other: a task that is done takes the next run. A run is so many functions, not so many instructions. To cut by size
would need the size for each kind of thing, and what is left to gain over the present number of runs is a few percent.

`parts.after` has no waves. A task takes the first thing that can start, and waits if there is none. With one task there always is one, so nothing is started and nothing waits. To take the thing with the longest way to the
end first would only save a few percent. A thing can only need those before it. So a cycle ends with a message, and not with tasks that wait for each other. The runs are given out by the same code, but `map` and the others keep
their results in their own way: with that of `after` the program has more code for each type of result.

Four forms of hidden state came up again and again, and each has one answer:

| Form | Answer |
| --- | --- |
| A number for each new thing, in the order in which functions ask | Each run counts from the same start. When the runs are put together, those of later runs get other numbers. The first run keeps its own, so one run costs nothing |
| A table in the order of first use | `parts.gather`, which joins tables in the order of the functions |
| A cache | Per run, or in a cell for all tasks if an entry depends on its key alone |
| Cells for the function at hand, made once for all functions | Made for each function |

## Map

What a step reads and keeps, from the code. "Done" means that it is divided and that a test says so.

### Optimizing

| Step | Reads besides the function | Counts, collects, caches | |
| --- | --- | --- | --- |
| Core to ANF (`lower_anf`) | Globals with several stores | Types of globals | Done |
| Depth of branches (`nesting`) | | First fault | Done |
| Module variables (`opt/module_vars`) | Which functions read and write a variable | Cells for new ids and for how many variables may move, shared by all functions and set again for each | Done, cells for each function |
| `defer` (`opt/defer_elim`) | | Ids of kept values, **from one function to the next**. Closures share the names of variables with the function around them, so these ids must differ in the whole program. Copies of closures, in order of discovery | The search is divided. Rewriting is not, few functions have a `defer` |
| Passes over a function (`opt/pipeline`) | Which globals are written | Timings and rounds | Done |
| Helpers (`opt/inline`) | All helpers | The helpers | Done |
| Second versions (`opt/record_parameters`) | Versions so far | An id for each version found | The choice of candidates is divided. The walk is not, there are few |
| Returned fields (`opt/record_results`) | All that return fields so far | Rounds until nothing changes | Done, each round by itself |
| Records in variables | | | Done |
| Functions that nobody needs (`opt/dce_funcs`) | | What each function refers to | Done, following these is not divided |

### Preparing

| Step | Reads besides the function | Counts, collects, caches | |
| --- | --- | --- | --- |
| Regions of vectors and builders | | Regions of all functions in one list, searched again for each function | Done, each function finds its own |
| Closures (`closure_convert`) | What each closure keeps, from the functions around it inwards | Ids of kept values | Finding and rewriting are divided. Types and ids come from a queue |
| Typed operations, boundaries, slots | Types of functions and globals | | Done |
| Representations (`repr_assign`, `mutvec_repr`) | | Three caches, by type | Done, per run |
| Ownership (`runtime_ownership`) | Which parameters are only read, solved for the whole program | Shapes of types. Functions that retire many fields, with ids in the order in which they are needed | Done, see below. Solving is not divided |
| Verifier | | First fault | Done |
| Plan of types (`wasm_plan`) | | Types, strings, tables and globals in the order of first use | Finding them is divided. Registering them is not |

Which vectors a record leads to was kept while it was worked out, with nothing in it at first. For records that contain each other the type that was asked for first decided. That was the only place where the
**order** of functions changed the code of a function. Nobody can make such a record, so it leads to nothing now.

### Writing

| Step | Reads besides the function | Counts, collects, caches | |
| --- | --- | --- | --- |
| Instructions (`emit`) | Plan, all functions | Layouts by type, in a cell | Done |
| Locals, owners, checks of the stack | | First fault | Done |
| Linker | New names | A queue of what is needed | Done, in waves: all that one wave leads to is the next one |
| Bytes (`wasm`) | Indices of all names | Caches of indices. Places of the bodies | Done, each run writes a buffer |
| Positions (`debug_lines`) | Files of the source | Origins in the order of first use. The functions of each file | Done |
| WAT | | | Done |
| C: signatures, circles of calls, checks | All signatures | Which functions are used as values | Finding is divided. Solving is not, but it needs only numbers |
| C: names, bodies, texts of the files, start values of globals | Names, signatures | What a body mentions | Done |
| Texts of bytes in C: data and positions | | The place in the line, **from one line to the next** | Each line has a fixed number of bytes, so it can be written by itself |
| Which function of C is in which file | Who mentions whom | Who is the only user | Reading what is mentioned is divided |

Not divided: the section of positions as bytes, the order of types, tables of indices, the bytes of strings for Wasm, and the ids of types in C.

### Reading files, and modules to Core

| Step | Reads besides its file, module or function | Counts, collects, caches | |
| --- | --- | --- | --- |
| Files (`query/files`) | | Ids of files. The store of what is known from before | Done, in waves: all that one wave imports is the next one. Ids are given out between the divided steps |
| Parser | The id of its file | Ids of expressions, by file | Done |
| Order of the modules (`analyze.discover_closure`) | All files | A module, then the first of its imports with all that this one uses. Messages follow it, and a file that cannot be read is an error at its first import in this order | Not divided. Made from the finished files |
| Ids of types (`with_type_ids`) | All files | An id for each type, in the order of the units | One walk over the syntax trees, before the first module is resolved |
| Resolver, checker (`query/unit`) | Interfaces of its imports, see [below](#checking-types) | Everything that is new, in the `UnitResult` | Done, by module |
| Methods on types of other modules | Interfaces of all modules before | An error for the second method with a name | Where the units are put together |
| Checked module to Core (`lowered_modules`) | Interfaces of its imports | Ids of variables, **from one function to the next** in a module, and of functions | Done, by module. By function it would need ids for each function |
| Linking modules (`core_linker`) | All modules | Ids of globals and functions, given out first | New ids in bodies and following references are divided. The tables of names are not |
| Generic functions (`monomorphize`) | All functions | Ids of versions, in the order in which they are needed | Done, in waves: ids are given out between them, in the same order as before |

## Cells that several tasks can reach

With several cores, a `get` and a `set` later can lose what another task did in between. So each cell that tasks share is either changed with `update`, which loses nothing, or only remembers what follows from its key alone.
Then a lost entry is just computed again. (`update` is used for these too.)

| Cell | Who reaches it | Why it is right |
| --- | --- | --- |
| `setting` in `parts` | All runs read it | Only tests set it, while no run is going on |
| `progress`, `done` and `results` in `parts` | The tasks of one division | `update`. Each run or thing has its own place in `done` and `results`. What a thing needs is there before anybody can take it |
| `layouts` in `backend/context` | All functions, while they are prepared and written | `update`. A layout depends on the type alone |
| `cache` of `ShapeCtx` in `backend/runtime_ownership` | All functions | `update`. A shape depends on the type alone, since a record that contains itself holds nothing |
| `parts` of `Sources` in `codegen/debug_lines` | All functions | `update`. It has the functions of a file, which depend on the file alone |
| The registry of files in `codegen/debug_lines` | All functions read it | Complete before the first run |
| What the language server knows of its progress (`progress_sink`) | All files that are read | It only decides whether a message is shown again. A lost entry is one message more |
| `wanted_round` of the language server | All files that are read | Runs only read it. If one sees the old number, it reads one file more |

All others belong to one function, one file, one module or one run, and are made there: `next_expr_id` of the parser, `next`, `room` and `types` in `opt/inline`, `opt/module_vars` and `opt/value_at_end`, `retire_funcs` in
`backend/runtime_ownership`, `used` in `unused_imports`. Those in `base_env` and `opt/defer_elim` are used by steps that are not divided.

`Buffer` is not a cell, but tasks also share the memory that buffers come from, when they write the bytes of functions. This is up to the runtime.

`tools/native/parts_check.py` ends turns at random places inside of all this. With `--mistakes` it takes a thing, or keeps a result, in two steps instead of one `update`, and a seed has to notice it. A lost entry in
one of the caches cannot be seen there, which is the point.

## Checking types

A **unit** is a module, or several that import each other. It is checked in one piece, as soon as all that it imports is finished.

A module can not start earlier: besides signatures, an interface has result types and types of values that nobody wrote, and what a function needs of its type parameters. All these come from bodies.

`Unit` in `query/unit.tw` has everything that the result depends on: the files of the members, the interfaces that they import, the builtins, and what is known from before. `check_unit` changes nothing. What is new comes back in the
`UnitResult`: errors, interfaces and changes of the store. `analyze.add_unit` puts the results together in the order of the units, which follows from the order of the imports alone.

What depended on the order of the modules before:

| What | Now |
| --- | --- |
| Ids of types, which the resolver gave out on its way | One walk over the syntax trees gives them out before, in the order of the units. The numbers are the same as before |
| Every module started with the types of all modules before it | It starts with the builtins, and gets the types that come with the interfaces that it imports. An interface is complete: it has all types that a value from this module can lead to, with the name that their own module gives them |
| A result type that nobody wrote, in a cycle, could be a type that only another member imports | Before their bodies are checked, the members tell each other the types that they know |
| Whether a module before has a method with the same name on the same type | Asked where the results are put together, since only there all modules are known. If there is such an error, the units that import this one are checked again without it, which ends at once |
| One store that was handed on, with counts of what was found in it | A unit only reads the store. Its changes are made in the order of the units |
| Messages, lints, times, order of modules | Put together in the order of the units |
| Whether an analysis is outdated | Each task asks before it starts a unit. What was finished is kept |

No message has changed, although a module knows fewer types now. Two things in the language server see it: completion of all variants, and the search for a declaration when nothing better is known, only find types that the module
can reach.

**Reusing results.** `Unit.key` stands for the sources and the interfaces of the imports. The types of the program and the check of methods were inputs that it did not have. Now it has all, which is what storing results
on disk needs. A module with a method on a type of another one could never be kept before, and now it is. Ids of types mean something in one program only. Since they are given out in one place, a stored result can get
those of its program by the path and the name of a type.

The resolver can still give types other ids when it imports them (`plan_export_type_ids`). Only tests that resolve modules by hand, without the walk, need that.

### By function, later

Only for a module that has nothing open once its results and top-level statements are settled. Then a body only adds: types of expressions by id, method calls, messages, and numbers for type variables that no other body
sees. Each body starts from the same state, and what it adds is put together in order. A module with something open has one run with all its bodies, so there is no second path. This is what would make the chain
below shorter: if the work on `checker.tw` were divided evenly, the limit would be about 8 instead of 4.9. It changes much of the checker, so it should wait until the first part has been measured.

## A shorter longest chain

The first of these three is done. The second waits until somebody works on the checker anyway, and the third is not worth it.

With any number of tasks, checking `boot/` cannot be faster than the longest chain of units that need each other. The numbers are for the three below, each with those before it, by the number of expressions with a type,
which is close to the work of the checker:

| | Longest chain | 4 tasks | 8 tasks | any number |
| --- | --- | --- | --- | --- |
| Before | 54,700 of 275,000 | 4.0 | 5.0 | 5.0 |
| 1. Types apart from the code (now) | 46,100 | 4.0 | 6.0 | 6.0 |
| 2. `checker.tw` in layers | 42,900 | 4.0 | 6.4 | 6.4 |
| 3. Its core divided too | 37,600 | 4.0 | 7.3 | 7.3 |

**Lowering is not in the chain.** A module is lowered by the task that has checked it, but those that import it go on before that (`parts.after_with_rest`). Counted in millions of instructions, of 9,340 for checking and lowering:

| | Longest chain | 4 tasks | 8 tasks |
| --- | --- | --- | --- |
| Those that import a module wait for both | 1,324 | 3.7 | 5.3 |
| All modules are lowered after the last check | 1,134 | 3.7 | 5.7 |
| Lowering is the rest of the check (now) | 998 | 3.8 | 6.2 |

The second way also has to keep the types and environments of all modules until then.

**1. Types apart from the code.** Most modules after the checker need no function of it, only the type `CheckResult`. The checker itself needs only the type `LintFinding`. So `check_result.tw` has `CheckResult` and the types in
it, and `lint_finding.tw` has `LintFinding`. Only `query/stage_runner.tw` and `query/cycle_check.tw` wait for the checker, lowering and `lint.tw` do not. A module that needs a type of a large module, and none of its functions, is the
thing to look for if the chain grows again.

**2. `checker.tw` in layers.** Its functions form these groups. A layer needs those above it, and the modules in one layer do not need each other:

| Layer | Modules | Share of the file |
| --- | --- | --- |
| 1 | `infer_context`: the state of a check, type variables, `unify`, reporting | 10% |
| 2 | `contract_proofs` (14%), `coverage` of `case` (2%), `endings`: what never gives a value (2%), `names_and_variants` (7%) | 25% |
| 3 | `expressions`: checking and synthesis. It is one circle, since every form of an expression contains others | 38% |
| 4 | `open_types`: settling what is not known at the end of a body | 14% |
| 5 | `function_results`, `cycle_results`, `top_level` side by side, then `checker` with `check` | 13% |

It gains little, because layer 3 is large and all others come before or after it. It is worth doing for the reader, not for the time.

**3. The core divided.** The circle can only be cut if calls, operators, data (records, fields, tuples, indices) and control flow (`if`, `case`, loops, patterns) get the functions that check an inner expression as values, in a record in the state of the
check. That is how the language wants capabilities to be passed, but each inner expression is then checked by a call through a closure, which costs instructions in every build. It should be measured before anybody decides. Checking by
function, see above, would also divide the core, without that cost and also in programs of others.

A thing to know for 2 and 3: `ctx.synth(e)` finds only methods of the module that has the type. Functions in other modules are called as `synth(ctx, e)`, or each module has its own alias of the type.

## Steps

1. Ids of types before checking. The compiler stays the same byte for byte
2. Types that a unit starts with, and the check of methods, with tests that a module beside it changes nothing
3. A unit as a function of its inputs, with one task
4. `parts.after`, and the units in it. Tests: a program with a cycle, a module that everybody uses, two modules with errors, one that depends on one with errors, and two with the same method. The same with 1, 2 and 7 tasks,
   backwards, and with random turns

## What is left, by weight

Counted by `tools/native/phase_count.py`, not timed: a native compiler builds `boot/`, and its clock gives the instructions that the process has retired. Each division is cut as for 8 tasks, and the
runs are done one after the other. What 4 and 8 tasks would need is simulated from the count of each run. Work of the collector is counted apart. It leaves out what several cores cost by themselves:
waiting for memory, locks and slower cores.

The third and fourth column say how many times as fast the phase gets, and the last two how much of the longest chain it is with 8 tasks.

| Phase | Not divided | 4 tasks | 8 tasks | Chain for Wasm | Chain for C |
| --- | --- | --- | --- | --- | --- |
| Reading, checking types, Core | Nearly nothing. The longest chain of modules is the limit | 3.4 | 4.8 | 26% | 17% |
| Linking Core | Tables of names and methods. The branch `short-lives` leaves most of them out | 1.3 | 1.4 | 11% | 7% |
| Versions of generic functions, ANF | | 2.6 | 3.7 | 3% | 2% |
| Optimizing | | 3.7 | 6.2 | 12% | 9% |
| Regions, closures, preparing | | 3.5 | 5.5 | 4% | 2% |
| Ownership | Little, but a few functions are very large | 3.0 | 4.0 | 13% | 9% |
| Verifying, planning types | Registering types | 3.2 | 4.8 | 6% | 4% |
| Instructions | | 3.6 | 6.3 | 5% | 3% |
| Linking | | 2.9 | 4.0 | 8% | 6% |
| Check of the stack | | 3.2 | 4.7 | 1% | 0% |
| Bytes of Wasm | A quarter: the order of types, positions, tables of indices | 2.3 | 2.8 | 10% | |
| C | A tenth, in many small pieces: ids of types, the graph of calls, files, positions | 3.1 | 4.4 | | 33% |
| **All without the collector** | | **3.0** | **4.3** (C 4.2) | | |
| **All, with a collector that divides its work as well** | At best, since marking on several threads is not that good | **3.2** (C 3.1) | **4.6** | | |

Before writing was divided further, it was 3.8 for Wasm and 3.4 for C with 8 tasks.

Nothing large is undivided any more, except for the chain of modules, see above. What comes next has several small pieces, of which each is about a hundredth of the chain:

1. **The compiled collector beside a program in C.** It is the same C for all programs, and is made again in each native build. The table does not have it, since `phase_count.py` puts it into the rest.
2. **Ids of types, and the graph of calls in C.**
3. **Positions:** they are found in tasks, but numbered again and written by one.

## Steps

1. Ids of types before checking. The compiler stays the same byte for byte
2. Types that a unit starts with, and the check of methods, with tests that a module beside it changes nothing
3. A unit as a function of its inputs, with one task
4. `parts.after`, and the units in it. Tests: a program with a cycle, a module that everybody uses, two modules with errors, one that depends on one with errors, and two with the same method. The same with 1, 2 and 7 tasks,
   backwards, and with random turns

## What is left, by weight

Counted, not timed: a native compiler builds `boot/`, and its clock gives the instructions that the process has retired. Each division is cut as for 8 tasks, and the
runs are done one after the other. What 4 and 8 tasks would need is simulated from the count of each run. Work of the collector is counted apart. It leaves out what several cores cost by themselves:
waiting for memory, locks and slower cores.

| Phase | Share for Wasm | Share for C | 4 tasks | 8 tasks | Not divided |
| --- | --- | --- | --- | --- | --- |
| Reading, checking types, Core | 28% | 19% | 3.3 | 4.8 | Nearly nothing. The longest chain of modules is the limit |
| Linking Core | 3% | 2% | 1.1 | 1.1 | Nearly all of it: tables of names |
| Versions of generic functions, ANF | 2% | 2% | 2.7 | 3.7 | |
| Optimizing | 18% | 12% | 3.7 | 5.7 | |
| Regions, closures, preparing | 5% | 3% | 3.4 | 5.2 | |
| Ownership | 12% | 8% | 2.8 | 3.6 | Little, but a few functions are very large |
| Verifying, planning types | 6% | 4% | 3.1 | 4.5 | Registering types |
| Instructions | 7% | 5% | 3.6 | 5.8 | |
| Linking | 7% | 5% | 2.8 | 3.9 | |
| Check of the stack | 1% | 0% | 3.0 | 4.3 | |
| Bytes of Wasm | 10% | | 1.8 | 2.0 | 40% of it: the small sections, and names and positions |
| C | | 37% | 2.3 | 2.9 | 22% of it: circles of calls, the tables of the program, what comes after the functions |
| **All without the collector** | | | **2.8** (C 2.6) | **3.8** (C 3.4) | |
| **All, if the collector works alone** | | | **2.1** (C 2.0) | **2.5** (C 2.3) | The collector is a fifth of a build |

So in this order:

1. **The collector,** which is a matter of the runtime. While it marks in one thread and all others wait, no division gets a build beyond about 2.5 times as fast.
2. **What is not divided in writing C** and in **the bytes of Wasm.** The first piece is done: circles of calls are found with numbers instead of names, and those of the whole program only once.
3. **Linking Core.**
4. **Very large functions:** they are the longest runs of ownership and of writing C. A run should be cut by the size of its functions, and not only by their number.
5. The chain of modules, see above.

## Steps

- [x] 1. The map, and one place that divides work
- [x] 2. Optimize, prepare and write functions, for Wasm, WAT and C
- [x] 3. Read and parse files, in waves
- [x] 4. Checked modules to Core, linking them, and versions of generic functions
- [x] 5. Check types, by module
- [x] 5a. Types apart from the code, for a shorter longest chain
- [x] 5b. What is left, by weight
- [x] 6. The number of tasks from the library: `Task.parallelism()`

## Tests

- `parts_suite`: dividing itself. `parts_turns_suite`: that several tasks really share the work, and that runs can finish in another order.
- `parts_output_suite`: a program with at least two functions for whatever is named or numbered once for the whole program gives the same WAT, Wasm and C with 1, 2 and 7 tasks, and with runs
  that finish backwards. If many functions have a fault, the first one is reported. Another test says which steps are divided, since a step that one task does alone gives the right output too.
- `files_in_parts_suite`: a program with files that several others use, files that use each other and files with errors, some of them used from nearby and from far away. The modules, their order and ids and the messages are the
  same, reading and parsing are divided, and an outdated search ends. It also makes a program of several modules.
- `module_environment_suite`: what a module knows follows from its imports alone, also in messages.
- `modules_in_parts_suite`: programs with cycles, with a module that everybody uses, with errors in several modules, with modules that need those, and with methods that several modules have. The messages, their order, ids of types,
  interfaces and what is stored are the same, from nothing and after a change in each of the modules. An outdated check keeps what is finished.
- `boot/tests/broken_modules.tw`: writes the messages of many programs that are almost right, each made from a real one with a few names or literals replaced. With several tasks, or with another compiler, they have to be
  the same. It is not in the suite.
- `tools/native/parts_check.py`: the same natively, with turns that end in random places, for many seeds. One seed also runs with checks of types and owners, which make the suites many times slower. With `--mistakes` it
  builds mistakes into `dividing.tw`, a small program with the suite about dividing work only. With `--large` also the next one.
- `boot/tests/large_in_parts.tw`: the compiler itself, compiled in several tasks. It takes minutes, so it is not in the suite.
- `make parts-mistakes` builds deliberate mistakes into the compiler. The suites have to notice each.

## Gates

- A build with one part needs no more instructions or objects than before.
- The compiler makes the same bytes of the same source.

## Faults inside of the compiler

An error in a program is a value, and the first one in order is reported. A fault of the compiler itself ends it where it is found. With several cores the one that is found first is
shown, so if there are several, it can be another one each time. The checks of the finished program do give the first one in order.
