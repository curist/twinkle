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

## Active Plan Index

Historical/completed indexes are in [archive/README.md](archive/README.md).

### Performance

Self-hosting is complete. Active performance tracking now lives under one parent
folder, split by outcome: generated-program runtime speed and compiler
throughput.

| Area | Description | Status | Details |
|------|-------------|--------|---------|
| Performance | Track compiled-program runtime performance, compiler performance, vector/order-by work, and dataframe benchmark context | In Progress | [performance/](performance/README.md) |


### Later — Tooling & Ecosystem

| Area | Description | Status | Details |
|------|-------------|--------|---------|
| Tooling | Formatter (done), linter, LSP, package manager | In Progress | [tooling.md](tooling.md) |
| Embeddable lib build | `twk build --lib` exports the entry's `pub` primitive functions/values as named wasm exports; compiler-free `loadLib` + Node/web scaffold harness | Done | [embeddable-lib-build.md](embeddable-lib-build.md) |
| Full lib-export ABI | Widen lib exports beyond primitives: `String`, callbacks, compounds (`Vector`/`Dict`/records), and returned closures, with bridge-backed `loadLib` marshalling | Done | [lib-export-abi.md](lib-export-abi.md) |
| LSP enhancements | Document symbols, references, rename, signature help, semantic tokens, workspace symbols, highlights, inlay hints, folding, and incremental sync | Planned | [lsp-enhancements.md](lsp-enhancements.md) |
| LSP code actions | Quick-fix actions: missing case arms, auto-import, function type annotations | Planned | [lsp-code-actions.md](lsp-code-actions.md) |
| Rebinding-ceremony fixers | Skeleton: three `twk lint`/`fix` rules from manual "tidy up" rewrites — named-ctor to anonymous `.{}` (A), numbered-accumulator rebind (B), full-record reconstruction to field rebind (C). A landed as `redundant-record-prefix` (three anchors: annotated `let`, declared return, record-field value; call-argument anchoring deferred from v1), applied across boot (2026-08-06, re-applied 2026-08-07). C's return-position variant landed via `record-copy-helper` (2026-08-06). B landed as `redundant-rebinding` (report-only detector + Shape-1 auto-fix under `--fix-redundant-rebinding`, 2026-09-12; pure aliases fire regardless of naming, computed advances keep the sibling heuristic; spec archived at [archive/lint-numbered-rebinding.md](archive/lint-numbered-rebinding.md)); C's let-binding/nested/block-expr variants remain | Planned (A done, B done, C partial) | [lint-rebinding-fixers.md](lint-rebinding-fixers.md) |
| LSP contract hover | Hover information for builtin contract bounds and contract-backed method calls | Done | [archive/lsp-contract-hover.md](archive/lsp-contract-hover.md) |

### Active cross-cutting plans

