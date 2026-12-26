# Two live bugs from the 2026-11-15 review bench

**Status:** both fixed. A landed in `6b92e68c`, B with the commit "Keep a record prefix
that gives a generic field its type". Both bugs reproduced on `5909c51c` with the Sep-30
boot payload.

**History:** `boot/compiler/ownership.tw`, which bug A cites below, was deleted with the static
ownership analysis. Whether a vector is updated in place is now decided at run time, see
`runtime-uniqueness.md`. The fixtures for bug A are still run.

**Origin:** a reviewer benchmark replayed two historical commits (`eec5b40c`,
`90fcd7d7`) as uncommitted diffs. Independent reviewers converged on two defects
that the later fix commits never addressed. Both were then reproduced on the
current compiler.

| # | Area | Symptom | Introduced |
|---|------|---------|------------|
| A | ownership: reconstruction projection move | **miscompile**: a persistent vector is mutated in place while an old record still reads it | `eec5b40c` |
| B | lint: `redundant-record-prefix` field anchor | `twk lint --fix` turns a compiling program into a type error | `90fcd7d7` |

---

## A. Reconstruction-projection move ignores successor-block liveness — FIXED

**Outcome.** `reconstruction_projection_dead` now also requires the base to be dead by
liveness, and three end-to-end run fixtures pin the behavior. Full boot suite green,
`make bundle-cli` reaches the stage3 == stage4 fixed point, AWFY shows no change beyond
noise, and both original repros print `9` / `99001` on the rebuilt CLI.

### Repro

```tw
type State = .{ values: Vector<Int>, count: Int }

pub fn go(flag: Bool) Int {
  values: Vector<Int> = collect _ in range(1) { 0 }
  st := State.{ values, count: 0 }

  next := State.{
    values: st.values.set_at(0, 9),
    count: st.count,
  }

  if flag {
    st.values[0] * 10 + next.values[0]
  } else {
    next.values[0]
  }
}

println(go(true))
```

Expected `9`; `target/twk run` prints **`99`**. A second shape that was reported
alongside it, where the projection is bound to a local first:

```tw
type State = .{ values: Vector<Int>, count: Int }

fn make(n: Int) State {
  values: Vector<Int> = collect i in range(n) { i + 1 }
  State.{ values, count: n }
}

pub fn run(n: Int) Int {
  s := make(n)
  v := s.values
  v2 := v.set_at(0, 99)
  t := State.{ values: v2, count: s.count + 1 }
  if t.count > 0 {
    s.values[0] + t.values[0] * 1000
  } else { 0 }
}

println(run(3))
```

Expected `99001`; `target/twk run` prints **`99099`**. The reviewer that found it
built the compiler from just before `eec5b40c` and reported `99001` there, which points
to that commit as the origin. That pre-commit build has not been rerun independently.

### Cause

`recognize_quartet_moves` (`boot/compiler/ownership.tw:472`) licenses an
`ARecordGet` projection to MOVE when `reconstruction_projection_dead`
(`ownership.tw:504`) says so. On the no-rebind path that function ends with:

```tw
!records.is_empty() and !exit_mentions_local(blk, base)   // ownership.tw:528
```

`exit_mentions_local` (`ownership.tw:369`) only checks the terminator's uses and
the outgoing edge arguments. A local that is simply still in scope in a successor
block is live-out without appearing in either, so this check misses it. `build_if`
creates branch edges with empty argument lists, so after an `if` the old record `st`
/ `s` is read again with no edge argument mentioning it. The projected vector is then
treated as uniquely owned, `set_at` updates it in place, and the successor's
`st.values[0]` reads the mutated backing.

The function's own comment states the intended invariant: "Without a rebind the
old shell must die here." The code checks only part of that.

### Fix — done

The block's full live-out set is already computed and in reach: `blk` is a parameter
of `reconstruction_projection_dead`, and `blk.exit.live` is filled by the liveness
stage before `block_prep` runs. No `scan` threading was needed, so the change is one
condition (`ownership.tw:528`):

```tw
!records.is_empty()
  and !exit_mentions_local(blk, base)
  and !live_contains_int(blk.exit.live, base)
```

