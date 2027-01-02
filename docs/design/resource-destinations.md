# Give a factory somewhere to register cleanup

**Finding.** An ordinary function can deliver fresh resources to its caller
without transferring anything on return. Give it a scope to register with.
A scope can accept new actions without giving anyone the ability to run,
inspect or cancel existing actions.

That buys ordinary imports, function values, generic helpers and user
factories. There are two costs. Passing a scope lets code add work that
lasts longer than the call. And in a library implementation, the scope's
actions and Twinkle's `defer` belong to different blocks. The latter is
observable. Keep the [closed opener trial](resource-strict.md) as the
comparison for ordinary programming.

## How it feels

This is ordinary Twinkle. The [native client](../../experiments/resources/destinations/native.tw)
passes a trace cell for testing.

```tw
fn factory(s: Scope, t: Cell<String>) Database!String {
  db.connect(s, ":memory:", t)
}

fn first(q: Query) String!String {
  (try q.next()).ok_or("missing row")
}

result := scope.run(fn(s) String!String {
  conn := try factory(s, t)
  conn.with_query("select 'hello'", first)
})
```

Call `scope.run` around the work. Pass `s` to helpers that need to keep
things alive for that work. They can register cleanup but cannot run it.
Keep or copy any handle. When the work finishes, the scope runs its
actions backwards. A later operation on an expired handle fails. Return
the copied text to use it afterwards.

A factory can itself be an argument. The [portable probe](../../experiments/resources/destinations/main.tw)
calls a supplied `fn(Scope, Int) Page!String` twice and returns a pair.
Both pages stay live at the caller. Neither the tuple nor the function
type carries an ownership convention. A function can also capture `s`,
which is convenient and weakens discoverability. A signature with no
scope parameter **does not prove** the call cannot register something
through a capture. A parameter is a permission, never proof that the
returned handle is fresh, live or even associated with that scope.

### What to choose

| Need | First choice | Cost or limitation |
| --- | --- | --- |
| Read, transform and return data | Provider opens and closes privately | Copy the data if it points into foreign storage. |
| Use one short-lived dependent object | Provider callback such as `with_query` | A callback has its own `try`, `return` and loop boundaries. |
| Build several independent resources through ordinary helpers | Explicit registration-only scope | Passing or capturing it can grow retained storage and delay effects. |
| Reject candidates before publishing a winner | Private validation, or the optional `attempt` combinator below | On success the whole batch survives. |
| Interleave arbitrary `defer`s with cleanup, preserve loop control | Direct lexical opener in the earlier compiler trial | Closed set, restrictions on imports and function values. Test a narrower compiler alternative below. |
| Allow arbitrary release or adoption of existing handles | Manual provider boundary | Account for every alias, outcome and in-flight operation. |

