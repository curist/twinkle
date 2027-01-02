# What an opaque provider can promise

Independent design investigation, followed by a challenge to direct factories.
Only the writer below ran as part of this study. The other designs are
proposals informed by the linked implementations.

## Start with the smallest boundary

Suppose the only public way to get a file is a callback.

```tw
fn copy(src: String, dst: String) Void!IoError {
  files.with_input(src, fn(input) {
    files.with_output(dst, fn(output) {
      pump(input, output)
    })
  })
}
```

The input wrapper opens, registers a private close with `defer`, and calls
the body synchronously. If opening the output fails the input closes.
On success the inner body runs its defers, the output wrapper finishes
and closes, then the input wrapper closes. A provider that must report
flush failures needs an explicit finish step before returning. Specify
which error wins if both writing and finishing fail. A dropped defer
result cannot make a successful copy report failure.

This approach works with ordinary opaque records, generics and functions.
Only the defining module can construct a handle or read its private fields.
Keep the close function private even from a public capability record.
Otherwise a callback `fn() { ops.close() }` can invalidate the input
between two reads even if the reader takes no resource parameters.
A separate copyable owner object with a public close has the same flaw.

The wrapper controls how long the callback runs. It cannot control what
the callback retains. A generic result, a closure or an outer cell can
hold the handle past return. Check every route back to storage including
iterator steps. Today's [typed windows](../../boot/stdlib/buffer/u8view.tw)
retain a pointer, an offset and a count. Exposing one would bypass the
wrapper. A private cell can also leak through a public accessor.

This is a useful **library-managed** baseline. It costs nesting and
changes the target of `return` and `try`. A body cannot `continue` an
outer loop. A helper can stop an HTTP stream by reading it to exhaustion.
It cannot thereby end the lifetime of a managed handle. A provider must
keep terminal state observable until cleanup and document what further
operations return. An API promising a still-readable stream would need a
stronger restriction on operations.

Opacity enforces representation hiding. Trust still covers every method,
including implicit contract calls, private callbacks and implementation
edits. Restrict raw storage, native calls and task publication to reviewed
boundaries or provide an enforceable task check. A programmer convention
cannot secure a module against arbitrary unsafe imports. Automatic
registration at a direct call, diagnostics on illegal factory returns and
verification of the managed subset would require compiler support.
A method shape like `close() Void` proves none of these properties.

## Challenge to direct factories

Even fresh results can depend on someone else's cleanup. Consider this
hypothetical factory.

```tw
fn statement(path: String) Statement!DbError {
  db := try open(path)
  return prepare(db, "select 1")
}
```

Moving only the fresh statement action into the caller leaves the
connection due to close first. A token check on reads cannot make a later
native disposer safe if it requires that connection. Require an
independent lifetime **including disposal** for the first set of
registered factories. An accepted socket can have this property despite
coming from a listener. A statement can stay in the connection's cache
or travel with the connection under one provider that discharges both
in dependency order. A local parent and a younger child work without
transfer if their enclosing blocks enforce this order.

The converse issue arises with an ordinary helper returning an alias.
A checked result may be expired even if the caller passed a live
handle. The helper might select a cached lease that ended earlier.
Failing a check safely preserves the input guarantee. It gives no
promise of a usable result. If the API requires that guarantee, return
independent data, expose an explicitly dependent operation under provider
review or use a registered independent factory.

## Protocols belong with the provider

