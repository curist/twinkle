# Plan: the compiler works in several tasks

The compiler divides its work into about as many parts as tasks can run at once. A native `twk` then uses all cores, as soon as the scheduler for several cores is there. Until then the tasks
take turns on one core, which is enough to build this and to show that it is right. The reasons are in [native-speed.md](native-speed.md#the-compiler-and-the-test-runner).

## Rules

- **One compiler with one path.** Nothing asks whether it runs natively or on V8. How many tasks can run at once is one number in `boot/compiler/parts.tw`. It is 1 until the library can tell,
  and tests set it. With 1 no task is started, and all is done in one part.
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

There are more runs than tasks, since functions differ a lot in size: a task that is done takes the next run.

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
| C: signatures, circles of calls, checks | All signatures | Which functions are used as values | Finding is divided. Solving is not |
| C: bodies, texts of the files | Names, signatures | What a body mentions | Done |

Not divided: the sections of names and positions as bytes, indices, types, strings, and the file for the whole C program.

### Reading files, and modules to Core

| Step | Reads besides its file, module or function | Counts, collects, caches | |
| --- | --- | --- | --- |
| Files (`query/files`) | | Ids of files. The store of what is known from before | Done, in waves: all that one wave imports is the next one. Ids are given out between the divided steps |
| Parser | The id of its file | Ids of expressions, by file | Done |
| Order of the modules (`analyze.discover_closure`) | All files | A module, then the first of its imports with all that this one uses. Messages follow it, and a file that cannot be read is an error at its first import in this order | Not divided. Made from the finished files |
| Resolver, checker | See [the proposal](#proposal-checking-types) | | Not divided |
| Checked module to Core (`lowered_modules`) | Interfaces of its imports | Ids of variables, **from one function to the next** in a module, and of functions | Done, by module. By function it would need ids for each function |
| Linking modules (`core_linker`) | All modules | Ids of globals and functions, given out first | New ids in bodies and following references are divided. The tables of names are not |
| Generic functions (`monomorphize`) | All functions | Ids of versions, in the order in which they are needed | Done, in waves: ids are given out between them, in the same order as before |

## Cells that several tasks can reach

With several cores, a `get` and a `set` later can lose what another task did in between. So each cell that tasks share is either changed with `update`, which loses nothing, or only remembers what follows from its key alone.
Then a lost entry is just computed again. (`update` is used for these too.)

| Cell | Who reaches it | Why it is right |
| --- | --- | --- |
| `setting` in `parts` | All runs read it | Only tests set it, while no run is going on |
| `next` and `done` in `parts` | The tasks of one division | `update`. Each run has its own place in `done`, and the results are used after all tasks have ended |
| `layouts` in `backend/context` | All functions, while they are prepared and written | `update`. A layout depends on the type alone |
| `cache` of `ShapeCtx` in `backend/runtime_ownership` | All functions | `update`. A shape depends on the type alone, since a record that contains itself holds nothing |
| `parts` of `Sources` in `codegen/debug_lines` | All functions | `update`. It has the functions of a file, which depend on the file alone |
| The registry of files in `codegen/debug_lines` | All functions read it | Complete before the first run |
| What the language server knows of its progress (`progress_sink`) | All files that are read | It only decides whether a message is shown again. A lost entry is one message more |
| `wanted_round` of the language server | All files that are read | Runs only read it. If one sees the old number, it reads one file more |

All others belong to one function, one file or one run, and are made there: `next_expr_id` of the parser, `next`, `room` and `types` in `opt/inline`, `opt/module_vars` and `opt/value_at_end`, `retire_funcs` in
`backend/runtime_ownership`. Those in `base_env`, `opt/defer_elim` and `unused_imports` are used by steps that are not divided.

`Buffer` is not a cell, but tasks also share the memory that buffers come from, when they write the bytes of functions. This is up to the runtime.

`tools/native/parts_check.py` ends turns at random places inside of all this. With `--mistakes` it takes a run, or keeps a result, in two steps instead of one `update`, and a seed has to notice it. A lost entry in
one of the caches cannot be seen there, which is the point.

## Proposal: checking types

Only a proposal, there is no code for it.

### What the checker needs

**Of other modules:** the finished interfaces of all that a module imports. Besides signatures these have result types and types of values that nobody wrote, and what a function needs of its type parameters, all of which
come from bodies. So a module can only start when its imports are checked. Modules that import each other are one unit, as now.

**Within a module:** `checker.check` keeps one set of equations between types for the whole module, and goes through the bodies one after the other. A body can tell a type that another one uses:

- the result of a function without a written result type
- the type of a module variable whose first value leaves it open, such as `[]`
- operators, integer literals and short forms such as `.None` that wait for such a type. All bodies are checked again while there are errors and more is known each time

### By module

A unit starts as soon as all its imports are finished, and the checker stays as it is.

**Not in waves.** The longest chain of imports in `boot/` has more than thirty units, and most waves have few modules or one that is much larger than the others. By the number of expressions with a type, which is close to
the work of the checker, and with the units that have the longest way to the end first:

| Tasks | 2 | 4 | 8 | any number |
| --- | --- | --- | --- | --- |
| Each unit as soon as it can start | 2.0 | 4.0 | 4.9 | 4.9 |
| In waves | 1.8 | 2.4 | 2.5 | 2.5 |

By the size of the source the first row is 2.0, 4.0, 5.4 and 5.5. The limit is the longest chain: `checker.tw` alone is more than a third of it, and `resolver.tw` and `lint.tw` come before it. A smaller `checker.tw` would help
the build of the compiler more than anything here. Programs with modules of even size gain more.

So `parts` needs a second form, for things of which some need others: `parts.after(needs, f)`, where `f` of a thing gets the results of those it needs, and the results come back in order. A task that finishes a unit
takes one that has become ready. With one task the units are done in their order, as now.

### What is hidden today, and what to do

| What | Why it depends on order | Answer |
| --- | --- | --- |
| Ids of types (`type_registry`) | The resolver gives them out while it goes through the modules | **Before checking**, one walk over the syntax trees in the order of the units, with the types of a module as they are written, gives out all ids. That is the order of today, so they are the same numbers. The resolver then only looks them up. It also gives an id to the record inside of a variant such as `Rect(.{ w: Int })`, which the walk has to do in the same way |
| `shared_env`, where every module starts | It has the types of all modules before, not only of those that are imported | Each unit starts with the types of all that it leads to, in the order of the units. What else is there today must not be seen by any message. A test: the same with types that nobody imports |
| Two modules with a method of the same name on a type of a third one (`duplicate_methods`) | Asks all modules before | The check moves to the place where the units are put together, in their order. All modules are finished there. Whoever imports the one with the error must not add messages of its own, as now |
| `state.cache` and its counts | One store that is handed on | A unit gets the entries for its modules and gives back new ones. They are stored in the order of the units |
| Order of modules (`module_order`), messages, lints, timings | Added as each module is finished | Put together in the order of the units |
| Whether an analysis is outdated | Asked before each unit | The same, by each task. What was finished is kept |

**What fixes the order:** the units of `graph_scc.strongly_connected`, which follows from the order of the imports alone. Nothing may ask which one is finished first. An interface is found by the path of its
module, so it does not matter when it came. A unit whose imports have errors is not checked, and the others are, exactly as now.

### Reusing results for each module

A unit already has a key: its sources and the fingerprints of the interfaces it imports (`component_key`), and `published_before` finds what is known for it. "Early cutoff" from the
[notes](../design/separate-compilation-notes.md) works like that in the language server today: if an interface comes out the same, those who import it are not checked again. This proposal keeps the key, and
makes the rest of a unit's input explicit, which is what is missing for storing results on disk:

- `shared_env` is an input that the key does not have. With the types of the imports only, the key is complete
- ids of types mean something in one run only. The walk before checking puts them in one place, where a stored result can get the numbers of this run by the path and name of a type
- a check that asks all modules cannot be stored with one. Today modules with such methods are not kept at all, for that reason. With the check outside of the unit they can be

### By function, later

Only for a module that has nothing open once its results and top-level statements are settled. Then a body only adds: types of expressions by id, method calls, messages, and numbers for type variables that no other body
sees. Each body starts from the same state, and what it adds is put together in order. A module with something open has one run with all its bodies, so there is no second path. This is what would make the chain
above shorter: if the work on `checker.tw` were divided evenly, the limit would be about 8 instead of 4.9. It changes much of the checker, so it should wait until the first part has been measured.

### Steps

1. Ids of types before checking. The compiler stays the same byte for byte
2. Types that a unit starts with, and the check of methods, with tests that a module beside it changes nothing
3. A unit as a function of its inputs, with one task
4. `parts.after`, and the units in it. Tests: a program with a cycle, a module that everybody uses, two modules with errors, one that depends on one with errors, and two with the same method. The same with 1, 2 and 7 tasks,
   backwards, and with random turns

## Steps

- [x] 1. The map, and one place that divides work
- [x] 2. Optimize, prepare and write functions, for Wasm, WAT and C
- [x] 3. Read and parse files, in waves
- [x] 4. Checked modules to Core, linking them, and versions of generic functions
- [ ] 5. Check types, see the proposal
- [ ] 6. The number of tasks from the library, once the scheduler offers it

## Tests

- `parts_suite`: dividing itself. `parts_turns_suite`: that several tasks really share the work, and that runs can finish in another order.
- `parts_output_suite`: a program with at least two functions for whatever is named or numbered once for the whole program gives the same WAT, Wasm and C with 1, 2 and 7 tasks, and with runs
  that finish backwards. If many functions have a fault, the first one is reported. Another test says which steps are divided, since a step that one task does alone gives the right output too.
- `files_in_parts_suite`: a program with files that several others use, files that use each other and files with errors, some of them used from nearby and from far away. The modules, their order and ids and the messages are the
  same, reading and parsing are divided, and an outdated search ends. It also makes a program of several modules.
- `tools/native/parts_check.py`: the same natively, with turns that end in random places, for many seeds. With `--large` also the next one.
- `boot/tests/large_in_parts.tw`: the compiler itself, compiled in several tasks. It takes minutes, so it is not in the suite.
- `make parts-mistakes` builds deliberate mistakes into the compiler. The suites have to notice each.

## Gates

- A build with one part needs no more instructions or objects than before.
- The compiler makes the same bytes of the same source.

## Faults inside of the compiler

An error in a program is a value, and the first one in order is reported. A fault of the compiler itself ends it where it is found. With several cores the one that is found first is
shown, so if there are several, it can be another one each time. The checks of the finished program do give the first one in order.
