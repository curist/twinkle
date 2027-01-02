# Stress tests for scoped resources

Use these cases to compare the [restricted proposal](resources.md) with
the [permissive experiments](resource-experiment.md). Start with everyday
programs. A useful restriction lets a reader rule out a surprising behavior
without inspecting another module. Record what the restriction costs as
well as what it buys.

The [WasmBuf rewrite exercise](resources.md#wasmbuf-as-a-rewrite-exercise)
is optional. Adapt the encoder to the candidate rules, change its API
or keep low-level management manual. Use the result to assess clarity
and practicality. Preserving the existing growth idiom is not a goal.

## Scope options to test

Compare [the candidates](resources.md#where-the-investigation-stands)
with the same file copy and SQLite query. The library observations are
[recorded here](resource-destinations.md#measured-ordering). The lexical
column describes proposed behavior for `scope.current()`.

| Scenario | Library group | Lexical capability target |
| --- | --- | --- |
| Open A, defer inspection of A, open B | Callback inspects A before B closes. Use `s.on_exit` for group order. | Automatic reverse order in the same block, close B, inspect A, close A. |
| Call a factory through a function value | Library-managed, pass the group explicitly. | Pass the caller's block capability. A helper's own defer still runs on return. |
| Validate after opening for a caller, then fail | Registration survives in the caller. Use a child attempt to roll back. | Same outcome if the caller handles the error and continues. |
| Open in a loop and skip an item | One group per callback execution. Signal loop decisions back to the caller. | Automatic drain on continue and break. Passing an outer scope deliberately retains items. |
| Retain the scope in a callback | Can register while open. Reject during drain and after exit. | Require the same checks, including reuse of a previous iteration's scope. |
| Register a statement outside its database lifetime | Reject different destinations or use a private query callback. | Same provider responsibility. Lexical ordering within one block cannot order unrelated scopes. |

Compare source ceremony and retained backing storage for the loop.
Inspect emitted cleanup calls and measure repeated registration costs.
Keep the method contract separate as a negative control. Try extracting
`plan.acquire` and passing it through a generic identity function. The
proposed direct-call rule should reject extraction at the reference.
Ordinary factories taking a scope should survive the same transformation.

## Managed binding follow-up

The [request experiments](resource-requests.md) move the trigger for
opening from a call to a binding. Read the older matrices below with
their original rules. These outcomes apply to the new candidate.
The [frontend trial](resource-frontend.md) checks the binding against
the actual embedded declaration.

| Scenario | Classification | Result |
| --- | --- | --- |
| Import the standard type under an alias or use a type alias | Automatic | The checker follows the declaration through aliases. |
| Supply a local opaque lookalike with public start | Deliberately rejected | Matching names grant no access to the hook. |
| Save the private start method for a callback | Deliberately rejected | Clients cannot separate opening from registration. |
| Propagate None from a binding | Automatic | Register before propagation, even when the output never reaches a name. |
| Pass a factory as a value and select a request in a branch | Automatic | The surrounding binding starts it. No caller duty at construction. |
| Discard a plan versus bind to `_` | Automatic | Only the latter runs the request. A discarded plan may merit a warning. |
| Execute a request twice versus inspect its Result twice | Automatic | Separate starts require separate lifetimes. Repeated extraction leaves one registration. |
| Bind an access handle or prefix as a request | Deliberately rejected | A borrowed value cannot authorize cleanup. |
| Acquire inside an unnamed argument | Deliberately rejected for simplicity | Bind locally before the call. The old direct-opener trial permits it. |
| Compose independent fallible requests | Library-managed | The shared type's `both` cleans a partial pair before returning failure. |
| Return a request capturing a local database | Library-managed | Check liveness when starting. Native preparation was skipped after expiry. |
| Provider returns cached live storage on each start | Unsafe provider | The inner exit invalidated the outer handle. Type shape and opacity were insufficient. |
| Transfer an already live statement into a longer scope | Deliberately rejected | Keep dependent disposal nested, or give it to a reviewed provider. |

## Explicit destination follow-up

These [measured outcomes](resource-destinations.md) refine the earlier
provider column. The library used today's Twinkle and private provider
cleanup. No new automatic language rule was tested here.

| Scenario | Classification | What changed |
| --- | --- | --- |
| Factory as an ordinary function, return a pair | Library-managed | Add directly to a supplied scope. The pair carries no action. |
| Retry while keeping only the successful batch | Explicit handoff inside the library | Attach sealed child actions together on success. Failed attempts drain before retry. |
| Defer between additions | Library-managed | A hook interleaves with releases. A source defer runs before the callback returns. |
| Register in parent while building child | Library-managed | Parent actions survive child failure. A successful batch occupies the position of commit. |
| Add to a draining or expired scope | Deliberately rejected for safety | Registration fails even while some earlier handles are still live. |
| Prepare a statement in a different scope | Deliberately rejected, sometimes inconvenient | Identity also rejects safe younger scopes. The private query callback works after a successful batch transfer. |
| Copy or retain SQLite bind input | Library-managed over manual C | A copied input can be freed before step. A retained one must survive finalization in this binding. |
| Close a busy connection, or finalize after step error | Explicitly manual control | Busy leaves the database open. A failing finalize still destroys the statement. |

## Decisions after the restricted trials

Read the [recommendation](resources.md) and the [evidence and counterexamples](resource-comparison.md)
alongside this matrix. These are design classifications, **not** claims
that the drivers compile every example. The columns compare the proposed
lexical model, the permissive design including its earlier slot library,
and a provider-only design using ordinary callbacks and groups.

* **A** automatic within the model. In the provider column this includes
  normal value operations inside a callback.
* **H** explicit handoff at a recognized boundary. In the permissive
  column this can be an internal handoff selected by inference, invisible
  in source.
* **L** library-managed, including an API rewrite.
* **M** explicitly manual. The binding, encoder or supervisor must own
  the action and settle all outcomes as described [here](resource-providers.md#protocols-belong-with-the-provider).
* **U** unsafe if attempted as stated. A safe interface must exclude it.
* **R** deliberately rejected. **R+** buys a guarantee, **R~** costs
  convenience, **R!** is a serious limitation, **R?** identifies a
  possible missing primitive. For provider APIs rejection means the
  interface withholds the operation. Ordinary Twinkle itself can still
  express unsafe implementations.

| Program | Lexical | Permissive | Provider | Decisive constraint or rewrite |
| --- | --- | --- | --- | --- |
| Scratch, file copy, partial opens, hash unnamed input, independent bytes | A | A | L | Nested callbacks cost indentation and change the target of `try`. |
| Defer directory removal, then open database | A | A | L | Close before removal, including ordinary failure. |
| Loop iteration, early return, failed `try`, break, continue, bare block | A | A | L | Use a callback per iteration in a library. Return a decision to the outer loop. |
| Discard, acquire inside defer | A | A | L | Preserve ordinary discard errors and inner cleanup. |
| Conditional work confined to one arm | A | A | L | Only the taken arm opens. |
| Use a fresh arm result after exit | R~ | H | L | Choose arguments before opening, or add into a group. |
| Prefix, slice, iterator, generic identity, record edit, selection, swap | A | A | A | Preserve dependency and registrations. Boot baseline rejects some swaps. |
| Repeated elements in vectors or dictionaries, closure, cell, cycles | A | R~ | A | Checked aliases may escape. The permissive pass lacks general storage summaries. |
| Rebind to another acquisition | A | A | L | Both retained until exit. Baseline compiler restricts slot switching. |
| Match stored fresh result repeatedly or map its error | A | R~ | A | A provider may return a group member. Baseline boot pass restricts stored effects. |
| Fresh delivery by registered opener including Result or Option | H | H | L | Only the provider owes partial failure cleanup. |
| Ordinary return of borrowed argument or prefix | A | A | A | No lifetime extension or general live-result guarantee. |
| Return a known dying view for later live use | R+ | R+ | L | Copy data. Library permits escape but subsequent checked access fails. |
| Return a selected local, an owned prefix or forward recursively | R! | H | L | Acquire in a designated group or use the winner inside a callback. |
| Return several fresh duties in a tuple | R~ | H | L | Open separately or issue one group. Distinct destinations needed for slot moves. |
| Fresh or borrowed under one ordinary live-result API | R+ | R+ | L | Split APIs. A group can support the fresh case if both lifetimes are explicit. |
| Select a validated winner and promptly release all losers | R? | H | L | Test a reviewed opener before adding general selection. Full negotiation unimplemented in the baseline. |
| Close early by handle or consume through a helper | R+ | H | R+ | Permissive handoff requires exclusive authority, no conflicting deferred use. |
| Deferred release invalidating delivery | R+ | R+ | R+ | No delivery of a known invalid winner. |
| Resize with preserving or consuming failure, retry or fallback | R+ | H | L | Ordinary APIs must preserve inputs. Hide growth inside a stable writer. |
| Callback closes caller's acquisition between reads | R+ | U | R+ | The earlier library demonstrated expiry. The boot baseline rejects indirect calls. |
| Save a checked reader and call it after exit | A | R~ | A | Report expiry before load. Check retention separately from validity. |
| Freely copy disposal authority, double take or alias a refilled slot | U | U | U | No model should expose this as safe. |
| SQLite partial open, statement cache, column lifetime, fallible commit | L | L | L | Copy diagnostics and columns, pin cache users and report protocol errors. |
| Accepted independent socket | H | H | L | Independence includes disposal. |
| HTTP body, streaming completion, timeout, checkout and pool reuse | L | L | L | Keep terminal state and seal each lease before recycling. |
| Dynamic collection genuinely owning members | L | L | L | Group creates fresh members. Collection aliases never own. |
| C adoption, retained pointer or callback, worker publication | M | M | M | Review recipient, unregister, join, and drain on failure. |
| Racing close, raw stale load, relying on cleanup after trap | U | U | U | Require synchronization or supervision outside this guarantee. |

For the [API evolution matrix](resource-permissive.md#change-only-the-imported-module),
compare definition diagnostics with the caller rejections and checked
escapes [actually tested](resource-strict.md#definition-side-experiment).

## Earlier prompts and controls

The material below preserves questions and expectations from the first
trials. The decision table above supersedes them where they differ,
especially for conditional arm results, escaping checked readers and
general handoffs.

## What should a caller be able to assume?

These are proposed tests for the next comparison. The experimental
compiler currently permits some operations the restricted model would
refuse.

| Program change | Local guarantee to test | Cost or counterexample to investigate |
| --- | --- | --- |
| Replace a reader's body with a call that disposes its input | Reject the implementation at the borrowing boundary. Existing callers still know they can use the input. | How would an API deliberately end a lease? |
| Pass the same handle through a generic helper, callback or captured alias | No ordinary call gains authority to release the caller's acquisition. | Can an indirect call invalidate the handle through a different path? |
| Put handles in a record, vector or cell, then copy it | Cleanup stays in the acquiring scope. Copies never prolong lifetime. | Compare checked access after escape with rejecting the escape. |
| Call a factory, store its result and inspect it twice | Register any fresh obligation on delivery. Reading the same payload twice adds no cleanup. | How does the caller recognize a factory? Can a delayed read observe released storage? |
| Swap handles from different acquisitions | The values change places. Cleanup order stays put. | Can a subsequent explicit early release identify the right acquisition? |
| Prepare a replacement and fail before committing | The caller still has the original. The preparation scope cleans up any abandoned candidate. | Compare a visible commit with keeping replacement inside a provider. |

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
| A buffer borrowed for inspection | A prefix that depends on the input | The acquiring scope |
| A requested length, with storage acquired inside a factory | A prefix of that fresh allocation through a recognized factory result | The receiving scope |

Both can call `truncate`. Only the factory has a local acquisition to
hand off. The [boot trial](resource-experiment.md#boot-compiler-trial)
kept the original disposal handle separate from the visible length.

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

Run both variants. For cases involving consumption, first ask whether
the operation should be available at all. Test the handoff details only
at a recognized boundary or in the permissive baseline.

| Change to the program | What to look for |
| --- | --- |
| Read a local view, then try returning it instead | Local reads work. Reject returning a view of a dying owner. Returning a view of a parameter can preserve that dependency. |
| Copy a buffer to an alias, then release through both names | A copy never creates disposal authority. Catch the second release. A stale slice cannot read a later allocation at the same address. |
| Return an owner after `defer inspect(b)`, then replace the read with a release | The read sees a live resource during handoff. Reject the deferred release that would invalidate the result. |
| Pass `b` to a consuming call whose later argument is `try prepare()` | If preparation fails, the caller still cleans up. An ordinary borrow cannot consume. At an explicit unconditional handoff the callee owes cleanup once the call starts, even on error. |
| Pass the same allocation twice, through `b` and a truncated alias | Two synchronous reads are fine. Reject two takes or a take overlapping a borrow. |
| Replace `try read_buffer(...)` with a stored `Result` and match it twice | Try settling cleanup when the result arrives. Repeated inspection must never register another action. Also test dropping an unexamined success. |
| Pass the result through `map_err` or a generic identity function | Keep the original obligation on the success path. Inlining or specializing the helper must not change whether the program is accepted. |
| Return either a fresh allocation or a borrowed input | A flag can say who owes cleanup but cannot identify the source of a borrow. Try separate APIs before adding a new result convention. |
| Copy a record, edit an unrelated field, then grow its buffer | Check that the copy retains its original handle. If a rewrite uses a shared writer instead, make the changed alias behavior clear. |
| Replace an owned buffer with a fallible resize | An ordinary preparation helper must preserve the input. Compare with a visible provider operation that consumes on failure. The error code alone cannot convey that promise. |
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

These classifications describe the [earlier library experiment](resource-experiment.md).
**Automatic** here means ordinary value semantics or block exit after
explicit registration. **Unsafe** marks a hole if trusted code violates
the protocol. An explicit handoff in this table does not mean the language
needs to support that handoff. The isolated boot pass covers a subset
and rejects some safe programs, including swaps between slots.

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
The table records the permissive baseline. Under ordinary borrowing,
changing a helper to release caller storage should fail in the helper
unless the API visibly changes.

| Change | Expected result |
| --- | --- |
| Wrap a borrowed prefix in generic identity | Preserve the borrow. Reject disposal through the result. |
| Move reserve into a record method | Accept a returned update of the original field. Reject losing the replacement or switching slots. |
| Change an imported helper from prefix to growth without changing its signature | Reject an unconditional read of the old input. Allow probing it and using the returned backing. |
| Hide an acquisition in a helper that discards it | Reject the caller until the helper itself has a cleanup plan. |
| Return the current backing on both success and simulated failure | Keep one responsibility. Compare with the outcome-specific cases below. |

## Fallible replacement controls

The [boot experiment](resource-experiment.md#fallible-resize) checks
these cases with the same result type and error code. Keep these as
controls for the permissive baseline and any explicit provider protocol.
They do not give an ordinary helper permission to consume.

| Scenario | Expected outcome |
| --- | --- |
| Switch an imported helper from preserving to consuming on failure | Invalidate any caller that uses the original unconditionally on error. Check ordering against an intervening defer. |
| Use `try` inside the encoder loop | Update the slot on success. On error settle the original obligation before leaving the loop and function. |
| Ignore success or match `.Ok(_)` | Keep the new allocation registered for cleanup, even without a payload name. |
| Rebind only on success, or return the original as fallback | Accept when failure preserves the same obligation. An older alias remains potentially stale. |
| Retry after an error | Permit retry only with the preserved input. Reject a helper whose identical error can mean either state. |
| Match a named result once immediately, then try matching twice | Accept the first program. Reject repeated extraction in the trial. |

## How to use the results

For each candidate, classify the outcome as **automatic**, **explicit
handoff**, **library-managed**, **deliberately rejected**, **explicitly
manual** or **unsafe**. Manual code has a known responsibility outside
the managed guarantee. An unchecked escape silently accepted as safe
is a failure, even when the example happens to run successfully.

Show the smallest example, what a reader needs to know at the call site,
the cleanup order and any retained storage. For a rejection, try a rewrite.
Explain whether the restriction buys a useful guarantee, causes an
acceptable inconvenience, rules out an important program or exposes a
missing primitive. Compare with the [existing harness](resource-experiment.md#reproduce)
under the same conditions. Distinguish an expected outcome from one
actually observed.
