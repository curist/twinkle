# Live bugs, then the remaining AWFY patterns

**Status:** In progress. Coordinates existing work; the linked documents hold the
detail and stay authoritative.

**Specs:** [review-bench-live-bugs.md](review-bench-live-bugs.md),
[param-sourced-thaw-followups.md](param-sourced-thaw-followups.md),
[inplace-pattern-coverage.md](inplace-pattern-coverage.md).

## Global Constraints

- Test-driven: write the failing test, record its failing output, then fix.
- The boot compiler in `boot/` is primary. Change Rust stage0 in `src/` only when
  bootstrap or correctness parity requires it.
- An unproven ownership case must stay persistent. Soundness beats coverage.
- Run heavy verification one command at a time: `make bundle-cli` (must reach the
  stage3 == stage4 fixed point), `make boot-test`, then `cargo test --release` for
  tasks that touch stage0 or emitted code.
- Run `target/twk fmt` on each edited `.tw` file and `target/twk lint` on its entry.
- Comments and file names describe intent, never task numbers or progress.
- Commit messages: imperative subject, body explaining what and why, no counts.

## Order

Tasks keep their numbers as new defects are found. Run them as 1, 7, 3, 2, 8,
then 4, 5, 6: wrong output first, and all ownership soundness fixes before the
ownership-dependent patterns.

## Task 1: `Vector.make<Byte>` literal fill boxes as Int

Spec: param-sourced-thaw-followups.md, E1. `xs: Vector<Byte> = Vector.make(4, 1)`
followed by `xs[0].to_int()` traps with an illegal cast; a fill bound to a
`Byte`-annotated name works.

- Pin it with an end-to-end run fixture, and cover the same contextual literal
  through other generic calls to establish how wide the defect is.
- Fix the root cause, not only `Vector.make`.
- Remove the `one_byte` workaround in `param_thaw_runtime_suite.tw`.
- Mark E1 fixed in the follow-ups document.

## Task 2: `redundant-record-prefix` anchors generic record fields

Spec: review-bench-live-bugs.md, section B, steps B1 onward, using B-conservative.
Update that document's status, including bug A, which landed in `6b92e68c`.

## Task 3: `quartet_ok` ignores successor liveness

Spec: review-bench-live-bugs.md, "Follow-up surfaced by review".

- Write a source-level fixture first. If no source program can reach it, pin the
  defect at the raw-ANF analysis seam and record why.
- Extend the liveness condition already used by `reconstruction_projection_dead`.
- Confirm that existing in-place fixtures and AWFY checksums are unchanged.

## Task 4: Pattern A, vectors in a threaded record (`towers`)

Design, plan and implement separately. The spec goes to
`docs/plans/dynamic-field-ownership.md`; its implementation tasks are tracked there.

## Task 5: Pattern B, `Vector<record>` update loops (`nbody`)

Establish why boxed MutVec does not fire on the owned spine, then choose a
representation for the record allocation cost. Separate spec.

## Task 6: Pattern C, mutate-and-restore backtracking (`queens`)

Needs a new transient outcome and restore lowering. Separate spec, last.

## Task 7: A field returned by a helper is still treated as unique

Found while designing Task 4. A callee that returns a parameter's field by alias
does not demote that field at the caller, so a later in-place update also changes
the returned value:

```tw
type P = .{ a: Vector<Int>, n: Int }

fn get(p: P) Vector<Int> { p.a }

fn go() Int {
  xs: Vector<Int> = collect i in 0..4 { i }
  p := P.{ a: xs, n: 0 }
  q := p.get()
  p.a[0] = 77
  p.a[0] * 1000 + q[0]
}

println(go())
```

Expected `77000`; prints `77077`. `TWINKLE_MUTABLE_PRODUCE=0` prints the correct
value. Reconstruction helpers such as `P.{ a: p.a, n: p.n + k }` fail the same way.

- Pin the getter, reconstruction, branch and loop forms with printed values, and
  assert that the callee summary publishes the shared field.
- Trace where the projected field's origin is lost, starting from
  `summarize_seeded` and `transfer_summarized_call` in `boot/compiler/ownership.tw`.
  A return field that originates from a parameter without a proven move must
  demote that field at the caller.
- Existing positive in-place fixtures keep their output. Compare self-build time.

## Task 8: Negating a `Byte` emits invalid Wasm

Found while fixing Task 1. `b: Byte = 1; c := -b` type-checks as `Byte` but
codegen produces an `Int`. Decide the intended rule from `docs/spec.md`, then
make the checker and codegen agree.