This design borrows the explicit destination idea from [Eio Switch](https://ocaml-multicore.github.io/eio/eio/Eio/Switch/)
and the separation of access and temporal checks from [Java arenas](https://docs.oracle.com/en/java/javase/25/docs/api/java.base/java/lang/foreign/Arena.html).
Eio also coordinates fibers and cancellation. The Twinkle experiment
takes only the explicit destination and reverse cleanup order.
[ZIO Scope](https://zio.dev/reference/resource/scope/) separates the
ability to add finalizers from the authority of `Scope.Closeable`.
Twinkle's ordinary scope exposes neither removal of an existing
registration nor close. The runner retains exclusive authority to drain.

## What the scope owns

[scope.tw](../../experiments/resources/destinations/scope.tw) keeps a private
cell containing an optional vector of actions. The slot for the whole
vector is emptied before running any action. Copies of the scope cannot
register during drain or after exit. The actions themselves are never
returned. A plain record with a user-supplied `register` function would
be dangerous here. It could call a provider's disposer immediately, save
it or run it twice. Opacity and constructing the registrar in trusted
code matter.

The [buffer provider](../../experiments/resources/destinations/scratch.tw)
checks that registration is open before allocating. It can rely on
registration succeeding because these operations are synchronous,
single-task, and make no user call in between. A provider that can
reenter or lose its destination needs a failure path that settles the
fresh acquisition itself. Never hand out a raw handle before installing
the fallback.

**Registration state and handle validity must be separate.** During
drain the scope is sealed, but a later hook can still read an earlier
allocation. A page holds a cell with the current raw buffer or `.None`.
Its individual action clears that cell before freeing. A single live bit
for the whole group worked in the [earlier group](resource-comparison.md#measurements)
only because no user action could observe the intermediate states.

### Measured ordering

Numbers are requested capacities. The following traces were asserted on
Wasm and native. `+n` creates a page and `-n` frees it.

| Work | Trace |
| --- | --- |
| Pair built through a function value | `+1 +2 use -2 -1` |
| Ordinary `defer` between additions in the callback | `+1 +2 read1 -2 -1` |
| `s.on_exit` at that position | `+1 +2 -2 read1 -1` |
| Helper with both kinds of cleanup | `+3 +4 defer caller -4 hook -3` |

The callback's defer runs as the callback returns. Only then does
`scope.run` execute its private defer. The hook goes into the same vector
as the releases, so it observes the intended interleaving. A hook also
tried to allocate while draining and received `sealed`. A retained scope
failed to allocate after exit. A page returned beyond its scope failed
its checked read.

This is a real reason to distinguish **a named group** from **the current
lexical block**. Rewriting all explicit defers as hooks would change
control flow, capture sites and registration failure handling. Keep
normal defer for local work and use the group's log only for actions
that deliberately belong to that group. Do not promise unified order
for the library.

## Selecting a winner without moving a handle

The [earlier retry test](resource-comparison.md#review-findings-that-changed-the-recommendation)
forced a choice between retaining every loser and using the winner
inside the callback. Try reserving the decision for a whole child scope.

```tw
result := parent.attempt(fn(child) Database!String {
  d := try factory(child, t)
  name := try d.with_query("select 'candidate'", first)
  if name != "candidate" { return .Err("rejected") }
  .Ok(d)
})
```

* Invoke the builder with a fresh child. Seal it on return.
* On `.Err`, drain the child before returning the error.
* On `.Ok`, attach one action that drains the child at the parent's
  current registration position. The child stays sealed. No ordinary
  handle points to a removable action.

This **is a transfer of a batch**. The library knows its exact source
and destination. No compiler pass must discover origins or interpret
the payload. The result tag is a decision by the builder. Returning
`.Ok(42)` would still keep all the child's resources. Returning an error
containing a child handle would leave it expired. The prototype uses
String errors for convenience.

| Work | Observed trace |
| --- | --- |
| Winner after rejected attempts | `+1 +5 -5 +6 -6 +7 done -7 -1` |
| All rejected | `+1 +5 -5 +6 -6 +7 -7 done -1` |
| Child adds 1 and 3, parent adds 2 during construction, success | `+1 +2 +3 returned -3 -1 -2` |
| Same registrations, failure | `+1 +2 +3 -3 -1 returned -2` |

Captured loser aliases had expired before the caller continued. A parent
hook registered during construction saw the provisional handle expired
even on success, because the complete batch was attached **after** that
hook. Register dependent work inside the child or after delivery.
Use a private nested callback for scratch storage that should disappear
on either path. Only child cleanup is conditional. External writes and
registrations made directly in the parent survive failure. This is no
substitute for a database transaction.

## Which C patterns fit?

[db.tw](../../experiments/resources/destinations/db.tw) uses actual native
SQLite. It is a focused binding for a single task, a single statement
per query and a non-null text result in the first column. It has no
statement cache or transaction API. The existing [SQLite example](../../examples/sqlite/sqlite.tw)
handles more protocols. This trial tests the lifetime boundaries.

### Adopt a fresh handle even on some errors

[Opening SQLite](https://www.sqlite.org/c3ref/open.html) can report an
error with a non-null connection. The binding checks the optional out
value, copies the message while valid, closes the partial connection
and returns the error. On success it registers closure of the complete
handle. Opening a file under a missing parent gave `open-error close`
**before** scope exit. The no-handle path is handled but was not forced.

### Keep dependent cleanup together

The [manual control](../../experiments/resources/destinations/manual.tw)
tried closing an in-memory database with an outstanding statement.
It observed `close=5 finalize=0 retry=0`. SQLite's
[close contract](https://www.sqlite.org/c3ref/close.html) leaves the
connection open on this busy result. Calling a disposer once cannot
guarantee that the resource was released.

The provider tested two ways to prevent that order.

* `d.prepare(s, sql)` compares the identity of `s` with the original
  registration scope. A statement registered later there finalizes
  before the connection closes. A separate younger scope was rejected
  even though it would have been safe. So was the parent after a
  successful `attempt`. The child that opened the database is sealed.
  Identity is too restrictive for a general dependent API.
* `d.with_query(sql, first)` creates a private nested scope and finishes
  the query before returning. This worked for the successful candidate,
  including a subsequent second query. A query returned from the callback
  failed with `expired query`. **Prefer this shape for dependent objects**
  or let the connection own its own cache. No ancestry graph was needed.

Failed preparation after a successful one gave `open prepare finalize close`.
An extra SQL tail was rejected after immediately finalizing the fresh
statement. The test copied text before stepping again and checked it
after finalization and close. [Column pointers](https://www.sqlite.org/c3ref/column_blob.html)
can expire even while the statement is live. A lifetime token for the
statement alone cannot protect a saved pointer.

A [forced arithmetic error](https://sqlite.org/lang_corefunc.html#abs)
gave a failing step followed by `finalize-error`. A later query on the
connection succeeded. [Finalization](https://www.sqlite.org/c3ref/finalize.html)
can return the evaluation error even though it destroys the statement.
Retrying that disposer would be wrong. The provider surfaces the step
error and records the repeated report. A fallible finish that conveys
new information needs an explicit result before automatic cleanup.

### Identical parameter shapes, different pointer lifetimes

The [C adapters](../../experiments/resources/destinations/bind.h) differ
in their [SQLite binding policy](https://www.sqlite.org/c3ref/bind_blob.html).
Both work from a private copy of a Twinkle byte vector containing an
embedded zero. Both produced `410042`. The test also tried binding to a
statement with no parameter, which returned a range error.

| Binding | Success | Failed bind |
| --- | --- | --- |
| `SQLITE_TRANSIENT` | `copy free step finalize` | `copy free finalize` |
| `SQLITE_STATIC` | `pin step finalize free` | `pin finalize free` |

For the copying call, release the Twinkle buffer on return from binding.
For retained input, the provider holds the original buffer until after
statement destruction, even on failed bind in this conservative trial.
Here `pin` means keeping an already stable manual buffer alive. No GC
pinning primitive is involved. An ordinary same-scope registration
**after** preparation would free the bytes **before** finalization.
Even matching scope identities cannot fix the reversed dependency.
The provider combines the two releases in one action. It supports a
single bind and no reset or rebinding.

Prefer copying when affordable. Allow retained storage only when a
private owner can establish the final point of use. The declarations
use today's `out`. The `c-libraries` proposal's `Returned<T>` and
`RoundTrip<T>` express data direction. Neither picks one of these
protocols. Keep asynchronous callbacks, arbitrary foreign adoption,
cross-task access and unreviewed pointer retention manual.

## What this changes for Twinkle

**Keep explicit scopes as a library experiment. Test one compiler
operation for ordinary blocks before reserving a whole namespace of
openers.** A hypothetical `scope.current()` would yield an opaque registrar
for the current source block. Only retrieving that destination would
need special treatment. Acquisitions could be ordinary Twinkle calls.

```tw
s := scope.current()
a := try files.open(s, path)
defer inspect(a)
b := try user_factory(s, config)
```

Here `current` means the block containing the expression. Calling it
inside `user_factory` would select the helper's own block. To open for
the caller, the helper must use the supplied `s`. Repeated retrieval
in one block should denote the same destination. Each loop iteration
gets a fresh instance. Taking the intrinsic as a function value should
be rejected in the first trial so the source block is unambiguous.

This distinction matters when checking a candidate before returning it.
If a helper opens into the caller's scope and then validation fails,
the registration survives until that scope drains. Use a private
attempt for prompt rollback. A `try` in the caller exits its ordinary
function, while a `try` in a `scope.run` callback exits that callback.
An intrinsic would also let a loop body use `break` and `continue`
directly.

For `b` to close before inspection and `a` after, the compiler must
interleave dynamic registrations with source defers **in the destination
block**. A helper's own defers remain local. One candidate lowering uses
the dynamic log for all actions of a block that requests a registrar,
leaving other blocks unchanged. Seal before drain, give a deferred
expression its own local destination, and fail registration into the
draining block. Preserve snapshots and the trap limitations of defer.
Compare code size and runtime with the direct-snapshot trial. No such
lowering was implemented here.

A simple lint can recognize direct local `current()` uses and reviewed view
operations. It cannot conclude from a scope argument alone which scope
a helper used. The strict trial's checked escape counterexample remains.
Never elide checks from the presence of a scope argument alone.

The costs here include GC cells, an action closure per registration,
persistent vector updates, a runtime drain and per-handle checks.
Only trusted code receives raw values. A captured scope can schedule
arbitrary effects including a trapping hook that skips remaining cleanup.
Traps and process exit have no guarantee. Concurrent access could race
every check and write. No prototype enforces the single-task boundary.

## Reproduce

From the repository root with SQLite development headers and clang,

```sh
dir=experiments/resources/destinations
target/twk run "$dir/main.tw"
for entry in main native manual; do
  target/twk lint "$dir/$entry.tw"
  CC=clang target/twk build "$dir/$entry.tw" --native --c-options -O2 -o "/tmp/dest-$entry" &&
    "/tmp/dest-$entry"
done
```

The native traces matched at `-O0` and `-O2`. The portable main also
matched Wasm. Only the native entries called SQLite. The traces measure
event order, not throughput or actual allocator usage.
