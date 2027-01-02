# Task as the lifetime owner

**Current design direction (2027-01-02).** Consolidates the resource experiments in
[#86](https://github.com/curist/twinkle/issues/86), the structured-task work in
[#25](https://github.com/curist/twinkle/issues/25), and the C FFI work in
[#9](https://github.com/curist/twinkle/issues/9). This is a direction for design
and implementation review, not a claim that the proposed runtime APIs already
exist in the production compiler.

## Decisions

- One general-purpose lifetime owner: a **Task**, including the program's
  conceptual root task. A shorter-lived logical child task provides a shorter
  resource lifetime. No separate general-purpose scope abstraction is needed.
- Task ownership determines **when** registered resources must be released.
  The resource provider determines **how**; an executor determines **where**
  foreign operations and cleanup must run.
- Task lifetime is not ownership of reachable values. Copying, rebinding,
  storing, capturing or returning an ordinary opaque handle never adds,
  transfers or removes a cleanup obligation. A provider can accept an explicit
  parent task registrar to acquire a resource directly for that parent's
  lifetime.
- Existing Twinkle assignment, value semantics, closure capture, `try`, loops,
  `return` and lexical `defer` remain unchanged. No new ownership annotations,
  `with` syntax, or implicit acquisition/destructor contract.
- **Keep `@std.buffer.Buffer` and its views exactly as they are now.** Manual
  allocation/free, raw address, unchecked reads/writes and existing view
  behavior remain explicit low-level features. Do not add
  `buffer.managed`, `ManagedBuffer`, or a parallel managed-buffer API. Existing
  compiler and CFFI code may continue to allocate/free internal buffers and
  replace storage according to their own protocols. A native provider may
  privately register cleanup for the raw buffers it owns; this is not an
  automatic change to the public Buffer API or to the lifetime of its aliases.
- Keep low-level `extern "c"`, `Address`, `out` and other ABI/data-direction
  mechanisms independent of resource ownership. Managed provider interfaces
  may hide raw pointers and maintain checked handles; raw FFI does not become
  memory-safe merely because a task owns a cleanup action.

## Candidate API decomposition

One logical task can expose different capabilities; it is not necessary to
give every `Task<T>` value the entire lifecycle API.

| Candidate surface | Responsibility |
| --- | --- |
| `Task<T>` | Typed completion handle: `await` and recoverable `try_await` |
| `Task.run` / `Task.try_run` | Synchronous logical child, returning only after its lifecycle is settled |
| `Task.spawn` | Scheduled work; keep current unstructured behavior initially or explicitly decide a structured replacement |
| `Task.current() TaskContext` | Result-type-independent view of the current logical task |
| `TaskContext.on_release` | Registration-only capability; accepts a release action while the destination is open |
| Structured child admission on the context | Establishes parent membership before a child starts; no implicit inference from passed values |
| Executor capability | Selects or dispatches to the required execution thread/context; does not own the task's resource lifetime |

The exact name/signature of structured spawn, `on_release` outcome and task
failure type is not finalized. A registration view has no authority to await
an unrelated typed completion, cancel the task, release existing registrations,
or close the task. A typed completion handle does not expose the registrar.

Illustrative future application interface:

```tw
parent := Task.current()
result := Task.try_run(fn() {
  // A provider defaults to the current task or receives a destination explicitly.
  db := try sqlite.open(parent, path)
  // Return independent data, not a child-owned live pointer.
  db.query(sql)
})
```

This is candidate syntax/API usage, not a runnable fixture for today's
compiler. The experiments inject an explicit callback context instead of
a genuine current-task intrinsic.

## Completion, failure, and foreign resources

A logical task's completion must account for body outcome, structured
children and registered cleanup before publishing its completion. The initial
prototype seals admission on body return, settles admitted children, attempts
registered releases in LIFO order, then publishes the result; the final
sealing/cancellation policy remains subject to structured concurrency review.
An accepted registration must be included exactly once in the release log
and a rejected registration never included. A provider must handle acquisition
failure and rejection before exposing the handle.

A normal returned `Result<T,E>` is data, not by itself a runtime failure.
A trapping body, failing child, returned cleanup failure and trapped cleanup
are separately identifiable outcomes. A failure must not cause older cleanup
hooks to be silently skipped. Preserve the failure information needed by
providers; exact public diagnostic shape and whether a failed outcome retains
the body's value remain review decisions. A resource hook which can fail must
have a defined reporting path. A provider still handles fallible protocols
such as a transaction commit or a failed native close rather than pretending
that invoking a destructor settles them.

For native acquisition, a provider can register a cleanup key before the
foreign call and arrange for C to publish the allocation in a private registry
before returning; this covers a Twinkle trap before publication of the checked
handle. A provider using open-then-register must close fresh native state if
registration is rejected and account for any failure window. Generation checks
or in-flight operation pinning are needed where unrelated tasks might race
release. Raw pointer validity remains the provider's contract.

A synchronous logical child need not enter a ready queue. Its runtime still
needs a distinct recovery/lifetime boundary if its body traps; no inference
or change to ordinary function semantics is required. A logical task can
migrate, so synchronous does not automatically mean main-thread-affine.

## Evidence

All experiments are isolated; published Twinkle 0.24.0 was used for the
executable probes, not a fresh production implementation of this design.

| Experiment | Result |
| --- | --- |
| [Explicit resource destinations](https://github.com/curist/twinkle/blob/experiment/runtime-resource-garden/docs/design/resource-task-lifetimes.md) | Existing Task supervision allows cleanup after body/child traps; joins preserve resource validity. |
| [Task-only lifetime and cost](https://github.com/curist/twinkle/blob/experiment/runtime-resource-garden/docs/design/task-owned-resources.md) | Root/child, parent registration and escaped values work on native and Wasm. A library-scheduled subtask per tiny allocation is costly; use tasks at work-unit boundaries and measure an optimized synchronous fast path. |
| [Actual C FFI](https://github.com/curist/twinkle/blob/experiment/task-cffi-lifetimes/docs/design/resource-task-cffi.md) | Partial allocation, copied bytes, retained native input, parent destination and trapped body all passed. |
| [Actual SQLite](https://github.com/curist/twinkle/blob/experiment/task-owned-sqlite/docs/design/task-owned-sqlite.md) | Root connection/cache and child statement/checkout lease fit; transaction commit/rollback and whole-transaction serialization remain provider protocols. |
| [Actual raylib](https://github.com/curist/twinkle/blob/experiment/task-raylib-lifetimes/docs/design/resource-task-raylib.md) | Scene lifetimes bound asset retention, while replacement slot is provider state; a render executor is independent of lifetime. |
| [TaskContext and SQLite regressions](https://github.com/curist/twinkle/blob/experiment/task-context-sqlite/docs/design/task-context-api-sqlite.md) | Atomic register/seal invariant; cleanup continues after returned failure and trap; successful body with cleanup failure rolls back instead of commits; actual busy close, step/finalize and commit errors retained. |
| [TaskContext and actual process-main raylib executor](https://github.com/curist/twinkle/blob/experiment/task-api-main-render/docs/design/resource-task-api-main-render.md) | Typechecker distinguishes registrar and typed Task; actual process-main-thread graphics, pre-registration before publication and generation-safe replacement verified on Linux. |

The library supervision prototypes schedule existing tasks and use
`try_await` to isolate failures. They do not measure a production inline
`Task.run`, implement a true `Task.current`, establish cancellation,
prove arbitrary native-pointer concurrency safety or demonstrate macOS
main-thread integration.

## Readiness and implementation order

The use-case evidence is sufficient to pursue the task-owned design rather
than more general ownership/lexical-scope experiments. It is sufficient to
write a design-first implementation plan, not sufficient to claim production
guarantees. Resolve these specific review decisions:

1. **Completion and public failure API:** normal body completion vs ordinary
   returned Result vs child trap vs cleanup error/trap; aggregation/priority,
   already-observed child failures, preserving existing await behavior.
2. **Structured membership and cancellation:** distinguish unstructured and
   structured spawn, explicitly define sealing and child admission, cooperative
   cancellation and join semantics; a child blocked on a failed parent must not
   deadlock cleanup. Handle top-level termination and ordinary traps distinct
   from forced process exit.
3. **Runtime accounting:** actual opaque current-task registration view,
   implicit root ownership, atomic register/seal and child reserve/start/publish/
   abort, GC rooting for registered action closures, robust cleanup draining,
   and accounting for nested logical tasks.
4. **Synchronous recovery:** design and measure `Task.run` on both native and
   Wasm; preserve trap isolation and avoid ready-queue overhead where possible.
   Existing native root failure currently ends the program, and spawned trap
   ends its task; inline/child recovery is not an ordinary function-call change.
5. **Foreign executors:** specify main-thread affinity and executor shutdown
   order; ensure executor lives until dependent releases complete. Verify actual
   main-thread runtime integration on target macOS before claiming portability.
6. **Provider adoption:** migrate representative audited resources (e.g. SQLite
   statements/leases, raylib assets) only after the structured lifetime API is
   defined. Preserve the existing manual Buffer, existing raw FFI, and provider
  -specific early release/replacement; do not generalize native callbacks or
   unchecked pointers into safe handles without corresponding protocols.

Use #25 for task-runtime and cancellation design, #86 for resource-provider
adoption and lifecycle guarantees, and #9 for C FFI interoperability. Keep the
experiments available as regression fixtures and controls.
