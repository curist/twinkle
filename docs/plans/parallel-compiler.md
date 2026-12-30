# Plan: the compiler works in several tasks

The compiler divides its work into about as many parts as tasks can run at once. A native `twk` then uses all cores, as soon as the scheduler for several cores is there. Until then the tasks
take turns on one core, which is enough to build this and to show that it is right. The reasons are in [native-speed.md](native-speed.md#the-compiler-and-the-test-runner).

## Rules

- **One compiler with one path.** Nothing asks whether it runs natively or on V8. How many tasks can run at once is one number in `boot/compiler/parts.tw`. It is 1 until the library can tell,
  and tests set it. With 1 no task is started, and all is done in one part.
- **The output does not depend on the number,** nor on which task finishes first: the same bytes, and the same messages in the same order.
- **What is done for a function depends on that function and on tables that are finished.** It gives out no numbers of the whole program. Whoever puts the parts together does that, in the order of the
  functions. The same is needed to keep results for each function from one build to the next ([per-module-compilation.md](per-module-compilation.md)).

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

### Reading, checking, linking modules

Not divided yet. What is known so far:

| Step | Reads besides its file or function | Counts, collects, caches |
| --- | --- | --- |
| Parser | | Ids of expressions, by file |
| Files | | Ids of files, in the order in which imports are found |
| Resolver | Exports of the modules that are used | Ids of types, in the order of the modules |
| Checker | Exports of other modules. Within a module: signatures, **and types that nobody wrote**, see below | Type variables, numbered through the module. Types of expressions. Messages |
| Checked module to Core | Exports | Ids of variables and functions, by module |
| Linking modules (`core_linker`) | All modules | Ids of globals and functions |
| Generic functions (`monomorphize`) | | Ids of versions, in the order of the search. The last pass over calls takes one function at a time |

Files are found in depth-first order: a module, then the first of its imports with all that this one uses. The order of modules, their ids and the messages follow from it. If files are parsed in waves, that order
has to be made from the finished parts.

**What the checker needs of a module.** It is not only signatures. `checker.check` keeps one set of equations between types for the whole module, and goes through the bodies one after
the other. So a body can tell a type that another one uses:

- the result of a function without a written result type. Functions that call each other in a circle are solved together, also across the modules of an import cycle
- the type of a module variable whose first value leaves it open, such as `[]`
- operators, integer literals and short forms such as `.None` that wait for such a type. All bodies are checked again while there are errors and more is known each time

Most modules have none of these open once their results and top-level statements are settled. Then a body only adds: types of expressions by their id, method calls, messages, and numbers for type variables that no other
body sees. So there are two ways to divide, and both can be used:

- **By module:** modules that do not import each other, directly or not, can be checked at the same time. They get ids of types in the order of the modules, so these have to be given out before, or changed when the parts are put
  together
- **By function,** if nothing is open: each body starts from the same state of the module, and what it adds is put together in order. A module with something open is checked as now, which is not a second
  path but one run that has all its bodies

## Steps

- [x] 1. The map, and one place that divides work
- [x] 2. Optimize, prepare and write functions, for Wasm, WAT and C
- [ ] 3. Read and parse files side by side. The parser depends on the file and its id alone. Ids of files are given out in the order in which imports are found, which one place does: a wave of files is
  parsed, then their imports in order are the next wave
- [ ] 4. Check types: first complete the map of what a body needs of its module. If that is much, a proposal instead of code
- [ ] 5. Checked modules to Core, and the last pass over generic functions. Both already take one module or function at a time
- [ ] 6. The number of tasks from the library, once the scheduler offers it

## Tests

- `parts_suite`: dividing itself. `parts_turns_suite`: that several tasks really share the work, and that runs can finish in another order.
- `parts_output_suite`: a program with at least two functions for whatever is named or numbered once for the whole program gives the same WAT, Wasm and C with 1, 2 and 7 tasks, and with runs
  that finish backwards. If many functions have a fault, the first one is reported. Another test says which steps are divided, since a step that one task does alone gives the right output too.
- `tools/native/parts_check.py`: the same natively, with turns that end in random places, for many seeds. With `--large` also the next one.
- `boot/tests/large_in_parts.tw`: the compiler itself, compiled in several tasks. It takes minutes, so it is not in the suite.
- `make parts-mistakes` builds deliberate mistakes into the compiler. The suites have to notice each.

## Gates

- A build with one part needs no more instructions or objects than before.
- The compiler makes the same bytes of the same source.

## Faults inside of the compiler

An error in a program is a value, and the first one in order is reported. A fault of the compiler itself ends it where it is found. With several cores the one that is found first is
shown, so if there are several, it can be another one each time. The checks of the finished program do give the first one in order.