| Case | Boundary and responsibility |
| --- | --- |
| [SQLite](../../examples/sqlite/sqlite.tw) | Library-managed wrapper over manual C. On open, handle null separately. Copy the diagnostic from a non-null error handle before closing. Keep prepared statements private. Reset after use, finalize on eviction and before database close. Copy columns before advancing. Prevent reentrant eviction while a statement is active. A live database alone says nothing about a previous column. |
| Transaction | Library-managed decision. Expire the transaction capability and drain users. Commit on success, report commit failure and roll back if still in a transaction. The example uses a supervising task and `try_await` to handle a trapped body. Its exclusive turn also means using the outer database from the body can deadlock. This protocol exceeds lexical defer. |
| [HTTP](../../boot/stdlib/http/client.tw) | `send_on` returns independent bytes and defers answer close. For streaming, adapt `open_on` to expose only reads and a shared terminal result. Keep close private. Recheck after a suspending read. A timeout or EOF can finish the private answer. The existing public close closure places that API outside strict borrowing. |
| Pool | Library-managed checkout via `with_lease`. Keep the connection private, give each checkout a fresh cell, invalidate it before recycling and reject escaped accesses. Pin the checkout throughout any operation, including native callbacks. Never let an old lease resolve through the pool's current occupant. |
| Dynamic groups | Grant an opaque group permission to create fresh members. Seal registration before draining in reverse order. A helper with this capability may increase retained storage in the caller's group. Document this cost. Reject adoption of arbitrary existing handles and duplicate entries. A vector of aliases has no such authority. |
| Foreign adoption | Explicitly manual. In `git show c-libraries:docs/design/c-libraries.md`, `Returned<T>` and `RoundTrip<T>` describe data flow. Neither specifies ownership, retention, address stability or failure policy. The wrapper must settle each outcome, invalidate access before unconditional adoption and ensure the recipient releases. Keep callback roots and stable storage until unregister and all in-flight calls complete. |
| [Worker publication](../../boot/compiler/parts.tw) | Explicitly manual for live pieces. Finish closures in a cell run after joining. Worker defers would free too soon. Prefer independent vectors or a supervisor owning destinations and draining published pieces even on worker failure. A check followed by a racing free and load is unsafe. Keep effects out of retryable cell updates. |

## A writer whose prefixes survive growth

Run the [client](../../experiments/resources/provider/main.tw) against
the [provider](../../experiments/resources/provider/writer.tw).

```sh
target/twk run experiments/resources/provider/main.tw
CC=clang target/twk build experiments/resources/provider/main.tw --native --c-options -O2 -o /tmp/resources-provider-trial
/tmp/resources-provider-trial
target/twk wat experiments/resources/provider/main.tw --func 'writer::read'
```

The trace receiver is instrumentation. The callback has the same shape
as a file wrapper.

```tw
fn encode(w: Writer) Result<Vector<Byte>, String> {
  alias := w
  for i in 0..257 {
    try w.emit(i % 256)
  }
  .Ok(alias.written().unwrap().bytes().unwrap())
}

xs := writer.trace().with_writer(encode).unwrap()
```

The [production record](../../boot/compiler/codegen/wasm.tw) saves its
own length and may retain freed backing after growth. The
[slot experiment](resource-experiment.md) detects expiry. Here every
writer copy sees the new length. This is deliberate shared mutation
through a private `Cell<State?>`. A prefix captures its original limit
and resolves the current backing on each read. Append-only operations
preserve the bytes below that limit. No raw view escapes. Closing sets
the cell to `.None` before freeing. There is no client-side slot,
transfer, commit or growth check.

Observed on Wasm and native clang with `-O2` for this byte loop, the
independent vector matched every expected byte after close. Requested
capacity matched the [manual comparison](resource-experiment.md#what-ran-and-what-it-showed).

```text
+8 +16 -8 +32 -16 +64 -32 +128 -64 +256 -128 +512 -256 -512 peak=768 live=0
```

* Injecting failure after copy, then retrying through a callback, gave
  `+8 +16 -16 +16 -8 -16`. The old prefix could still read byte seven
  after growth. Only the expanded writer could read byte eight.
* Returning the prefix gave a failed read and failed copy after close.
  An alias in a cell returned `Err("expired")` on write. A propagated
  invalid-byte error after growth gave `+8 +16 -8 -16`.
* Emitted WAT for `read` loads the cell and checks the option tag and
  prefix bounds before the byte load. The implementation also updates
  state per append. The traces exclude GC costs and allocator rounding.
  No speed comparison follows.

This prototype assumes one task and no reentry between obtaining a raw
buffer and finishing its use. A callback between operations is safe.
A callback **inside** a read could grow storage, leaving a cached raw
address stale even while the writer remains live. Keep operations
indivisible or reacquire and revalidate after callbacks. The prototype
does not enforce task confinement or recover from traps.

A caller-controlled commit could preserve record lengths but would need
authority to invalidate saved handles. A persistent byte vector preserves
snapshots at the cost of changing the storage algorithm. For sequential
encoding, try the stable writer where independent bytes suffice. Keep
zero-copy truncated output manual until a reviewed boundary can transfer
the full allocation. The next discriminating test is encoding a complete
section with nested payloads and comparing actual output and allocation
cost against a persistent vector. The byte loop cannot decide that trade.
