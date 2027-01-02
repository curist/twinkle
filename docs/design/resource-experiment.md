# Transferring cleanup without moving values

See [Scoped resources](resources.md) for the current design. This report
records the evidence and limitations of the ordinary Twinkle experiments.

**Recommendation for the next trial.** Give a confined acquisition one
lexically registered cleanup action. Let trusted code transfer that action
into an empty, active position. Keep the position private. Ordinary copies
carry access to the allocation and no means to select a cleanup action.
Use a separate shared validity check wherever access may outlive release.
Start with explicitly identified operations in fixtures. Leave the language
and the proposed `Resource` contract open.

The surprising result from [WasmBuf](../../boot/compiler/codegen/wasm.tw)
is how often **nothing needs to move**. The caller can keep its cleanup
position for a whole loop. A helper that returns a new record with the
same backing allocation has changed no responsibility. Growth needs a
handoff only for the new allocation. This works if the helper has trusted
access to the right position. The experiment also shows exactly how that
assumption fails.

## Reproduce

Run these from the repository root with a built `target/twk` and a native C compiler.

```sh
target/twk run experiments/resources/main.tw
target/twk lint experiments/resources/main.tw
python3 experiments/resources/compare.py
CC=clang target/twk build experiments/resources/main.tw --native --c-options -O0 -o /tmp/resources-debug
/tmp/resources-debug
CC=clang target/twk build experiments/resources/main.tw --native --c-options -O2 -o /tmp/resources-opt
/tmp/resources-opt
target/twk wat experiments/resources/main.tw --func across_callback --calls
target/twk wat experiments/resources/main.tw --func region::read
```

The [entry file](../../experiments/resources/main.tw) traps on a failed
expectation. It runs deliberate misuse as negative controls. Passing means
the expected hazards were reproduced too. The compiler and standard
library are unchanged.

## What is actually implemented

[cleanup.tw](../../experiments/resources/cleanup.tw) uses a cell containing
a vacant position, a pending action or a closed position. A position is
called a slot in the code. The action is a closure over the **original**
disposal value. In the direct variant the following is sufficient.

* **Acquire** into a vacant slot with `defer slot.close()` already in place.
  Install the action immediately on success. An empty slot does nothing
  at exit.
* **Transfer** checks the source and destination before changing either.
  Empty the source and fill the destination with the same action, without
  calling user code between the writes. An occupied destination, including
  self-transfer, fails without changing either side.
* **Release** removes the action before calling it. Early release allows
  reuse. Final cleanup seals the slot first, even if empty. Repeated release
  returns false. Sealing prevents a disposer from refilling a position
  whose last cleanup is running.

The same `defer` which snapshots a local record would snapshot a plain
Boolean too. Capturing the cell lets cleanup see later transfers. Ordinary
Twinkle can do all this, including a caller-supplied destination for a
return. It cannot enforce registration, prevent copies of a slot, or
guarantee that an action was installed for every acquisition. Forgetting
the defer leaks. A copied cleanup closure installed twice can run twice.
Use trusted non-reentrant disposers, especially during early release.
Traps, failed tasks and process exit have no unwinding guarantee here.

[region.tw](../../experiments/resources/region.tw) privately wraps real
`Buffer` and `U8View` values. Each acquisition gets a fresh GC-managed
`Cell<Bool>`. Prefixes, windows and subslices share it. Transfer leaves it
alone. Release clears it before calling `free`. Reads return `None` and
writes return false on invalid access so tests can continue. Bulk copies
trap on invalid input and check once before a callback-free loop. The
wrapper checks bounds but does not track initialization. Only initialized
prefixes are copied in the encoder. The address comparison is a test probe.

Today `Buffer.frees` gates repeated frees but the raw accessors do not
check it. The standard typed windows retain an address, offset and count.
A production provider could try reusing the release state, including it
in all typed views, slices and iterator state. This trial uses a separate
cell and covers only the wrapped byte operations. Raw constructors,
address extraction and unreviewed calls bypass the guarantee.

## What ran and what it showed

The Wasm GC run and native clang builds with `-O0` and `-O2` passed.
Those flags control native C compilation. No unoptimized Wasm comparison
was made. In these runs the allocator reused the address in the alias
probe. The old slice refused a read and a stale write left the new byte
unchanged. Reuse is printed, never required of an allocator. A callback
closed the allocation between reads. In emitted WAT, `across_callback`
still calls `region::read` on each side and that function reads the
`Cell_i32` field before accessing the window. Hoisting across this callback
would be wrong. This says nothing about final machine code.

[compare.py](../../experiments/resources/compare.py) extracts the current
private production buffer functions into a temporary program, instruments
allocation and free, and exposes the miniature's private encoder in a
temporary copy. Both start at capacity 8 and emit the same 257 bytes
(`i % 256`). With the same CLI defaults the vectors and requested capacity
traces matched. The final free accounts for full capacity even through a
truncated result.

