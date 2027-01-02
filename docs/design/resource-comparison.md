# Which resource operations should Twinkle refuse?

[Recommendation](resources.md) · [Scenario decisions](resource-scenarios.md) ·
[Historical experiments](resource-experiment.md)

**Follow-up.** The [explicit destination experiment](resource-destinations.md)
tested the validated winner and dependent disposal questions below. It
reopens the decision to privilege factory calls. The rest of this report
records the earlier comparison.

## Independent positions

* [Strict lexical ownership](resource-strict.md) removes the ability to
  invalidate any managed handle from ordinary expressions. A captured
  callback defeats a rule applied only to parameters.
* [Permissive inference](resource-permissive.md) gives the best account
  of a value-style growth loop and of choosing a validated winner. Its
  implementation-change tests put the cost at the caller.
* [Opaque providers](resource-providers.md) manage dependent lifetimes
  and private backing with ordinary APIs. They require trust and can
  change what a saved handle observes.
* **Language perspective.** In Twinkle a record update has an entirely
  local meaning even if its field happens to be a handle. Keep that
  property across a call by imposing the restriction on **available
  operations**. Otherwise a callback on an unrelated value can reach a
  captured disposer and force reasoning about every other argument.
  Try an ordinary provider first. Pay for a language rule only where it
  lets programmers keep ordinary blocks, error propagation and loops.

These positions were developed independently before cross-review. The
experiments below test where their predictions disagree.

## Compare the same work

Consider reading a file, optionally inspecting its contents and copying
it somewhere else. These are sketches with the same failure paths.

```tw
// Today's manual Buffer
b := try fs.read_buffer(src)
defer b.free()
if verbose { inspect(b) }
try fs.write_buffer(dst, b)

// Proposed closed opener
b := try scoped.read_buffer(src)
if verbose { inspect(b) }
try files.write_buffer(dst, b)

// Callback provider using ordinary language features
try files.with_input(src, fn(b) {
  if verbose { inspect(b) }
  files.write_buffer(dst, b)
})
```

An inferred opener could look exactly like today's read with the defer
removed. It requires a fresh-result summary and a borrowing summary for
the inspector. The permissive driver does not handle this filesystem
API. In today's version an inspector can free the buffer. In both
restricted versions it cannot, assuming a checked managed graph or
a trustworthy provider with no escape of authority. Nest another open
and the callback version nests the entire remaining computation.
A `return` there exits the callback. A `continue` cannot reach the outer
loop. The lexical version keeps Twinkle's control flow and interleaves
a user defer with both releases. This is the strongest everyday argument
for compiler support.

| Question | Closed openers | Inferred effects | Callbacks and groups |
| --- | --- | --- | --- |
| What does the reader need? | Visible opener list and block exits | Origin, outcome and replacement behavior of callees | Provider contract, callback extent and group lifetime |
| What remains freely copyable? | All access values | Values, with restrictions on new uses after a possible move | All public handles, potentially shared mutable protocol state |
| What can change in an unrelated module? | No new caller duty or input invalidation. Ordinary results can still expire | A body can change a client's obligations or acceptance | A provider edit can silently break promises unless audited. An ordinary callback can retain handles |
| Where is the expense? | Snapshots, exits, validity state, access checks, import and privilege checks | Also slots, result joins, field associations, invalidation, specialization and summary dependencies | Nesting, callback captures, explicit storage and provider checks |
| What needs a rewrite? | Arbitrary factories and public revocation | Unknown calls, repeated extraction, aliases the trial cannot associate | Early loop exits, non-nested lifetimes and dynamic selection |
| Where does failure surface? | At prohibited operations or certain escapes, otherwise at checked access | Often at a later caller use, sometimes an unknown call | At a missing operation or a later access. Manual errors may go unnoticed |

**Decision.** Keep the closed opener as the only proposed automatic
boundary. Use ordinary providers for everything that already has a
protocol. Leave low-level code manual where the abstraction breaks.
Do not add inferred consumption, automatic ownership of fields, shared
release keys or generalized moves. The extra convenience of an ordinary
consuming helper requires *every* caller to know whether it is one.
The narrower rule is valuable even if no opener syntax ever ships.

## Measurements

Run at the repository root after `make build`. The compiler drivers in
`experiments/resources/compiler/` apply the changes. The runner uses Node for
`main.tw` and `strict.tw` because they execute generated Wasm.
Do not execute their input modules as independent programs.

```sh
target/twk run experiments/resources/main.tw
python3 experiments/resources/compare.py
python3 experiments/resources/compiler/run.py
target/twk run experiments/resources/files.tw
target/twk run experiments/resources/group/main.tw
target/twk run experiments/resources/provider/main.tw
```

For native runs use the ordinary examples only. For example,

```sh
CC=clang target/twk build experiments/resources/group/main.tw --native --c-options -O2 -o /tmp/tw-group-probe
/tmp/tw-group-probe
```

**Baseline reproduced.** The address probe saw reuse. A stale write
failed and the replacement retained its byte. The wrong-slot and copied
authority controls still reproduced the hazards with direct slots, armed
bits and generations. The byte comparison matched output and requested
capacity. The original boot driver still exercised its negative controls,
cross-module edits and both optimization paths. See the [original report](resource-experiment.md)
for their exact scope. No baseline source or production path changed.

