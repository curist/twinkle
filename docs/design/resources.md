# Scoped resources

**Current recommendation.** Start with one private lexical cleanup
entry per acquisition and a separate validity token shared by aliases.
Transfer the cleanup action only when responsibility changes. In the Wasm
encoder, keep the caller's entry across updates and replace its contents
only on growth.

The [isolated boot trial](resource-experiment.md#boot-compiler-trial)
supports this protocol for a single resource field, including updates
through [imported helpers](resource-experiment.md#inference-across-modules). Today
[`Buffer`](buffer.md) still requires manual cleanup and the
[specification](../spec.md#defer) defines the exits covered by `defer`.
The [experiment report](resource-experiment.md) records what ran and how
to reproduce it. The [scenario catalogue](resource-scenarios.md) includes
cases beyond the tested subset.

## Why start here?

The [ordinary Twinkle prototype](../../experiments/resources/cleanup.tw)
models a position in the cleanup order, called a **slot** below. Each slot
can hold one action. The harness passes slots explicitly so it can test
misuse. The boot trial generates hidden locals for the tested client functions.

| Decision | Evidence and limit |
| --- | --- |
| Start with direct transfer between slots | All variants passed the same byte and cleanup trace checks. Direct transfer needs no extra guard when entries cannot escape. |
| Keep slots hidden | A copied slot can close its replacement. Supplying another live slot can close the wrong allocation. Both errors survived every guard tested. |
| Keep validity separate | An existing slice survived transfer and refused access after release, even when the allocator reused the address. |
| Defer the representation choice | The guarded variants added flags or stamps to the same slots. This did not compare costs against a compiler emitting direct calls or local flags. |
| Leave syntax and provider opt-in open | The boot trial needs different summaries for `prefix` and `reserve` despite identical signatures. |

The leading design is a rule about **who owes cleanup**. A slot describes
where that duty sits in the exit order. It need not become a heap object,
a programmer-visible value or a new language construct.

## Acquire, transfer, release

On every ordinary path, each outstanding obligation has exactly one
responsible party. While a return is in progress that party can be the
compiler holding an action for delivery. The action remembers the original
disposal value, even if the visible result is a shorter prefix.

| Operation | Cleanup responsibility | Access through existing aliases |
| --- | --- | --- |
| Acquire successfully | Register one action in the current block | A fresh token permits access |
| Copy, truncate, slice or rebind an unrelated field | Unchanged | Same token and original allocation |
| Transfer within Twinkle | Move the action to an empty, active destination and leave the source empty | Still valid while the recipient keeps the allocation live |
| Release early or on exit | Remove the action before invoking the disposer once | Invalidate the token before freeing storage |
| Copy bytes into a vector | The source still needs cleanup | The vector is independent |

Failure before acquisition creates no entry. If a provider obtains a
handle and subsequently reports an error, it still owes cleanup unless
it hands the handle off explicitly. An empty entry has nothing to release.
Seal an entry before its final cleanup so a callback cannot refill it as
its scope ends. Only a trusted replacement operation may refill a vacated
entry in the trial.

Consider the difference between these results, both of type `Buffer`.

```tw
b := buffer.new(64)
if short {
  prefix := b.truncate(8)
  inspect(prefix)
}
b.to_bytes()
```

Only `new` acquires storage. Releasing the prefix at the inner brace would
invalidate the final copy. Under the proposal the outer block releases
the full allocation after copying. **Today this example needs an explicit
`defer b.free()` after acquisition.**

## One scope-exit mechanism

Interleave implicit cleanup with explicit [`defer`](defer.md) in the same
block. Walk registrations in reverse order after evaluating the outgoing
value. This includes fallthrough, `return`, failed `try`, `continue` and
`break`. Loop-body registrations end on each iteration. A deferred block
that acquires a resource runs its own cleanup before older defers resume.
Traps and process exit give no such guarantee.

For example, suppose opening a database registers cleanup. A directory
removal deferred before opening runs after close. An inspection deferred
after opening runs before close. On open failure only the removal runs in
the caller. Grouping implicit actions separately would break this order.

### Rebinding and replacement have different exit orders

```tw
a := buffer.new(8)
defer inspect(a)
a = buffer.new(16)
```

Ordinary rebinding registers a second acquisition. Release the second,
inspect the first, then release the first. The explicit defer captured
the original value. Neither rebinding nor last use changes its place.

An explicit replacement instead discharges the old action immediately
and installs the new action at the old position. In the
[ordering fixture](../../experiments/resources/scenarios.tw), a marker
registered between acquisitions runs **before** cleanup of the replacement.
If that marker needed the old allocation, prompt replacement would be
invalid. Reject known conflicts with pending reads. Never infer replacement
from assignment alone.

### Crossing a block or call boundary

* **Borrow.** A synchronous reader gets no authority to release or retain
  the resource. Returning a dependent prefix of a parameter preserves
  that dependency. Returning a bare view of a dying local is an error.
* **Owned result.** Reserve the selected action on the outgoing edge,
  run remaining defers, then publish it to the recipient. A deferred read
  can still see live storage. Reject a deferred release of that result.
  The library prototype moves early into a caller slot. The boot
  trial detaches on the outgoing edge and registers in the caller only
  after return. It rejects deferred consumption.
* **Conditional result.** Only the selected arm transfers. When selecting
  between two existing acquisitions the loser cleans up locally. For
  `Result` and `Option`, identify the payload carrying the duty. A discarded
  success still needs cleanup. A borrowed arm mixed with a fresh result
  needs more information than a success bit. Exclude it initially.
* **Consuming call.** Commit at call entry after all arguments succeed.
  In `consume(b, try prepare())` the caller still owes cleanup if preparation
  fails. Once an unconditional handoff commits, the callee owes cleanup
  even on error. Reject duplicate consumption and overlapping consumption
  and borrowing of the same acquisition.

## WasmBuf as the design stress test

The [production encoder](../../boot/compiler/codegen/wasm.tw) repeatedly
rebinds this record.

```tw
type WasmBuf = .{ buf: Buffer, len: Int }
```

The [miniature](../../experiments/resources/encoder.tw) also tested moving
responsibility into and out of every loop iteration. Keeping the caller's
position produced the same output and cleanup order with fewer explicit
handoffs. Use the following protocol for any trusted helper that replaces
one backing resource.

| Step | Action |
| --- | --- |
| Construct | Transfer the factory's action to the caller. Copies of the record retain the original buffer and their own length. |
| Reserve with room left | Return the record with its existing backing. Leave the action alone. |
| Prepare growth | Acquire a temporary backing in a fresh local entry. Copy the written prefix. On recoverable failure clean up the temporary and leave the original available for retry. |
| Commit growth | Verify the caller's entry belongs to this backing. Release the old allocation, transfer the temporary action into the vacated position and return the updated record. Allow no fallible step or user callback during commit. |
| Finish with a buffer | Return the truncated result and transfer the action for the entire backing. Truncation alone grants no authority. |
| Finish with bytes | Copy the written prefix before release. The vector survives independently. |
| Write to multiple targets | Keep the result live through the final write or first error. Clean up on both exits. |

**Association is the limit on replacement.** In the negative control,
growing A with B's slot freed B and left A's old allocation live. Both
slots were occupied and both tokens were live. A generation validated
the current entry in B's slot perfectly well. The helper must receive
authority derived from the same acquisition as the selected field. Require
a proven association or a trusted provider that enforces it. Reject an
ambiguous call in the checked subset.

The [comparison](resource-experiment.md#what-ran-and-what-it-showed)
covered production byte primitives. The miniature separately simulated
write failure. A full module comparison and worker handoff remain open.
[`parts.runs`](../../boot/compiler/parts.tw) stores results in closures
and collections before the joiner copies and frees each piece. Even one
task crosses this boundary. Keep it manual until a supervisor can accept
each piece exactly once and recover abandoned work. See the
[worker trace](resource-experiment.md#workers).

## What the token guarantees

A GC-managed token keeps the validity information reachable through
aliases. Lexical cleanup determines when storage is released. A stale
checked access must fail before touching memory. The prototype returns
`None` or false on individual invalid accesses and traps on invalid bulk
copies. The user-facing failure policy remains open.

Today's [buffer implementation](../../boot/stdlib/buffer.tw) shares a
free counter across truncations. Investigate reusing it for validity.
Carry the dependency through typed windows, slices and iterator state.
Recheck after any callback that might release the allocation. A token
alone proves neither bounds nor initialization. Exclude raw addresses,
unchecked view constructors and adapters that lose the dependency.

Confine access and disposal to one task with no reentrant release inside
an unchecked operation. Concurrent release can occur between a live check
and a load. A shared provider would need synchronization covering the
whole operation. Counting ordinary aliases would change lexical timing
and leave cycles unresolved. Separate leases or active-operation counts
belong to providers that need them.

## Provider and C boundaries

Start with reviewed operations identified by resolved function identity.
For each, specify what is acquired, which result depends on which input,
who releases on failure and how to dispose. A method named `dispose` alone
cannot describe these facts. Leave fallible decisions such as transaction
commit explicit. Keep existing manual APIs and explicit deferred frees
unchanged outside the trial. Diagnose conflicting cleanup inside it.

[Current C declarations](../calling-c.md) use `out`. On the `c-libraries`
branch, `Returned<T>` and `RoundTrip<T>` describe data flow. Neither says
whether a pointer is borrowed, adopted, replaced or consumed. For example,
[SQLite open](../../examples/sqlite/sqlite.tw) can return an error with
a connection that must remain live for the diagnostic and then close.
A binding must account for that path separately from a null result.

For a reviewed unconditional handoff to C, end Twinkle access before entry
and give the native recipient the release duty. Keep conditional transfers,
retained callbacks and independently expiring views in manual wrappers.
The trial has not tested a C ownership declaration.

## How far the compiler trial gets

The [pass](../../boot/experiments/resources/trial.tw) associates the
result of each registered acquisition with a fresh hidden local. Copying
a record preserves that association. Replacing its resource field requires
the same slot on both sides. The same rule handled `WasmBuf.buf` and
`Packet.payload`, which occupy different field positions. It rejects
putting B's resource in A's field even if the programmer meant to swap
them. The library experiment can swap ordinary values, but this trial
cannot follow a change of association through assignment.

After a possible replacement the old aliases lose authority. An explicitly
checked reader can still test the old token. The saved alias in the packet
fixture remained live on reuse and expired on growth. Calling the reader
did not restore permission to dispose. This is the clearest benefit of
separating access from responsibility.

The prototype refreshes the slot after **every** reserve, including reuse.
It also allocates a slot for straight-line cleanup. These are implementation
costs to investigate. See the [boot results](resource-experiment.md#boot-compiler-trial)
for scope preservation, negative controls and the limits of this check.

## What a helper can tell the caller

The [inference experiment](resource-experiment.md#inference-across-modules)
accepts more ordinary programs without new syntax. Start from reviewed
provider operations. Follow one resource through a helper body and
record how the result depends on the input. For example, generic identity
preserves the original association, even for a borrowed prefix. Returning
a prefix of a fresh allocation instead transfers the release duty.

A helper may take and return a whole record. For `w = .grow(needed)`
the pass proves the new backing goes into the same field and returns
with the record. The caller keeps the cleanup position. When a helper
changes from borrowing to replacing, callers that assume the old value
is still live must be checked again even if the type signature is unchanged.

Use these summaries only where the body or an explicit provider promise
justifies them. The trial recomputes them from linked specialized functions.
It cannot yet infer ownership through arbitrary collections, swaps or
recursion, or verify an independently distributed summary.

## Fallible replacement

**Keep the same cleanup position. Describe what happens on error.**
The [fallible resize trial](resource-experiment.md#fallible-resize)
tested imported helpers with identical signatures and error values.
Success always returns the current backing. The remaining question for
the caller is whether failure leaves the original obligation intact.

| Outcome | What happens to the caller's entry | What the caller may use |
| --- | --- | --- |
| `.Ok(next)` | Refresh the entry with `next`, including on reuse | The returned handle. Old aliases require a checked access. |
| Preserving `.Err(e)` | Leave the entry alone | The original input, including for retry |
| Consuming `.Err(e)` | Detach the entry because the callee disposed the input | No unchecked access to the old storage |

This lets the compiler accept a useful expression without asking the
programmer to manipulate cleanup state.

```tw
r = case helpers.preserving(r, 2, fail) {
  .Ok(next) => next,
  .Err(_) => r,
}
```

Both arms produce the current value for the same obligation. Replacing
the helper with its consuming counterpart makes the error arm invalid.
Substituting another allocation there would change the association and
is also outside the trial.

Use the existing result tag to choose the cleanup action before the
arm runs. With `try`, settle the error path before unwinding defers. A
discarded result still needs this decision. The prototype inserts a match
in that case. The distinction between preserving and consuming is part
of the compiler's summary. No ownership bit travels alongside the result.

## Next decision

The trial accepts a direct match or a binding matched once immediately.
Test whether keeping the new backing in the slot at call completion can
also support inspecting a stored result later. Try an intervening release,
a second extraction and a delayed read through a copy. A saved success
must never reinstall a spent obligation. Keep delayed extraction outside
the checked subset until those cases have a clear answer.
