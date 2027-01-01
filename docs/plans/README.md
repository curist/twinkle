# Twinkle Implementation Plan

## Goal

Drive Twinkle toward a self-hosted compiler (`twc.wasm`) while keeping stage0
delivery practical and the active plan set actionable.

## Architecture Reference

Architecture details are consolidated in
[docs/design/compiler-architecture.md](../design/compiler-architecture.md):

* goal and high-level pipeline
* runtime/linker and host-interface shape
* design principles
* current repository layout

---

## Plan Lifecycle

To keep this directory actionable:

* `docs/plans/` top level contains active WIP/planned documents.
* completed plans are moved to `docs/plans/archive/`.
* archived stage/history indexes live in [archive/README.md](archive/README.md).

---

**To go on with the present work, begin with [where-we-are.md](where-we-are.md).**

## Active Plan Index

Historical/completed indexes are in [archive/README.md](archive/README.md).

### Performance

Self-hosting is complete. Active performance tracking now lives under one parent
folder, split by outcome: generated-program runtime speed and compiler
throughput.

| Area | Description | Status | Details |
|------|-------------|--------|---------|
| Performance | Track compiled-program runtime performance, compiler performance, vector/order-by work, and dataframe benchmark context | In Progress | [performance/](performance/README.md) |
| AWFY gaps | `towers` and `bounce`, the programs furthest behind Node: what was tried, what is not known, and how to start | Planned | [towers-and-bounce.md](towers-and-bounce.md) |
| Native compiler experiments | Beat LLVM `-O2` while keeping `twk run` fast. The agent chooses the approach | Open | [Research brief](../design/native-policies.md), [generations and handoff](../design/native-generations.md), [optional branch layout example](branch-layout.md) |
| Reuse between builds | Generate code again only for functions that changed, and check only modules that changed. Stable names and stable C files are done, the rest waits for a decision. Design: [per-module-compilation.md](../design/per-module-compilation.md) | In progress | [per-module-compilation.md](per-module-compilation.md) |


### Later — Tooling & Ecosystem

| Area | Description | Status | Details |
|------|-------------|--------|---------|
| Tooling | Formatter (done), linter, LSP, package manager | In Progress | [tooling.md](tooling.md) |
| Embeddable lib build | `twk build --lib` exports the entry's `pub` primitive functions/values as named wasm exports; compiler-free `loadLib` + Node/web scaffold harness | Done | [embeddable-lib-build.md](embeddable-lib-build.md) |
| Full lib-export ABI | Widen lib exports beyond primitives: `String`, callbacks, compounds (`Vector`/`Dict`/records), and returned closures, with bridge-backed `loadLib` marshalling | Done | [lib-export-abi.md](lib-export-abi.md) |
| LSP enhancements | Document symbols, references, rename, signature help, semantic tokens, workspace symbols, highlights, inlay hints, folding, and incremental sync | Planned | [lsp-enhancements.md](lsp-enhancements.md) |
| LSP code actions | Function type annotations and lint rewrites in the editor; missing case arms, imports and moving a type to its own file are done | In Progress | [lsp-code-actions.md](lsp-code-actions.md) |
| Rebinding-ceremony fixers | Skeleton: three `twk lint`/`fix` rules from manual "tidy up" rewrites — named-ctor to anonymous `.{}` (A), numbered-accumulator rebind (B), full-record reconstruction to field rebind (C). A landed as `redundant-record-prefix` (three anchors: annotated `let`, declared return, record-field value; call-argument anchoring deferred from v1), applied across boot (2026-08-06, re-applied 2026-08-07). C's return-position variant landed via `record-copy-helper` (2026-08-06). B landed as `redundant-rebinding` (report-only detector + Shape-1 auto-fix under `--fix-redundant-rebinding`, 2026-09-12; pure aliases fire regardless of naming, computed advances keep the sibling heuristic; spec archived at [archive/lint-numbered-rebinding.md](archive/lint-numbered-rebinding.md)); C's let-binding/nested/block-expr variants remain | Planned (A done, B done, C partial) | [lint-rebinding-fixers.md](lint-rebinding-fixers.md) |
| LSP contract hover | Hover information for builtin contract bounds and contract-backed method calls | Done | [archive/lsp-contract-hover.md](archive/lsp-contract-hover.md) |

