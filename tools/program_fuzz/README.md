# Random programs

Generators of small Twinkle programs whose outcome is known without the compiler: what they
print, how they end, or that they must be rejected. `run.py` compiles and runs them and
compares. Nothing looks at generated code, so the checks stay valid when the compiler does the
same thing in another way.

```bash
make fuzz                                              # a minute, new seeds each time
make fuzz FUZZ_FLAGS="--seconds 600"                   # longer
python3 tools/program_fuzz/run.py values order --seconds 120
python3 tools/program_fuzz/run.py --formatted patterns  # and each program formatted by twk fmt
python3 tools/program_fuzz/run.py --help
```

`make fuzz` uses the compiler in `target/boot.wasm`, on Node. It is not part of `make test`.

With `--formatted`, `twk fmt` formats each program that is valid. The result must do the
same, and formatting it once more must not change it. `make fuzz` does that for a short time too.

| Generator | Covers | What the outcome is compared with |
|---|---|---|
| `values` | updates of vectors, records and dicts that share parts under several names, through helpers, loops and branches | a model with values that cannot change |
| `closures` | captured variables, variables of the top level read by functions, `defer` | the same |
| `order` | operands, arguments and update targets that change the variables beside them, or wait while another task does | the same |
| `exits` | `return`, `break`, `continue` and `error` in the place of a value, code that nothing reaches | the same |
| `inference` | operators on values whose type is told later; functions without a result annotation, used at several types | the program with annotations; a known output |
| `modules` | functions without annotations spread over an import cycle; names that several modules or the prelude have, variables named like a module | the same functions in one module; the name rules of the specification |
| `equality` | `==`, `!=` and `eq` on nested types with an own `eq`, NaN, cells and shared parts | a model of the types |
| `keys` | generic functions that use their type parameters as keys, directly, through each other and through `eq` and `to_string` | a model that follows every function with every type it is used at |
| `tasks` | tasks, channels, failures and deadlocks | a model of the scheduler |
| `turns` | tasks that calculate for long, with results that do not depend on who has the turn when. `tools/native/turn_check.py` runs them with many seeds for the turns | the same calculations in Python |
| `vectors` | vectors of `Int`, `Float`, `Bool`, `Byte` and a record that move between variables, records, enums, tuples, closures and helpers of one module, and several versions made from one by appending, or kept while the vector is used as a stack | a model with values that cannot change |
| `vector_flows` | the same vectors passed through another module: generic functions, cells, dicts, tasks, old versions beside updated ones | the same statements in Python |
| `large_vectors` | slices, joins, updates and pushes and pops of vectors with up to some ten thousand elements, whose old versions are kept and used again, in many programs mostly by appending to them | lists in Python |
| `vector_versions` | vectors of strings, records, options and vectors whose versions go apart by an element at a time, in variables, record fields, tuples, helpers, closures, a list and loops, near the lengths at which the tail is full or the tree gets another level | lists in Python |
| `decided` | conditions that the compiler can decide, in long chains, with branches, loops and matches that are never reached or never left | the same statements in Python |
| `index_writes` | generic functions that assign through `IndexRead` and `IndexWrite`, with vectors and with a type that logs each call | a model; a function with concrete types |
| `captures` | closures that capture vectors, records and closures, and update what they captured; several reads of one vector in a row, after branches and in `defer` | the same statements in Python |
| `dicts` | dicts from empty to some thousand entries under several names, in records, vectors, enums, cells, closures, tasks and other dicts, updated in turn, also while a loop goes over them | the same operations on dicts in Python that are never changed |
| `function_values` | functions of every kind as values, sent through each place that a value can take | a model |
| `options` | options and results of random types that functions take, return, leave early with and keep in records, vectors, cells and closures, called directly, last, as values and through variables of the program | the same functions in Python |
| `iterators` | loops and `collect` over iterators and chains of them, with states and values of several types, left early, used again, and with step functions that print or fail | an iterator in Python whose state cannot change |
| `patterns` | `case` with nested patterns over enums, generic and recursive ones, options, results, tuples and literals, with `Void` payloads that are left out, and the same with an arm or a payload missing | the patterns in Python; the ones with something missing must be rejected |
| `records` | small records made in straight code, branches, loops and recursions, read field by field, updated, compared, kept on some paths only; fields made from variables that change later, or that take each other's place; functions that only use the fields of their records and call themselves with new records, with the same ones, or both, and may use them whole where the recursion ends; functions that return a new record on every way, also from each other, and callers that read, keep or ignore it; NaN and types with an own `eq` | the same statements in Python, where a record is one object as long as nothing makes it anew |
| `small_helpers` | many small functions with branches, `return`, `try`, `defer` and errors, called in loops, by each other and leading back to their caller; `x = f(x)` with records, vectors and dicts whose old versions are kept; records with NaN | the same functions in Python |
| `one_field` | records with one field around numbers, text, NaN, nothing, functions, vectors, options, enums and other such records, generic ones and some that contain themselves, with the same names in several modules and an own `eq`, `compare` or `to_string`; updated, compared, sorted and sent through helpers, recursion, closures, cells and tasks | values in Python that cannot change |
| `dropped` | values of every type at the end of functions and closures that return `Void`, in arms and branches of statements, loops and `defer`, some of which leave instead | the same statements in Python |