**Files.** [files.tw](../../experiments/resources/files.tw) hand-expands
registration using today's manual read and a defer on the whole Result.
It creates a temporary directory and compares the resulting file and
independent bytes to the input. Observed on Wasm and native clang at
`-O2`, with minus signs indicating calls to free by original byte length,

| Path | Trace |
| --- | --- |
| Missing first input | empty |
| Missing second input | `read65 -1` |
| Write to nonexistent parent | `-2 read65 -1` |
| Successful copy | `-2 read65 -1` |

The marker reads the first byte after the second buffer closes.
Repeated extraction adds no release. The [strict compiler follow-up](resource-strict.md#follow-up-with-fallible-delivery)
independently generated this kind of defer for a synthetic opener. These
are complementary tests. The compiler did not transform the file API.

**Group.** The [opaque provider](../../experiments/resources/group/pool.tw)
owns a cell containing an optional vector of full manual buffers.
A single private defer seals the group before draining backwards. Every
handle shares that cell and can read only the initialized first byte.
One token suffices because all members expire together. No member can
be removed, adopted or individually recycled. Only fresh additions
are possible. Escaped handles retain metadata and a raw descriptor,
but the cell no longer holds the vector after close.

```tw
reply := pool.scoped(events, fn(g) Int? {
  h := g.add(attempt).unwrap()
  if attempt < 3 { return .None }
  h.first()
})
```

The [client](../../experiments/resources/group/main.tw) checks recursion,
swaps, repeated result reads, record snapshots, a callback that adds
while an existing handle stays live, and a discarded success. The
retained reader returns `.None` after exit. The retained allocator
returns `.Err("expired")` without allocating. An escaped successful
handle is also expired. Observed on both backends as above,

| Path | Trace |
| --- | --- |
| Batch | `+1 +2 +3 +4 marker -4 -3 -2 -1` |
| Invalid size on second addition | `+1 marker -1` |
| Shared group across retries | `+1 +2 +3 use -3 -2 -1` |
| Separate group per attempt | `+1 -1 +2 -2 +3 use -3` |

The marker was registered between additions. It runs **before every
member release**, unlike lexical per-call registration. Giving a helper
the group, even via capture, lets it increase retained storage until
group exit. It cannot prolong an existing member or adopt a local
allocation. This experiment models negotiation with buffers and a
chosen attempt. No network was involved.

**Compiler and writer.** The [definition-side trial](resource-strict.md)
accepts a swap and checked cell escape while rejecting release in the
helper. A [reader changed to retain a callback](resource-strict.md#retention-edit)
passed and observed expiry after exit. The [permissive edits](resource-permissive.md#change-only-the-imported-module)
accept release after last use and reject an unchanged caller that reads
again. The [writer](resource-providers.md#a-writer-whose-prefixes-survive-growth)
matched the byte pattern and peak requested backing while preserving
old prefixes. It changes saved cursor semantics. The trial compares a
byte loop, not complete module emission. No measurements establish
machine-code costs, object counts or throughput.

## Review findings that changed the recommendation

1. **A fresh result may have a dependent disposer.** Preparing a statement
   on a local database and forwarding the statement leaves cleanup needing
   a dead parent. Even perfect read checks cannot fix that. Require
   independent disposal or one provider owning both lifetimes.
2. **A direct return diagnostic is no proof of liveness.**
   `identity(provider.acquire(n))` got through the strict trial and
   produced `+9 -9 expired`. Limit the unconditional promise to existing
   live handles and registered delivery. An alias-to-fresh edit hidden
   behind an ordinary call can still ruin result usability. The caller
   has no new cleanup duty. Document specific live alias promises only
   at verified or trusted boundaries.
3. **A group cannot release only failed candidates.** The retry traces
   above confirm the objection. A per-attempt callback works for a
   copied reply. For two independently negotiated connections, nest
   callbacks or publish only a validated winner in a provider. Distinguish
   handshake failure from failure after selection to avoid retrying
   side effects. This is the best unresolved case for a restricted
   user factory.
4. **Confinement cannot be inferred from local syntax.** Imagine a child
   stores a writer in a shared cell and traps. Its defer may never seal
   the token. Even on normal exit a racing `add` can read the group,
   lose a race to closure and write an open vector back. Exclude task
   creation and foreign publication in the first managed graph. An atomic
   bit alone proves neither safety nor cleanup.
5. **Authority survives wrappers.** An early release that empties a
   slot before calling out permits reentrant refill via a captured slot.
   Final sealing blocks refill but a copied slot can still select another
   current action. Withhold slots entirely. Group closure seals before
   disposal and the writer makes no user call while holding raw storage.

## Diagnostics to try next

Prefer source locations on the violating use, with a note at the relevant
opener or declaration. These are suggested messages, not driver output.

| Location | Message |
| --- | --- |
| Helper calling reserve | “Growth may invalidate the caller's buffer. Use a stable writer or prepare independent bytes.” |
| Factory converted to an ordinary function | “Call this opener directly so the block that registers cleanup is visible.” |
| Arm returning its own handle | “This handle expires at the end of this arm. Choose the size here and open in the surrounding block.” |
| Checked access after escape | “Lease expired before this read.” Include acquisition and end sites in debug mode if available. |

Open questions include whether qualified-only openers justify the exception
to ordinary function values, how far to specify definite-expiry diagnostics,
whether to standardize fallible stale access, and how to enforce a managed
import boundary without excluding useful existing libraries. Prioritize
the [next experiment](resources.md#next-decision) before extending the
language.
