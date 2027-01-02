# Scoped resources

**Draft for discussion.** Today [buffers](../../boot/stdlib/buffer.tw) need manual
cleanup. This proposes a closed `Resource` contract and a trial with buffers and
their views. The [specification](../spec.md#defer) still describes the language.

**Experiment update.** The [executable trial](resource-experiment.md)
suggests keeping the caller's cleanup position across ordinary encoder
updates. It also demonstrates why a freely copied cleanup slot is unsafe.
The proposal below records the original hypotheses.

**Original recommendation.** Give each acquisition a lexical cleanup entry. Allow
local aliases. Reject known escapes at compile time and check liveness
before a managed access when the compiler cannot prove it. Try this before
adding reference counting. Start with `Buffer` to test the mechanics.
**Use the compiler's [`WasmBuf` implementation](#wasmbuf-as-the-design-stress-test)
as the required design stress test before proposing language rules.** It
exercises ownership transfer, replacement and aliasing in the same code.

Use the [companion stress tests](resource-scenarios.md) to check how far
one rule goes. An acquisition registers one cleanup action, copying leaves
it in place, and a handoff moves responsibility for it. Try this across
ordinary programs and tricky failure paths before adding another language
feature. Some cases may be best handled by a library or a clear diagnostic.

## What should become easier

In [cffi.bytes](../../boot/stdlib/cffi.tw), it should be safe to leave out
`defer b.free()`. The copy must finish before the buffer goes away.

```tw
pub fn bytes(from: Address, count: Int) Vector<Byte> {
  b := buffer.new(count)
  memory.copy(b, from, count)
  b.to_bytes()
}
```

Now consider a smaller window on that memory.

```tw
b := buffer.new(64)
if short {
  prefix := b.truncate(8)
  inspect(prefix)
}
b.to_bytes()
```

Both calls return a `Buffer`. Only `new` acquires memory. Closing the prefix at
the inner brace would break the last read. An acquisition creates one duty to
clean up, called an **obligation** below. Copying a value never duplicates it.

## WasmBuf as the design stress test

Use the actual [Wasm encoder](../../boot/compiler/codegen/wasm.tw). A scratch
buffer that dies in the block that allocated it is only the starting point.
The encoder passes this record through a chain of functions and loops.

```tw
type WasmBuf = .{ buf: Buffer, len: Int }
```

The hard case is `reserve_wasm_buf`. With room left it returns its argument.
When it grows, it allocates a replacement, copies the written prefix, frees
the old region, rebinds the field and returns the updated record. Callers
need the same guarantee on both paths.

**Try treating reserve as consuming one owner and returning one owner.**
The caller gives up responsibility when the call starts. The callee can
forward the incoming obligation or discharge it and return a new one. Either
way the caller receives exactly one obligation on success. This avoids
exposing a choice between a borrow and an owner to every caller. The open
question is how to express or infer consumption for a Twinkle function
whose signature today looks like an ordinary record transformation.

| Exercise in the encoder | What the design must demonstrate |
| --- | --- |
| `wasm_buf_with_capacity` | The record carries the fresh allocation out of the factory. Copying the record never duplicates cleanup. |
| `reserve_wasm_buf` with and without growth | Preserve the written prefix. Release the old allocation exactly once on replacement. A saved copy of the record cannot access released memory or dispose the replacement. |
| Repeated `emit_u8` calls in a loop | Pass the updated owner back to the next iteration. Keep the final buffer alive beyond the loop and release superseded regions promptly. |
| `wasm_buf_to_buffer` | Transfer responsibility with the truncated result. The recipient sees only the written length and can release the entire allocation. |
| `wasm_buf_to_bytes` | The independent vector survives release of the backing allocation. |
| [Writing output](../../boot/commands/build.tw) | Retain the result across writes and release it on both success and the first failed write. |

The initial rules below deliberately fail parts of this test. They forbid
owners in records, transfer through a truncated alias and carrying a fresh
owner out of a loop by rebinding. Try a checked replacement of an existing
owner on every loop path before permitting arbitrary escapes. For truncation,
test whether transferring the original cleanup entry alongside the shorter
view suffices. A borrowed prefix must never acquire the right to release.

Also trace `EncodedFuncs.bytes` through [`parts.runs`](../../boot/compiler/parts.tw).
Workers return pieces through closures and a shared collection. The encoder
copies each piece into the output and frees its buffer. The single-task
trial must identify this boundary. Document any manual handoff and the
rule that prevents the worker from freeing the piece too early. Passing
the local tests alone cannot establish that the full encoder is safe.

Run the existing encoder and the prototype on the same input. Compare
emitted bytes under identical settings, peak live buffer memory, allocation
and release traces, and build time. Force both reserve paths and inject a
write failure. Record source changes and every required annotation or
unchecked operation. Before proposing the design for the spec, demonstrate
the sequential cases above without special compiler knowledge of `WasmBuf`
and account for the parallel path. If the encoder still needs manual
management, explain precisely where the model stops and revisit its scope.

## Who does what

- The defining module opts an opaque type into `Resource` and supplies an
  inherent `dispose(self) Void`, which may be private. The method name alone
  never opts a type in. Start with a compiler registration for the trial.
  Leave public opt-in syntax open. No structural derivation.
- The compiler records where each acquisition came from, who owes cleanup,
  and which values depend on it. Parameters borrow for the call by default.
  A borrower cannot release or keep the resource.
- The provider releases the underlying handle once. A fallible operation
  such as committing a transaction stays explicit. Automatic disposal must
  have a meaningful fallback such as rollback. Types without one stay manual.
- The GC keeps bookkeeping alive while an alias can reach it. It never
  decides when to close a file or release a lock.

## One scope-exit mechanism

Keep [`defer`](defer.md) for actions the caller chooses, such as removing
a temporary directory. Use `Resource` for cleanup the type provider defines,
such as closing a database. Both register actions in **one ordered sequence
per block**. Their relative order matters when one action depends on another.

```tw
folder := try fs.make_temp_dir()
defer fs.remove_all(folder)
db := try sqlite.open(path.join(folder, "people.db"))
defer inspect(db)
```

Suppose `sqlite.open` returns a managed database. On success, inspect the
database, close it, then remove the directory. If opening fails, only the
directory removal has been registered in this block. Running all explicit
defers first would try to remove the directory while the database is open.

The compiler can represent this sequence at compile time. Feed both kinds
of entry through the same [defer lowering](../../boot/compiler/opt/defer_elim.tw)
so each exit walks the same registrations in reverse. Only implicit entries
can be disarmed by ownership transfer. Explicit defers keep their captured
values and their place in the sequence.

### When cleanup runs

Register cleanup at acquisition in the nearest block, alongside explicit
`defer`s. Capture the acquired value immediately. Run entries in reverse
registration order after evaluating the outgoing value, including on
`return`, failed `try`, `break`, `continue` and loop fallthrough. As with
`defer`, traps and `proc.exit` give no cleanup guarantee. Last use and
optimization level have no effect on the order. A pending cleanup keeps
the frame just like a pending `defer`. Module initialization ends before
other modules can use its exports, so reject managed globals in the trial.

```tw
a := buffer.new(8)
defer inspect(a)
old := a
a = buffer.new(16)
```

Release the second buffer, inspect the first, then release the first.
Rebinding never changes an earlier entry. An acquisition in a loop body
belongs to that iteration. Reject storing it in a longer-lived binding.

Returning an owned result transfers its obligation to the caller. Cancel
the local entry only on the edge that actually hands it off. In
[fs.read_buffer](../../boot/stdlib/fs.tw), `.Ok(buf)` transfers the buffer.
An earlier error after allocation would release it locally. A caller using
`try` acquires only on success. A discarded owned result still needs cleanup.
Start with direct returns and the success payload of `Result` or `Option`.
Reject other containers of owners until their transfer rules are defined.

### Crossing a block boundary

```tw
b := if small { buffer.new(8) } else { buffer.new(64) }
defer inspect(b)
b.to_bytes()
```

Each arm hands its result to the enclosing block as a function would hand
it to a caller. Only the chosen arm runs. The outer block registers cleanup
when it receives the result, so the inspection still precedes release.
An alias of an outer resource passed through a block keeps its original
entry. A local owner can leave through the block result, never by assigning
to an outer variable as a side effect. Apply this rule to `case` arms too.

On handoff, reserve the outgoing obligation, run the remaining defers,
then give the recipient the obligation. A deferred read of that resource
is valid during the handoff. A deferred release would hand out a dead
resource and is a compile error. Apply the rule to implicit tails too.
An unnamed temporary such as `buffer.new(n).to_bytes()` registers cleanup
just like a named binding in the same block.

## What the checker needs to know

Separate two questions. **Who will release this allocation?** Every path
must account for the obligation. A validity check cannot recover a lost
obligation. **May this operation still access it?** Reject a known stale
use. Omit the check when validity is proven. Otherwise check the shared
token before access, provided the operation stays within the checked
subset. An unknown escape that could bypass the token or race with release
remains an error.

Summarize functions before optimization. Preserve the summaries across
module boundaries. Start with these cases.

| Expression | Result | On scope exit |
| --- | --- | --- |
| `buffer.new(n)`, `buffer.from_bytes(xs)` | Fresh owner | Release unless transferred |
| `other := b`, `b.truncate(n)` | Alias of `b` | No new work |
| `b.view_u8(0, n)` | Depends on `b` | No new work |
| `view.slice(lo, hi)` | Same dependency as the view | No new work |
| `b.to_bytes()` | Independent copy | Ordinary GC value |

Only the original owner can transfer its entry in the trial. For example,
returning `b.truncate(n)` from a local allocation is rejected. Permitting
it later would require carrying the original disposal value alongside
the shorter result. Returning the same expression from a borrowed parameter
is fine when the result summary names that parameter.

Returning a view of a parameter can pass the dependency back to the caller.
Returning a view of a local owner is an error. A view cannot keep memory
alive beyond its owner's scope. Diagnose escapes through cells, closures,
tasks, collections and opaque calls conservatively. The same applies through
generic functions. Never silently drop tracking when a function is unknown.

For the trial, permit early release through a recognized consuming call
only when the caller owns the obligation and no pending deferred use needs
it. Disarm the entry and invalidate all aliases. A call through an ordinary
borrow cannot consume. Keep today's manual APIs working outside the trial.

Keep earlier arguments borrowed through evaluation of later arguments
and the call. Reserve a consumed argument until the call begins. Reject
two takes of one acquisition, or a take alongside a borrow such as
`consume(b, b.view_u8(0, 8))`. In `consume(b, try prepare())`, failure of
`prepare` leaves the caller's entry armed. Reject a second consumption
or a known use after consumption at compile time.

Do not silently reinterpret existing `defer b.free()`. Its position relative
to other defers is observable. In automatic mode diagnose an explicit
deferred release of a managed acquisition and show where the implicit
entry would run. Initially keep [manual buffer tests](../../boot/tests/library/buffer.tw)
including repeated and concurrent free in manual mode. Never pass managed
values to unchecked code without a reviewed boundary.

## Two independent decisions

The following bits describe logical state. Their physical representation
is an experiment.

A **live bit** says whether Twinkle may still access this acquisition.
Today's `Buffer.frees` already shares state across truncations. Extend that
idea to views and slices, which can otherwise retain only an address.
Each allocation gets a fresh GC-managed token even on address reuse. Check
it before touching memory. A stale access traps before the load or store.
The token holds no right to dispose. The provider needs a private release
path that can use the handle while invalidating it.

This checks lifetime given in-bounds accesses. It cannot check a byte
range from the token alone. Exclude raw address extraction and public
constructors such as [u8view.new](../../boot/stdlib/buffer/u8view.tw)
that take an integer address. Managed view factories must carry the
token. Exclude `view.iter()` until its hidden iterator state also carries
the token and its result summary preserves the dependency.

An **armed bit** belongs to a cleanup entry. It says whether this scope
still owes cleanup. A transfer can disarm the entry while the resource is
still live. Where the compiler knows the answer on every exit, emit the
corresponding calls directly. Otherwise a hidden local can guard cleanup.
A by-value `defer` capturing the initial bit would get this wrong.

| Event | Local entry armed | Token live |
| --- | --- | --- |
| Acquire or create a local alias of an owned value | Yes, one entry | Yes |
| Return ownership to a Twinkle caller | No, caller takes over | Yes |
| Release early or at block exit | No | No |
| Hand ownership to C | No | No, even if C keeps the allocation |

Consider returning either a new buffer or an alias of a parameter. A
hidden result bit could tell the caller whether to register cleanup. It
cannot say which owner the borrowed branch depends on. Reject mixed results
in the trial. Later, compare passing that bit plus dependency information
with requiring separate functions.

### Alternative to an armed bit

Compare the local flag with an ownership generation on the shared token.
An entry records the current generation. An authorized transfer advances
it and gives the recipient the new generation. At exit, only a live token
with a matching generation permits release. Old entries become inert.
Ordinary aliases never get a cleanup entry. The generation identifies
cleanup authority, so advancing it alone must leave valid borrows usable.

Measure the extra token reads and writes against the cost of carrying local
flags through branches. Test repeated handoffs in the encoder loop. A
generation scheme must prevent reuse while an old entry can still run and
must still establish who may initiate a transfer. Prefer local flags unless
the alternative simplifies real handoffs enough to justify that cost.

### Concurrency

A live check followed by a load races with concurrent release. Restrict
the trial to resources confined to one task, with no reentrant release
during an access. Shared use would need synchronization spanning the entire
access, including calls into C. An atomic flag alone is insufficient.

## Why skip reference counting in the trial?

Counting every alias would let a view prolong a buffer's life. That changes
when cleanup happens. A persistent vector can share nodes across versions,
and an unreachable cycle of cells and closures has no last explicit release.
A tracing collector need not report either event at a lexical boundary.
Consider explicit shared handles later for libraries with retain/release
semantics. A count of active operations could also prevent concurrent
close during a borrow. It solves a different problem from counting aliases.

## At the C boundary

[Today's declarations](../calling-c.md) use `out`. The separate
`c-libraries` design (see `docs/design/c-libraries.md` on that branch)
proposes `Pointer<T>`, `Returned<T>` and `RoundTrip<T>` in `@std.cffi`.
The following extends that proposal. None of these examples is current syntax.

```tw
fn open(path: String, db: Returned<Owned<Pointer<Db>>?>) Int
fn destroy(image: Taken<Pointer<Image>>)
```

`Returned` describes where C writes a value. `Owned` says each present
result brings a release obligation. `Taken` unconditionally transfers it
to C. These declarations do not change the ABI. No ownership keywords,
tagged pointers or global table of addresses. Header checking cannot verify
these promises. A binding author must review them.

For the opening example, explicitly trust `memory.copy` to borrow the
destination synchronously without retaining it. The binding still has
to ensure the source is readable for the requested length. A managed
transfer to C invalidates every Twinkle view before entering C. Only the
address crosses the boundary. An untracked raw pointer has no such check.

Keep raw pointers as addresses. An opaque Twinkle wrapper can provide the
right disposer. Require the binding to adopt the pointer into that wrapper
or release it explicitly on every path. Never guess `free` from the pointer
type. For [SQLite](../../examples/sqlite/sqlite.tw), even a failed open can
leave a connection. Copy the error message before closing that connection.

Leave conditional transfers and retained callbacks to manual wrappers.
A proposed `Borrowed<T>` alone cannot identify which argument owns a result,
or when advancing a statement invalidates a row. Copy short-lived results
as the SQLite binding does today. A later experiment could compare generation
numbers on views against copying. Keep unreviewed C calls outside the guarantee.

## Trial and decision

Keep today's manual code working while the trial runs in isolated fixtures.
Use these experiments to decide how far to take the proposal. Record
[how each candidate handles the scenarios](resource-scenarios.md#how-to-use-the-results)
so a more elaborate design has to show what it buys.

1. **Validity.** Try sharing the existing buffer release state with views
   and slices. Measure tight loops, including a loop with a call that could
   invalidate a view. Check that any hoisted validity check remains sound.
2. **Cleanup.** Start by diagnosing missed or repeated manual cleanup.
   As a baseline, explicitly mark acquisitions in the trial harness and
   lower them with `defer`. This isolates cleanup costs from inference and
   requires no decision about new syntax.
3. **Transfer.** Exercise direct, conditional and wrapped returns. Compare
   local flags and generations where path-specific cleanup is needed.
4. **Composition.** Run the [WasmBuf stress test](#wasmbuf-as-the-design-stress-test)
   before settling ownership inference or rules for records.
5. **Inference.** Replace explicit marks with inferred function summaries.
   Compare the diagnostics and annotations still needed with the baseline.
   If two identical signatures have different ownership behavior, show how
   a caller can discover that difference and detect a change across modules.
6. **C bindings.** Try reviewed ownership declarations on SQLite. Identify
   protocols that must remain inside manual wrappers.

### Checks across experiments

Compare optimized and unoptimized execution on Wasm GC and native builds
where supported. Run C bindings on native builds.

- Record the order of acquisitions, deferred reads and releases across
  nested blocks, rebinding, loops, early returns and failed `try`.
- Check that a returned buffer survives its factory and a copied vector
  survives disposal. Reject a returned local view and a captured owner.
- Exercise a failed later argument, a transfer through a branch, a deferred
  read before handoff and an attempted double take. Require exactly one
  release per acquisition on every completed path, accounting for the
  recipient's release after a transfer.
- Force address reuse and exercise stale slices through the checked runtime
  directly. Verify that the new allocation remains untouched.
- Compare the cost of tokens and checks in buffer loops with manual cleanup.
  Inspect generated code before claiming any checks can disappear.
- Walk the SQLite error paths and the escaping closures in
  [http.client.open_on](../../boot/stdlib/http/client.tw). Record which
  patterns still need a manual implementation before proposing migration.
