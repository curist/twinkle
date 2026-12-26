# Ownership Coverage Report — Design

> **History.** This describes the ownership analysis that was removed on 2026-12-26. Updates in place are now decided at run
> time, see [runtime-uniqueness.md](../runtime-uniqueness.md). The passes named here are deleted, and so are `twk ir --cfg` and
> `twk ir --census`. The text below is as it was.

**Status:** Design — revised after review (both reviewers' findings folded in;
not yet planned, not yet spiked)

**Goal:** Make the `sound-uniqueness` coverage frontier *visible to the people who
can act on it* — the compiler authors first, then users. The pipeline already
computes a per-site verdict and (separately) whether that verdict was consumed.
It just cannot say **where in the source** a site is, **why** it fell back in terms
one can navigate to, or **whose problem** it is. This design adds positions,
classification, and renderers over those existing readouts. It adds no analysis.

---

## Why now

The uniqueness work deliberately trades away coverage: annotation-free plus
zero-runtime-overhead leaves coverage as the property that gives
(`sound-uniqueness/analysis/design-rationale.md:56-73`; the `Rust / Clean` row
sacrifices annotation-freedom, Twinkle sacrifices *complete* coverage and keeps a
conservative persistent fallback). That is a coherent corner, and this design does
not reopen it. But the cost is unreported, and three properties of it hurt:

- **Demotion is silent.** Adding one extra reader can demote a hot loop from flat
  `MutVec` back to persistent `PVec`. No type error, no test failure, clean diff.
  A human files that away once; an agent rewriting freely has no memory that the
  loop was flat last week.
- **The existing readouts are keyed to the compiler's internals, not the source.**
  `census.tw:10` — *"Contains NO ownership analysis"* — counts per family from
  optimized ANF with no span, no verdict and no reason; the census walker discards
  the ANF `Let` span (`census.tw:18-25,57-60`). The verdict text that *does* exist
  is keyed `"<func_id>#<local>"` (`ownership_verdicts.tw:49,706`), which is not a
  place in a file.
- **Two readouts of the same decision already disagree.** Observed on a
  two-write dict fixture: `twk ir --census --sites` headlines `dict_set 2 0`
  (zero in place) while every audit row reads `MutableSelected` and the emitted
  WAT calls `$rt_dict__set_in_place` twice. The census measures the pre-codegen ANF;
  the backend claims, clones, replaces and retargets afterwards. Nothing in the
  tooling explains that gap today, and a user reading `2 0` would wrongly conclude
  the compiler gave up.

## Goals

1. **Positions.** A file-qualified source span for each update site, plus the
   concrete *lowering instances* realized for it.
2. **A blocker, not a verdict.** For each fallback, what blocked in-place lowering,
   with a navigable location where one exists, and an explicit `unknown` when the
   existing evidence cannot decide it.
3. **Two metrics, honestly named.** Pre-codegen ANF candidates vs actually emitted
   in-place operations, with a documented mapping between them. No equality claim.
4. **Routing by who can act** — `compiler` / `nobody` / `unknown` — so the report is
   a work queue, never a style guide.
5. **One projection, three renderers**: `twk explain` (human), JSON (CI/agents),
   LSP diagnostic + hover (editor). No consumer re-derives ownership.

## Non-goals (inherited — do not relitigate)

- **No user-visible ownership annotations or borrow checker**
  (`sound-uniqueness/architecture.md:935`).
- **No runtime uniqueness flags or refcounts** (`architecture.md:936`).
- **No speculative runtime "maybe shared" COW decision** (`architecture.md:937`).
- **No advice about code *shape*.** If the compiler can act on a shape it should,
  and shape advice becomes debt the user cannot retract once the limitation is gone.
  Report what happened and whose problem it is; never prescribe a rewrite.
- **Observational only.** This plan must not change what the compiler emits. It is a
  readout. Any rule that would *restrict* optimization in the name of the report is
  out of scope (see "Open questions" on allocation/OOM).

## Constraints

