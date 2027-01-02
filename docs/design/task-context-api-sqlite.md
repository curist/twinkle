# Testing the task context API against SQLite failures

This is a follow-up to the [task-as-owner spike](task-owned-resources.md)
and the [native SQLite stress test](task-owned-sqlite.md). It tests a
more precise API rather than rerunning the previous owner facade:
one task lifecycle, separate typed result handle, result-independent
registrar, synchronous logical child, structured spawned children,
and failure-aware cleanup that does not stop at the first failing hook.

## Candidate API

The proposed production surface includes `Task.current() TaskContext`,
`Task.run`/ `Task.try_run` for a synchronous logical child, and
`Task.spawn` with an independent typed `Task<T>` result handle.
`TaskContext.on_release` registers cleanup but does not close/cancel
the task. The scheduler/executor is a separate concern. For example,
an inline logical child would not have to join a ready queue; resources
with thread-affine constraints may still require a particular executor.

The [library experiment](../../experiments/resources/destinations/task_context.tw)
cannot add these production runtime primitives. It uses an explicit
callback parameter of opaque type `TaskContext` in place of
`Task.current()`, and opaque `Completion<T>` wrapping today's raw
Task result handle:

```tw
task_context.root_try(fn(ctx) {
  child := ctx.spawn("worker", fn(current) {
    current.on_release("file", fn() Void!String { .Ok }).unwrap()
    42
  }).unwrap()
  // Completion<Int>, without any registrar/close authority.
  result := child.await()
  // Logical child is complete before returning to the caller.
  value := ctx.run(fn(current) { result + 1 })
  // Recoverable runtime/cleanup result, rather than trapping:
  ctx.try_run(fn(current) { value })
}).unwrap()
```

A registerable cleanup hook returns `Void!String` in this probe so
a provider may report a real C return code as a failure. A hook which
traps is a different outcome. Labels aid diagnostics. Production
syntax and the choice of cleanup error type are not decided by
this experiment.

Neither copying a registrar nor returning a typed completion confers
authority to terminate a task. The context itself has no close/cancel
operation; the private supervisor controls its lifecycle. An ordinary
`Result<T,E>` returned by the body remains ordinary data.

## Failure and cleanup semantics

The probe's `Outcome<T>` is `Result<T, TaskFailure<T>>`. In a failed
outcome, `TaskFailure<T>` carries:

- `body: T?`, the optional normally returned value. It is absent on a
  body trap, and is retained only as diagnostic context on a child or
  cleanup failure. It is not a successful task result.
- An ordered vector of typed diagnostics with a label, stage and
  message. Stages include rejected start, body trap, returned cleanup
  error, cleanup trap, and unexpected supervisor trap. Child
  diagnostics are prefixed with their registration label.

This permits `try_run` to distinguish `.Ok(.Err(e))` (a callback's
ordinary returned error) from `.Err(failure)` caused by a body trap,
a child failure, or a cleanup error and from the combination of
ordinary body failure and cleanup failure. The choice of a generic
failure retaining a body's data is illustrative; another runtime API
could provide a structured completion record. For a failed task the
retained data may contain expired checked handles, never ownership.

A plain `run` traps when its logical child fails; recoverable
`try_run` returns the structured failure to its caller. Await and
try-await behave similarly for typed asynchronous completions. The
trapping counterpart in this library formats child diagnostics into
a trap message; it does not create a new structured native exception
mechanism.

