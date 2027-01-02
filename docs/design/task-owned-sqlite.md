# Task-owned resources: SQLite stress test

The [TaskContext API follow-up](task-context-api-sqlite.md) tests these
failed CFFI patterns with typed cleanup diagnostics, atomic registration,
and a rule that cleanup failure must prevent a successful commit.

The [task ownership model](task-owned-resources.md) says a task owns
cleanup obligations, not every value that points into that task's
resources. SQLite provides a useful test because it has several different
lifetimes: connections, prepared statements, statement execution leases,
transactions, and column pointers. **A task can own each lifetime's
cleanup, but that does not make every foreign protocol the same.**
The original [SQLite example](../../examples/sqlite/sqlite.tw)
already implements connection serialization, transactions, and a cache.
This experiment asks how much of that kind of library fits task
ownership while keeping the required provider protocol visible.

The new [provider](../../experiments/resources/destinations/task_sqlite.tw)
and [stress cases](../../experiments/resources/destinations/task_sqlite_cases.tw)
are isolated. They use actual SQLite C functions and the existing
`task_owner.Owner` library simulation. No production compiler, runtime,
CFFI, stdlib or example library is changed.

## Surface, by lifetime

A connection may outlive many requests. Open it for the parent/root
task, then run short-lived query and transaction tasks using that
connection. As before, the root function and explicit owner tokens
model the conceptual root task and future `Task.current()`; they are
not present production intrinsics.

```tw
task_owner.root(fn(root) {
  db := task_sqlite.open(root, path, events).unwrap()
  db.transaction(root, fn(tx) Void!String {
    insert := try tx.prepare(
      "insert into items values (?, 'item-' || ?)",
      "batch",
    )
    for i in 1..65 {
      try insert.bind(1, i)
      try insert.bind(2, i)
      try insert.done()
      try insert.reset()
    }
    .Ok
  }).unwrap()
  db.with_statement(root, "select value from items", "rows", rows).unwrap()
})
```

The fixture's `events` and statement labels are test instrumentation,
not necessary API arguments in a real library.

| Resource/protocol | Who owns it? | What happens at end? |
| --- | --- | --- |
| Physical connection | root task | finalize cached statements, successfully close DB |
| Uncached statement | query/transaction task | invalidate checked handle, finalize C statement |
| Cached physical statement | connection (and thus its owning task) | finalize before closing connection |
| Checkout/statement execution lease | requesting child task | invalidate this checked lease, reset and clear bindings, then return the connection's turn |
| Transaction | exclusive connection turn + child task | finalize child-owned statements, explicitly commit or rollback, check outcome, then return turn |
| Column text/blob storage | SQLite statement at its current row | copy before next step, reset, or finalize; no raw address exposed |
| Bound bytes | SQLite if copied; provider if retained | for retained input, keep it until the last native use, not just an arbitrary task end |

The old task lifetime experiment's cost finding applies: a unit of
work/transaction/query task is attractive; a scheduled task for every
SQL operation or allocation is not a premise. In the measured batch
one transaction task prepares one INSERT, binds/steps/resets it
repeatedly, and releases only once. A connection-owned cache avoids
repreparing the same query between request tasks. This is about API
shape and native protocol, not a new throughput benchmark.

The one-entry cache prototype exposes `db.with_cached_statement(root, sql,
fn(s) { ... })`. It holds the connection turn for the entire worker
callback. The cached raw statement survives the returned handle, but
each lease's checked view is invalidated (including after a trap).
The next short task uses a new lease of the same underlying statement.
Root close finalizes the cache; short child cleanup only resets/clears
it. A production bounded cache would add eviction and quarantine on
reset/clear failure, independent of task ownership.

A connection pool could similarly own physical resources in a
long-lived task, and reserve a lease to a request's task. The lease
would return the connection only after successful reset/rollback and
quiescence. The pool, not the request, closes the connection. Pool
behavior is an architectural consequence, not a tested fixture.

## Transactions are a fallible protocol, not a destructor

The provider waits on an exclusive connection turn, begins, runs the
transaction body in a supervised child, and **waits for that child's
statement cleanup before deciding the transaction outcome**:

- A normal body returning `.Ok(value)` attempts COMMIT. COMMIT can
  fail; the provider then rolls back before returning the error.
- A normal body returning `.Err(e)` or a trapped worker rolls back.
- The transaction handle expires, and the connection turn is returned
  only after settlement.

