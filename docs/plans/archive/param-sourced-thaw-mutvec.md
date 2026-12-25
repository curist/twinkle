# Param-sourced thaw — interprocedural MutVec slice 2

**Status** — Implemented. Design decisions resolved on 2026-12-12; the
boot-compiler implementation landed on branch `param-sourced-thaw-mutvec`
(slice 2), with the acceptance record in the
[implementation plan](param-sourced-thaw-mutvec-plan.md#measurement-method-and-results);
deferred work and defects found along the way live in
[param-sourced-thaw-followups.md](../param-sourced-thaw-followups.md).
See the [implementation plan](param-sourced-thaw-mutvec-plan.md) for tasks and gates.

This extends the [caller-born wrapper optimization](2026-08-27-interprocedural-mutvec-slice1.md)
on the [S4 storage track](../sound-uniqueness/storage/README.md#s4--owned-specialized-mutable-abi-across-calls).
See also [Pattern D](../inplace-pattern-coverage.md) and
[MutVec Phase 9](../mutvec-checklist.md).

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

The factored loop currently calls persistent `rt_arr__get` and `rt_arr__set`.
The same loop over a local `collect` in `bubble_direct` uses
`mutvec_get_i64` and `mutvec_set_i64`. The original warm timings were about
172 ms versus 2 ms per call at n=2000. At n=10000 the ratio dropped to
about 7×. The [plan](param-sourced-thaw-mutvec-plan.md) records the latest run.

The goal is to bring factored `bubble` within measurement noise of the local
loop without source changes. Preserve the existing lowering whenever a proof
or a rewrite fails.

## Where slice 1 stops

Slice 1 recognizes a caller loop that threads a handle through a thin update
wrapper such as `xs = xs.set_at(k, v)`. In `bubble`, the caller constructs
the vector and passes it once. The helper owns the entire nested loop.
The compiler must prove the handoff, verify the helper's control flow and
rewrite both ends together.

## Decisions

### Pass order and direct calls

Keep the order in [prepare_codegen](../../../boot/compiler/codegen/codegen.tw).
Local MutVec (S2) and builder rewriting run before ownership specialization
(8G). Run parameter lowering last within S4, after the wrapper and aggregate
rewrites and before closure conversion. Inspect actual direct global calls.
If earlier optimization inlines the call, S2 owns any resulting local region.
If devirtualization exposes a direct call before analysis, it is eligible.
An indirect call, a stale target or a site already rewritten by S4 stays on
its existing path. Never force or inhibit inlining to make a site qualify.

### Ownership at the call

Use [ownership.call_uniques_sited](../../../boot/compiler/ownership.tw) on the
original caller's pruned CFG with the matching summary table and optimizer
semantics. Its `arg_unique[k]` already requires a unique, valid local at last
use appearing once in the argument list. No new summary kind or lattice state
is needed. Join the proof to the surviving call by caller, result local,
original callee, argument position and actual argument. Reconcile an 8G
retarget only through its exact route.

An 8G clone is optional. [candidate_variants](../../../boot/compiler/summary.tw)
ordinarily requires the vector to reach a return, which excludes a scalar
reduction. The measured `bubble` also calls the generic function. Discover
direct calls independently of published variants and require a separate
proof that the caller can **produce the argument flat**.

### Recursion

Accept structured loops within one invocation. Defer self-recursion and
mutually recursive callees. Reject a nontrivial call-graph component or a
singleton with a self-edge. A recursive handoff would need a proof for every
entry and backedge, including where the final freeze belongs. The existing
recursive aggregate pass retains its own contract.

### Representation at the boundary

For each accepted group, build a private sibling with one flat input. Only
proven sites target it. Preserve the generic function and any existing owned
clone for other callers. This keeps the public ABI stable even for a function
also used as a value.

| Exit | Parameter | Callee action | Caller receives |
|---|---|---|---|
| Tail return of the receiver | MutVec | Freeze once at the tail | Persistent vector |
| Scalar reduction | MutVec | Drop the handle | Scalar |

Both use `return_mutvec = false`. The freeze result follows normal persistent
vector routing. Upgrading the return or call-result slot to MutVec would
contradict that boundary. A materialized PVec cannot be cast to a MutVec.

## Scope

- One receiver of family Int, Bool, Float or Byte from a caller-local
  `collect` or `Vector.make`. Eliminate materialization at the producer.
- Nested loops and conditionals, indexed reads and writes, length, and
  bounds-preserving optional reads. Require a single normal tail exit.
- Keep unsupported cases on their existing path, including arbitrary incoming
  PVec values, boxed elements, multiple receivers, record carriers, captures,
  forwarding the handle to another helper and chaining flat returns.
  A future general PVec thaw needs a real conversion and a cost model.

## Implementation constraints

- Run `make bundle-cli`, `target/twk run boot/tests/main.tw` and
  `cargo test --release` sequentially in the foreground after each behavior
  change. Require self-host convergence and passing suites.
- Preserve S2 as a separate pass and reuse the registered family operations.
  Commit the producer, call, sibling body and ABI together.
- Discover sites in program order and allocate deterministic sibling names
  and IDs. Keep unaffected output stable.
- Avoid adding `@std.math` to the bootstrap graph. The earlier slice found
  that pulling in `Float.abs` broke self-hosting.
- Format edited Twinkle files and lint the relevant entries.

## Large-input performance

The direct loop also slows down relative to Node and Go at larger sizes.
The cause remains unsettled. Track it separately from proving the handoff,
as described in [Pattern D](../inplace-pattern-coverage.md).
