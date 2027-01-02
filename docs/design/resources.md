# Scoped resources

**Scopes own resources. Values provide access.**
Today [Buffer](buffer.md) remains manual. Only [defer](../spec.md#defer)
and the ordinary Twinkle examples linked below work without an experiment.
This branch leaves production behavior unchanged.

## For a Twinkle programmer

**A request describes what to open. The block that runs it owns cleanup.**
A factory can return a request like any other value. Run it with a
managed binding. Each execution acquires separately, even when you use
the same request twice. Copying a handle gives another way to use the
same resource. It never moves cleanup.

```tw
fn config(path: String) Acquisition<File!IoError> {
  files.open(path)
}

fn copy(src: String, dst: String) Void!IoError {
  plan := config(src)
  with opened := plan
  input := try opened
  defer report(input)
  with output := try files.create(dst)
  try pump(input, output)
  .Ok
}
```

These are illustrative managed APIs. The proposed `with` and its
`try` shorthand work in an [isolated compiler trial](resource-frontend.md).
If output creation fails, report on the input then close it. If both
open, close the output first, even if pumping fails. Use a smaller block
for earlier release. Keep explicit operations for a fallible finish.

An ordinary call cannot close your live handle. It can retain a copy,
change shared bytes or advance a cursor. After the block exits, access
through any surviving copy fails. Return independent data or a request
for later use. A request depending on a handle can itself go stale.

## Where the investigation stands

**Prefer one opaque `Acquisition<R>` and a lexical binding.**
The [compiler trial](resource-frontend.md) checks the standard type,
rejects lookalikes and keeps the start operation private.
The [binding experiment](resource-requests.md) also tested a nominal
description with private `acquire` and `release` methods. Both gave
the intended cleanup order. The shared type supports different providers
in one module and composition without exposing cleanup. Neither proves
that a provider respects existing handles. The distinction matters for
both the access promise and native calls.

## Why limit ordinary calls?

```tw
inspect(b)
write_output(b)
```

Fix the identity of the **value** passed on the first line. On normal
return, if it was live it remains live, including its existing managed
windows. This applies even to aliases the callee found elsewhere. It
says nothing about a second evaluation of `cell.get()`, successful I/O,
unchanged contents or the lifetime of an arbitrary result of `inspect`.

This is a stronger rule than leaving the caller's cleanup entry alone.
A provider that frees storage and leaves a pending no-op destructor, or
invalidates old windows on growth, violates it. Detecting that failure
with a token would still break the promise. It is weaker than prohibiting
retention. The callee can save a reader in a cell. Users who require
confidentiality or no retention need another API.

The [permissive trial](resource-experiment.md#a-signature-preserving-edit)
accepts an implementation edit that changes a borrow to replacement, then
rejects a caller. The [additional edits](resource-permissive.md) show
that even disposal passes when the caller stops using the input. That
makes the meaning of a call depend on the implementation and sometimes
on its continuation. We prefer to lose that implementation freedom.
Reject the disposal **inside the helper**, including when nobody currently
uses the argument again.

### What makes this enforceable?

Start with a whole managed program on one task. Only reviewed providers
can manufacture handles, perform raw operations or run finalizers.
A managed module may import other checked modules and the managed faces
of reviewed providers. Check definitions, initializers, generated calls,
closures and function values transitively. Reject exposing manual
primitives, spawning tasks, unreviewed externs or passing an unverified
callback into this graph. An unrestricted application calling into this
code does not inherit its guarantee. A provider's private manual code
is part of the trusted base. An arbitrary module with an opaque export
does not qualify.

Under these conditions the only authority to end a managed lifetime
is in an inaccessible exit action on the synchronous stack. While a
callee runs, it cannot pop the caller's block. Its nested actions own
distinct acquisitions. The same argument applies recursively to an
indirect call, a capability record or a callback reached through a global.
No public close, replace, lease return, slot, cancel closure or raw
address can provide a second path. Even giving a separate close key
only to the original caller fails this test.

```tw
saved.set(fn() { key.close() })
inspect(b)    // could invoke saved.get()()
```

For this reason **omit explicit early release and consuming arguments**
in managed code. A name such as `close` cannot confine the effect to its
direct caller. For prompt release use a block or a scoped callback.
For a fallible protocol use explicit operations on protocol state and a
separate infallible fallback. A helper may finish a transaction if given
that capability. It may never revoke a managed memory lease. APIs needing
revocation must stay outside this guarantee or keep that authority private.

The [strict driver](resource-strict.md) tests a small closed fixture,
not this entire enforcement boundary. In particular today's opaque
types hide fields but cannot prevent cross-task publication or raw memory
corruption elsewhere in the process.

## How a call acquires

Only the managed binding starts a description in ordinary client code.
The proposed type `Acquisition<R>` determines the entire output R.
A provider describes how to open the resource. The standard module’s
private start operation returns this output and one action. Evaluate the request expression once, start once,
register the action before exposing the output, and preserve that
action independently of any later rebinding.

| Expression | Consequence |
| --- | --- |
| `plan := files.open(path)` | Construct a description. Arguments and ordinary factory code evaluate now. The file opens later. |
| `with stored := plan` | Start once. For a fallible opener, bind the entire Result. |
| `a := try stored`, then `b := try stored` | Read one outcome twice. No new action. |
| `with c := try plan` | Start again. Shorthand applies `try` to the new outcome. |
| `with _ := plan` | Explicitly run and discard the output. Keep cleanup. |
| `_ := plan` | Discard a description without starting it. |
| `with x := a` for a file handle | Type error. An access handle is not a request. |

A failed acquisition settles any partial foreign state before returning
an error and supplies a no-op action. The compiler need not decode
Result or Option to place cleanup. Ordinary [discard rules](../spec.md#710-value-discarding)
apply to the output. A lint for accidentally ignored descriptions
would help distinguish `files.open(path)` from an eager manual API.
Use separate names or types when migrating today's eager operations.

The shorthand is a real syntax choice. Ordinary `try files.open(path)`
would be invalid if the call returns a description. The explicit form
`with stored := plan` followed by `a := try stored` needs no change to
`try`. Decide how much the shorter form buys after testing both.

### Why consider a contract?

A closed `Acquire<R>` on an opaque description could select private
methods by inherent lookup, as existing [contracts](contracts.md) do.
The description fixes R. Capture the original request and outcome
in `defer req.release(original)`. A handle should never qualify merely
because it has a close method. Private methods alone cannot enforce
freshness. A [faulty provider](resource-requests.md#evidence-and-limitations)
reissued a live page and inner cleanup expired the outer handle.

The nominal alternative avoids requiring an action closure in source.
The shared type keeps the disposal value entirely private and lets a
library combine requests with a single cleanup. The [Wasm comparison](resource-frontend.md#cost-and-next-decision)
shows indirect cleanup in the shared version. The runtime cost remains
unmeasured. No production implementation
of either alternative exists.

### Explicit destination

The [library prototype](resource-destinations.md#how-it-feels) has
`scope.run(fn(s) { ... })`. Helpers can accept `s` as an ordinary value.
They may add actions but cannot close the scope. Unlike a general
transfer operation this never selects an existing duty by handle.
A successful batch can be attached to a parent as a unit. Use this
only where prompt cleanup of failed attempts matters.

The price is visible in two places. A captured scope can grow the
caller's cleanup list without a scope argument at the call site. A
library scope's actions interleave with its own hooks, while ordinary
defers still run at their own block exits. This makes it a useful group
API today and leaves the unified lexical ordering question open.

### Direct opener alternative

The [strict driver](resource-strict.md) recognizes a closed registry
of direct calls and registers on delivery, including unnamed arguments.
It must prevent factory status from being erased through an ordinary
function value. Requiring a managed binding instead costs a local name
for `hash(input)`, but lets factories be passed, aliased and selected
normally. The caller can identify every registration in this block
without reading the registry or another module.

## One scope-exit mechanism

This is the target for language support. The library group alone cannot provide it.

Tie each managed binding to the same source block as an explicit
`defer`. This includes function and bare blocks, branches, each loop
body iteration, module initialization and deferred blocks. Evaluate
the outgoing value first. Unwind exited blocks inside out, reversing
registrations within each. Preserve defer capture by value, restrictions
on control flow inside deferred expressions, and top-level `try`.
Generated branches must never shorten a source lifetime.

```tw
with a := memory.buffer(8)
defer inspect(a)
with b := memory.buffer(16)
defer {
  with scratch := memory.buffer(1)
  inspect(scratch)
}
```

Open and inspect the scratch byte during exit, release it, release
`b`, inspect `a` and finally release `a`.

The same order applies on `return` and failed `try`. A `continue` or
`break` unwinds just the scopes left by that jump. A pending cleanup
can keep a recursive frame, as for explicit `defer`. Traps, abrupt
task failure and `proc.exit` carry no unwinding guarantee. A trap in
one action can skip the rest. Exactly once means one disposal invocation
per successful acquisition on completed, unwinding paths. A failing OS
close does not become a successful one by running it exactly once.

A conditional factory can return a request from either arm.

```tw
plan := if flag { memory.buffer(8) } else { memory.buffer(16) }
with good := plan
bad := {
  with local := plan
  local
}
```

The surrounding block owns the storage accessed through `good`.
The inner block releases its allocation before `bad` can use it. Warn at that escape.
Returning a request instead works when its captured inputs remain valid.

## Access after release

| Evidence at access | Rule |
| --- | --- |
| Fresh in a still-active scope, or a proven projection of it | A compiler may remove the lifetime check if the proof covers the entire operation. |
| Could be expired, including an ordinary result, cell read or escaping closure | Check before touching storage. Use a fallible provider API for stale access, such as `first() Int?`. An infallible accessor must trap before loading. |
| Obviously dead local returned directly, its known view, or a known dead dereference | Warn locally in lint. Permit an explicit liveness probe. |

Start lint with direct local escapes, aliases and known views. Let
unknown calls lose precision. More ambitious origin proofs must never
change the meaning or acceptance of callers based on imported bodies.
The trial's direct-result check is incomplete. **Ordinary handle results
have no general live-on-return guarantee.** Hiding a local in a helper
or container can return a checked but already expired success. An edit
can therefore break a caller relying on an undocumented result lifetime,
even though its input and cleanup list are protected. Reject all escapes
only if prepared to track origins through arbitrary containers, cells and
higher-order calls, or forbid useful cases wholesale. Prefer the check
and a distinct fresh API when liveness on delivery matters.

Issue fresh GC state per lifetime, even at a reused address. Invalidate
before free. Carry it through prefixes, views, slices, iterators and
bulk operations. [Today's views](../../boot/stdlib/buffer/u8view.tw)
carry raw offsets, and [Buffer.frees](../../boot/stdlib/buffer.tw)
guards repeated free only. Separate bounds, arithmetic overflow and
initialization checks remain necessary. No check justifies retaining
a raw pointer over reentry. Resolve again or prevent reentry for the
whole access. A provider that relocates storage must preserve every
promised public view.

## Language, provider and manual code

* **Language** supplies lexical order, a recognizable destination,
  the restriction on ordinary calls and ordinary copying. There is no
  destruction by reachability, assignment or structural recursion.
* **Compiler** would resolve the standard request type, invoke its
  private start operation and insert a hidden defer. Preserve source
  scopes before [lowering](../../boot/compiler/lower_core.tw) flattens
  bare blocks. Insert before [defer elimination](../../boot/compiler/opt/defer_elim.tw),
  inlining, dead-code and tail-call decisions. A discarded managed
  binding is effectful. Recheck changed definitions before specialization.
  No body-derived ownership summary is needed by an ordinary importer.
* **Providers** hide all raw state, enforce checked access and the
  lifetime promise even in callbacks, and handle partial construction,
  failed disposal and protocol decisions. [Provider examples](resource-providers.md)
  include transactions, leases, streaming and native libraries.
* **Manual modules** own every release, retained pointer, callback and
  publication protocol they initiate. Keep raw Buffer, C FFI, unreviewed
  host functions and worker handoffs behind an audited boundary. Imported
  raw operations or escape of authority invalidate the managed guarantee.
  The proposed `Returned<T>` and `RoundTrip<T>` on the `c-libraries`
  branch describe value direction. Neither decides adoption or who
  releases on error. Never infer that from pointer equality.

Origins become necessary for selecting **which existing action** to
remove, move or replace, or promising a result depends on a particular
input. They are unnecessary for registering fresh deliveries and leaving
every registration untouched. [Earlier slots](resource-experiment.md)
handle moves but need a correct association. Armed bits and generations
did not repair a copied slot targeting the wrong allocation.

## WasmBuf as a rewrite exercise

The [current reserve](../../boot/compiler/codegen/wasm.tw) can invalidate
the caller's saved record. Keep it manual. The [writer experiment](resource-providers.md)
offers a sequential alternative when shared identity is acceptable.

| Strategy | Consequence |
| --- | --- |
| Infer replacement | Preserve `w = .grow(n)` and bounded backing, but callers need field, alias and failure summaries. |
| Explicit replacement | Visible at the commit, yet an ordinary helper could hide that commit. Requires noncopyable authority or association checks. |
| Prepare, then commit | Preparation failure permits retry. A borrowed old buffer plus a fresh candidate does not by itself authorize release or move the candidate out of an iteration. Use internally in a provider. |
| Shared append-only writer | Saved aliases see a common cursor. Fixed prefixes resolve against current storage. Return independent bytes. |
| Persistent byte chunks or size pass then one allocation | Preserve snapshots or avoid growth. Expect additional traversal, chunk retention or copying. Neither measured here. |
| Manual encoder | Preserve today's private algorithm and zero-copy truncated result with an explicit duty on the recipient. Audit every error path. |

[Worker publication](resource-experiment.md#workers) through `parts.runs`
still needs a surviving owner, synchronized publication, quiescence and
failure recovery. No sequential result establishes those properties.

## Next decision

Try a real isolated frontend binding for the shared request type.
Compare the explicit Result binding with the `try` shorthand. Test
a fake type with a method named `start`, private access through function
values, definite-escape warnings and preservation of source spans.
Compare emitted code with direct private witnesses. Keep the
[block registrar](resource-destinations.md#what-this-changes-for-twinkle)
as an alternative for dynamic groups. The request binding needs no
dynamic list for ordinary lexical cleanup.

For native code, prefer private localized protocols. The [SQLite tests](resource-destinations.md#which-c-patterns-fit)
explain why merely choosing the right scope cannot settle pointer
retention and dependent disposal. See also the [earlier comparison](resource-comparison.md)
and [scenario catalogue](resource-scenarios.md).
