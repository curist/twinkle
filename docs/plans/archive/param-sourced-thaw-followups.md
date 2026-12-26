# Param-sourced thaw follow-ups — work deferred out of S4 slice 2

> **History.** This describes the ownership analysis that was removed on 2026-12-26. Updates in place are now decided at run
> time, see [runtime-uniqueness.md](../runtime-uniqueness.md). The passes named here are deleted, and so are `twk ir --cfg` and
> `twk ir --census`. The text below is as it was.

Tracks everything deferred while implementing [param-sourced thaw](param-sourced-thaw-mutvec.md)
(interprocedural MutVec storage S4 slice 2, landed on branch
`param-sourced-thaw-mutvec`). The feature itself is complete: the caller's
producer, the private `$mv` sibling, the ABI upgrade, the census table and the
runtime/WAT suites all land together and are verified end to end.

Nothing here is load-bearing for the landed behaviour. Every item below was
triaged by the final whole-branch review as "keep, fix opportunistically": the
compiler fails closed in each case, so none can reach emitted code today. They
fall into five groups, in the order worth doing them:

| # | Area | Lead item | Why now |
|---|------|-----------|---------|
| D | Deferred scope | Optional-read expansion, arbitrary `PVec` thaw, global `init_hinge` fix | These are what turn the feature from "bubble-shaped" into general |
| A | Compiler / analysis | Suffixed-freeze producer, pass cost, `accept`-field disagreement | Correctness-discipline and compile-time cost |
| E | Pre-existing defects | `Vector.make<Byte>` boxing miscompile | Real miscompile, found but not fixed here |
| B | Tests / harness | Missing negative coverage, duplicated compiles | Test precision and suite cost |
| C | Observability | Census shows the generic target, not the clone | Reporting detail |

Deferred items are recorded with `file:line` anchors as of the landing commit;
expect drift.

---

## D — Deliberately deferred scope

### D1. Optional-read expansion (`Vector.get`)

