# Ownership analysis throughput

Goal — reduce the time the self-hosted compiler takes to compile
`boot/main.tw` while preserving ownership decisions and emitted Wasm.
This work is separate from [param-sourced thaw](../param-sourced-thaw-mutvec.md),
which targets generated user programs.

| Priority | Work | State |
|---|---|---|
| 1 | Land integer-set and liveness improvements | Implemented |
| 2 | Land redundant fixed-point elimination | Implemented |
| 3 | Optimize predecessor joins and widening | Implemented |
| 4 | Investigate a dirty-predecessor liveness worklist | Next experiment |
| 5 | Reduce speculative field-tier specialization | After the worklist decision |

Work on one priority at a time. Record the measurements and the decision here
before moving on. A negative result with a reproducible explanation closes
an investigation.

## Results

The final implementation rebuilt a frozen copy of `90c6cda0` in
**21.62–21.71 s**, down from **28.47–28.49 s** with the original compiler.
That saves about 24% of build time. Both compilers produced identical Wasm
for the same input. The new compiler also reached the self-host fixed point
and passed the boot and Rust suites. `TWINKLE_SEEDVERIFY=1` produced the same
bytes. The FIXVERIFY census matched the frozen baseline, including its
existing mismatches in `collect_global_monos_expr`, `merge_roots`,
`scan_func_field_stores` and `unique_analysis_diags`.

Measurements used the same Deno driver and working directory, in baseline,
changed, changed, baseline order. Run a fresh comparison for the next change.

### Prototype measurements

On 2026-12-12, Deno on Apple silicon ran freshly built compiler payloads
against the same source at `90c6cda0`. The normal ownership passes were enabled
when timing the builds. The table gives wall times with diagnostics off.

| Compiler payload | Observed self-build time |
|---|---|
| Baseline | 28.00–30.57 s |
| Priority 1 prototype | 24.00–24.45 s |
| Priorities 1–3 together | 21.45–21.54 s |

The combined prototype produced byte-identical output on the fixed input and
rebuilt itself byte-for-byte. Priorities 2 and 3 were measured together, so
their individual contributions are unknown. Run fresh comparisons for future
changes, especially after refactoring.

A separate V8 GC trace showed cumulative allocations falling from roughly
178 GB to 122 GB. Pauses decreased from 3.89 s to 3.31 s while wall time fell
from 28.32 s to 21.91 s. Most of the saving came outside GC pauses.
The CPU profile highlighted backward liveness, repeated dictionary lookups
in predecessor joins and vector construction in `int_keys_union`. The optimized
ANF showed no hot primitive parameter update loop like AWFY bubble.

## Implemented changes

All three changes live in [ownership.tw](../../../boot/compiler/ownership.tw).

1. **Integer sets and liveness.** Detect duplicate insertions before building
   a prefix and disjoint differences before copying. Use indexed block lookup
   only when the stored ID matches. Preserve the fallback for other layouts.
   Reuse sorted live sets on parameter-free edges and the first union with an
   empty accumulator. Filtering a sorted unique set preserves its order.
2. **Fixed-point reuse.** Share initial loop seeds. Reuse the cold solution
   from `stabilize_seeds` only when no seeds were retracted and the final field
   seed is empty. Otherwise recompute cold. This is independent of
   `TWINKLE_8G_FIXREUSE`, which already defaults on across compiler passes.
3. **Predecessor joins and widening.** Look up predecessor maps once per
   join and retain their edge positions. Unprocessed predecessors contribute
   nothing. Processed empty maps contribute defaults. Only sparse joins can
   return early when all sources are empty. In `merge_targeted`, return the
   next map unchanged when no lock exists or can be introduced. Read the
   previous value only for a changed key with history.

## 4. Investigate a dirty-predecessor liveness worklist

**Hypothesis** — after the first backward sweep, many blocks have unchanged
successor inputs. Skipping their scans may pay for maintaining a worklist.