The supervisor waits for the body outcome, seals the release and
child lists, waits for registered children, then calls **every**
release in reverse registration order. Both a returned hook error
and a hook trap are aggregated, and later hooks still execute. It
records a failed child again at parent completion even if its failure
was already observed by explicit try-await; this is one policy to
test, not a decision for [#25](https://github.com/curist/twinkle/issues/25).

Today's native `src/runtime/c/twinkle_tasks.c` already tracks current
and top tasks, but top-task failure is different from spawned-task
failure: the latter reaches task completion while top failure ends
the program. A genuine `Task.current()` and root cleanup lifecycle
need runtime support. The experiment supervises each body and each
cleanup hook through the existing `Task.spawn(...).try_await()` to
catch traps. A synchronous child therefore actually schedules a raw
worker, and cleanup hooks can run on different native threads. This
tests outcome ordering, not inline same-thread recovery, executor
affinity or the performance of a native `Task.run`. An inline
logical child may still require a separate stack/recovery frame even
if it bypasses the ready queue.

## Register vs seal

The context cell contains an immutable state: Open (pending releases
and children), Sealed (snapshot), or Closed. The successful atomic
`Cell.update` that returns Open acknowledges an appended release.
An update racing the seal either appends before the snapshot or
observes Sealed/Closed and rejects. Its callback performs only pure
value transformations, since native `Cell.update` may retry it.
Providers acquire outside this update, register before publishing
their handle, and release the just-acquired resource on rejection.
An initial acceptance check is only advisory.

Only the private supervisor takes the sealed snapshot and clears the
stored actions. Both Sealed and Closed reject new registrations,
including while the supervisor joins existing children. The context
can accept registrations from explicitly authorized children while
Open. A provider must handle rejection if a parent ends during an
acquisition.

The [API cases](../../experiments/resources/destinations/task_context_cases.tw)
also reserve a child join entry before starting its raw worker. A
rejected reservation starts no child. There is still a gap between
successful reservation and publication of its raw Task handle: the
library cannot guarantee this gap is closed if the spawner traps or
is cancelled. Runtime start/publish/abort must address that
atomically. Spawning was tested only from the parent body itself;
synchronous try-run likewise assumes its explicit context belongs
to its caller, which a real current-task intrinsic should enforce.

The pure registration/seal case has eight child workers registering
distinct hook IDs into the parent while it ends. Each worker has a
guaranteed early accepted and late rejected registration plus middle
registrations that may race the seal. The final assertions compare
actual accepted IDs and exact release counts: every accepted release
runs once, every rejected release runs zero times. The native setup
runs multiple worker threads and Wasm is cooperative. Exact acceptance
counts can vary; only the invariant is asserted. No concurrently
accessed foreign pointer participates in this race test.

## Native SQLite: results matter before COMMIT

The [adapted provider](../../experiments/resources/destinations/context_sqlite.tw)
uses the new TaskContext instead of the previous Owner facade. It
defines a typed `OperationFailure<T>` with explicit SQLite protocol
failure, ordinary returned callback error, structured worker failure
(`TaskFailure<Result<T,String>>`), and settlement-failure reporting.

The connection turn covers the entire transaction, and a child task
owns each uncached statement/short query lease. The connection owns
cached physical statements. When a transaction's supervised child
returns, its statements and cleanup have already run. The provider
commits only if the child outcome is `.Ok(.Ok(value))`. An ordinary
returned error, body trap, or **any cleanup failure** rolls back:

```tw
result := db.transaction(root, fn(current, tx) Int!String {
  stmt := try tx.prepare("insert into items values (?)", "insert")
  try stmt.bind(1, 4)
  try stmt.done()
  try current.on_release("provider", fn() Void!String {
    .Err("simulated provider release failure")
  })
  .Ok(77)
})
```

Task failure retains the normally returned 77 for diagnosis, but the
transaction API returns Worker failure, not that value as a success.
Actual statement finalization and rollback must still happen; it is
not enough that the cleanup hook was called. Explicit COMMIT is
itself fallible and separate from task cleanup.

The [native regression cases](../../experiments/resources/destinations/context_sqlite_cases.tw)
use actual SQLite 3.55.0, not mock C calls. They assert:

| Case | Asserted outcome |
| --- | --- |
| Registration rejected after actual open | `open registration-rejected close`. The expired registrar rejects admission; the provider closes the newly acquired connection synchronously. SQLite memory used is zero. |
| Real wrong dependency order | `prepare:busy-stmt close-code:5 finalize:busy-stmt close`. Early sqlite3_close returns SQLITE_BUSY as a typed cleanup error, then the remaining hooks still finalize the dependent statement and retry close successfully. Memory used returns to zero. |
| Successful transaction | `begin prepare:committed finalize:committed commit` |
| Ordinary callback error | `begin prepare:ordinary finalize:ordinary rollback`. Returned failure, not a task trap. |
| Trapped body | `begin prepare:trapped finalize:trapped rollback`. Worker failure stage BodyTrap, no returned body value. |
| Normally successful body, simulated cleanup failures | `begin prepare:dirty cleanup-trap cleanup-return finalize:dirty oldest rollback`. Both injected error types aggregated, normal body `.Ok(77)` retained only diagnostically, actual statement finalized, later hook runs, rollback not commit. Only the one previously committed row exists. |
| Actual step + finalize failure | `begin prepare:duplicate finalize-error:duplicate rollback`. Returned body error contains UNIQUE and real sqlite3_finalize returned SQLITE_CONSTRAINT (19); both retained in the worker failure. |
| Deferred foreign-key failure at COMMIT | `begin prepare:deferred finalize:deferred commit-error rollback`. Clean task body and cleanup; explicit SQLite error only at commit, rollback leaves zero child rows. |
| Partial prepare failure | `begin prepare:partial prepare-error:bad finalize:partial rollback`. Normal returned error, first statement released. |
| Cached leases, including trap | Prepare/store once, each lease resets/clears, two cache hits including a trapped callback; returned lease is expired, copied text survives. Root finalizes cached statement then closes physical connection. |

The busy-close probe deliberately registers hooks in a wrong
dependency order to see whether subsequent hooks recover. It uses a
live context and checks the actual close return before any further
use. SQLITE_BUSY is not destruction. The later successful retry
settles the physical resource, but the task still reports the earlier
failure. A provider cannot assume a failed close releases anything.

The simulated release-error and release-trap hooks in the dirty
transaction are synthetic failures around a real native INSERT and
finalization. The duplicate/finalize, commit constraint, open,
busy close, and cache failures/operations are actual SQLite behavior.
All native connections and statements close; final SQLite memory
accounting is zero.

## What this does not solve

- TaskContext registration linearization does not pin a C operation
  or serialize its native use. A checked handle can be loaded from
  a cell by an unrelated worker just before another thread releases
  it. These providers still enforce an exclusive connection turn and
  a single callback-body-use convention. A real library needs
  operation quiescence, checked access, foreign protocol constraints,
  and correct use of executors; no unsafe concurrent raw use is tested.
- The provider copies SQLite column data before the next step,
  reset or finalize. A task's lifetime cannot make a borrowed
  column address valid on another row. Native retained inputs
  remain provider-owned until the actual last native use. The
  prior SQLite and CFFI controls cover these distinctions.
- This is a single-cache-entry experiment, not a production database
  driver. Rollback failure and cache clear failure need quarantine;
  the sample does not make a failed session fit for reuse merely
  by reporting its error. Provider registration rollback paths also
  need to preserve multiple causes if acquisition and emergency
  release both fail; this case is not exercised.
- Cleanup draining survives returned errors and ordinary task traps
  in the tested runtime. It does not promise recovery after process
  death, an aborting foreign failure, a finalizer that never returns,
  cancellation, an allocation trap before registration, or an
  unpublished child reservation. Separate supervised cleanup tasks
  are a workaround until the runtime can handle failure and affinity
  directly. Task-scoped cleanup is not a mechanism for safe arbitrary
  CFFI and it is not a replacement for library protocols.

The tests strengthen the task-owner direction: it can express actual
native acquisition, completion and failure-aware cleanup while keeping
Twinkle values ordinary. The hard requirements are now precise:
runtime recovery, atomic registration/sealing/child publication, and
continued cleanup with typed outcomes, alongside provider-specific
lifetime and synchronization.

## Reproduce

Use the same pinned release compiler and actual SQLite library as
the [previous SQLite reproduction](task-owned-sqlite.md#reproduce):
Twinkle npm 0.24.0, Node 26.15.1, Zig 0.17.1, official SQLite 3.55.0
SHA3-verified amalgamation, built static for Linux x86_64
`SQLITE_THREADSAFE=1` and `SQLITE_OMIT_LOAD_EXTENSION`.
The local library is not committed. With Node 26, the release `twk`,
and Zig on PATH, and `sqlite` the include/library directory prepared
by that reproduction:

```sh
dir=experiments/resources/destinations
for file in task_context task_context_cases context_sqlite context_sqlite_cases; do
  twk lint "$dir/$file.tw"
done
twk run "$dir/task_context_cases.tw"
twk build "$dir/task_context_cases.tw" --native --c-options "-O2" -o /tmp/task-context-cases
/tmp/task-context-cases
twk build "$dir/context_sqlite_cases.tw" --native \
  --c-options "-O2 -I$sqlite -L$sqlite" -o /tmp/context-sqlite-cases
/tmp/context-sqlite-cases
```

The portable API cases passed in Wasm and native, and ten repeated
native runs matched the invariant checks and traces. The native
SQLite regression was also repeated ten times with identical
asserted traces (including zero SQLite memory used). The tests
measure semantic invariants, not benchmark performance or target
macOS/native-affinity behavior.
