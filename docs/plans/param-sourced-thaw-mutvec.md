# Param-sourced thaw — interprocedural MutVec slice 2

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Brainstorm/design review before Phase 1 if any open question below is still open.

**Status:** Spec / not started. The next slice of interprocedural MutVec (storage
**S4**) after the landed caller-born wrapper slice
([`archive/2026-08-27-interprocedural-mutvec-slice1.md`](archive/2026-08-27-interprocedural-mutvec-slice1.md)).
Tracked as Pattern D in [`inplace-pattern-coverage.md`](inplace-pattern-coverage.md)
and Phase 9 in [`mutvec-checklist.md`](mutvec-checklist.md); listed as explicitly
deferred in [`mutvec-later-slices.md`](mutvec-later-slices.md) and
[`sound-uniqueness/storage/README.md#s4`](sound-uniqueness/storage/README.md).

## Goal

Make an idiomatic array-mutating function factored over its own parameter run on
the flat MutVec path instead of the persistent trie. The driving exemplar is a
bubble sort factored the obvious way:

```tw
fn bubble(arr: Vector<Int>) Vector<Int> {   // arr arrives as a PVec parameter
  n := arr.len()
  i := 0
  for i < n {
    j := 0
    for j < n - i - 1 {
      if arr[j] > arr[j + 1] {
        tmp := arr[j]
        arr[j] = arr[j + 1]                  // today: persistent rt_arr__set
        arr[j + 1] = tmp
      }
      j = .inc()
    }
    i = .inc()
  }
  arr
}

arr := collect k in 0..n { ... }   // owned producer in the caller
sorted := bubble(arr)              // arr is dead after the call
```

**Measured today** (AWFY suite: `examples/performance/awfy/twinkle/bubble.tw` vs
the flat-floor `bubble_direct.tw`, warm): the factored form stays on persistent
`rt_arr__get`/`set` (every read *and* write an O(log₃₂ n) trie walk); the identical
loop over a locally-born `collect` fires the flat path
(`mutvec_get_i64`/`mutvec_set_i64`). They differ only by the call boundary —
~172 ms/call vs ~2 ms/call at n=2000 (≈86×); the ratio is ~7× at n=10000 (the flat
path super-scales down at small n). `bubble_direct` is the existence proof: the
lowering, the ops, and the freeze all already exist and fire; the only missing
piece is proving ownership *across the parameter*.

**This slice's target:** factored `bubble` reaches the inline form's flat-MutVec
timing (within noise) with **no source change**, and falls back to persistent when
ownership can't be proven.

## Why this is the next slice (not covered by slice 1)

Slice 1 claims a **caller-born** `collect`/`make` handle threaded through a *thin
single-update wrapper* (`xs = xs.set_at(k, v)` in a caller loop). Two things make
the bubble shape different:

1. **The mutation lives in the callee body, not a caller region.** `bubble` is not
   a one-write wrapper — its whole nested loop reads and writes the vector. The
   region to lower flat is the **callee's entire body**, entered through a
   parameter, not a caller region threaded through a call.
2. **The producer and the mutation are in different functions.** The caller owns
   the producer (`collect`); the callee owns every access. Soundness needs a
   **cross-function** fact: *the argument is a dead, uniquely-owned value at the
   call site* ⇒ the callee may thaw its parameter in place.

Everything else is reused unchanged: the `MutVec<fam>` repr + `mutvec_*` ops + the
boundary `freeze` (all element families shipped), the ABI-upgrade mechanism that
types a clone's param/return `MutVec<fam>`, and the `sound-uniqueness` ownership
facts.

## Shape of the solution

Three pieces, in dependency order:

1. **Caller-side uniqueness at the call site.** Prove the argument passed to the
   candidate call is a uniquely-owned value that is **dead after the call** (the
   linearity hinge, already the analysis's core decision — here applied to a call
   argument rather than an `AInit` source). Owned producers (`collect`/`make`
   results, or a param already proven unique) that are not read again after the
   call qualify; anything live/aliased after the call does not.