**State.** `mutvec_param_verify` classifies an optional get as its own
`OptionalRead` op (`boot/compiler/codegen/mutvec_param_verify.tw:26`, accepted
at `:485`), and the rewriter refuses any candidate that contains one
(`mutvec_param_rewrite.tw`'s `has_optional_read` gate). The plan's own text
says to reject until the expansion is proven, so this is intended — but the
safety of the split currently rests on two distant places agreeing (the
verifier accepts the op; the rewriter must refuse the candidate), which is
exactly the shape a future edit breaks silently.

**What the expansion needs.** `mutvec_get` returns `T` and traps outside the
logical length, while the persistent op returns `Option<T>`. A rewrite must
guard the flat read with `0 <= i && i < len` in full Int width, construct `Some`
only on the in-range branch and `None` otherwise, preserve the original
`Option<T>` result type, and register the fresh locals in `op_result_mono`.
Always using the guarded form is the simpler sound choice; an unguarded fast
path needs the index proven in range, which this slice does not do.

**Until then.** Move the refusal from prose into data: either reject the op in
the verifier until the rewrite exists, or carry an explicit
`rewritable: Bool` / ops split on `MutVecParamBody` so the refusal is
structural.

### D2. Thaw from an arbitrary incoming `PVec`

The slice accepts only a caller-built `collect`/builder freeze or `Vector.make`.
A vector that arrives from elsewhere (a stored field, a call result, a parameter
of the caller) stays persistent — there is no `PVec → MutVec` conversion and no
cost model for one yet. The census shows the concrete instances this leaves on
the table: `nbody`'s `advance` and `energy` are rejected for
`non-straight-line-handoff` and `no-receiver-write` respectively, so the nbody
shape named in the S4 design is **not** covered by this slice.

### D3. Make the `L = init L` canonicalization global

Ownership's `init_hinge` (`boot/compiler/ownership.tw:4025`) takes the
"alias: both Shared" branch whenever the source is live afterwards, which for
`src == result` — the degenerate self-copy the optimizer leaves behind for an
inline argument — demotes a local for no semantic reason. Discovery works
around this locally by erasing `L = init L` from its analysis CFG and recording
`canonicalized_view` on the candidate; every consumer that re-verifies ownership
must apply the same canonicalization (`mutvec_param_rewrite` does).

A two-line no-op for `src == result` in `init_hinge` would delete the
workaround and benefit every ownership consumer. It is deferred because it
changes analysis results globally (8G in particular) and therefore needs the
full gate: self-host fixed point, boot suite, `cargo test --release`, and a byte
-comparison of emitted WAT for unrelated fixtures.

### D4. Rejected-by-design shapes

These stay on the persistent path on purpose, and each would need its own
soundness argument to accept: self-recursion and mutual recursion (a recursive
handoff needs a proof for every entry and backedge, and a decision about where
the single freeze belongs); more than one receiver; boxed element families;
record carriers; closure captures of the receiver; forwarding the handle to
another user function; a second freeze of the same builder; chaining one flat
return into another call; a call inside a loop repeatedly consuming a handle
constructed outside it; receiver use inside a `defer` body (freeze ordering
around deferred mutation is outside this proof).

### D5. Non-i64 collect producers are uncommittable

`producer_rewrite_ok` recognizes only the unsuffixed `vector$builder_freeze`
(`mutvec_param_rewrite.tw:720`), while discovery's `is_freeze_op`
(`mutvec_param_region.tw:741`) also accepts `vector$builder_freeze<suffix>`.
A `collect` over a non-i64 family is therefore discoverable and verifiable but
silently never commits. Mirror the `all_families()` loop, or narrow discovery
and say so — either way the two predicates must agree.

---

## A — Compiler and analysis hardening

| # | Item | Where | Note |
|---|------|-------|------|
| A1 | `run_mutvec_param` costs ≈195 ms per compile even when nothing commits | `mutvec_param_region.tw:284` (`prior_s4_touched`) | Boot claims no parameter-sourced site, so this is pure discovery cost. Dominated by hashing a one-function `AnfModule` for every function. Lever: skip the pass for modules with no direct call whose vector argument has a producer, or compute the S4 delta once. |
| A2 | `MutVecParamRewrite.sites` means different things per entry point | `mutvec_param_rewrite.tw:48` | `rewrite_verified_param_regions` returns only the verifications passed in; `run_mutvec_param_rewrite` widens to all discovered sites in discovery order. Undocumented; one suite test relies on the narrow form. |
| A3 | Failure paths fabricate an upgrade next to `ok: false` | `mutvec_param_rewrite.tw:1094` | `clone_func: -1`, `fam .I64`, `vector_mono .Vector(.Int)`. Both callers check `ok` first, but the object invites mis-application. Return `MutVecCallAbiUpgrade?`. |
| A4 | `MutVecParamVerification.candidate.verdict` is always `.Accept` while `verdict` may reject | `mutvec_param_verify.tw:68` | Two fields that can disagree; a consumer filtering on `candidate.verdict` would treat a body-rejected candidate as approved. Drop the inner verdict or fold the reason into it. |
| A5 | Rejected candidates always report `canonicalized_view = false` | `mutvec_param_region.tw` (the `pending` path) | The flag is only assigned on the path that keeps a candidate, so the census is imprecise for rejects. Harmless for the accept contract. |
| A6 | A definition-less (builtin) callee now vanishes from the census | `mutvec_param_region.tw` (callee resolution before record creation) | Deliberate: builtin calls must not be reported as `stale-call`. A user call whose definition is missing would lose its explanation; the `touched`/generated-caller guards make that unreachable today. |
| A7 | `optional-read` reason precedence can mask `stale-verified-body` | `mutvec_param_rewrite.tw:333` | A stale body that also has an optional read reports `optional-read`. Cosmetic in an audit table, but it hides a regression. |
| A8 | `stale-identity` also fires when `pruned_view` is empty | `mutvec_param_verify.tw:618` | Under `TWINKLE_VARIANT_SPECIALIZE=0` the view is documented empty, so every candidate rejects with a misleading reason. Fail-closed; fall back to a direct self-edge check or document it. |
| A9 | Dead `.Incomplete` variant | `mutvec_param_region.tw:39`, `:95`, `:485` | Every path out of `analyze_site` sets a real reason or pends, and `finalize_pending` overwrites it. |
| A10 | `receiver` uses a `-1` sentinel for "absent" | `mutvec_param_region.tw:77` | A `LocalId` with `{ id: -1 }` conflates a sentinel with a real id in a record the census renders. Prefer `LocalId?`. |
| A11 | `is_freeze_op` re-resolves `vector$builder_freeze<suffix>` per call | `mutvec_param_region.tw:741` | String interpolation plus dict lookup, called per call op inside fill loops. Precompute the id set in `BuilderIds`. |
| A12 | `expr_uses(ctx.whole, result)` runs per write | `mutvec_param_verify.tw:451` | Quadratic in body size. Fine for helper-sized callees; build a use-count dict once per body if verification ever becomes hot. |
| A13 | Six structurally identical expr/op walker pairs | `mutvec_param_region.tw` | ~200 lines over the same four structured ops. Matches house style, but it is the boilerplate `docs/plans/fold-core-expr.md` exists to remove. `count_builder_pushes` and `collect_push_results` walk the same body twice. |
| A14 | `atom_eq` is triplicated | `mutvec_param_rewrite.tw:116` plus the region module and the suite | Adding an `Atom` variant is compiler-caught in all three, so this is maintenance, not hazard. One shared `Atom` equality. |
| A15 | Unreachable `_ =>` in the reclaim path | `mutvec_param_verify.tw:444` | `is_receiver_write` already matched `ACall` with `args.len() == 3`, so `scan_write` indexes `args[1]`/`args[2]` on a caller invariant. Move the length guard into `scan_write`. |
| A16 | Three inline `no_reuse_*` ternaries | `boot/compiler/codegen/codegen.tw:237`, `:242`, `:248` | Bind `reuse := !param_rewrite.changed` once. |
| A17 | The inserted freeze uses `span.unknown()` | `mutvec_param_rewrite.tw:883`, `:896` | A trap inside the boundary op is not source-mapped even though the `.Return` case has a span. |
| A18 | `prime` is documented as the post-slice-1 module | `mutvec_param_region.tw` (`run_mutvec_param_rewrite` doc) | It must be the **pre-8G** module: `original_index` and `generic_target` come from it. Passing the post-module makes `generic == actual`, so every retargeted site rejects as `stale-route` — fail-closed but silent. |
| A19 | `family` is computed twice for the same mono | `mutvec_param_region.tw:623` | The local `family` binding exists only to unwrap `c.vector_mono`; fold both into one `case`. |

---

## E — Pre-existing defects found along the way (not caused by this branch)

### E1. `Vector.make<Byte>` with an Int literal fill is a boxing miscompile — FIXED

**Symptom.** `xs: Vector<Byte> = Vector.make(4, 1)` boxed the fill as
`rt_types__BoxedInt` while reads cast the element to `i31`, so the read trapped.

**Cause.** Not `Vector.make`, and not inference: the checker solves the literal
to `Byte`. Lowering to ANF then dropped that type, because the literal atom had
no way to say it was a `Byte`. Every consumer without another source for the type
treated it as `Int`: vector append and index write, `collect`, `Cell` contents,
dict values, closure arguments, early `return`, and dense `case` tables. A
literal `Byte` dict key was the worst case, since it missed silently.

**Fix.** ANF and the prepared IR carry a distinct `ALitByte` atom, and the
verifier now rejects an Int literal in a `Byte` slot. Covered by the
`byte literal:` fixtures in `codegen_integration_suite.tw`; the runtime matrix
no longer needs its module-level Byte constant.

### E2. `ownership.init_hinge` demotes a self-copy

Described under D3. Pre-existing imprecision in a shared analysis, not
introduced here; this branch works around it locally and records the
dependency on each candidate.

### E3. `unused-must-use` finding in the suite run

`boot/tests/suites/parser_suite.tw:2610` discards a `Result`, so every
`target/twk lint boot/tests/main.tw` ends with one finding. Pre-existing; it
means the lint gate's output is never pristine and a new finding is easy to
miss. Fix the fixture's discarded result, or scope the lint run.

### E4. `tests/cow_analysis.rs` census-section parser had gone stale

The `#[ignore]`d audit matched a line exactly equal to `mutable decisions`
while the report had long since grown a `post-S4 mutable decisions` header and
a `param-thaw` block, so it reported "target/twk is stale" instead of failing
loudly. Already out of date at the merge base. Fixed in this branch (`7525ac1e`):
it accepts the new header and stops on the first non-9-column line. Residual: a
genuinely malformed row *inside* the table now truncates silently where the old
code returned an error, and the legacy-header branch is no longer exercised by
the fixture.

### E5. Env-gated CLI steps have no in-repo assertion

`TWINKLE_VARIANT_SPECIALIZE=0` cannot be toggled in-process, so the fixture
comparison is a documented CLI step with expected output
(`boot/tests/suites/param_thaw_suite.tw:112-140`), not an assertion. The
structural guarantee is real — `discover_param_regions` returns `[]` without a
`pruned_view`/`summary` — and the AWFY baseline is re-measured, but a future
regression in the disabled path would only be caught by a human running the
command.

---

## B — Tests and harness

| # | Item | Where | Note |
|---|------|-------|------|
| B1 | The `unclassified-use` catch-all has no test | `mutvec_param_verify.tw:546` | It is the only guard for the brief's mandated "stores / indirect uses" rejection. One constructed `ARecord`/global-store/anyref-wrap shape holding the receiver would cover it. |
| B2 | Several defensive rejects are untested | `mutvec_param_verify.tw:393`, `:416`, `:426`, `:448`, `:499`, `:502`, `:508`, `:577` | Receiver as a let-bound value, if-condition, scrutinee, index, or write value; `Break(Some(scalar))`; `Continue` outside a loop; the identity rejects. Type-unreachable today, but each is the only guard for a named rule. |
| B3 | `redirect_receiver_init` has no rewrite-level slot assertion | `mutvec_param_rewrite.tw:545` | The `receiver != producer_local` alias path is only covered at discovery level plus a compiled-output mirror. |
| B4 | The overlap half of the atomicity test is not load-bearing | `boot/tests/suites/param_thaw_suite.tw` | Replaying the same verified site is also rejected by `producer_rewrite_ok`, so the test passes with the overlap check deleted. Add an overlap-only fixture or drop the claim from the name. |
| B5 | `"not-committed"` placeholder is unasserted | `mutvec_param_rewrite.tw:359`, suite | Every group outcome overwrites it; a skipped group would surface as a plausible reason. Assert it never reaches a rendered row. |
| B6 | Defer accept test only uses a void atom | `boot/tests/suites/param_thaw_suite.tw` | Proves an empty defer does not break the scan, nothing more. |
| B7 | `exercise()` = 396 is asserted nowhere | `boot/tests/suites/param_thaw_runtime_suite.tw:207` | The runtime-matrix checksum lives in a comment; each family is asserted individually, so only a cross-run composition regression could slip. One `assert.equal(exercise(), 396)` makes the documented checksum falsifiable. |
| B8 | The census name assertion cannot detect a resolution miss | `boot/tests/suites/param_thaw_suite.tw` | It compares against `func_name(...)`, which returns `""` on a miss, while the renderer prints `f<id>`; both sides matching wrong is still a pass. Assert the rendered name contains `$mv`. |
| B9 | The runtime fixture imports a test suite | `boot/tests/fixtures/cfg/param_thaw/runtime_matrix.tw:3` | Drags `compiler.pipeline`, `lib.module.loader` and `commands.common` into a program meant to run. Move the helpers into a plain fixture module imported by both. |
| B10 | Audit tests recompile and cross-reference a second WAT | `boot/tests/suites/param_thaw_runtime_suite.tw:306`, `:408` | Each test re-runs the pipeline and `pipeline.emit_wat` re-runs `prepare_codegen`, so sibling ids are looked up in WAT from an independent preparation. Fails loudly if they diverge, but the determinism assumption is uncommented. |
| B11 | `discovery_run` recomputes S4 twice per discovery test | `boot/tests/suites/param_thaw_suite.tw` | Done to have an independent baseline; doubles the most expensive step of every discovery test. |
| B12 | `two_receivers.tw` never takes its indexed-write branch | `boot/tests/fixtures/cfg/param_thaw/two_receivers.tw` | `size = 8` with `i * 3` never exceeds `100 - i`. The static disqualifier is the real check; the runtime half proves nothing. |
| B13 | One test constrains whole-module routes | `boot/tests/suites/param_thaw_suite.tw` (`sum_scalar`) | `pc.specialization.routes.len() == 0` breaks on an unrelated valid route; check the named reduction site instead. |
| B14 | `body_calls` duplicates `count_op_calls` | `boot/tests/suites/param_thaw_runtime_suite.tw` | Generalize the existing helper to take a body string. |

### Pre-existing lint noise in this list's gate

See E3. Also noted at the time: the pre-existing `parser_suite` finding is
outside every diff here, and it kept the "lint clean" claim from being exact.

---

## C — Observability

### C1. The census prints the generic target, not the clone actually called

`render_param_rows` renders `param_func_name(m, c.generic_target)`
(`boot/commands/ir.tw:248`). For an 8G-routed site the row therefore shows the
generic function, not the clone that the call now targets, so a reader cannot
tell from the table which function was cloned. The plan's "target" arguably
meant both; rendering `generic → actual` (or the resolved actual) would remove
the ambiguity.

### C2. `param-thaw` rows are omitted without `--sites`

Deliberate and tested (`boot/commands/ir.tw:332`): the summary census stays
short, `--sites` opts into per-site rows. No action, recorded so nobody
"fixes" it.

---

## Verification expected of anyone taking these items

The compiler-level items (D3, D5, A-items that touch emitted code) need the
plan's full gate, run sequentially: `make bundle-cli`,
`target/twk run boot/tests/main.tw`, `cargo test --release`. Test-only items
need `make boot-test` plus `target/twk fmt` and `target/twk lint` on the
touched entries. Any change to the discovery or rewrite predicates must keep
the census's committed-decision contract: a site the lowering cannot rewrite
must never reach `Accept`.
