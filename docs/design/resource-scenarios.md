# Stress tests for scoped resources

These are design questions for [scoped resources](resources.md). Some come
from Twinkle today. Others are small hypothetical variations meant to expose
a bad rule. The [WasmBuf implementation](resources.md#wasmbuf-as-the-design-stress-test)
remains the required end-to-end test. Use the smaller cases here to find
out why a candidate design succeeds or fails.

## Start with one cleanup obligation

Try to explain each case with the same rule. **An acquisition registers
one cleanup action. The responsibility for that action can change hands.**
An ordinary copy gives access to the same resource and leaves the action
where it was. A handoff disarms the source and makes the recipient
responsible. Release runs the action once and ends access. A checked
borrow can use the resource while it is live.

For example, compare two ways to return a prefix of a buffer.

| What the function receives | What it returns | Who releases the allocation? |
| --- | --- | --- |
| A buffer borrowed for inspection | A prefix that depends on the input | The original owner |
| Responsibility for a finished encoder buffer | The written prefix and responsibility for the allocation | The recipient |

Both can call `truncate`. The [miniature encoder](../../experiments/resources/encoder.tw)
returns the prefix while handing off the action for the full allocation.
The caller must have authority over that same allocation. The [boot trial](resource-experiment.md#boot-compiler-trial)
checks this association for a single local field. It trusts the provider
to preserve the original disposal handle. Worker publication remains a separate open problem.

## Everyday programs to support

Start with these before adding machinery for unusual APIs. Each row gives
a way to tell whether cleanup happened at the right time.

| Scenario | Expected outcome |
| --- | --- |
| [Copy a file](../../boot/lib/native/store.tw) with `try fs.read_buffer` | Failure to read creates no caller obligation. On successful read, release after the write on both success and failure. |
| Open an input, then fail to open the output | Close the input. Never try to close an uninitialized output. On success close output before input. |
| [Hash a file](../../boot/lib/native/build.tw) using an unnamed temporary | The buffer survives the entire hash call. Naming it or inlining it in the same block preserves its cleanup point. |
| Create a temporary directory, then open a database in it | Close the database before the deferred directory removal. If open fails, still remove the directory. |
| Reuse a name and defer a read of its previous value | The deferred read observes the original allocation before its release. The replacement has its own entry. |
| Process files in a loop with `continue`, `break` and failed `try` | Release each iteration's scratch buffer before leaving the iteration. Keep resources of the surrounding block until that block exits. |
| Choose between two factories in `if` or `case` | Only the selected factory runs. Its result survives the arm and has one cleanup in the receiving scope. |
| [Accept a connection](../../boot/stdlib/net.tw), then stop listening | The accepted connection remains usable. Acquiring a resource through another handle does not imply a lifetime dependency. |
| [Read an entire HTTP response](../../boot/stdlib/http/client.tw) in `send_on` | Close on completion, timeout, size limit and failed read. Returned bytes remain usable. |

## Small changes that expose a bad rule

Run both variants. Prefer a precise rejection when the implementation
cannot preserve the obligation or protect a later access.

| Change to the program | What to look for |
| --- | --- |
| Read a local view, then try returning it instead | Local reads work. Reject returning a view of a dying owner. Returning a view of a parameter can preserve that dependency. |
| Copy a buffer to an alias, then release through both names | A copy never creates disposal authority. Catch the second release. A stale slice cannot read a later allocation at the same address. |
| Return an owner after `defer inspect(b)`, then replace the read with a release | The read sees a live resource during handoff. Reject the deferred release that would invalidate the result. |
| Pass `b` to a consuming call whose later argument is `try prepare()` | If preparation fails, the caller still cleans up. If the call starts, the callee owns cleanup even when it returns an error under an unconditional transfer contract. |
| Pass the same allocation twice, through `b` and a truncated alias | Two synchronous reads are fine. Reject two takes or a take overlapping a borrow. |
| Replace `try read_buffer(...)` with a stored `Result` and match it twice | Inspecting a result must not duplicate ownership. Define how one successful extraction transfers it, or reject a second take. Also test dropping an unexamined success. |
| Pass the result through `map_err` or a generic identity function | Keep the original obligation on the success path. Inlining or specializing the helper must not change whether the program is accepted. |
| Return either a fresh allocation or a borrowed input | A flag can say who owes cleanup but cannot identify the source of a borrow. Try separate APIs before adding a new result convention. |
| Copy a record, edit an unrelated field, then grow its buffer | A persistent copy must neither duplicate cleanup nor silently follow the replacement. Test both growth and reuse in `reserve_wasm_buf`. |
| Replace an owned buffer with a fallible resize | On failure, test both possible API promises separately. One preserves the old allocation for retry. The other consumes it even on failure. Never infer which from the error code alone. |
| Use a view directly, then through a slice or iterator | Preserve the dependency through every layer, including hidden iterator state. Reject an adapter that loses it. |
| Call a closure immediately, then store it in a `Cell` for later | A synchronous reader such as [SQLite's `with_buffer`](../../examples/sqlite/sqlite.tw) only needs a borrow. An escaping callback needs a longer-lived owner or a diagnostic. |

## Where a library protocol may be enough

Keep these as tests of the boundary. A wrapper, a copy, a manual `defer`
or a diagnostic can be a good outcome. Record what the user has to write
and which safety claims still hold.

| Scenario | Smallest solution to try |
| --- | --- |
| [SQLite open](../../examples/sqlite/sqlite.tw) fails with a non-null connection | A binding copies the diagnostic and releases the handle before returning the error. Test a null result separately. |
| A prepared statement is cached or evicted | Let the database own its cache. Callers borrow statements. Finalize on eviction and before closing the database. A cache hit must never create another owner. |
| A column pointer expires on the next step while its statement stays alive | Copy the column before advancing. A live owner alone cannot establish pointer validity. |
| A transaction commits, rolls back, or fails during commit | Keep the decision and error reporting in the [transaction wrapper](../../examples/sqlite/sqlite.tw). Scope exit cannot infer success. Test its task failure path separately from ordinary `try`. |
| [An HTTP reply](../../boot/stdlib/http/client.tw) escapes through `open_on` | Try one owner for the reply with a shared terminal state for its closures. End of stream, read failure and explicit close must agree on whether the underlying answer has closed. |
| A write timeout already closed a [connection](../../boot/stdlib/net.tw) | Let the provider handle an already closed connection. A pending lexical cleanup is no proof that the peer or host still permits I/O. |
| A connection returns to a pool and another request checks it out | End the old lease even though the underlying connection stays live. Try a distinct token per lease before adding generations to every resource. |
| A native library retains a callback or a byte pointer | Require an explicit unregister or completion protocol. Keep the backing state alive until outstanding calls finish. A synchronous borrow is insufficient. |
| A worker returns an encoded piece through [`parts.runs`](../../boot/compiler/parts.tw) | Try one handoff to the joiner. Account for pieces already produced if another worker fails. Reject or isolate the path if the worker can still release a handed-off piece. |
| One task closes a handle while another is inside a native call | Require confinement or a provider that synchronizes the whole operation. Checking liveness immediately before entry leaves a race. |
| The last reference disappears in a persistent collection or a cycle | Try an explicit owner for the collection's resources. Do not promise deterministic release based on GC reachability. Require a concrete use case before adding general reference counting. |
| A trap interrupts work, or disposal itself traps | Preserve [`defer`'s exit guarantees](../spec.md#defer). If cleanup must survive a failed task, put responsibility in a surviving supervisor. Process exit remains outside the guarantee. |

## Additional cases and trial classifications

See the [experiment report](resource-experiment.md) for the guarantee under
test. **Automatic** below means ordinary value semantics or existing block
exit after explicit registration. These classifications describe the
library experiment and the intended policy. The isolated boot pass covers
a subset and rejects some safe programs, including swaps between slots.
Today's production checker has no such rule. **Unsafe**
marks an actual hole if trusted code violates the protocol.

| Scenario | Classification | What to observe |
| --- | --- | --- |
| Acquire both `x` and `y`, return either | Explicit handoff | Move the chosen entry into the caller's empty destination. Release the loser before the caller writes the winner. |
| Swap `x` and `y` through a temporary | Automatic | The first acquisition still closes through its original entry. After the swap that invalidates `y`. A later consuming operation needs the corresponding entry. |
| Prepare `Pair.left`, fail before `Pair.right` | Automatic | Register each successful field acquisition locally. On failure release only the left. Construct the immutable record after both succeed. |
| Return both fields as a tuple | Explicit handoff | Use distinct, empty caller destinations in a known order. A repeated destination would need rejection before either move. Sequential moves do not provide atomic rollback. |
| Invoke a closing callback between reads | Library-managed | Recheck a slice on resumption. The second read fails before loading. Holding a raw pointer across the callback is unsafe. |
| Forward an owned result through recursion | Explicit handoff | Each returning frame empties its local entry into its caller's. No frame closes the winner early. Pending defers can retain frames. |
| Rebind repeatedly in a long-lived scope | Explicit handoff | Ordinary rebinding leaves old entries pending. For prompt replacement, release the old value and transfer into its vacated position. Test a marker deferred between acquisitions. |
| Acquire while running a deferred block | Automatic | Give the acquisition a fresh nested registration. Its cleanup completes before older outer defers resume. |
| Copy a slot before refill, or supply another record's live slot | Unsafe | Even a generation guard permits closing the replacement or the wrong record. Hide authority and reject ambiguous associations. |

[scenarios.tw](../../experiments/resources/scenarios.tw) exercises the
scope and tuple cases. [main.tw](../../experiments/resources/main.tw)
checks callback invalidation. [encoder.tw](../../experiments/resources/encoder.tw)
tests repeated updates and the deliberately wrong slot.

## Cross-module controls

The [inference trial](resource-experiment.md#inference-across-modules)
compares the same callers with and without inferred helper summaries.

| Change | Expected result |
| --- | --- |
| Wrap a borrowed prefix in generic identity | Preserve the borrow. Reject disposal through the result. |
| Move reserve into a record method | Accept a returned update of the original field. Reject losing the replacement or switching slots. |
| Change an imported helper from prefix to growth without changing its signature | Reject an unconditional read of the old input. Allow probing it and using the returned backing. |
| Hide an acquisition in a helper that discards it | Reject the caller until the helper itself has a cleanup plan. |
| Return the current backing on both success and simulated failure | Keep one responsibility. Compare with the outcome-specific cases below. |

## Fallible replacement controls

The [boot experiment](resource-experiment.md#fallible-resize) checks
these cases with the same result type and error code.

| Scenario | Expected outcome |
| --- | --- |
| Switch an imported helper from preserving to consuming on failure | Invalidate any caller that uses the original unconditionally on error. Check ordering against an intervening defer. |
| Use `try` inside the encoder loop | Update the slot on success. On error settle the original obligation before leaving the loop and function. |
| Ignore success or match `.Ok(_)` | Keep the new allocation registered for cleanup, even without a payload name. |
| Rebind only on success, or return the original as fallback | Accept when failure preserves the same obligation. An older alias remains potentially stale. |
| Retry after an error | Permit retry only with the preserved input. Reject a helper whose identical error can mean either state. |
| Match a named result once immediately, then try matching twice | Accept the first program. Reject repeated extraction in the trial. |

## How to use the results

For each prototype, record the outcome as **automatic**, **explicit handoff**,
**library-managed**, **rejected**, or **unsafe**. Include the smallest
example, the observed order of cleanup, any retained memory, and what the
programmer had to know. An unchecked escape that the compiler silently
accepts as safe is a failure, even if a particular run succeeds.

Use the [explicit harness](resource-experiment.md#reproduce) as the baseline.
First compare its traces with compiler-generated cleanup and verify that
the compiler rejects the unsafe controls. Then consider inference. If a rule saves an annotation
but makes it unclear who closes a resource on failure, keep the explicit
form for that case. If several unrelated examples need the same missing
operation, try adding just that operation and rerun the earlier cases.
Leave library-specific policies in their wrappers. The goal is to find
the smallest rule that handles everyday code and the encoder well.