2. **Param-sourced thaw in the callee.** For a parameter proven unique by *every*
   routed caller, specialize an owned clone whose parameter ABI is `MutVec<fam>`:
   at entry the handle is already flat (the caller passes flat — no per-call thaw
   needed when the ABI is upgraded), the whole body's `get`/`set`/`len`/index uses
   lower to `mutvec_*`, and the single `return arr` refreezes to `PVec<fam>` at
   exactly one boundary (or zero, if the result is itself consumed by another
   MutVec region — out of scope for this slice; freeze-at-return is fine).
3. **Mixed-caller partitioning + fallback.** If some callers can't prove
   uniqueness, emit a sibling `…$mv` clone for the owned callers and leave the
   generic persistent clone for the rest (the HP-5 mechanism slice 1 already has).
   Any unproven caller, multi-exit callee, or aliased parameter → persistent
   fallback. **Never emit a partial MutVec ABI.**

### Reads matter as much as writes

Bubble is comparison-dominated: the inner loop reads two elements every iteration
and swaps only some. So the win depends on the thaw making **reads** flat too, not
just writes — the callee-body region must claim index-read uses (the slice-1
region whitelist already includes `index-read`/`len`), so a thawed param gets O(1)
`mutvec_get_i64` for the comparisons. A write-only thaw would leave most of
bubble's cost on the trie.

## Scope

**In:** single owned `Vector<fam>` parameter, mutated across the callee body,
returned (single exit) or reduced to a scalar (no-escape); all shipped element
families (Int/Bool/Float/Byte) via `PVecFamily`; mixed owned/generic callers via
sibling clones.

**Out (later slices):** more than one thawable vector parameter; a thawed param
flowing into a *further* call (compose S4 regions across two hops); carriers
(vector-in-record) — that is Pattern A/B territory; freeze-free hand-off of a
returned MutVec into another MutVec region (keep one freeze at return).

## Global constraints (house rules + S4 invariants)

- **Self-host gate at every behavior-changing step**, run **sequentially, never
  concurrently or backgrounded** (see [[feedback_sequential_heavy_verification]]):
  `make bundle-cli` self-host fixed point **+** `target/twk run boot/tests/main.tw`
  **+** `cargo test --release`, all green.
- **Fallback is always correct.** Any unproven caller / unproven parameter /
  multi-exit callee / stale route → persistent `vector$set_in_place` ABI. Never a
  partial MutVec ABI; a non-owned caller must never reach a MutVec ABI.
- **Reuse, don't fork, the family/repr machinery** — `PVecFamily` / `mutvec_*`;
  never hard-code to `set_at`/i64.
- **Keep S2-local and S4 passes separate**; do not merge into
  `mutvec_region.rewrite_module` (byte-identical-critical).
- **Determinism:** program-order discovery; deterministic `…$mv` clone names;
  stable module order (self-host fixed point is the proof).
- **Do not import `@std.math` into the compiler** (pulls `Float.abs` into the
  bootstrap graph, breaks self-host — inline integer helpers). (slice-1 gotcha)
- After editing any `.tw`: `target/twk fmt <file>` then `target/twk lint <entry>`,
  both clean before commit.

## Phased plan

### Phase 0 — Fixtures + floor bench (no behavior change)
- [ ] The perf reference pair already lives in the AWFY suite:
  `examples/performance/awfy/twinkle/bubble.tw` (factored, the target) and
  `bubble_direct.tw` (flat floor, mirroring `sieve`/`sieve_direct`); keep them in
  sync. Target: factored `bubble` reaches `bubble_direct`'s row within noise.
- [ ] Add callee-body fixtures under `boot/tests/fixtures/cfg/param_thaw/`: positive
  (`sort_return.tw` — owned arg, single return), positive no-escape
  (`sum_scalar.tw` — param mutated then reduced to Int, no vector return), and
  negatives: `arg_alias.tw` (caller reads the arg after the call), `two_callers.tw`
  (one owned + one generic caller → sibling clone), `multi_exit.tw` (callee returns
  the vector from two branches), `non_family.tw` (param not a shipped family).