This mirrors the existing SQLite example's supervised worker approach.
Automatic task cleanup is an important guarantee for finalization, but
cannot unconditionally commit as a cleanup hook. The outcome is part
of the API and must remain observable. The sample checks deferred
foreign keys, which can pass at INSERT and fail at COMMIT. A release
hook's `Void` return is not a place to hide that failure.

Likewise, `sqlite3_finalize` may return the previous step's failure
even though it destroys the statement. The prototype reports the
original step failure, invalidates the view and records the finalizer
status in its trace. By contrast, a failing `sqlite3_close` with
SQLITE_BUSY means the DB is **still open**. The old manual control
observed `close=5 finalize=0 retry=0`. A correct close gate has to
ensure that all statements/leases are finished. It cannot merely
declare a resource gone because it invoked cleanup once.

## Measured native cases

Actual SQLite 3.55.0 (serialized build, `SQLITE_THREADSAFE=1`) was
used on Linux x86_64, with pinned npm Twinkle 0.24.0, Node 26.15.1
and Zig 0.17.1 at `-O2`. The complete stress executable ran ten
times with identical asserted traces and results.

| Workload | Observed outcome |
| --- | --- |
| Failed open under a missing parent | Partial connection closed; SQLite memory accounting returned zero. |
| Schema, batched writes, committed query | Reused one prepared INSERT for 64 bound writes with explicit reset/clear. `begin prepare:batch finalize:batch commit`; copied strings from first and last rows survived statement and root close. Returned statement rejected access. |
| Cached query | `prepare:cache cache-store cache-reset`, then `cache-hit cache-reset` twice; each short child owns a lease, not the underlying prepared statement. One callback trapped after reading its row; the next request still succeeded. The first copied row survives reset. |
| Partial prepare failure | `begin prepare:partial prepare-error:bad finalize:partial rollback`; prior successful write rolled back. |
| Rejected trailing SQL | `begin reject-tail:multi rollback`; partial statement finalized before failure. |
| Duplicate primary key (step error) | `begin prepare:duplicate finalize-error:duplicate rollback`; provider surfaced the constraint error, SQLite still destroyed the statement. |
| Deferred foreign-key violation | `begin prepare:deferred finalize:deferred commit-error rollback`; insert step succeeded, commit failed, zero child rows remained. |
| Trapped transaction | `begin prepare:trap-insert body-trap finalize:trap-insert rollback`; retained transaction rejected further preparation, prior committed data intact. |
| Trapped query callback | `prepare:query-trap query-trap finalize:query-trap`; connection turn released to further requests. |
| Concurrent writer transaction and reader | Same-connection transaction saw its uncommitted count 65. Separate requesting task waited for exclusive turn, and saw committed count 64 after rollback. Writer's finalizations preceded rollback and the reader's preparation. |
| Many concurrent requests | Eight independent transaction tasks each reused a statement for ten writes; each entire begin/prepare/finalize/commit sequence was contiguous. Final committed row count 144. |
| Root return, outstanding child, cache and close | `root-return prepare:last finalize:last last-child cache-finalize close`; root joined child then finalized cache and closed. Retained DB handle rejected new queries; reopened file had 144 rows. SQLite memory accounting returned zero. |

