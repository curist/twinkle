# Implement param-sourced thaw for MutVec

**Status** — Ready for implementation. Decisions recorded in the
[spec](param-sourced-thaw-mutvec.md). Applies to the boot compiler, S4 slice 2.

## What should change

A fresh primitive vector passed at last use into a mutating helper should stay
flat from construction through the helper's loops. In the running example,
[`bubble.tw`](../../examples/performance/awfy/twinkle/bubble.tw), the original
caller still reads `sorted` after the call. Only the old `arr` must be dead.

| Stage | Before | After |
|---|---|---|
| Caller | Build, freeze, call `bubble(arr)` | Build flat, call private `bubble$mv(arr)` |
| Helper | Persistent indexed reads and writes | Flat reads and writes, including both sides of the swap |
| Vector exit | Return the current vector | Freeze once and return a persistent vector |
| Scalar exit | Return the reduction | Return the reduction without freezing |

On 2026-12-12, using a compiler rebuilt from `6b92e68c`, the warm AWFY
median at n=2000 was 189.63 ms/call for factored bubble and 2.09 ms/call for
[`bubble_direct.tw`](../../examples/performance/awfy/twinkle/bubble_direct.tw).
Both produced checksum `2657177200`. The direct form also avoids a boundary
freeze, so compare the costs of the loop and the handoff separately if needed.
Re-establish the baseline in the session that measures the change.

## 1. Pin the input and the fallback

- [ ] Add `boot/tests/suites/param_thaw_suite.tw` and register it in
  [main.tw](../../boot/tests/main.tw). Reuse the public
  [mutvec_call_stage](../../boot/tests/suites/mutvec_call_suite.tw) for
  `prime`, `spec`, `sem`, builtins and environment. Use `prepare_codegen` for
  assertions about committed routes and physical types.
- [ ] Add fixtures under `boot/tests/fixtures/cfg/param_thaw/`. Start with
  `sort_return.tw` matching the nested swap loop and `sum_scalar.tw` using
  `Vector.make`. Use the actual AWFY entry as a separate integration check.
  Keep the fixtures large enough to preserve a direct call. Assert that the
  post-specialization caller still has the expected direct call and that the
  callee still has indexed writes. Match by definition and site, never by
  a literal function number.
- [ ] Capture the optimized shape of `collect` with and without an `AInit`
  between its freeze and the call. Check the call consumes the old local and
  binds a distinct result. Include a locally inlined control handled by S2.
- [ ] Add `arg_alias.tw` and `two_callers.tw`. Read the original vector after
  the call on the shared path and check its contents as well as the sorted
  result. Exercise both paths in the same executable.

**Gate** — The harness distinguishes direct calls from local regions, observes
the baseline checksum and catches mutation through a surviving alias. Keep
these fixtures working when specialization is disabled.

## 2. Join call ownership with a rewritable producer

- [ ] Add `boot/compiler/codegen/mutvec_param_region.tw`. Return deterministic
  candidate records containing caller, call-result local, generic and actual
  targets, receiver index and local, producer, vector mono, family and verdict.
  Key by `vid.site_key(caller, result)`. Keep the receiver index explicit.
- [ ] Pass the exact `sem_env` from [prepare_codegen](../../boot/compiler/codegen/codegen.tw)
  to the parameter pass. Run it on the module returned by
  [run_mutvec_call](../../boot/compiler/codegen/mutvec_call_phase.tw) before
  `convert_closures`. Preserve wrapper and aggregate decisions. Track which
  functions those passes touched and skip overlaps. No prior view or summary
  means no candidates, including `TWINKLE_VARIANT_SPECIALIZE=0`.
- [ ] Index original functions and current definitions once. Scan direct
  `ACall(.AGlobalFunc(...), args)` sites in program order. Filter first for
  a primitive vector argument from a supported producer and a callee with a
  receiver write. Do not start from `spec.routes` or `route_caller_funcs`.
  The generic bubble call and scalar reduction may have no route at all.
- [ ] For each surviving original caller, run
  [call_uniques_sited](../../boot/compiler/ownership.tw) once on its
  `spec.pruned_view` function using `spec.summary`, builtins, matching
  semantics, empty suppression and empty entry seeds. Skip generated callers.
  Require an exact matching site, argument list and `arg_unique[k]`. This
  already checks ownership, validity, last use and duplicate operands.
  A live alias, missing proof or stale identity rejects the site.
