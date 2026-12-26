# Migration Track

> **History.** This describes the ownership analysis that was removed on 2026-12-26. Updates in place are now decided at run
> time, see [runtime-uniqueness.md](../../runtime-uniqueness.md). The passes named here are deleted, and so are `twk ir --cfg` and
> `twk ir --census`. The text below is as it was.

**Status:** Planned; starts after existing-hook codegen lowering and the storage
representation track prove the end-to-end performance path.

This track owns cleanup and consolidation. It should not be the first mutable
lowering or private mutable-storage implementation. First, the codegen track
should prove that ownership facts can safely drive today's existing hooks; then
the storage track must let proven-owned collections stay in private mutation-
enabled storage long enough to reach the Buffer-retirement performance target.

## Track invariants

- Migration does not create a second legality path. Ownership facts and decisions
  remain the only source of mutability legality.
- Existing hooks become implementation details behind a shared internal contract.
- User-facing immutable APIs remain unchanged.
- `collect` and other semantic builder uses must keep working independent of
  optimization.

## Phase 9 — Mutable-intrinsic migration and hook cleanup *(architecture: 2E)*

- [ ] **Define the compiler-private intrinsic family.** Finalize internal
  operations such as `begin`/`read`/`write`/`append`/`remove`/`freeze`, operand
  encoding, ANF annotation vs side-table representation, and proof/debug ids.
  Details: [mutable-intrinsics.md](mutable-intrinsics.md).
- [ ] **Migrate existing hooks behind the intrinsic layer.** Route vector builder
  hooks, vector set helpers, dict in-place helpers, and record shell update hooks
  through the shared decision/intrinsic interface while preserving runtime
  implementations where possible.
- [ ] **Remove split-brain mutability decisions.** Delete or disable any ad hoc
  recognizer/legality path that can independently decide mutation. Hooks are
  implementation targets only.
- [ ] **Preserve non-optimizer builder uses.** `collect` and semantic builder
  lowering required independent of optimization must remain supported.
- [ ] **Update inspection output.** `twk ir` and census output should show both
  ownership proof and final intrinsic-or-hook lowering.

## Phase 10 — Optional precision recovery and end-of-track verification *(architecture: Follow-up)*

- [ ] **Extern copying-borrow precision.** Treat host imports as borrow with owned
  GC results only when the copying-marshalling contract is explicit.
- [ ] **Evaluate non-escaping closure recovery.** Keep escaping/unknown captures
  conservative unless real workloads justify recovery.
- [ ] **Evaluate advanced concurrency distinctions.** Refine serialized-copy vs
  shared-transfer cases only when the runtime contract is explicit.
- [ ] **Run end-of-track performance gates.** Compare ordinary AWFY variants to
  current `*_mut` workaround ceilings from the same machine/session, after the
  storage track has delivered private mutable storage targets and owned-chain
  materialization behavior.
- [ ] **Retire Buffer workaround usage when justified.** Only after ordinary code
  reaches the target class and `Vector<Byte>` covers crypto needs. This requires
  storage-representation work, not just hook consolidation. Details:
  [buffer-cleanup.md](buffer-cleanup.md).

## Deferred-work ledger

| Deferred work | Phase |
|---|---|
| Compiler-private mutable intrinsic family | Phase 9 |
| Migration of existing builder/in-place hooks behind shared internals | Phase 9 |
| Removal of ad hoc mutability legality paths | Phase 9 |
| Extern copying-borrow precision | Phase 10 |
| Non-escaping closure recovery | Phase 10, optional based on workload evidence |
| Advanced concurrency copy/share refinement | Phase 10, optional based on runtime contract |
| Buffer retirement | Phase 10, after private mutable-storage performance parity is demonstrated |