```text
+8 +16 -8 +32 -16 +64 -32 +128 -64 +256 -128 +512 -256 -512
peak=768 live=0
```

The peak in bytes is the old allocation overlapping the replacement.
It excludes allocator rounding, retained pages, GC objects and tracing
overhead. One sequential local Wasm build sample took 0.190 s for the
instrumented manual probe and 0.198 s for the slot probe. These are
different small programs, subject to cache and startup effects. No speed
ranking follows. This compares production byte primitives, not complete
module builds. A full parallel encoder comparison is outstanding.

[encoder.tw](../../experiments/resources/encoder.tw) checks this trace
under each representation, both with a fixed caller position and moving
out and back on every iteration. It checks saved record length, shared
writes before growth, stale access after growth, a deferred read during
return and vector contents after release. A simulated sink fails on the
second write. The trace ends `w0 w1 -512`, skipping the next write, as
required by the target loop in [build.tw](../../boot/commands/build.tw).
No filesystem failure was induced.

Reservation allocates into a temporary slot and copies before committing.
A failure injected after copy produces `+8 +64 -64` and leaves the old
byte readable. Retry appends `+64 -8 -64`. Actual allocation traps are
outside this test. Contrast [the consuming call](../../experiments/resources/scenarios.tw).
Failure evaluating a later argument gives `+4 caller -4`. Once the call
starts, even a failed result gives `+4 call -4 caller`. The move happens
on entry. Moving while evaluating the first argument would be premature.

## Comparison

All modes share the same slots, data semantics, LIFO exits, checked access
and explicit call sites. Flags and stamps are incremental alternatives
inside this harness. The separate `entries` probe retains old snapshots
across repeated forwarding and checks that neither release nor another
transfer succeeds through those snapshots. These are source-level costs
and predictions, not measured object sizes or throughput.

| Representation | What guards cleanup | Cost and compiler implications |
| --- | --- | --- |
| Direct slot | Only the occupied slot runs an action. A detached copy of the action itself has no protection. | A cell per position, closure per acquisition and slot state changes. No per-transfer guard required. Hidden locals and direct calls may suffice for nonescaping positions. |
| Armed entry | Clear the source flag and arm a fresh destination. Old snapshots see false. | In this implementation a new flag cell per handoff, plus reads and writes. A compiler can instead specialize exit edges or use a local flag for conditional paths. |
| Generation entry | An immutable stamp must match a shared counter. Advance on transfer, retire on release, refuse overflow. | A counter cell per acquisition, a stamp in each entry and shared reads and writes on transfer. Requires non-reuse and a failure policy. No additional protection for data or copied slots. |

All three involve ordinary GC values on both tested backends. An inactive
snapshot may still retain its closure and bookkeeping until unreachable.
Release timing is independent of GC. A stable slot avoids per-byte
transfers by construction. The extra cell checks, closures, wrappers and
diagnostic logging preclude a zero-cost claim. Compare generated code and
runtime with tracing removed before choosing a lowering.

Counting ordinary aliases would make release depend on persistent copies
and cycles. It solves a different problem. A generation might suit a
provider with independently expiring leases, but did not simplify this
handoff. A mandatory consuming call for every record update adds work
without changing the tested output. A general borrow checker, a public
`take()` and a new contract have no demonstrated necessity in this subset.

## Where the model breaks

Independent review prompted these executable counterexamples.

* **Wrong authority.** In `wrong_slot`, grow A using B's occupied slot.
  B becomes stale and A's old allocation stays live until its own cleanup.
  Every mode accepts this. In `hazards`, a copy of the slot closes a later
  replacement. A stamp protects an old entry snapshot, but a slot alias
  reads the *current* entry. Keep positions hidden and prove which
  acquisition is being replaced, or encapsulate replacement in a trusted
  provider. Never infer permission from matching record types.
* **Order.** In `ordering` the observed trace is
  `+1 -1 +2 +3 -3 marker -2 outer`. The deferred block acquires and
  releases its own scratch allocation. The marker runs before release of
  the replacement because the slot was registered before the marker.
  A fresh registration after the marker would reverse that pair.
  Reserve fixed positions for explicit replacement protocols. Ordinary
  rebinding must leave earlier entries alone. A deferred read of the old
  allocation cannot survive prompt replacement. Reject known conflicts.
* **Escaping or reentrant cleanup.** Without sealing, a captured destination
  could accept an action after its defer ran, including during final
  disposal. The closed-state test covers both. It cannot prevent capture
  before exit. An outward transfer in the harness becomes visible before
  remaining defers run. A deferred callback holding the destination could
  release it before return. Require an inaccessible destination until
  successful completion, or stage the handoff and publish after defers.