In addition, the preceding [resource destination controls](resource-destinations.md#which-c-patterns-fit)
were rerun against the same native SQLite build. They passed, including
the failed-close control and actual copying/retaining binds:
`copy free step finalize` versus `pin step finalize free`.
That latter distinction matters even inside one task: SQLite can keep
a pointer beyond the binding call, and release dependencies must
respect the C API rather than the task's creation order.

## Limits that matter to the design

- **Thread safety is not transaction isolation.** A physical
  connection is transactional state shared by its users. Serializing
  individual C calls is insufficient; a separate operation using the
  same connection can see an uncommitted write or accidentally join
  its transaction. The tested provider holds the connection turn
  for the whole transaction. It uses a distinct opaque transaction
  capability inside the worker. Re-entering the root database from
  within a transaction awaiting that same turn would deadlock; this
  restricted API does not prevent arbitrary captured calls. Nested
  savepoints, pool sessions and automatic poisoning on irrecoverable
  rollback failure are production provider questions.
- **A task-root owner is not ownership of all reachable raw data.**
  `sqlite3_column_text` storage can expire at the next step even
  though the task lives. Copying columns immediately preserves ordinary
  Twinkle values. Similarly, a retained input must outlive SQLite's
  use of it. Arbitrary raw pointer publication, re-entry, C callbacks,
  and concurrent stale operations are outside the tested boundary.
- The statement and transaction access APIs assume the callback's body
  alone uses them. The connection turn and structured join make the
  tested concurrent requests orderly, but a copied checked handle in an
  unrelated task could race a native free. The underlying task-owner
  prototype has no concurrent registrar linearization or general
  native operation pinning. A safe implementation needs enforced
  quiescence or serialization at the provider/runtime boundary,
  not just `Cell<Raw?>` validity checks. No unsafe native race was
  attempted.
- Timely cleanup of deliberately trapped body tasks is tested; process
  death, trapping cleanup hooks, a failed rollback that leaves a
  transaction active, cancellation, and dead children blocked on the
  parent are not. A real DB driver must quarantine a failed session
  instead of making it available as if settled. A finalizer trap in
  this library may skip remaining cleanup or leave a turn held.
- This prototype is intentionally narrower than the existing SQLite
  library: a single cache entry, integer bindings, non-null text
  in the first column, a single SQL statement per preparation, and
  no arbitrary client concurrency inside a transaction. It is not
  intended as a replacement SQLite library or a general CFFI safety
  feature.

**Conclusion:** the task model works well for owning physical resources
and lease cleanup, and preserves ordinary value semantics even when
results escape. The provider still defines the transaction/lease
protocol and serializes native use. Cleanup should remain distinct from
fallible explicit completion. This is consistent with [#86](https://github.com/curist/twinkle/issues/86)
and the structured task decision in [#25](https://github.com/curist/twinkle/issues/25).

## Reproduce

With a compatible SQLite development library and the normal native
toolchain, run the new stress entry and controls:

```sh
dir=experiments/resources/destinations
twk lint "$dir/task_sqlite.tw"
twk lint "$dir/task_sqlite_cases.tw"
twk build "$dir/task_sqlite_cases.tw" --native --c-options "-O2" -o /tmp/task-sqlite
/tmp/task-sqlite
twk build "$dir/native.tw" --native --c-options "-O2" -o /tmp/sqlite-control
/tmp/sqlite-control
twk build "$dir/manual.tw" --native --c-options "-O2" -o /tmp/sqlite-manual-control
/tmp/sqlite-manual-control
```

For the exact Linux Zig-static measurement, the system lacked SQLite
development headers. The official [SQLite download page](https://sqlite.org/download.html)
listed the amalgamation, which was downloaded outside the checkout and
verified using SHA3-256:

```sh
sqlite="$(mktemp -d)"
curl -fL https://sqlite.org/2026/sqlite-amalgamation-3550000.zip -o "$sqlite/sqlite.zip"
# SHA3-256, not ordinary SHA-256
python3 - "$sqlite/sqlite.zip" <<'PY'
import hashlib, pathlib, sys
assert hashlib.sha3_256(pathlib.Path(sys.argv[1]).read_bytes()).hexdigest() == (
    "d1ae05ff834bde94ce8d795034d3727ea12fae09711b96703539ba580b824214"
)
PY
unzip -j "$sqlite/sqlite.zip" '*/sqlite3.c' '*/sqlite3.h' '*/sqlite3ext.h' -d "$sqlite"
zig cc -target x86_64-linux-musl -O2 -DSQLITE_THREADSAFE=1 -DSQLITE_OMIT_LOAD_EXTENSION \
  -c "$sqlite/sqlite3.c" -o "$sqlite/sqlite3.o"
zig ar rcs "$sqlite/libsqlite3.a" "$sqlite/sqlite3.o"
unset CC
twk build experiments/resources/destinations/task_sqlite_cases.tw --native \
  --c-options "-O2 -I$sqlite -L$sqlite" -o /tmp/task-sqlite
/tmp/task-sqlite
# The same -I/-L flags apply to the two earlier controls.
```

The executable configures SQLite memory status before first open and
asserts zero outstanding SQLite-managed memory at failed-open and
final-close boundaries. This is a useful check, not a general leak
proof for all Twinkle/native allocations. The npm CLI's `twk test`
uses Wasm, so the existing example's C-extern test runner was not
executed here. The new fixture and old destination controls were built
and executed natively, not simulated via SQL in another language.
