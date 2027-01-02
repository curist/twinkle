# Scoped resources

**Scopes own resources. Values provide access.**

The design goal is local reasoning. A reader should be able to tell from
a function and its visible APIs what the function acquires, when cleanup
runs, and which operations can end access. In particular, passing a handle
to an ordinary function should leave the caller free to use it afterwards.

This is a **direction to investigate**. Today [buffers](buffer.md) require
manual cleanup and the [specification](../spec.md#defer) defines `defer`.
The [experiments](resource-experiment.md) tested a more permissive model.
They establish what the compiler can do. We are reconsidering how much
of it a Twinkle programmer should have to understand.

## Why limit ordinary calls?

Consider a function that uses the same managed buffer twice.

```tw
inspect(b)
write_output(b)
```

Under the proposed rule, both functions borrow. Neither may release the
caller's allocation, replace it behind the caller's back or pass that
power to another function. A reader can reason about the second call
without tracing the implementation of the first.

The [cross-module experiment](resource-experiment.md#a-signature-preserving-edit)
shows why this matters. Changing an imported helper from returning a
prefix to growing the buffer changed which callers were safe. Its type
stayed the same. The experimental compiler found the affected caller.
Under the restricted proposal, the first diagnostic should be at the
helper that broke its borrowing promise. Changing the caller's lifetime
would require a visible change of API.

This is the same kind of trade Twinkle makes with
[rebinding](immutability.md) and [closed contracts](contracts.md).
Giving up an implementation freedom lets a reader rule out a behavior
without searching the rest of the program. Here the promise concerns
lifetime. A borrowed buffer can still expose writes to its bytes, and a
network connection can still fail.

## The smallest rules to try

| Rule | What a reader can stop tracking |
| --- | --- |
| **Acquire** registers one cleanup action in the nearest block. | Which variable happens to hold the last copy. |
| Copying, passing, projecting and rebinding values leave registrations alone. | Whether a record, collection or closure silently acquired a destructor. |
| Ordinary arguments borrow for the call. | Whether a helper's implementation consumes an argument on some path. |
| **Transfer** is confined to recognizable boundaries. Start with returning a local acquisition from a factory. | Whether an arbitrary call, assignment or pattern match moved the duty to clean up. |
| **Release** runs the action once and ends access. Scope exit is the default. | Whether an optimizer, the GC or the last use determines cleanup time. |

Start with resources confined to one task. These examples illustrate
proposed managed behavior. With today's manual buffer API the acquiring
block still needs `defer b.free()`.

```tw
b := buffer.new(64)
prefix := b.truncate(8)
parts := [b, prefix, b]
inspect(parts[1])
b.to_bytes()
```

The block owes one release of the full allocation after the byte copy.
The vector holds handles. Copying it, dropping it or keeping it reachable
cannot change that release time. A later use of an escaped handle still
needs a safety rule.

## One scope-exit mechanism

Interleave implicit cleanup with explicit [`defer`](defer.md) in the same
block. Walk registrations in reverse order after evaluating the outgoing
value. Cover fallthrough, `return`, failed `try`, `continue` and `break`.
Each iteration cleans up its own acquisitions. A deferred block runs its
own cleanup before the next outer action. Traps and process exit carry
no unwinding guarantee.

```tw
a := buffer.new(8)
defer inspect(a)
a = buffer.new(16)
```

There are two acquisitions. Release the second, inspect the first, then
release the first. The explicit defer captured the original handle.
Rebinding, inlining and last use do not change the order. Swapping two
local handles should likewise leave both cleanup actions in place.

This rule can retain temporary storage longer than necessary. Try a
smaller lexical block first. If an algorithm needs prompt replacement
across iterations, compare an explicit operation, a provider abstraction
and manual management before adding a general rule for assignment.

## Where responsibility may cross a boundary

Start with a synchronous borrow and a factory result. They solve different
problems even when both expressions have type `Buffer`.

| Example | Proposed responsibility |
| --- | --- |
| `b.truncate(n)` or a helper that returns a prefix of its argument | The original scope keeps its action. The result depends on the input. |
| A factory returns a buffer acquired in its own body | The receiving scope gets the action. Failure before delivery leaves cleanup in the factory. |
| A factory returns a successful `Result` containing a fresh buffer | Try registering at call completion on success, including when the result is ignored. Matching later only reads the value. |
| A function returns a view into its own dying local allocation | Reject the escape. A view alone cannot move cleanup. |
| A function sometimes returns its argument and sometimes a new acquisition | Start with separate APIs. A caller needs to know which lifetime applies. |

A transfer preserves the original disposal value. Reserve the outgoing
action, run remaining local defers, then deliver the result. A deferred
inspection can still read it. A deferred release would invalidate it
before delivery and should be rejected.

**Open design question.** How can a caller recognize a factory result
without reading the factory body? Compare a small closed set of provider
operations with a visible declaration for user-defined factories. Try
direct results before adding wrapped or multiple results. No syntax or
`Resource` contract has been chosen.

Start by excluding ordinary consuming parameters. If early release,
replacement or an unconditional handoff to C is needed, make the boundary
recognizable to the caller. For example, a well-defined provider operation
could end a lease. Merely naming an ordinary function `close` grants no
such permission. Review whether the benefit justifies each exception.

## What inference should prove

Use inference to follow dependencies, catch definite misuse and remove
unnecessary checks. A generic identity function can preserve the origin
of its argument. A helper that returns an independent byte vector can
end the dependency. An inferred relationship should respect the public
borrowing promise across specialization and module changes.

The [boot trial](resource-experiment.md#boot-compiler-trial) also inferred
consumption, field replacement and [different duties on failure](resource-experiment.md#fallible-resize).
Keep these as a comparison. They are useful evidence for what a reviewed
provider may need to describe. They do not justify making every ordinary
call a possible transfer.

In particular, a preserving resize lets the caller retry after an error,
while a consuming resize can return the same error after releasing the
input. Under the restricted proposal, a preparation helper can borrow
the original and return a fresh candidate. The caller decides whether to
commit. An API that consumes even on failure belongs at an explicit
boundary or inside a manual wrapper.

## Access after release

A GC-managed validity token can remain reachable through aliases after
the scope has released the underlying storage. Test this division of work.

| What the compiler knows | Candidate behavior |
| --- | --- |
| Definitely live throughout the operation | Allow access. Elide the check only with a proof. |
| Possibly expired | Check the shared token before touching storage, provided the whole operation is protected. |
| Definitely expired | Diagnose the use at compile time. |

Every acquisition needs fresh validity state even if an address is
reused. A token conveys no disposal authority. Today's
[`Buffer.frees`](../../boot/stdlib/buffer.tw) protects repeated frees.
Extending it to checked access would require carrying the state through
windows, slices and iterators too. Bounds and initialization are separate
questions.

An ordinary borrow must not gain a way to invalidate the input through
a captured alias, callback or indirect call. Test these cases before
promising that a call preserves access. Start by rejecting unknown escapes
that could bypass the token. Compare rejection with checked non-owning
handles for stored aliases. A token can catch a stale read. It cannot
recover an obligation lost by a bad handoff.

A check before a callback or concurrent operation is insufficient if
release can occur before the actual load. Require confinement or provider
synchronization for the entire access. Raw addresses and retained native
pointers stay outside the checked subset.

## Language, provider and manual code

| Layer | Responsibility |
| --- | --- |
| Language | Lexical order, ordinary borrowing, value copying and the few permitted transfer boundaries. |
| Provider | Define acquisition and disposal, protect access, document invalidation and handle failures. Keep decisions such as commit versus rollback explicit. |
| Explicitly manual code | Manage storage, publication, callbacks or foreign protocols whose lifetimes cannot be expressed cleanly under these rules. Document who releases on every supported exit. |

For example, [SQLite open](../../examples/sqlite/sqlite.tw) can return
an error with a live connection. The binding must copy the diagnostic
before closing it. [HTTP replies](../../boot/stdlib/http/client.tw) can
share a terminal state across escaping closures. The provider can coordinate
completion, failure and close. Neither case requires the language to
recursively dispose ordinary records.

[Current C declarations](../calling-c.md) use `out`. The `c-libraries`
branch proposes `Returned<T>` and `RoundTrip<T>` for data flow. Direction
alone says nothing about adoption, replacement or release. Keep unreviewed
C calls manual. A managed handoff to C would need to end Twinkle access
before entry and assign the release duty to the recipient.

## WasmBuf as a rewrite exercise

The [Wasm encoder](../../boot/compiler/codegen/wasm.tw) was written for
manual memory management. **Design the rules for everyday code first.
Then see how naturally the encoder can be rewritten under those rules.**
Keeping the current implementation manual is an acceptable outcome.
Neither migration nor source compatibility is a condition for adopting
a resource model.

The useful question is what a reader can tell from this update.

```tw
w = w.reserve_wasm_buf(extra)
```

Today the helper sometimes returns the input and sometimes allocates,
copies and frees its backing. A saved record retains the original handle.
Under ordinary borrowing, that call cannot silently invalidate it.
Try changing the API or the algorithm.

| Rewrite to compare | What to look for |
| --- | --- |
| Prepare growth while borrowing the old buffer, then let the caller commit | Can the reader identify the invalidation point and see why retry is safe? Does the commit need special language support? |
| Use an opaque writer with stable identity | Can the provider manage its own storage and return independent bytes? Document whether saved writer handles see growth and when old windows expire. This changes the semantics of saved record copies. |
| Keep the low-level writer manual behind a small API | Can clients use lexical cleanup while allocation, growth and publication remain explicit inside the encoder? |
| Retain the permissive inferred replacement prototype as a baseline | How much ceremony does it save, and which lifetime changes can a reader discover only by following the implementation? |

For example, a caller-controlled rewrite might look like this. The
operations are hypothetical. In particular, the spelling of `replace`
does not grant an ordinary function permission to consume.

```tw
if w.len == w.buf.len() {
  next := try prepare_growth(w.buf, w.len)
  w.buf = replace(w.buf, next)
}
w.buf.set_byte(w.len, byte)
w.len = .inc()
```

Here `prepare_growth` borrows the old buffer and returns a fresh, copied
allocation. The old buffer survives preparation failure. Only the proposed
commit may invalidate old views. Ask whether making that point visible
earns the cost of adding a replacement operation. If the need is specific
to the encoder, a manual writer behind a small API may be simpler.

Compare readable call sites, saved aliases, peak live backing storage,
output bytes and cleanup on failure. Include loops and finishing with a
truncated buffer versus an independent vector. Treat [worker publication](resource-experiment.md#workers)
separately. Even a pleasant sequential rewrite may leave that path manual.
The [existing comparison](resource-experiment.md#what-ran-and-what-it-showed)
covers byte primitives and a miniature, not a production rewrite.

## Next decision

Use the [scenario catalogue](resource-scenarios.md) to compare ordinary
borrowing with the permissive prototype. Start with file copying, nested
cleanup, borrowed views, a factory and a changed helper implementation.
For each restriction, name what a programmer can stop checking and show
the cost of rewriting a program it excludes. Keep a restriction when the
local guarantee is worth that cost. Look for an additional primitive only
when several unrelated everyday programs expose the same gap.