### Active cross-cutting plans

| Plan | Description |
|------|-------------|
| [runtime-uniqueness.md](runtime-uniqueness.md) | **Adopted 2026-12-26.** Whether a vector or a dict is updated in place is checked at run time, so that equivalent forms of a program cost about the same. The analysis that proved it before is deleted; [sound-uniqueness/](sound-uniqueness/) describes it and is history. Open: strings, vectors and records that a loop at the top level of a file changes are slow, strings quadratic. That is the next step. Small records as fields are not built, a new design study is under way. |
| [native-collector.md](native-collector.md) | **In progress.** Native programs free their memory, with the collector written in Twinkle, and the compiler builds itself with it. Left: whether sticky marks are worth it |
| [parallel-tasks.md](parallel-tasks.md) | **Steps 1 to 7 done.** Native programs run tasks on all cores. `Task` and `Channel` hold their state, so results that nobody can reach are freed. Loops and circles of calls give their turn to others. What tasks share is safe wherever a turn ends. The specification says what may run at the same time. Left is a list of what may come if measurements ask for it. Reasons and measurements in [the design](../design/parallel-tasks.md) |
| [lighter-tasks.md](lighter-tasks.md) | **Built, one number to check.** Many native tasks that wait need less than in Go: beyond 1024, they share the addresses of their stacks, and what is in use is copied aside. Left: whether 1024 is right, on a quiet machine |
| [parallel-compiler.md](parallel-compiler.md) | **In progress.** The compiler divides its work between tasks, so that a native `twk` uses all cores. Reading files, checking modules, optimizing and writing functions is divided. How many tasks there are comes from `Task.parallelism()`. Next is a shorter longest chain of modules |
| [native-boundaries.md](native-boundaries.md) | **In use.** What the remaining parts of the native backend promise each other, and which files each may change, so that they can be built in parallel |
| [native-seed.md](native-seed.md) | **Not begun.** The seed as a native program, so that a build only uses Node for its last check |
| [machine-code.md](machine-code.md) | **In progress.** Machine code of our own. `twk run` and `twk test` use it on macOS with arm64. Next: program files without a C compiler, Linux, calls of C libraries |
| [Where values lie in memory](data-layout.md) | Idea |
| [inlining.md](inlining.md) | **Built on SSA.** Functions put into their callers for our own machine code: the rule, what it brings and costs, what was tried, and what is next |
| [known-facts.md](known-facts.md) | **Index checks, types and null are built. Next is a decision about checks that only the runtime needs.** What the language knows about values and calls, kept in SSA: ranges, pure calls, types, objects that nobody else has |
| [native-tests.md](native-tests.md) | **In progress.** Every finding of two reviews of the native tests, and what happens with it: no extremely long tests, no sleeping or spinning, and no time limit that counts as success |
| [tidy-tools.md](tidy-tools.md) | **Planned for after the next release.** `boot/` becomes `src/`, the runtimes move there too, and `tools/` gets folders for checks, mistakes, random input and measurements. What each script is for, and what goes away |
| [native-speed.md](native-speed.md) | **A list to pick from.** Ideas for speed and memory that are still open, mostly for the C backend, and how to work on one |
| [native-cleanup.md](native-cleanup.md) | Shortcuts and unchecked agreements in the native backend, with those to settle before several threads |
| [typecheck-speed.md](typecheck-speed.md) | **Stages 0 to 2 done; the rewrite in stages 3 to 5 will not be done.** Where the time of `twk check` goes, a check that finds every error without lowering the program, and checking only what an edit affects. Also the design of a checker with interned types, kept for reference, and what it takes to store one-field records as their field and enums in one form. |
| [stack-safety-transform.md](stack-safety-transform.md) | **Primary stack-safety direction** (chosen bet: user *runtime* deep recursion is a real target, not just the compiler's compile-time overflow — else the combinator fallback is cheaper). ANF→ANF pass auto-rewriting statically-unbounded (SCC, non-tail) recursion into a driver loop over a per-entry heap shadow stack; hybrid depth-threshold keeps shallow recursion native. Technique + scalar-frame perf validated (~1.05× on integer `sum`, `@std.buffer`). **OPEN BLOCKERS (Phase 0): reference-typed frames can't use a Buffer — the primary target (compiler walkers) has ref-heavy frames needing a mutable GC frame-struct array that doesn't exist yet and is UNMEASURED; plus per-entry lifetime (reentrancy/Task safety), `defer`, and tail/`return_call` correspondence.** Phased: representation+re-spike → differential harness (ref+defer fixtures) → tier-1 → tier-2 → hybrid threshold. |
| [compiler-stack-safety.md](compiler-stack-safety.md) | **Fallback** for shapes the transform can't reach (superseded as primary by stack-safety-transform.md). Hand-convert the compiler's recursive IR tree-walks to explicit stacks so deeply-nested IR (wide `cond`, long side-effecting statement sequences, deep `if/else`) doesn't overflow. Wide `case` already fixed; the CLI and npm package now run on a 128 MB stack, which leaves browsers as the open case. **Its `prepare.tw` MutVec deep-module bailout soundness fix is independent and still required.** |
| [vector-byte-buffer-interop.md](vector-byte-buffer-interop.md) | How `Vector<Byte>`, `String` and `Buffer` store bytes, what a conversion between them costs and why (copies in groups of eight, `String.from_utf8` shares the array, `utf8_bytes` copies), and what remains for `Buffer`: addresses, wide access and shared writes. Ends with possible additions that nobody has decided on, such as `buffer.from_string`. |
| [task-channel-api-maturation.md](task-channel-api-maturation.md) | **Design-stage concurrency roadmap.** The inference fix, `Channel` documentation, recoverable `Task.try_await`, and typed `Channel.send` failures have shipped. Remaining work is design-first: specify `select` semantics and scheduler behavior (WS-E), then structured task lifetimes, joins, cancellation, timeouts, and channel ownership (WS-F). Each reviewed design becomes its own implementation plan. |
| [mutdict-dense-freeze-input.md](mutdict-dense-freeze-input.md) | **DORMANT / BLOCKED — S5 `MutDict` re-entry point.** The publication seam landed (`freeze_dense` + `Dict.compact()`), but the mutable Wasm-GC `MutDict` runtime was never built: the 2026-08-29 representation gate ended **STOP WITHOUT SELECTION** (evidence-closure execution plan + bottom-up builder spike both archived). Candidate M wins update-dense rows, but the boot compiler's own maps are build-once/low-overwrite, so no customer justifies reopening boxed hot storage. Kept as the spec/re-entry doc; Task 4 stays hard-gated until a concrete update-dense region appears. Dicts that nobody shares are flat tables by now and are updated in place, see "Dicts" in [runtime-uniqueness.md](runtime-uniqueness.md), which covers what this was for. |
| [live-bugs-and-awfy-patterns.md](live-bugs-and-awfy-patterns.md) | **Correctness work done.** Of the speed tasks, `runtime-uniqueness` replaced or answered most. Left: `queens` (6), to be looked at again, and one long function that switches the optimizer off for the program (38). |
| [random-testing-next.md](random-testing-next.md) | **Ideas, not started.** What to add to the random program tests: other layouts, edits that must change neither the outcome nor the speed, automatic shrinking of failures. |
| [correctness-round-notes.md](correctness-round-notes.md) | What that work changed for users, known limits and leftovers. Raw material for the next release notes. |
| [review-bench-live-bugs.md](review-bench-live-bugs.md) | **Both fixed**; kept here while [live-bugs-and-awfy-patterns.md](live-bugs-and-awfy-patterns.md) links to it. Two live bugs found by the 2026-11-15 reviewer bench. (A) Miscompile, fixed in `6b92e68c`: a field of an old record was updated in place although a successor block still read that record. (B) `redundant-record-prefix` treated the field of a generic record as having a known type, so its fix turned compiling code into a type error. |

### Archived reference docs

Completed plans, superseded strategy docs, and self-hosting milestone records
live in [archive/README.md](archive/README.md).