- [ ] When 8G retargeted the call, require a successful route matching the
  site, generic target and current clone. Build from the generic definition
  and verify its body independently. Reject ambiguous, recursive, capped or
  conflicting routes. Never borrow an owned clone's entry seeds for the new
  sibling. Keep the original seed table for unchanged clones.
- [ ] Require [classify_producer_prime](../../boot/compiler/codegen/mutvec_call_region.tw)
  and `sole_receiver_index`. Validate the complete use chain, including the
  optional copy source, builder aliases and push results. Only allow a fresh
  builder, its initialization aliases, pushes during construction, one freeze
  and the handoff, or a direct make and handoff. Reject extra readers of the
  original producer, retained aliases, second freezes, foreign rebinds or
  calls. Require construction and handoff on the same straight-line path,
  allowing the collect's fill loop. A call inside a loop must not consume a
  handle constructed outside it repeatedly.
- [ ] Check exact parameter/argument mono equality and `elem_family_of` for
  Int, Bool, Float or Byte. `repr_agrees` alone also admits boxed families.
  Get op suffix and physical representation from the family registry.

**Gate** — In discovery-only tests, prove the eligible site in each positive
fixture, including the case with no 8G clone. Fail closed for duplicates,
live inputs, captured aliases, foreign producers, typed builder shapes the
rewriter cannot handle, and synthetic stale routes. Compare the untouched
module fingerprint and ABI upgrade list against the existing S4 output.

## 3. Verify structured callee bodies

- [ ] Add `boot/compiler/codegen/mutvec_param_verify.tw`. Compute recursive
  membership once from the original view using [order_sccs and callee_ids](../../boot/compiler/summary.tw).
  Reject components with multiple members and singletons that call themselves.
  Check the generic identity even when the actual target is a clone.
- [ ] Implement a dedicated structured verifier. Keep
  [verify_clone_continuation](../../boot/compiler/codegen/mutvec_call_verify.tw)
  and [analyze_flat_continuation](../../boot/compiler/codegen/mutvec_propagate.tw)
  strict for their straight-line clients. Produce an explicit list of approved
  operations keyed by result local, the receiver parameter local, and the exit
  kind. Reject unclassified uses.
- [ ] Maintain one invariant at each statement boundary. The parameter local
  is the only usable handle. Consume a write and its immediately following
  reclaim as one unit, `t = set_unsafe(h, i, v)` followed by `assign h = t`.
  Require that the assignment is the sole use of `t` in the whole body.
  Reject reads of old aliases, intervening uses, reassignment from elsewhere
  or a pending result crossing a control-flow edge. Require a verified write.
- [ ] Visit both branches, every match arm and every loop body. Each normal
  join, backedge, break and continue must preserve the same receiver local
  without carrying the handle as a value. Check conditions, scrutinees,
  closure captures, defer bodies and terminals too. Reject nested returns,
  handle-valued branch results, stores, indirect uses and passing the handle
  to another user function. Unrelated scalar calls such as `inc` are fine.
- [ ] Accept one outer `Atom` or `Return(Some(...))` carrying the receiver or
  a primitive scalar. Match the declared return mono. Reject any other exit.
  Distinguish indexed reads, optional reads and length as separate operations.

**Gate** — Test a swap under nested loops, conditional writes, zero iterations
and scalar reduction. Reject early returns, an escaping temporary, a stale
read between write and reclaim, a second receiver, recursion, mutual recursion
and capture. Use constructed ANF for malformed cases the optimizer erases.

## 4. Build and commit one complete handoff

- [ ] Add `boot/compiler/codegen/mutvec_param_rewrite.tw`. Group verified
  sites by generic function, receiver index and family. Always create a private
  sibling for a nonempty accepted group, even if all visible callers qualify.
  This preserves indirect users and avoids changing an existing function ABI.
  Allocate collision-free IDs after existing S4 siblings, in program order.
  Use a deterministic `$mv` name with a disambiguator when needed. Count
  existing variants and siblings against `variant_cap` before reserving one.
- [ ] Reuse [rewrite_regions_in_func](../../boot/compiler/codegen/mutvec_region.tw)
  for the caller producer with `escapes = false`. Verify the actual rewrite
  succeeded. The make or builder creation and pushes must be flat and the
  old builder freeze eliminated. The existing helper can silently return the
  original function. Retarget only the approved call-result locals.