- [ ] Profile `compute_liveness_labeled` again after priorities 1–3. Separate
  pruning, summary and analysis calls. Measure scans, changed live-in sets,
  live-out-only changes and time spent on small versus large functions.
- [ ] Preserve the current full sweep as a temporary differential reference.
  Start every block dirty, including disconnected blocks. Visit blocks in the
  current reverse vector order. Clear a block before processing it so a self
  edge can enqueue it again. When live-in changes, mark each predecessor
  dirty using its actual block ID. Process later positions in this sweep and
  already visited positions in the next. Stop when no dirty blocks remain.
- [ ] Always store changed live-out, even if a local definition kills the
  difference before entry. Only live-in feeds predecessors through
  `edge_live_contribution`. Preserve edge-argument translation, terminator
  uses, assignment kills and pattern-bound locals. Leave the forward solver
  and its widening order alone.
- [ ] Compare both live sets for every block against the reference. Cover
  self-loops, nested loops, joins with different positional arguments, a
  live-out-only change, disconnected blocks and non-dense block IDs. Include
  repeated pruning and the real self-build.
- [ ] Apply the verification protocol below. Keep the change only if savings
  survive repeated end-to-end measurements. If worklist bookkeeping dominates,
  record the result and revert only the experiment.

## 5. Reduce speculative field-tier specialization

**Hypothesis** — many record-reconstruction candidates pay the cost of an
ownership solve before failing a necessary condition for publication.

- [ ] Profile [summary.tw](../../../boot/compiler/summary.tw) from
  `candidate_variants` through `run_scc_variants` and `variant_valid`.
  Separate shell and field candidates, rejection causes, solver visits,
  publications and final routes. Compare against the current baseline.
- [ ] Identify a cheap, provably necessary condition for the field branch.
  Validation requires an in-place path, a fresh returned record and direct
  lineage from the requested input fields. A generic summary alone can lose
  facts that the seeded analysis recovers. Treat uncertain cases as eligible.
- [ ] Run the proposed filter in observation mode first. Compare the complete
  published keys and summaries, including recursive peers. A candidate that
  eventually fails can still influence other members through the optimistic
  overlay. Prove that excluding it preserves their results or leave the
  component unchanged.
- [ ] Keep shell behavior, deterministic ordering, clone caps and fallback
  routes stable. Compare routes and generated code on recursive aggregates,
  boxed vectors, record reconstruction and the boot self-build. Apply the
  protocol below and document the decision.

The [prior investigation](compiler.md) attributes the variants regression to
additional field candidates and more expensive solves. Gating
`projected_shell` alone was a measured dead end.

## Verification protocol for each experiment

1. Save a baseline compiler payload and freeze the input tree **before**
   editing. Compare old and new compilers against the same source, in the
   same directory, using `BOOT_WASM` with the Deno driver. Alternate runs
   sequentially. Time builds without tracing and collect phase timings in
   separate runs with `TWINKLE_TIMINGS=1`.
2. Require byte-identical output on that fixed input. For each compiler run
   with both `TWINKLE_FIXVERIFY=1` and `TWINKLE_FIXVERIFY_CENSUS=1`. Compare
   sorted unique `[fixverify:census]` rows against the baseline. Investigate
   every new mismatch. The first-mismatch trap alone is misleading on a
   baseline with known mismatches. Use `TWINKLE_SEEDVERIFY=1` for seed changes.
3. Format edited Twinkle files and lint affected entries. Run the following
   sequentially. Require stage3 and stage4 to match, and inspect the test
   results. Keep unrelated workspace edits out of the commit.

```sh
make bundle-cli
target/twk run boot/tests/main.tw
cargo test --release
git diff --check
```

For the fixed input, use absolute paths for the payload, driver and output
and run from the frozen project root.

```sh
BOOT_WASM="$payload" deno run --allow-read --allow-write --allow-env \
  "$repo/tools/js_runtime/deno_main.mjs" build boot/main.tw -o "$output"
```
