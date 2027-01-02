# Scoped resources

**Scopes own resources. Values provide access.**
Today [Buffer](buffer.md) remains manual. Only [defer](../spec.md#defer)
and the ordinary Twinkle examples linked below work without an experiment.
This branch leaves production behavior unchanged.

## Where the investigation stands

Keep lexical cleanup and ordinary borrowing. The [destination experiment](resource-destinations.md)
changes which part is worth compiler support. Ordinary Twinkle factories
can already add cleanup to a caller-supplied scope without taking or
returning ownership. This worked with buffers and real native SQLite.
The open question is whether Twinkle can give that scope the same order
as lexical `defer` without special rules for factory calls. Keep the
direct-opener model below as a comparison until that is tested.

## For a Twinkle programmer

In the lexical proposal a successful opening puts cleanup in the chosen
block. A direct opener chooses the current block. An explicit API
like `files.open(s, path)` uses the destination you pass. On the way out,
the block works backwards through openings and `defer`s. Copy a handle, put it in a record, pass it to a helper, or
rebind the variable as often as you like. Copies never move a cleanup.
An ordinary call cannot close a live handle you gave it. It can keep a
copy, change shared bytes or advance a cursor. A helper with access to a scope can add new work to it. A copy
kept past its owning block expires. A checked read then fails. Return independent data when you need
it later. Use a smaller block when you want earlier cleanup.

Here `scoped` illustrates the **direct opener alternative**. Only its
openers acquire for the caller. Its handles have no public `free`.

```tw
fn copy(src: String, dst: String) Void!FsError {
  input := try scoped.read_buffer(src)
  try files.write_buffer(dst, input)
  .Ok
}

fn hashes(paths: Vector<String>) Vector<Int>!FsError {
  out: Vector<Int> = []
  for path in paths {
    out = .append(hash(try scoped.read_buffer(path)))
  }
  .Ok(out)
}
```

In `copy`, a failed read leaves nothing for this function to close. A
failed write still releases the input. In `hashes`, even the unnamed
input lasts to iteration exit. The copied hash survives. An existing
manual counterpart must still write `defer input.free()`.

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

Reserve **direct calls to a closed set of reviewed definitions**. Publish
that set in the visible API, grouped in an acquisition-only module. For
the first trial require qualified direct calls, disallow renaming or
destructuring these operations, shadowing the qualifier, method sugar,
implicit contract dispatch and conversion to an ordinary function value. Resolve by declaration
identity and reject lookalike modules in that reserved namespace. These
are proposed import restrictions for the trial. The fixtures use a
registry and do not enforce the proposed spelling. No keyword is needed.

| Surface | Meaning |
| --- | --- |
| `scoped.buffer(n)` | One independent fresh lifetime on normal delivery. |
| `scoped.read_buffer(path)` | One on `.Ok`, none on `.Err`. Likewise for `.Some` and `.None`. |
| `prefix(b, n)`, `identity(b)`, `lookup(k)` | No caller cleanup. A result may be a checked alias. Only a documented dependency such as prefix promises which live input it follows. |
| `g.add(n)` | Allocates inside a specific library group. The group already has a lifetime. No new entry in the caller's block. |

Two ordinary functions of type `fn(Buffer) Buffer` cannot differ in
whether they impose cleanup on the caller. A different type for a
managed buffer separates it from today's raw Buffer. Opacity alone
cannot distinguish opening from slicing the same type. A method-shape
[contract](contracts.md) cannot establish freshness or independent
disposal either. Naming alone fails through imports and function values.
Body inference can discover the difference too late for a reader. An
explicit public factory declaration could scale beyond a closed list,
but needs interface rules, verification and the same defense against
erasure. Defer that extension. Pass ordinary configuration or a function
that builds a request when the choice of opener must be dynamic.

A provider owns partial construction and any failure cleanup. It delivers
a fresh, independently disposable identity, with its complete disposal
value available privately even for a short visible extent. No user code
runs between success and registration. A direct forwarding factory like
the one tested by the strict driver can be treated as a registry alias
if it does exactly that call. It needs no local registration to detach.
Do not yet generalize this to arbitrary returns of locals, mixed paths,
multiple outputs or recursive forwarding.

```tw
stored := scoped.read_buffer(path)
a := try stored
b := try identity(stored)
parts := [a, b, a]
```

Register at the call, even for `_ := scoped.read_buffer(path)`. No action
at a match, projection, `try`, `map_err` or generic identity. Existing
[discard rules](../spec.md#710-value-discarding) still apply. An ignored
success still costs storage. Assigning `stored` again leaves the original
registration in place.

## One scope-exit mechanism

This is the target for language support. The library group alone cannot provide it.

Use source blocks, including a bare block, function body, module
initialization, each branch or match arm (even an expression arm), each
loop body iteration and execution of a deferred expression. For repeated
loop tests give each evaluation a temporary scope. Evaluate a loop's
iterable once in the enclosing block. A short-circuit right operand
gets its own conditional scope. These last choices need frontend tests.
Compiler-generated branches such as the expansion of `try` never shorten
the source lifetime. Register in actual evaluation order after successful
delivery. Evaluate the outgoing value first. Unwind exited blocks inside
out, reversing registrations within each. Preserve existing `defer`
capture by value, transfer restrictions inside deferred code, and
top-level `try` handling.

```tw
a := scoped.buffer(8)
defer inspect(a)
a = scoped.buffer(16)
defer inspect(scoped.buffer(1))
```

Acquire and inspect the scratch byte during exit, release it, release
the second allocation, inspect the first and finally release the first.
The same order applies on `return` and failed `try`. A `continue` or
`break` unwinds just the scopes left by that jump. A pending cleanup
can keep a recursive frame, as for explicit `defer`. Traps, abrupt
task failure and `proc.exit` carry no unwinding guarantee. A trap in
one action can skip the rest. Exactly once means one disposal invocation
per successful acquisition on completed, unwinding paths. A failing OS
close does not become a successful one by running it exactly once.

**Conditional acquisition is the sharp edge.** This deliberately revises
the earlier catalogue's promotion of arm results.

```tw
bad := if flag { scoped.buffer(8) } else { scoped.buffer(16) }
good := scoped.buffer(if flag { 8 } else { 16 })
chosen := if flag { good } else { other }
```

Diagnose the first expression because either returned handle dies in its
arm. The second opens once in the surrounding block. The third just
selects existing handles. If the arms genuinely need different openers,
do the work there, pass a request to a common provider, or use a group.
Moving a call across braces can change its lifetime. Introducing a
temporary in the same block cannot.

## Access after release

| Evidence at access | Rule |
| --- | --- |
| Fresh in a still-active scope, or a proven projection of it | A compiler may remove the lifetime check if the proof covers the entire operation. |
| Could be expired, including an ordinary result, cell read or escaping closure | Check before touching storage. Use a fallible provider API for stale access, such as `first() Int?`. An infallible accessor must trap before loading. |
| Obviously dead local returned directly, its known view, or a known dead dereference | Diagnose locally before optimization. Permit an explicit liveness probe. |

Make mandatory diagnostics a small specified set of source patterns.
More ambitious origin proofs should produce lint or optimization, never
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
* **Compiler** can emit a private snapshot and `defer finish(result)`
  where the finisher tests the existing tag. This can retain an error
  payload unnecessarily. A conditional local or specialized exit edge
  may avoid it. Preserve source scopes before
  [lowering](../../boot/compiler/lower_core.tw) flattens bare blocks.
  Insert before [defer elimination](../../boot/compiler/opt/defer_elim.tw),
  inlining, dead-code and tail-call decisions. A discarded acquisition
  is effectful. Keep spans for both ends of an escape diagnostic.
  Cache validated interfaces and the registry version. Recheck changed
  definitions, including unused bodies before specialization. No
  body-derived ownership summary is needed by an ordinary importer.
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

Compare a [block registrar](resource-destinations.md#what-this-changes-for-twinkle)
with the direct-opener trial and callback providers. The proposed
`scope.here()` would make the **destination** special and leave
factories ordinary. No spelling has been chosen. Test a real fallible
file read, conditional opening, loop control and a helper that captures
the registrar. Require source-order interleaving with defer on both
backends. Measure the cost of dynamic registrations against direct
snapshots. If groups and callbacks suffice, keep this library-only.

For native code, prefer private localized protocols. The [SQLite tests](resource-destinations.md#which-c-patterns-fit)
explain why merely choosing the right scope cannot settle pointer
retention and dependent disposal. See also the [earlier comparison](resource-comparison.md)
and [scenario catalogue](resource-scenarios.md).