- **Ownership is whole-program.** The decision is a CFG fixpoint over interprocedural
  summaries with SCCs and caller seeds (`summary.tw:3-8,1771-1801`;
  `ownership.tw:3737-3744,5365-5378`). A per-document snapshot cannot reproduce it.
  The query layer lowers nothing today (`query/semantic.tw:4`;
  `SemanticSnapshot` has no lowered field) — although `query/cache.tw:43-48` already
  has a `lowered` map slot that current paths leave unpopulated. So the LSP is a
  *renderer* unless it runs a whole-entry build.
- **The facts are live only briefly.** On the build path the scoped analyzed CFG
  exists inside `produce_mutable_decisions_seeded_with_sem`, after MutVec/builder
  rewrites and specialization; `PreparedCodegen` keeps decisions, producer rows and
  prepared IR but *not* `OwnershipArtifacts` (`codegen.tw:137-219`;
  `mutable_produce.tw:525-588`). A late report cannot recover discarded evidence —
  the MutVec detector already collapses rejection to `supported: false`
  (`mutvec_region.tw:154-162`). **The projection must be extracted while the facts
  are live.**
- **Instruction spans are gone by then.** CFG instructions discard spans
  (`cfg.tw:17`); `path_prov` holds parameter ids and projected roots, not publication
  locations (`ownership.tw:3765-3769`).

## What already exists (name it, don't rebuild it)

| Readout | Where | Has | Lacks |
|---|---|---|---|
| Census tallies | `census.tw:40`, `twk ir --census` | per-family counts, per-site outcome bit, `func`/`local`/`family`/callee | span, verdict, reason; counts pre-codegen ANF only |
| Verdict text | `ownership.tw:5292-5422`, `ownership_verdicts.tw:49,706` | per-ANF-local human verdicts (`persistent(base still live)`, `persistent(aliased shell)`, carrier accept/reject proofs, transport rejections), plus reuse flags; persisted with an ANF fingerprint (`artifact_key_for_anf`) | source span; a general "this read at this span blocked it" record |
| Dry-run join | `dry_run.tw:58`, `twk ir --census --sites` | candidates × verdicts × catalog targets; `would_use = reusable_shell and has_mutable` | it is a *prediction*, pre-specialization; not the emitted outcome |
| Emit audit | `mutable_audit.tw:1-13,31-41`, `twk ir` (`commands/ir.tw:278`) | per prepared call site: consumed / fallback / stale, with `reason` and `proof` from the same selector `emit.tw` consults | span; ownership verdict; any user-facing surface |

The honest framing of this project: **one projection that joins these four and adds
positions, classification, and renderers.** Not "a producer" — there are already
three, and adding a fourth analysis path is exactly what the constraint above
forbids.

## Approaches considered

| # | Approach | Trade | Verdict |
|---|----------|-------|---------|
| A | **Escape hatch**: `Mut<T>` handle / Clojure-style `transient`, user declares uniqueness | Buys coverage by giving up annotation-freedom — the `Rust / Clean` corner. Unchecked it is unsound; checked it is a borrow checker | **Rejected** (`architecture.md:935`) |
| B | **Scoped restore semantics** for backtracking (`queens`, 3.23×): a ternary hinge (move/transient/alias) + undo-log | Real missing expressiveness, high generality; but a language capability, not a reporting feature, and not a prerequisite | **Separate spec** (`inplace-pattern-coverage.md` pattern C) |
| C | **Position + classify + render the existing readouts** | Costs nothing in the language model; produces the evidence A and B would need | **Picked** |

Surface form (within C): **rejected** inlay hints (contends with the existing
type-hint channel; range-scoped and cache-only in the current server); **picked**
`Information` diagnostic with a navigable related location, plus hover for detail
(both already have plumbing: `query/hover.tw:22-36`; `lsp/hover.tw:11-30`);
**deferred** CodeLens (no capability or handler registered today).

## Design

### 1. Site identity

ANF identity `(func_id, result local)` is not a site: one source update can realize
several lowering instances (queens has three caller sites reaching one generic
`set_at__Bool`, while other callers reach a flat specialization of the same source
helper), and local ids mean nothing in a file. So:

```
Site      := file, source span of the update expression, family, function name
Instances := 0..n lowering realizations, each with its own realized representation
```

- The source span is captured where the span still exists (frontend/ANF `Let`,
  `anf.tw:33-37`) and carried forward with the projection; it is *not* recovered
  later.
