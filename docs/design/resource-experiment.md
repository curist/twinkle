# Transferring cleanup without moving values

**Historical baseline.** This report records the ordinary
Twinkle experiments and the [boot compiler trial](#boot-compiler-trial).
The trial allows the compiler to infer that an ordinary helper consumes
or replaces a caller's resource. The [current design direction](resources.md)
asks what callers gain if ordinary arguments always borrow instead.
The examples and measurements below remain evidence for comparison.
The [follow-up](resource-comparison.md) tests restricted alternatives.
References to untested restrictions below describe the earlier phase.

**Starting hypothesis.** Give a confined acquisition one
lexically registered cleanup action. Let trusted code transfer that action
into an empty, active position. Keep the position private. Ordinary copies
carry access to the allocation and no means to select a cleanup action.
Use a separate shared validity check wherever access may outlive release.
Start with explicitly identified operations in fixtures. Leave the language
and the proposed `Resource` contract open.

The surprising result from [WasmBuf](../../src/compiler/codegen/wasm.tw)
is how often **nothing needs to move**. The caller can keep its cleanup
position for a whole loop. A helper that returns a new record with the
same backing allocation has changed no responsibility. Growth needs a
handoff only for the new allocation. This works if the helper has trusted
access to the right position. The experiment also shows exactly how that
assumption fails.

The encoder was a stress test for these experiments. Future proposals
can [rewrite the encoder](resources.md#wasmbuf-as-a-rewrite-exercise)
or leave it manual. Its present API imposes no language requirement.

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
required by the target loop in [build.tw](../../src/commands/build.tw).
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
The following classifications describe the permissive model across
the tested representations. Only the cases described as run above or exercised
in the fixtures have executable evidence.

| Cases | Disposition in the permissive model |
| --- | --- |
| File copy, temporary hash input, sequential opens, directory and DB, iteration scratch, deferred reads, synchronous HTTP response | Automatic once registered at the acquisition site. Unnamed and discarded owned results also need entries. |
| Factories, branch results, independent accepted connection, returning a prefix, retryable growth or unconditional consumption | Explicit handoff with a known source, destination and failure policy. Borrowed prefixes alone carry no duty. |
| Escaping local views, deferred disposal of outgoing results, duplicate consumption, overlapping take and borrow, stored or generic results with unknown ownership, mixed fresh and borrowed returns | Rejected until a summary or wrapper accounts for each path. Current Twinkle does not enforce this. A checked stale read is a fallback, never recovery of a lost obligation. |
| Synchronous closure, view adapters, statement cache, expiring columns, transaction outcomes, pools, timeout and reply state, ownership of collections | Library-managed. Preserve dependencies through adapters, copy ephemeral data or issue a fresh lease. Reject escaping closures and adapters that lose the token in the checked subset. |
| Uncoordinated workers, retained native access, concurrent close, dependence on trap unwinding | Unsafe. Require a reviewed protocol or exclude from the trial. |

### Workers

[parts.runs](../../src/compiler/parts.tw) captures each result in a finish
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
[HTTP open_on](../../src/stdlib/http/client.tw) shares a terminal result
between escaping closures and rechecks it after reading. That provider
decides when work ends. A lexical fallback alone cannot describe the
protocol. Keep commits, rollbacks, retained callbacks and failing disposers
explicit.

## Boot compiler trial

Run the [driver](../../experiments/resources/compiler/main.tw) from the
repository root.

```sh
python3 experiments/resources/compiler/run.py main
```

The [fixture](../../experiments/resources/boot/fixture.tw) is input to
the driver. Running it directly bypasses the transformation. The driver
uses the existing parser, compiler, optimizer and Wasm backend. No
production compiler path enables these rules. The same command runs the
[cross-module comparison](#inference-across-modules) and
[fallible resize trial](#fallible-resize) below.

### What changed between the experiments

The first experiment explicitly passed a slot and a region to a helper.
The boot pass derives a private slot from the acquisition site. In the
fixture the caller writes ordinary field rebinding.

```tw
w := WasmBuf.{ buf: acquire(8), len: 0 }
for w.len < 257 {
  w.buf = .reserve(w.len + 1)
  w.buf.put(w.len)
  w.len = .inc()
}
defer w.buf.inspect()
w.buf.prefix(w.len)
```

The [pass](../../experiments/resources/compiler/trial.tw) works on unoptimized
ANF from the boot compiler. It resolves an explicit table of fixture
functions to function IDs and checks selected client bodies. Provider
bodies, signatures, summaries and the fixture's top-level assertions are
trusted. The pass does not recognize record names. The registry distinguishes
`prefix` from `reserve` even though both have type `fn(Region, Int) Region`.

* Acquisition inserts a hidden `Cell<Region?>` and an `ADefer` calling
  `close` on that cell. Existing defer elimination handles snapshotting
  and exit order. A simple acquired result still pays for a cell.
* Copying a local, constructing a record with one tracked field, projecting
  the field or editing other fields propagates its origin. A replacement
  refreshes the same cell and marks previous aliases as possibly stale.
  The trusted provider releases old storage on growth. This implementation
  writes the cell even on reuse. It assumes non-reentrant replacement
  with no recoverable failure inside the commit.
* A consuming call detaches immediately before the call, after ANF has
  evaluated its arguments. An approved return detaches on the selected
  exit. Remaining defers can read the resource. A fresh caller registration
  uses the returned handle. No callback can reach the generated local.
  This works for a fixed disposer and an original handle recoverable from
  the result. It does not transport an arbitrary cleanup closure.
* The analysis requires stable slot and field identities on assignment.
  Branches merge possible invalidations conservatively. Loops repeat the
  analysis until the back edge adds none. A deferred capture prevents
  consumption or replacement while the deferred read is pending.

There is one pre-ANF step. The frontend normally flattens bare blocks
without defers. [scopes.tw](../../experiments/resources/compiler/scopes.tw)
finds block expressions with the parser and inserts an empty defer in
the in-memory source before compiling. That invokes existing block
preservation. This shifts source offsets. A production experiment should
preserve the block in lowering and keep the original spans.

### Observed results

The driver checks the same transformed program with defer elimination
alone and with the normal ANF optimizer including record passes. Both
variants run through the Wasm backend. Both passed the byte and order
assertions. This comparison does not disable backend transformations or
the host engine's own optimization. Native runs earlier in this report
cover the ordinary Twinkle prototype only.

| Fixture | Observed behavior |
| --- | --- |
| `encode` and `exercise` | The written bytes survived cleanup. The trace ended `+512 -256 read -512`. The deferred inspection saw live data before the caller copied and released it. |
| `packet` | The resource occupies a different field position. The trace was `+1 live +2 -1 expired live read -2`. The old alias remained readable without growth. After growth only the new handle permitted the checked read. |
| `selected` and `selection` | An early return and an implicit tail transferred different acquisitions. The loser closed before the caller's read. A deferred acquisition whose result was discarded closed in its own block. |
| `exits` | Bare-block cleanup preceded the following marker. Failed `try`, loop exits and nested deferred acquisition preserved the expected interleaving. |
| `later` | A failed later argument gave `+9 caller -9`. A callee that consumed and returned failure gave `+9 call -9 caller`. |

The first prefix implementation reported `-257` for a backing of capacity
512. The underlying free still used the right address, but reconstructing
the cleanup from a truncated buffer had lost the full disposal value.
The provider now keeps the full handle and a visible extent, truncating
only when it copies bytes. An owned prefix carries a release duty and
cannot be resized. A borrowed prefix cannot consume.

### Rejections and limitations

The driver requires each negative fixture to fail for the expected
reason before emitting the positive program. The closest equivalent to
passing the wrong slot is assigning the result of reserving B to A's
tracked field. That and branch-dependent reassignment are rejected.
Other controls cover duplicate release, captured resources, unapproved
returns, deferred invalidation, stale records and attempted consumption
after a checked read. Diagnostics here are internal reasons without
source locations.

Independent review found an indirect call to an allocator could bypass
registration. The driver now rejects indirect and unregistered calls,
including a factory taking no tracked arguments. Review also exposed the
lost prefix restriction across a factory return and the discarded result
of a deferred acquisition. Both cases have regression fixtures.

The analysis rejects some safe programs. In `loop_alias`, capacity is
sufficient on every iteration. The ordinary inspector is rejected on the
back edge because the pass cannot prove reuse. The reviewed `probe`
operation accepts a possibly stale handle and checks the token before a
load. It returns no authority. That distinction lets aliases remain useful
without making every call safe by default.

## Inference across modules

**More safe programs passed without marking the helpers.** The driver
first checks each new client with the original explicit summaries. It
requires an unknown-call rejection. It then infers summaries from the
same unoptimized, specialized ANF and rechecks the same clients. Both
the original and edited import graphs run through both Wasm paths.

The [provider](../../experiments/resources/boot/provider.tw) owns the
opaque region and its primitive operations. Their summaries are still
trusted. The [helpers](../../experiments/resources/boot/helpers.tw)
are ordinary Twinkle. The [analysis](../../experiments/resources/compiler/summaries.tw)
selects that module for inference and revisits unresolved functions
until it learns no new effects. It does not register individual helper
names. The tests separately assert the effects of the functions edited
in memory.

| Previously unknown call | What the body establishes | Observed result |
| --- | --- | --- |
| `make`, `identity<T>`, `read`, `copy` | Specializing identity for a region preserves its origin. The factory returns a fresh region. Reading and copying leave cleanup with the caller. | A copied vector retained its bytes after growth and final release. Forwarding another acquisition into the first slot was rejected. |
| `shorter` and `small` | A prefix of the input borrows. A prefix of a new local allocation carries cleanup for its original backing. | Borrowed disposal and owned-prefix resize were rejected. The owned prefix released its full backing. |
| `retry` | One tail branch forwards the input and the other may replace it. On both exits the returned region is current. | The simulated failure left the original readable and the next attempt grew it. This uses a normal return on both edges. No error payload carries the ownership decision. |
| `finish` | The callee consumes even when returning `None`. | The trace was `+3 call -3 caller`. Reading the old alias afterwards was rejected. |
| `Writer.grow` | Read a region field, call a known replacement, put the result back into that same field and return the updated record. | The whole-record loop matched the local encoder's bytes. Discarding the replacement or assigning another writer's result was rejected. |

### Whole-record replacement

The inferred field summary records the nominal type and field identities.
The caller verifies the tracked field, projects the returned backing and
refreshes its existing slot. No slot crosses the helper boundary. The
helper relies on a trusted non-reentrant provider for the actual growth.

```tw
pub fn grow(w: Writer, needed: Int) Writer {
  w.buf = resized(w.buf, needed)
  w
}
```

The loop calls `w = .grow(w.len + 1)`. It retains a saved alias across
growth, checks that it expired and verifies the current backing is live.
The pass requires the updated record on return. Returning the old record
would leave the slot targeting released storage.

### A signature-preserving edit

The driver reuses the compiler query store and edits only the in-memory
body of `helpers.policy`, from `shorter(r, n)` to `resized(r, 3)`.
Both branches of the experiment start with an initialized allocation of
capacity 2. The inferred effect changes from borrow to replacement in
both `policy` and its caller `forward_policy`.

* The compile-only client `borrowed` reads the original unconditionally.
  It passes before the edit and fails with a stale-alias diagnostic after it.
* The unchanged client `use_result` inspects the result and probes the
  original through the token. Before the edit its trace is
  `+2 read live -2`. Afterwards it is `+2 +4 -2 read expired -4`.
  The driver supplies the expected variant to the guest assertions.

This exercises real imports and rebuilding with a warm compiler cache.
Summaries are recomputed over linked bodies each time. There is no
serialized summary, separate binary interface or proof that the same
analysis works without the imported bodies.

### Where inference stops

The analysis follows one origin from the first parameter or a new
allocation. It handles direct calls, local aliases, a single projected
field and compatible tail branches. It assumes accepted helpers need
no local cleanup insertion. A lost acquisition, return after release,
incompatible fresh and input branches, indirect call or unresolved cycle
gets no usable summary. The driver rejects clients that need one.

Review identified a hole where a global could appear independent merely
because it had no tracked local. Global values now fail inference. A
harmless global cell exercises this control. Region results also require
a recognized origin. These restrictions reject some valid programs.
The helper module is a selected test boundary. Unselected functions,
module initialization and trusted provider implementations have no
general checking guarantee.

## Fallible resize

**Finding.** A single unconditional transfer rule loses information here.
For the tested resize family, success always supplies the current backing,
so one static choice for failure suffices. No extra runtime ownership
field or general description of effects was needed.

The [imported helpers](../../experiments/resources/boot/helpers.tw)
`preserving` and `consuming` both return `Result<Region, Int>`. Both
call the same replacement operation on success. Both report `.Err(7)`
on injected failure. Only `consuming` disposes the original before returning
the error. The failure is a branch before reserve. This exercise does
not recover from an allocator trap or simulate a partially completed
native operation.

### Inferring and applying the distinction

The [analysis](../../experiments/resources/compiler/summaries.tw) recognizes
the resolved builtin `Result` variants in tail branches. It accepts an
`Ok` carrying the replacement and an `Err` with either the original
obligation intact or the input already consumed. A direct forwarding
helper inherits the summary. A helper that sometimes consumes and
sometimes preserves on the same error gets no summary. The test
requires its caller to be rejected.

The [driver](../../experiments/resources/compiler/main.tw) rebuilds from
the original compiler query store with independent edits. The growth
edit above stays separate. The failure edit changes only the function
called by `resize_policy`, from `preserving` to `consuming`. It leaves the
signature, error code and all clients unchanged. The driver checks the
inferred policies and requires the client that reads the original on
error to change from accepted to rejected.

The [pass](../../experiments/resources/compiler/trial.tw) inserts the slot
update directly into the existing ANF match. Success refreshes the slot
before the arm, even if the pattern is `.Ok(_)`. The consuming error arm
detaches before user code or the early return generated by `try`. A
preserving error arm needs no update. The provider must not reenter
caller cleanup between release and the match. Ignoring the result
generates a match with the same actions and no exposed payload.

### What ran

The [fixtures](../../experiments/resources/boot/fixture.tw) assert exact
event order on the original and edited programs with defer elimination
alone and with normal ANF optimization. In these traces `+1` acquires a
byte, `-1` releases it, `exit` is an explicit defer registered after the
acquisition and `done` runs immediately after discarding the result.

| Injected failure | Preserving | Consuming |
| --- | --- | --- |
| Propagate with `try` | `+1 exit -1` | `+1 -1 exit` |
| Probe the original inside `.Err` | `+1 live exit -1` | `+1 -1 expired exit` |
| Discard the result | `+1 done exit -1` | `+1 -1 done exit` |
| Fail after earlier encoder growth | `+1 +2 -1 exit -2` | `+1 +2 -1 -2 exit` |

On success the discarded result gave `+1 +2 -1 done exit -2`. The new
backing remained registered at the original position. A nested retry
after a preserving error read the old allocation before growing it.
The encoder's `w.buf = try helpers.resize_policy(...)` exercised reuse
and growth, verified the written bytes after cleanup, and propagated
the injected error before field assignment on failure.

### Joining the paths

Independent review identified a false rejection. After a preserving
resize, assigning `r = next` in the success arm and doing nothing on error
leaves `r` current either way. The original analysis invalidated `r`
before combining the arms. It also treated the incoming state as an
extra path through a nested bare block. The pass now combines the actual
arm exits for those blocks and tracks which binding was restored. A
previous alias still needs a checked read. The fixtures distinguish
successful reuse, successful growth and failure.

The equivalent expression returning `next` or the original is accepted
when both denote the same live slot. The error fallback is rejected for
a consumed input or an unrelated acquisition. A stale read following
`try`, a read after discard and repeated matching of a stored result are
also rejection controls.

### Limit of this result

This is a restricted transformation for `Result<Region, Int>` and one
input. It handles direct matches, one immediately matched binding and
unused bindings. It does not infer a general effect for arbitrary sums,
payloads carrying additional resources, or helpers that return different
obligations for the same tag. A delayed match after another operation has
changed the slot remains untested. Whether to support that case depends
on the proposed transfer boundaries.

## What the experiments leave open

The signature-preserving edits make the design tradeoff concrete. The
permissive compiler detects a newly unsafe caller by analyzing a changed
helper. A borrowing rule could instead reject the change inside the
helper, preserving the guarantee for every ordinary caller. Compare
where each design reports the problem and what a programmer has to
rewrite. The [scenario catalogue](resource-scenarios.md#what-should-a-caller-be-able-to-assume)
starts that comparison. No restricted compiler has been tested here.