- [ ] Suite `boot/tests/suites/param_thaw_suite.tw` with a `stage` harness
  reproducing `link_program` order through `variant_specialize` (copy the slice-1
  `s4_stage` pattern), plus `count_op_calls`. Gate: boot-test green (dead code).

### Phase 1 — Caller-side call-argument uniqueness
- [ ] Extend the call-site analysis to classify each vector argument as
  `owned-dead` (uniquely owned, not read after the call) vs `shared`/`live`.
  Consume existing `sound-uniqueness` liveness/ownership facts — do not add lattice
  state. Printable via `twk ir --sites` (add a `param-thaw` candidate row).
- [ ] Negative-matrix tests from the fixtures (alias-after-call ⇒ `shared`).

### Phase 2 — Param ABI upgrade + callee-body region
- [ ] For a parameter proven `owned-dead` by **every** routed caller, upgrade the
  owned clone's param + return ABI to `MutVec<fam>` (reuse
  `mutvec_repr.apply_mutvec_call_abi_upgrades`).
- [ ] Lower the callee body: `get`/`set`/`len`/index uses on the thawed param →
  `mutvec_*`; single `return` → one `mutvec_freeze`; verify the reject-by-default
  continuation verifier accepts the body (single exit, no capture/escape of the
  raw handle). Reuse `mutvec_call_verify`.
- [ ] Caller call-result slot typed `MutVec<fam>`→frozen `PVec<fam>` (no rebox).

### Phase 3 — Mixed callers + fallback hardening
- [ ] Sibling `…$mv` clone for owned callers when only some routed sites qualify
  (HP-5). Generic persistent clone unchanged for the rest.
- [ ] Full negative matrix green (each negative stays persistent); guard fixture
  asserting a non-owned caller never reaches the MutVec ABI.

### Phase 4 — Perf + self-host gate
- [ ] `bubble.tw` factored form reaches `bubble_direct.tw`'s row within noise;
  record before/after in this doc. Confirm the emitted `bubble` clone calls
  `mutvec_get_i64`/`set_i64`, not `rt_arr__get`/`set` (`twk wat --func bubble --calls`).
- [ ] Non-Int family fixture (Float/Byte) proves family-generality end-to-end.
- [ ] Compiled-and-run checksum guard in the suite (slice-1 suites were WAT/ANF-text
  only — close that gap here).
- [ ] Self-host fixed point + boot-test + rust-test green.

## Open questions

- **Interaction with the ANF inliner / closure-devirtualizer.** Slice 1 added a
  standing guard that the routed call *survives* as a plain call post-specialize;
  param-thaw needs the same guard, and must decide the order vs any pass that would
  inline `bubble` into its caller (if inlined, the inline-form region fires and
  this slice is moot for that call — which is fine, but the two must not fight).
- **Does the caller-argument uniqueness reuse the recursive-summary ownership
  facts as-is, or need a call-argument-specific summary?**
- **Recursive mutating functions** (callee calls itself with the thawed param): in
  scope eventually; confirm the single-exit/continuation verifier handles the
  recursive edge, or defer to a later slice.

## Residual after this slice (not an ownership gap — do not conflate)

Once the flat path fires there is a **separate, size-dependent residual that is
orthogonal to this slice** — and whose attribution is **not yet settled**. At
n=2000 the flat path is competitive with Node/Go; the gap only opens at scale
(~15× Node at n=10000, degrading worse than n²), pointing mainly at memory/cache
behavior of the GC array, with smaller cold→warm tier-up (~2×) and verbose emitted
IR (no LICM/CSE/copy-prop, boolean-materialized conditions) as secondary factors.
Do not quote a single "×off native" figure. Full characterization belongs to
[[project_typed_vector_repr]]'s read-wall track and is sequenced **after** this
slice — thaw first routes idiomatic factored code onto the flat path, *then* close
whatever remains at scale. See the "Residual" note in
[`inplace-pattern-coverage.md`](inplace-pattern-coverage.md) Pattern D.
