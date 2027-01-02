# Twinkle Documentation

## Language

- [spec.md](spec.md) — Language specification (canonical reference)
- [projects.md](projects.md) — Guide: `twinkle.toml`, and how to run tests
- [API.md](API.md) — Built-in and standard-library API reference
- [library-style.md](library-style.md) — Names of parameters, for everybody who writes a library
- [calling-c.md](calling-c.md) — Guide: how to use a C library in a native program
- [contracts.md](contracts.md) — Builtin contract reference (`Stringify`, `Eq`, `Ord`, `Concat`)
- [grammar.ebnf](grammar.ebnf) — Formal grammar

## Design

Language design notes, rationale, and open questions.

- [module.md](design/module.md) — Module system design (imports, resolution, aliasing, re-exports)
- [compiler-architecture.md](design/compiler-architecture.md) — Compiler pipeline, architecture principles, and repository layout
- [records.md](design/records.md) — Nominal record types
- [dict-hash.md](design/dict-hash.md) — How dicts hash their keys, and why nobody can choose keys that make them slow
- [values-in-parts.md](design/values-in-parts.md) — How `Option` and `Result` are passed without an object
- [vector-tails.md](design/vector-tails.md) — How versions of a vector share the room behind their last element
- [native-backend.md](design/native-backend.md) — Exploration of native programs through C: objects, garbage collection, calling C, and in which order
- [Native compiler experiments](design/native-policies.md) — Research brief, [experiments with the pipeline](design/native-policies.md#experimenting-with-the-pipeline), comparison with LLVM `-O2` and criteria for integrating a result
- [Generations of compiler experiments](design/native-generations.md) — How fresh sessions inherit code and evidence, compare candidates and choose the next starting commit
- [running-from-memory.md](design/running-from-memory.md) — How the native `twk` will run programs and tests with its own machine code, without a C compiler: handing over the code, the runtime inside of `twk`, what still goes through C, steps, tests
- [parallel-tasks.md](design/parallel-tasks.md) — How native programs can run tasks on several cores: alternatives, measurements, proposed text for the specification
- [moving-objects.md](design/moving-objects.md) — Why a native program with free memory could run out of it, how objects move then, who may hold an address, tests
- [idle-memory.md](design/idle-memory.md) — How a native program that waits collects and gives memory back, when it is worth it, how work that arrives ends it, tests
- [parallel-marking.md](design/parallel-marking.md) — How the threads that stand still during a collection help to mark: measurements, handing over work, the end, tests
- [traits.md](design/traits.md) — Why no traits; records-of-functions instead
- [iterator.md](design/iterator.md) — Iterator design
- [defer.md](design/defer.md) — `defer` semantics
- [resources.md](design/resources.md) — Scopes own resources, values provide access. A proposal for local reasoning about cleanup
- [resource-experiment.md](design/resource-experiment.md) — Permissive compiler experiments, runnable comparisons and counterexamples
- [resource-scenarios.md](design/resource-scenarios.md) — Everyday programs and tradeoffs for comparing resource rules
- [immutability.md](design/immutability.md) — Immutability and explicit state
- [stdlib.md](design/stdlib.md) — Standard library API design
- [dates.md](design/dates.md) — Moments, days and times of day: `@std.timestamp`, `@std.date` and `@std.time_of_day` (first draft)
- [web.md](design/web.md) — HTTP server and client: the `@std.http` contract, middleware and dependencies, HTML as values
- [api-conventions.md](design/api-conventions.md) — Naming and return-type conventions (Option/Result/trap, unwrap/must/_unsafe)
- [named-arguments.md](design/named-arguments.md) — Names of arguments at the call, default values for fields of records, and why there is no row polymorphism: what others do, rules, steps, questions
- [integer-overflow.md](design/integer-overflow.md) — What happens when a number does not fit an `Int`: why to stop, the alternatives, which of our code wraps, how to check it on Wasm, in C and in machine code
- [enums.md](design/enums.md) — Proposal: when a `case` may end in `_`, when to write out the variants, and why one flat enum with a sorting function is mostly better than nested ones
- [contracts.md](design/contracts.md) — Contract-system design rationale and non-goals
- [bytes.md](design/bytes.md) — How `Vector<Byte>`, `String` and `Buffer` store bytes, and what a conversion costs
- [stringify-vector.md](design/stringify-vector.md) — Historical plan for `Vector<T>` stringification under the earlier `Stringify` design

## Open Questions

- [open-questions.md](open-questions.md) — Unresolved design concerns and discussion items

## Compiler Internals

Implementation details for compiler and runtime contributors.

- [ir.md](internals/ir.md) — Core IR and ANF IR specification
- [host-abi.md](internals/host-abi.md) — Host import contract (what Wasmtime/browser/Node.js must provide)
- [persistent-runtime.md](internals/persistent-runtime.md) — Backend-agnostic runtime surface for immutable data operations
- [query-pipeline.md](internals/query-pipeline.md) — Refactoring the pipeline into pure per-stage functions (for LSP, testing, self-hosting)
- [tooling.md](internals/tooling.md) — Design for formatter, linter, and LSP (`twk fmt`, `twk lint`, etc.)
- [test-plan.md](internals/test-plan.md) — Testing methodology across all compiler stages and runtimes

## Plans

Implementation plans and stage breakdowns — see [plans/README.md](plans/README.md).