- The gate and the baseline key on `(file, span, family)` with instances counted
  separately. Class is advisory in the baseline key — see §4.
- Synthetic/aggregate-only evidence is allowed to have **no** span; a row without
  one must still be emittable and must not be silently dropped.

### 2. Two metrics, no lockstep

```
candidates_anf      update sites in optimized ANF            (census rule)
in_place_anf        of those, already reduced in place       (census rule)
emitted_in_place    lowering instances actually selected     (audit)
```

The census's in-place bit and the audit's selection **must not be required to
agree** — the dict fixture above shows they legitimately differ, because
specialization and preparation happen in between. Instead:

- `twk explain` prints both, labelled as pre-codegen and emitted, and never sums
  them into one "in place" number.
- A test asserts the *mapping is total*: every audit row has a candidate site, and
  every candidate has either an audit row or an explicit `not-reached` state. That
  is the lockstep invariant that is actually true.

### 3. Blocker model

A verdict string is not a blocker. `persistent(aliased shell)` collapses `Shared`
and `Unknown`; `persistent(base still live)` does not by itself establish that an
*old version* must remain observable (towers: the original **record** is live for
reconstruction while the selected old **field value** may be dead). So a row
records a **list** of blockers, each with a confidence:

| confidence | meaning |
|---|---|
| `proven` | the evidence establishes the fallback is required (e.g. an old-version read of the same value) |
| `missing-proof` | the analysis could not see through something it might one day (field projection, call route, boxed spine) |
| `unknown` | the existing evidence does not decide it — **the default**; never upgraded by guessing |

and an axis, because several independent things can block one site:

```
ownership/shared-or-unknown   ownership/old-value-live
ownership/unsupported-projection   ownership/call-route
lowering/no-helper   lowering/policy-disabled   lowering/selector-stale
representation/record-allocation
```

`lowering/*` come from `mutable_audit`'s existing `reason`/`proof`;
`representation/record-allocation` is not even an `effect == .Update` candidate
today (`census.tw:74-111`), so it can only arrive as a note on a neighbouring
site — see §5. Note the census candidate rule is not literally `effect == .Update`:
`vector_builder` is admitted regardless of effect and registered
`in_place_equivalent` ids count as in place (`mutable_catalog.tw:105-128,145-153`).

**Owner routing is derived, conservatively:**

- `compiler` only when a `proven`/`missing-proof` blocker matches a *named* catalog
  precision gap (pattern A / B-spine / D) — and even then the row says "the
  compiler should be able to keep this flat", not that it will.
- `nobody` only when a `proven` blocker shows an old-version observer.
- `unknown` otherwise. A row that cannot be classified is not a failure of the
  report; mislabelling it as `compiler` is.

There is no `user` owner in v1. The only candidate for one — "this pattern needs a
capability we don't have" — is exactly the pattern C / restore-scope conversation,
and it belongs in that spec, not in a per-site report.

### 4. Renderers

| Surface | Shape | Notes |
|---|---|---|
| `twk explain <entry> [--func <substr>] [--json]` | table / JSON | Primary v1 surface. Computes through the build path so the projection is extracted while facts are live. |
| `twk build --ownership-report <path>` | artifact | Off by default. Per **entry** (whole-program result); never per module or per worker. |
| CI gate | baseline diff | Fails on a **new** `compiler`-owned `proven`/`missing-proof` row, matched on `(file, span, family)` with instances compared separately. `nobody`/`unknown` rows are never gated. State in the plan which losses are intentionally not gated. |
| LSP | `Information` diagnostic + hover | Phase 2. See invalidation below. |

Editor phase requirements, all of which are new work, not plumbing:

- `query_diagnostics.Diagnostic` carries no `code`, no configurable `source`, and no
  `relatedInformation` (`query/diagnostics.tw:24-32`), and `diagnostic_to_json`
  hardcodes `source: "twinkle"` (`lsp/diagnostics.tw:15-34,49-80`). The model and the
  adapter both change.
- `publishDiagnostics` is whole-list-per-URI replacement, and the publish loop
  suppresses subsequent groups for a URI (`server_core.tw:1091-1124`). Ownership
  rows must be **merged into the single publisher**, never published by a second one.