1. **A1 — bug pinned.** done. `boot/tests/suites/codegen_integration_suite.tw` gains a
   "Reconstruction-projection moves vs successor liveness" section driven by
   `assert_runs_to` (`boot/tests/helpers/codegen_harness.tw`): it compiles the fixture
   through `pipeline.compile_source` and runs the Wasm via the same `proc.run_wasm`
   path `twk run` uses. The fixtures recompile against the boot sources on every suite
   run, so this is a real RED/GREEN cycle even though `target/twk` itself is prebuilt.
   RED was recorded before the fix:

   ```
   x projection move: sibling read in successor
     -> expected 9, got 99
   x projection move: bound intermediate rebinds a fresh record
     -> expected 0, got 1        (the `if code != 99001 { error(...) }` trap)
   ```

   The seam reports only the guest exit code (0–255), so the second repro asserts with
   `if code != 99001 { error("bad") }` rather than folding the value mod 256 — the
   fixture stays byte-identical to the reported repro, at the cost of reading a trap as
   the failure signal. Run one test with
   `TWK_TEST_FILTER="projection move" target/twk run boot/tests/main.tw`.

   Pointers that look right and are not: `mutvec_call_suite.tw` is CFG/ANF *inspection*
   (fixtures under `boot/tests/fixtures/cfg/mutvec_call/`), and `tests/run/*.tw`'s
   `// Expected output:` blocks stopped being executed when wasmtime was removed.
2. **A2 — full liveness check.** done, as above. `exit_mentions_local` is kept because it
   covers the terminator and edge arguments; liveness covers everything else.
   `blk.exit.live` is populated before the recognizer on every path that reaches
   `block_prep` — `analyze_function`, `call_uniques_sited_with_live`, `summarize_seeded`
   and `run_fixpoint_validated`, each stamping `entry.live` / `exit.live` on the blocks
   it hands downstream (the `cached_fx` reuse path still calls `block_prep` per block
   afterwards). The field-flow scan also stamps liveness for its own flow fixpoint but
   never calls `block_prep`, so it is not a route into the recognizer. Liveness itself
   is the right oracle here: `edge_live_contribution` keeps successor live-ins that are
   not block parameters, which is exactly the case the edge-argument test missed. The
   fixture going green is the end-to-end confirmation.
3. **A3 — rebind path confirmed.** done: `projection move: rebound shell reads the
   fresh record` rebinds `st = next` and reads `st.values[0]` in the successor block;
   it printed the rebound value before the fix and still does. The rebind path
   (`AAssign(base, fresh_record)`) is untouched by the change — the successor reads the
   new shell, so successor liveness says nothing about the old one.
4. **A4 — no measurable perf regression.** The `variant_specialize` / `mutvec_call` /
   recursive carrier fixtures all pass in the full suite. AWFY twinkle suite run twice
   pre-fix and twice post-fix: every delta sits inside run-to-run noise (repeated pre-fix
   runs of unchanged benchmarks differ by up to 6%, e.g. bubble 1781 / 1982 ms), no
   benchmark's checksum changed, and the benches the move licenses were meant to help
   (storage, permute, list, json, bounce, nbody) are flat. Nothing to record under
   `docs/plans/performance/`. Timing alone cannot prove a benchmark no longer used the
   removed move — only that nothing got measurably slower.
5. **A5 — self-host.** done. `make bundle-cli` rebuilt stage0 → stage1 → stage2 and
   reported `Fixed point reached: stage3 == stage4`; the full boot suite passes on the
   rebuilt CLI, and the two original repros print `9` and `99001`.

### Risks (resolved)

- No *measurable* benchmark regression: see A4 — the noise floor is larger than any
  observed delta, so there was nothing to record. That is weaker than "no benchmark used
  the removed move", which timing cannot establish.
- `blk.exit.live` population: verified on every path into `block_prep` (A2).

### Follow-up surfaced by review — FIXED

`quartet_ok` ended with the same terminator/edge-only check when the record is not
rebound. A field that is projected, updated and written back with `ARecordUpdate`
could be moved although a successor block still read the original record. Both
recognizers now share one condition, `dead_at_exit`, which also requires the record
not to be live-out.