## A failure

The runner prints the generator, the seed and the first difference, and keeps the program in
`target/program_fuzz/GENERATOR/SEED/N/`, with the whole outcome in `failure.txt`. `N` counts
the forms of one program. The exit code is 1 if anything failed.

With `TWINKLE_ALWAYS_COPY=1` no vector and no dict takes an update in place. A failure that is gone
then comes from an alias that the compiler did not mark.

A seed always gives the same programs, until a generator is changed:

```bash
python3 tools/program_fuzz/run.py closures --seed 1234 --count 1
python3 tools/program_fuzz/run.py closures --seed 1234 --write        # only write the program
python3 tools/program_fuzz/run.py closures --seed 1234 --count 1 --compiler /path/to/an/older/twk
```

To reduce a program, delete statements as long as the difference stays. When the bug is fixed,
add the small program to the test suite.

An internal error, an invalid module, a trap that the program does not ask for and a program
that does not end in `--limit` seconds are failures whatever is expected. So is error output
besides warnings and the one error that ends a program.

A program that the compiler rejects is a failure, unless the generator put a mistake into it.
The summary counts the seeds of the second kind as rejected as they should be. So a generator
must know which of its programs are valid, and must not call a program valid that the
specification allows the compiler to reject. For example, only printing and comparing are
certain to accept a value of the type `Never`.

## Rules that are not in the specification

Some models follow what the runtime does where `docs/spec.md` is silent. If one of these
changes on purpose, change the model:

- `tasks`: tasks that can go on take turns in the order in which they became ready. A deadlock
  has one of two messages, depending on whether a task waits for a channel. An error at the top
  level ends the program at once. If tasks have failed that nothing awaited, the program ends
  with the message of the one that was started first.
- `records`: a record stays the same object when it is assigned, passed, returned, captured or put
  into a field, an option, a vector, a dict or a cell and read again. A literal and an update
  always give a new one. `==` shows this if a record holds a NaN. `docs/contracts.md` leaves open
  how often an own `eq` is called and in which order parts are compared, so no `eq` prints anything.
- Division rounds toward zero and `%` has the sign of its left operand. The messages for a
  divisor of zero, and for the smallest `Int` divided by -1, are those of the engine.

## Adding a generator

A generator is a module with a function `generate(seed)` that returns a list of `Program`
(`case.py`): the files, and the wanted `Ran(printed, error)` or `Rejected()`. If the output is
not known, the first program wants `Valid(..)`: it must be accepted, print a first and a last
line, and may only end with the errors named there. A program without a wanted outcome must do
the same as the first one of the list. Add its name to `GENERATORS`
in `run.py`. All randomness must come from `random.Random(seed)`, and nothing may depend on the
order of a `set`.

`captures` and `vector_flows` write each statement twice, for Twinkle and for Python, and run
the second text to get the output.

`language.py` generates statements and expressions together with their meaning. `values`,
`closures`, `order`, `exits` and `dropped` only choose how often each form occurs and add a few. A new form
is a method that returns the text and a Python function that does the same.

A generator is worth keeping if it finds a bug that is known. Run it with a compiler from
before the fix, or take the fix out.

`record_mistakes.py` does it without a compiler: it puts mistakes into the models of `records`, such
as a field that is read from a variable with another value by now, or a record that is made a second
time, and checks that enough of the programs print something else then. `make fuzz` runs it too.
`--show KIND` prints a model with such a mistake. `make records-in-variables-mistakes` puts mistakes
into the compiler itself, and checks that its suites notice them. `make record-parameters-mistakes` does
the same for functions that take the fields of a record, and `make record-results-mistakes` for those
that return them. `make value-discarding-mistakes` does it for values that are dropped.

`object_counts.py` compares two compilers by the number of objects that the programs make when they
run. A program can print the right thing and still make a record too often, or copy a vector that
could have been updated in place. Times and random numbers are the same in every run:

```bash
python3 tools/program_fuzz/object_counts.py old/boot.wasm target/boot.wasm records --count 100
```

## Edits in the language server

`tools/edit_fuzz/run.py` has the same purpose for the language server. It makes a random series
of edits, to generated projects with import cycles or with `--real FILE` to a copy of a module of
the compiler, and compares one server that sees all of them with a new server after each edit:
the errors shown, and the answers to requests at random names.