- **Freshness.** A whole-entry result depends on the entry, imported sources, and
  build flags, and the editor may hold unsaved buffers. Define: which build applies;
  validate its inputs against the current buffers; and on any mismatch **clear the
  performance rows and republish ordinary diagnostics** — the rule is "never show a
  stale performance fact", not "stay silent", because silence leaves old rows
  visible.
- If the LSP is to show current facts it must run a real whole-entry build on save;
  today's save path runs only the query pipeline under a generation token
  (`commands/lsp.tw:1-10,271-300`). That is a phase-2 decision, not a free render.

### 5. Example (schematic fixture, not real line numbers)

Drawn from `examples/performance/awfy/twinkle/towers.tw` (dynamic `case` field
selection, `Pegs = .{ a, b, c, moves }`):

```
$ twk explain examples/performance/awfy/twinkle/towers.tw
towers — candidates_anf 14, in_place_anf 9 · emitted_in_place 9

  move_top  Pegs a|b|c  vector_append(…)   persistent   compiler
      ↳ missing-proof: ownership/unsupported-projection
        value selected through a dynamic `case` field projection
      ↳ instances: 1 (persistent PVec)
```

```
move_top: persistent vector — copies on every update
  why: the value is selected through a dynamic `case` field projection,
       which ownership analysis cannot follow                 [line N]
  this is a known compiler-side precision gap, not a cost of your code
```

Wording rules: say what happened, where the cause is, whose problem it is.
`unknown` rows say so and say nothing else.

## What's left to the builder

1. **Spike: extract the projection where the facts are live.** Inside
   `produce_mutable_decisions_seeded_with_sem` (or from the `OwnershipArtifacts`
   that are already persisted with an ANF fingerprint), capture for each candidate:
   source span, verdict text, reuse flags, and the audit reason when one exists.
   Demonstrate it on `queens` and `towers`. The spike answers the only structural
   question left: **how much of the table above is joinable without a second pass.**
2. **Fix the site-identity key** against real data (three-queens-caller-sites case).
3. **Prove the mapping is total** between census candidates and audit rows, and write
   down where it is not.
4. **Decide the LSP freshness mechanism** (§4) and whether a whole-entry build on
   save is acceptable.
5. **Freeze the blocker vocabulary** (`ownership/*`, `lowering/*`,
   `representation/*`). A stable vocabulary is the difference between a grep-able
   report and prose.

## Testing

- One fixture per **emitted** owner/confidence combination — `compiler` +
  `missing-proof`, `nobody` + `proven`, `unknown`. (Not "one per class": several
  classes cannot appear as site rows.)
- Ambiguous case: two blockers on one site, one `proven` and one `missing-proof`,
  asserting the row keeps both and routes by the `proven` one.
- A real in-place→fallback transition, pinning that the baseline diff catches it
  (`mutvec_call_suite.tw:1650-1677` is the existing caller-sensitivity fixture to
  build on).
- Serialization tests for the new diagnostic fields (`lsp_diagnostics_suite.tw`),
  hover detail + fallback to ordinary hover (`lsp_hover_suite.tw`), and save/freshness/
  merge/clear behavior in `lsp_server_core_suite.tw`.

## Open questions

- **Allocation and OOM are a language-policy question, not a reporting rule.** An
  earlier draft treated any asymptotic allocation change as semantics and routed it
  to `nobody`. That is not established: the project actively pursues storage
  rewrites to avoid persistent allocation, and the trap claim needs qualification —
  `Task.try_await` catches every failure raised in a spawned task, *including*
  native Wasm traps (`docs/spec.md:1316-1325`), though traps stay uncatchable within
  the task's own control flow. Keep this report observational; make allocation policy
  its own decision.
- Should `nobody` rows appear in the editor at all? They are the majority in
  backtracking code, and a wall of grey is the likely outcome. Try CLI-only first.
- Does `repr` need to be user-facing, or is "copies on every update / updates in
  place" enough? The representation names (`MutVec(ElemRepr)`, `TypedVec`,
  `rt_types__MutVecBoxed`, `rt_types__PVecI64`) are internal and one of them
  (`PVecI64`) is storage, not a "copies" verdict at all.