This was a latent gap, not a miscompile. No source program reaches it today:

- `ARecordUpdate` comes only from field assignment syntax. Its base is the assigned
  variable, which the next instruction rebinds; an unnamed temporary read only for
  that update; or a module global, which is not a local.
- Copy propagation never replaces a variable that is assigned somewhere, so it cannot
  put another name in the base position.
- An instrumented compiler never took the no-rebind path while compiling itself, its
  test suite, the AWFY programs, the fixtures and the examples.

A new lowering, an inliner or a record-update expression could make it reachable. The
defect is therefore pinned on raw ANF in `cfg_field_facts_suite.tw`, next to a positive
test where the successor reads only the new record. `alias_update_base.tw` checks
printed values for the nearest source forms: a later branch, a loop, an early return, a
helper and a nested record.

The third caller of `exit_mentions_local`, the transport check, does not share the
defect. It looks for mentions of the record in every block of the function, so a read
in a successor is already seen.

---

## B. `redundant-record-prefix` anchors generic record fields — FIXED

**Outcome.** B-conservative, with one difference: the fields of a *named* literal are
anchored by the arity of its name alone, also where the literal itself is not in an
anchored position. `w := Wrap.{ inner: Config.{ .. } }` says which type `inner` has, so
nothing is gained by staying silent there. An anonymous literal passes on the anchoring
of its position, and a declared result anchors only if it is a type without parameters.
Tests in `lint_fix_suite.tw` apply the fixes to whole programs and compile the result.

The boot sources had no findings before or after, because the rule had been applied to
them. For steps B3 and B4, a scratch copy got a name before each anonymous literal where
one is in scope. About one in fifty findings disappears there. Nearly all of those are the
outer literal of a function that returns a generic type, as in
`fn block_map<T>() BlockMap<T> { BlockMap.{ .. } }`, where the shorter form does compile.
That is the cost of B-conservative, and too little to justify B-precise. With all remaining
fixes applied, that copy type-checks.

### Repro

```tw
type Config = .{ a: Int }
type Box<T> = .{ value: T }

b := Box.{ value: Config.{ a: 2 } }
println(b.value.a)
```

`twk run` prints `2`. `twk lint` reports `redundant-record-prefix` on the inner
`Config.{ … }` as auto-fixable. Its edit produces `Box.{ value: .{ a: 2 } }`, which
fails with `no field 'a' on type ?0` / `expected a record type, got ?N`.

### Cause

`walk_expr` (`boot/compiler/lint.tw:2489`) walks every record field value with
`expected = true` under the comment "A record field always carries a declared type"
(`lint.tw:2498`, and the `.Record` arm just below it). That is false for a field
whose declared type is a type parameter. `synth_named_record` instantiates the
record's type arguments as fresh metavariables, so the field's expected type is
unsolved. `check_record_lit` then rejects a bare `.{ … }` against it.

There are three unsound anchors, not one:

- **named literal, generic record** — `Box.{ value: Config.{ … } }` with
  `type Box<T> = .{ value: T }`: the field's declared type is `T` (the repro above).
- **anonymous literal, generic expected type** — `g(.{ value: Config.{ a: 1 } })` with
  `fn g<T>(b: Box<T>) Int`. Confirmed on the current compiler: it fires on `Config` at
  `7:18`, and the stripped form fails `expected a record type, got ?3`. The `.Record`
  arm (`lint.tw:2492`) ignores its own `expected` parameter and hardcodes
  `walk_expr(v, true)`, so every field of *any* anonymous literal is anchored, even
  when the literal itself was reached unanchored (here as a call argument, whose
  parameters are generic).
- **declared-return tail of a generic fn** — `fn mk<T>() Box<T> { .{ value: Config.{ … } } }`.
  `PrefixCtx.returns_typed: Bool` cannot tell `Box` from `Box<T>`, so the tail's field
  type (`T`) is anchored.

This is the same unsoundness class that already removed call-argument anchoring
(`0b896e4e`, "a parameter's declared type can be a type variable"). Field anchoring
was kept as "sound" at the time. It is sound only for non-generic fields.