| Plan | Description |
|------|-------------|
| [inplace-pattern-coverage.md](inplace-pattern-coverage.md) | **Umbrella / catalog.** The remaining AWFY losses (towers, nbody, queens), framed as *positions relative to the one `sound-uniqueness` linearity hinge* (move-if-dead / else-alias) rather than three separate analyses: (A towers, B-spine nbody) = **precision gaps** on that hinge (already move/dead cases it can't yet see — dynamic `case` field projection; boxed-spine routing); (C queens) = the one **expressiveness** change, extending the hinge binary→ternary (move / **transient** / alias) for backtracking; (B-record-alloc nbody) = an **orthogonal representation** axis (in-place struct fields / SoA), nbody's dominant cost, not ownership. `permute`/`sieve` out of scope (recursion/inlining- and read-path-bound). Suggested first spin-off: Pattern A (precision-only, clean unboxed-Int win, de-risks B-spine). Each promotes into its own spec later. |
| [runtime-uniqueness.md](runtime-uniqueness.md) | In progress, not adopted. Replaces most of the static proof behind in-place vector updates with an ownership check at run time, so that equivalent forms of a program cost about the same. Works for `Int`, `Bool`, `Float` and `Byte` vectors on the spike branch; the old analysis is deleted there. Local optimizations bring AWFY back to today's speed. Vectors that grow by `append` have room to do so and stay fast. Revisits the "no runtime uniqueness flags" non-goal of `sound-uniqueness`, which still stands. |
| [typecheck-speed.md](typecheck-speed.md) | **Stages 0 to 2 done; the rewrite in stages 3 to 5 will not be done.** Where the time of `twk check` goes, a check that finds every error without lowering the program, and checking only what an edit affects. Also the design of a checker with interned types, kept for reference, and what it takes to store one-field records as their field and enums in one form. |
| [sound-uniqueness/](sound-uniqueness/) | Rebuild boot compiler uniqueness analysis and mutable lowering from scratch, with printable ownership facts before codegen. **Single home for all owned-collection in-place work** — the `fixpoint-map-inplace` / aggregate-field / owned-variant cluster was consolidated here 2026-07-27 (findings folded into `storage/README.md` + `analysis/worked-examples.md`; the standalone plans archived). The `run_fixpoint`/`merge_targeted` in-place goal is a storage-track **S4** customer, not a separate plan. |
| [stack-safety-transform.md](stack-safety-transform.md) | **Primary stack-safety direction** (chosen bet: user *runtime* deep recursion is a real target, not just the compiler's compile-time overflow — else the combinator fallback is cheaper). ANF→ANF pass auto-rewriting statically-unbounded (SCC, non-tail) recursion into a driver loop over a per-entry heap shadow stack; hybrid depth-threshold keeps shallow recursion native. Technique + scalar-frame perf validated (~1.05× on integer `sum`, `@std.buffer`). **OPEN BLOCKERS (Phase 0): reference-typed frames can't use a Buffer — the primary target (compiler walkers) has ref-heavy frames needing a mutable GC frame-struct array that doesn't exist yet and is UNMEASURED; plus per-entry lifetime (reentrancy/Task safety), `defer`, and tail/`return_call` correspondence.** Phased: representation+re-spike → differential harness (ref+defer fixtures) → tier-1 → tier-2 → hybrid threshold. |
| [compiler-stack-safety.md](compiler-stack-safety.md) | **Fallback** for shapes the transform can't reach (superseded as primary by stack-safety-transform.md). Hand-convert the compiler's recursive IR tree-walks to explicit stacks so deeply-nested IR (wide `cond`, long side-effecting statement sequences, deep `if/else`) doesn't overflow. Wide `case` already fixed; the CLI and npm package now run on a 128 MB stack, which leaves browsers as the open case. **Its `prepare.tw` MutVec deep-module bailout soundness fix is independent and still required.** |
| [mutvec-checklist.md](mutvec-checklist.md) | **Living progress tracker for MutVec**, independently phase-numbered (1..N, not tied to storage `S*`/codegen `8*`). `Int`/`Bool`/`Float`/`Byte` shipped end-to-end and unconditional; boxed (Phase 7 spike done, impl deferred), Float/Byte `set_in_place` write-routing (Phase 8), and param-sourced thaw (Phase 9, cross-track) remain. Points at mutvec-later-slices.md / mutvec-slice1-design.md for detail. |
| [mutvec-later-slices.md](mutvec-later-slices.md) | Successor to the landed MutVec slice-1 (i64, unconditional): generalize the seven `mutvec_*` ops over `PVecFamily` for `Bool`/`Float`/`Byte`/boxed element families. rt-arr-family-dedup (its `PVecFamily` prerequisite: `suffix`/`leaf_store`/`elem_box`) is **DONE** (archived 2026-08-03); Phases 1–3 unblocked. Float and Byte each need a new typed `PVec` first (`PVecF64` / `PVecByte` = `array i8`) — same shape of work, can land together; Byte unboxes the `readfile` `Vector<Byte>` result and complements (not replaces) `@std.buffer`. Captures S4 param-sourced thaw and append-only unification as deferred. |
| [ownership-coverage-report.md](ownership-coverage-report.md) | **Design (revised after review; not planned).** Make the `sound-uniqueness` coverage frontier visible to whoever can act on it. The pipeline already computes per-site verdict text (`ownership.tw:5292-5422`, persisted in `ownership_verdicts` with an ANF fingerprint), a pre-codegen join (`dry_run`), and post-emit consumption reasons (`mutable_audit`) — none of them source-positioned or classified. This adds **positions** (file-qualified span + lowering instances), a **blocker list** (`proven`/`missing-proof`/`unknown` × `ownership/*`|`lowering/*`|`representation/*`), conservative owner routing (`compiler` only on a named catalog precision gap, `nobody` only on a provable old-version observer, else `unknown`), and renderers (`twk explain` → `--ownership-report` JSON → phase-2 LSP diagnostic+hover). **Two metrics, no equality claim**: pre-codegen ANF counts vs emitted in-place ops (an observed dict fixture reads `census 2/0` while the WAT calls `set_in_place` twice). **Not** an annotation hatch (`Mut<T>`/Clojure transient = rejected Rust corner, `architecture.md:935-937`) and **not** the backtracking restore scope (catalog pattern C, separate spec). First task is a spike: extract the projection where the ownership facts are still live, before they are discarded. |
| [vector-byte-buffer-interop.md](vector-byte-buffer-interop.md) | **Placeholder / deferred.** Once `Vector<Byte>` is unboxed (`PVecByte`, mutvec-later-slices Phase 4), Buffer's ~30× codec edge collapses toward single-digit× (loses the ref-cast/unbox half), narrowing Buffer to FFI / shared-memory / hottest-loop territory. Records the hard ceiling — no Wasm-GC array↔linear-memory bulk copy exists, so conversions stay O(n) — and the two narrow follow-ups: typed-leaf `from_bytes`/`to_bytes`, and re-benching the codec go/no-go against the unboxed baseline. Blocked on `PVecByte`. |
| [task-channel-api-maturation.md](task-channel-api-maturation.md) | **Design-stage concurrency roadmap.** The inference fix, `Channel` documentation, recoverable `Task.try_await`, and typed `Channel.send` failures have shipped. Remaining work is design-first: specify `select` semantics and scheduler behavior (WS-E), then structured task lifetimes, joins, cancellation, timeouts, and channel ownership (WS-F). Each reviewed design becomes its own implementation plan. |
| [mutdict-dense-freeze-input.md](mutdict-dense-freeze-input.md) | **DORMANT / BLOCKED — S5 `MutDict` re-entry point.** The publication seam landed (`freeze_dense` + `Dict.compact()`), but the mutable Wasm-GC `MutDict` runtime was never built: the 2026-08-29 representation gate ended **STOP WITHOUT SELECTION** (evidence-closure execution plan + bottom-up builder spike both archived). Candidate M wins update-dense rows, but the boot compiler's own maps are build-once/low-overwrite, so no customer justifies reopening boxed hot storage. Kept as the spec/re-entry doc; Task 4 stays hard-gated until a concrete update-dense region appears. |
| [live-bugs-and-awfy-patterns.md](live-bugs-and-awfy-patterns.md) | **Correctness work done; the speed tasks are on hold** until `runtime-uniqueness` is decided: in-place updates independent of coding style (4), `nbody` (5), `queens` (6), short-lived second versions (15), slices that slow down unrelated reads (31), and one long function that switches the optimizer off for the program (38, independent of the spike). |
| [correctness-round-notes.md](correctness-round-notes.md) | What that work changed for users, known limits and leftovers. Raw material for the next release notes. |
| [param-sourced-thaw-followups.md](param-sourced-thaw-followups.md) | **Work deferred out of S4 slice 2 (landed; plan archived).** Nothing load-bearing: the compiler fails closed on every item. Leads with what turns the feature general (Optional-read expansion, thaw from an arbitrary `PVec`, the global `init_hinge` self-copy no-op), then pass cost (`run_mutvec_param` ≈195 ms per compile even when nothing commits), then two pre-existing defects found on the way — a `Vector.make<Byte>` literal boxing miscompile and `init_hinge`'s self-copy demotion — plus harness gaps and a census that prints the generic target rather than the clone actually called. |
| [review-bench-live-bugs.md](review-bench-live-bugs.md) | **Both fixed**; kept here while [live-bugs-and-awfy-patterns.md](live-bugs-and-awfy-patterns.md) links to it. Two live bugs found by the 2026-11-15 reviewer bench. (A) Miscompile, fixed in `6b92e68c`: a field of an old record was updated in place although a successor block still read that record. (B) `redundant-record-prefix` treated the field of a generic record as having a known type, so its fix turned compiling code into a type error. |
| [tuple-pattern-rebinding-impl.md](tuple-pattern-rebinding-impl.md) | **Draft.** Add `(a, b) = expression` for simultaneous rebinding of existing tuple-shaped names across boot, stage0, formatter, docs, and tree-sitter. |

### Archived reference docs

Completed plans, superseded strategy docs, and self-hosting milestone records
live in [archive/README.md](archive/README.md).