- [ ] In the sibling, rewrite exactly the certified indexed reads, length and
  writes using family builtins. Preserve assignments, spans and all unrelated
  operations. Reuse the op mapping in `mutvec_call_phase` where semantics match.
  For a vector exit insert a fresh `mutvec_freeze` local, register its vector
  type in `op_result_mono` and return that local. For a scalar exit leave the
  tail alone. Derive the receiver mono from the parameter.
- [ ] Handle [optional get](../../docs/API.md) separately. Its result is
  `Option<T>` while `mutvec_get` returns `T` and traps outside the logical
  length. Guard the flat read with `0 <= i && i < len` in full Int width,
  construct Some only on the in-range branch and None otherwise. Preserve
  the original optional result type and register fresh locals. Until that
  expansion is verified, reject the entire candidate containing optional get.
- [ ] Append a `MutVecCallAbiUpgrade` with the sibling ID, receiver parameter
  local, family, vector mono and `return_mutvec = false` for **both** exits.
  [apply_mutvec_call_abi_upgrades](../../boot/compiler/backend/mutvec_repr.tw)
  then types the receiver alone. Check `route_typed_vec` owns the freeze result
  and the call agrees with the persistent return ABI. No cast between MutVec
  and PVec is legal.
- [ ] Stage caller edits, sibling definitions, retargets and upgrades together.
  Validate them against the final module before publishing. Compose disjoint
  edits per caller, reject overlaps, and discard a failed group in full.
  No approved calls means no orphan sibling or upgrade. Preserve existing
  S4 decisions exactly when no group commits.
- [ ] Wire the committed module into closure conversion and mutable decisions.
  The current producer receives pre-S4 reuse inputs. For the first implementation,
  when any parameter group commits, supply `no_reuse_view()`,
  `no_reuse_summary()` and `no_reuse_fix_cache()` to the producer while retaining
  existing seeds. This prevents stale analysis of rewritten callers. Keep the
  fast path for unchanged modules. Measure this cost before considering selective
  invalidation of affected callers and their dependencies.

**Gate** — Verify the prepared parameter, return and caller result slots in
both exit modes. Check mixed callers, multiple accepted sites, a refused cap,
a failed producer rewrite and a generic function also used as a value. A
rejected call must retain its prior target and representation.

## 5. Audit and verify end to end

- [ ] Expose final per-site decisions through `PreparedCodegen` and
  [render_census_report](../../boot/commands/ir.tw). Render `param-thaw` rows
  in `twk ir <entry> --census --sites` with site, target, receiver, family,
  exit, selected sibling or fallback reason. Use the committed decision.
  Keep pre-specialization census totals separate.
- [ ] Execute compiled examples following the
  [boxed runtime suite](../../boot/tests/suites/mutvec_boxed_runtime_suite.tw).
  Cover all primitive families, both producer shapes, empty and singleton
  vectors, repeated values, alias preservation and both exit kinds. Exercise
  negative, upper-bound and large Int optional indices. Run trapping indexed
  reads and writes separately so an expected trap cannot end the suite.
- [ ] Compare with specialization disabled for observable results. Inspect
  the selected sibling's WAT, since the persistent generic may coexist.
  Require flat reads and writes in the loop, exactly one freeze for returned
  vectors, none for scalar exits, and no persistent receiver operations.
- [ ] Run the [spec's verification gates](param-sourced-thaw-mutvec.md)
  sequentially at each behavior change. Format each edited Twinkle file and
  lint the affected entries. Check deterministic output and unchanged WAT
  for unrelated fixtures. Track self-build timings with `TWINKLE_TIMINGS=1`.

```sh
make bundle-cli
target/twk run boot/tests/main.tw
cargo test --release
```

- [ ] Run the following with the rebuilt CLI. Repeat warm runs in the same
  session and divide each benchmark's elapsed time by its own iteration count.

```sh
entry=examples/performance/awfy/twinkle/main.tw
target/twk ir "$entry" --census --sites
target/twk wat "$entry" --func bubble --calls
target/twk run "$entry"
TWINKLE_VARIANT_SPECIALIZE=0 target/twk run "$entry"
```

**Acceptance** — Record before/after medians, run-to-run variation, checksums,
WAT evidence and self-build impact here. Aim for factored bubble to match
the direct form within observed noise. If a repeatable gap remains, isolate
the freeze and subsequent persistent checksum reads before attributing it to
the loop. Keep larger-input flat-array performance in the
[separate investigation](inplace-pattern-coverage.md).