See the [catalogue](resource-scenarios.md#additional-cases-and-trial-classifications)
for selection, swaps, partial initialization, tuples and recursion.
For the earlier catalogue, the following boundaries apply equally to
each representation. Only the cases described as run above or exercised
in the fixtures have executable evidence.

| Cases | Disposition for the next trial |
| --- | --- |
| File copy, temporary hash input, sequential opens, directory and DB, iteration scratch, deferred reads, synchronous HTTP response | Automatic once registered at the acquisition site. Unnamed and discarded owned results also need entries. |
| Factories, branch results, independent accepted connection, returning a prefix, retryable growth or unconditional consumption | Explicit handoff with a known source, destination and failure policy. Borrowed prefixes alone carry no duty. |
| Escaping local views, deferred disposal of outgoing results, duplicate consumption, overlapping take and borrow, stored or generic results with unknown ownership, mixed fresh and borrowed returns | Rejected until a summary or wrapper accounts for each path. Current Twinkle does not enforce this. A checked stale read is a fallback, never recovery of a lost obligation. |
| Synchronous closure, view adapters, statement cache, expiring columns, transaction outcomes, pools, timeout and reply state, ownership of collections | Library-managed. Preserve dependencies through adapters, copy ephemeral data or issue a fresh lease. Reject escaping closures and adapters that lose the token in the checked subset. |
| Uncoordinated workers, retained native access, concurrent close, dependence on trap unwinding | Unsafe. Require a reviewed protocol or exclude from the trial. |

### Workers

[parts.runs](../../boot/compiler/parts.tw) captures each result in a finish
closure. `do_runs` stores that closure in the shared `done` cell.
`do_all` awaits the other tasks, then finish closures append results in
run order to another cell. Even a single task crosses closure and collection
boundaries. Both name-section pieces and `EncodedFuncs.bytes` follow this
path. The joiner copies the bytes, frees each piece and, for code, adjusts
debug offsets. The existing worker deliberately leaves returned backing
storage live. A normal local defer there would invalidate it too soon.

Keep that path manual. A possible library experiment would give a surviving
supervisor one destination per run. Publication must transfer responsibility
exactly once before worker cleanup, with no worker access thereafter.
Keep effects outside retryable cell updates. On failure, drain published
pieces after workers stop, including pieces whose finish closures never
ran. Account separately for a worker trapping before publication. The
current slots have neither synchronized publication nor recovery. A live
bit cannot cover the race between a check and a concurrent load or C call.

### Foreign and provider protocols

On the `c-libraries` branch, `docs/design/c-libraries.md` uses
`Returned<T>` and `RoundTrip<T>` for direction of data flow. Neither
establishes ownership. All candidates need the same reviewed facts about
adoption, disposer, borrowing, invalidation and failure. A round trip may
preserve the old handle, replace it or consume it even on error. Never
infer this from address equality. On unconditional transfer to C, disarm
Twinkle cleanup and invalidate Twinkle access before entry. The native
recipient must provide its own release. No C binding was changed or run.

[SQLite open](../../examples/sqlite/sqlite.tw) returns early on a null
connection. With a non-null error handle it obtains the diagnostic before
closing. A wrapper must adopt even that error handle. Likewise
[HTTP open_on](../../boot/stdlib/http/client.tw) shares a terminal result
between escaping closures and rechecks it after reading. That provider
decides when work ends. A lexical fallback alone cannot describe the
protocol. Keep commits, rollbacks, retained callbacks and failing disposers
explicit.

## Next experiment in the boot compiler

1. In an opt-in fixture harness identify acquisition, borrow, transfer and
   release sites by resolved function identity. Include two helpers with
   identical signatures and opposite ownership behavior. Keep provider
   summaries explicit and inspectable. No new surface syntax yet.
2. Preserve the lexical block before ANF flattening, including bare blocks
   that otherwise have no defer. Emit implicit entries in registration
   order with explicit defers. Use the existing
   [defer elimination](../../boot/compiler/opt/defer_elim.tw) for exit
   order. Start with cells for conditional paths so snapshotting cannot
   freeze the initial flag. Compare edge-specific omission later.
3. Track a source acquisition through direct aliases, a known field and
   truncation. Give a successful return an inaccessible destination.
   Reject the wrong-slot control, duplicate moves, escaping raw views,
   deferred invalidation and unknown calls. Require explicit trusted
   replacement for the encoder loop. Test the same operation on an
   unrelated wrapper. If provenance is ambiguous, retain the manual API.
4. Replay byte, error and ordering traces with optimization on and off.
   Compare uninstrumented check costs, GC retention and full sequential
   encoder output before widening the trial. Test supervisor publication
   separately before claiming parallel support. Consider inference only
   after the explicit baseline can diagnose the negative controls.