A variant payload such as `Option.Some(Config.{ … })` was reported as a third
instance at `90fcd7d7`. It no longer fires on the current compiler: a variant
constructor is a `.Call`, and call arguments stopped being anchored in `0b896e4e`.

### Fix

What any fix has to satisfy, from the three anchors above: a field value is anchored
only when its expected type is guaranteed concrete, which (in the syntactic subset
the walk can prove) means the enclosing record type is known **and** has no type
parameters; and an anonymous literal's fields inherit the anchoring of the literal
itself.

A generic-name set alone is not enough — it fixes the first anchor only, and leaves
the plan's own B1 negative test #2 red, because there the offender is `Config`
(arity 0) while the genericity lives in the expected type of the *outer*, anonymous
literal.

The resolved env is already in scope where the pass is built, so the "no type
environment" premise is weaker than it looks: `lint_module(module, env, …)`
(`lint.tw:59`) calls both `PrefixCtx` constructions (`:82`, `:2700`), and
`lookup_type(env, name)` returns a `TypeEntry` whose `arity` is the type-parameter
count (`resolver.tw:588`, entry built at `:1418`).

- **B-conservative (recommended first):** carry the anchor decision instead of a bare
  `expected: Bool`, and compute it per literal:
  - `.Record` propagates its *incoming* `expected` to its entries instead of
    hardcoding `true`;
  - `.NamedRecord(name, …)` passes `field_expected = expected and arity(name) == 0`;
  - a function's tail/return anchor requires a declared return type with arity 0
    (so `returns_typed` becomes "tail anchored").

  This is sound with only name→arity lookups, no expected-type threading. Cost: it
  drops true positives where a concrete expected type reaches an anonymous literal —
  e.g. `fn f(w: Wrap)` called as `f(.{ inner: Config.{ a: 1 } })` fires today and its
  rewrite compiles. Measure that drop in B3.
- **B-precise (later):** thread the resolved expected record name through the walk
  (annotations, declared returns, arm tails) so a concrete instance of a generic record
  keeps its anchors, and decline exactly when the field's declared type mentions a
  parameter. That is what recovers the B-conservative drop; it is not the same
  machinery the deferred call-argument anchoring needs, so the two can be decided
  separately.

Steps:

1. **B1 — pin the bug.** In `boot/tests/suites/lint_pass_suite.tw`, next to the
   existing `rp_findings` tests, add these negative tests:
   - the `Box<T>` repro above (inner literal must not fire);
   - an anonymous outer record against a generic expected type:
     `fn g<T>(b: Box<T>) Int { 0 }` with `g(.{ value: Config.{ a: 1 } })` — fires today,
     so it pins the `.Record`-arm half of the fix;
   - a declared-return tail whose return type has parameters:
     `fn mk<T>() Box<T> { .{ value: Config.{ a: 1 } } }`;
   - `Option.Some(Config.{ a: 1 })` (does not fire today; pin it so it stays that way).

   Also keep a positive test showing a field of a non-generic record still fires, so
   the fix does not silently turn the rule off.
2. **B2 — implement B-conservative** and update the `lint.tw:2498` comment to state
   the real invariant.
3. **B3 — measure the cost.** Run `twk lint` over `boot/main.tw` before and after,
   and record how many `redundant-record-prefix` findings disappear. A large drop
   means B-conservative is too blunt; reconsider B-precise.
4. **B4 — prove the fixes compile.** Apply every remaining finding's edit to a scratch
   copy of the tree and run `twk check` on it. The rule must produce zero type errors.
   This check found the call-argument bug in review, so keep it as a script under
   `tools/` if it is cheap to keep.
5. **B5 — update the docs.** In `docs/plans/lint-rebinding-fixers.md`, change the
   three-anchor description to say that the record-field anchor excludes generic
   fields.

---

## Not in scope

- The field-flow fixpoint hang fixed in `e4d39c3a` already has its follow-up recorded
  there (making the lattice monotone).
- The earlier closure-return and qualified-path findings were fixed in `0c9eeb18` and
  `4e65207f`.
