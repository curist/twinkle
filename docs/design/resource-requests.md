# Binding an acquisition description

**A description says what to open. A block owns the cleanup. A handle
provides access.** The [design](resources.md) proposes a lexical binding.
This experiment compared two representations using the same programs.
Neither `with` nor a new contract is implemented in the language.

## Why put the hook on the description?

```tw
plan := files.open(path)
with a := try plan
defer report(a)
with b := try plan
alias := a
```

Building the plan captures the path. Each binding opens separately.
Exit closes `b`, calls `report` on the first handle and closes `a`.
The alias changes nothing. A plain binding of a plan does no opening.
An unused managed binding still runs the operation.

A hook on a handle would have to distinguish a freshly opened file from
a cached one of exactly the same type. With descriptions, `with c := a`
and `with c := a.prefix()` are type errors for access-only handles.
An ordinary factory can return a description selected in an arm, store
it, pass it through generic identity or supply it as a function result.
Allocation happens when the caller binds it. There is no owner to move
out of the factory.

This shares the lexical shape of [Clojure's with-open](https://clojure.github.io/clojure/clojure.core-api.html#clojure.core/with-open).
Twinkle can use a separate binding for each operation and place ordinary
defers between them. The caller has no general operation to close an
arbitrary handle. Existing trap and process exit limitations remain.

## Candidate A — a private contract on nominal descriptions

In the style of [parameterized access contracts](contracts.md#parameterized-contracts),
let the description determine one type `R`. The proposed closed contract
`Acquire<R>` requires these signatures, shown schematically.

```tw
fn acquire(request: Self) R
fn release(request: Self, original: R) Void
```

For [Allocation](../../experiments/resources/requests/pages.tw),
`R` is `Result<Page, String>`. For [Ticket](../../experiments/resources/requests/ticket.tw),
it is `Int`. Release gets the whole original outcome, even when it is
an error. It does nothing on an error that the provider has already
settled. The provider may need private data in the handle to recover
the full disposal value.

Here is the simulated expansion of `with page := try make(t, n)`.
The compiler would own the temporary names and access to private methods.

```tw
req := make(t, n)
original := req.acquire()
defer req.release(original)
page := try original
```

[Private methods can already back syntax](../spec.md#82-imports).
That solves visibility at a call, only part of this proposal. Today's
[contract table](../../boot/compiler/contracts.tw) would need a Void
result shape, a way to determine R from acquisition and to check it against
the second parameter of release, plus checking and lowering for the new
binding. Automatic conformance by shape also raises a policy question.
Public `acquire` and `release` on an ordinary type would accidentally
qualify. Requiring private witnesses would still leave all code in that
module able to invoke them. Audit providers regardless of visibility.

Nominal descriptions allow named configuration fields and static calls.
Several different description types need separate witness definitions.
Ordinary module functions share a value namespace, so independently
defining `acquire` twice in one module is awkward. A generic bound would
help generic **callers** execute a request. It gives ordinary code no
way to extract the action for composition without also exposing authority.

## Candidate B — one opaque standard type

The prototype's [Acquisition<R>](../../experiments/resources/requests/acquisition.tw)
stores a function returning an outcome and its private cleanup action.

```tw
pub opaque type Acquisition<R> = .{ open: fn() (R, fn() Void) }
```

The equivalent expansion uses a single privileged library operation.

```tw
req := make(t, n)
(original, finish) := req.start()
defer finish()
page := try original
```

The standard module can keep `start` private. A real compiler should
recognize the nominal type by resolved identity and invoke that precise
operation. A coincidentally named method must never grant access.
A library without syntax can offer a scoped callback instead, at the
usual cost to control flow. The trial constructor accepts a closure.
Code creating a plan with access to raw resources is trusted. Restrict
raw imports and distribution of release authority independently of
whether constructing a description is public.

A provider can capture the original allocation in `finish` and return
only a bounded view. Two unrelated providers can produce the same
`Acquisition<R>` and be selected dynamically. The trial pays for a
request closure, a pair and a cleanup closure in source. Inlining, object
elimination and direct dispatch are possible optimizations. No speed or
allocation measurements here establish that they happen.

### One output type covers failure

```tw
with n := ticket.new(t)                 // R = Int
with result := sqlite.open(path, t)     // R = Result<Database, String>
db := try result
again := try result
```

Each binding evaluates its description once, starts it once, installs
one action and yields R. Two extractions read the same payload. The
example uses provider-specific notation for the ticket and the shared
representation for SQLite. The same rule can handle an Option outcome
by analogy. Option was not tested. No `TryAcquire` contract is needed.

`with db := try sqlite.open(path, t)` is experimental shorthand for
the last binding followed by `try` on its outcome. This overloads the
usual reading of `try`, because the expression itself produces a plan.
If constructing the plan can also fail, spell that separately with
`plan := try configure(path)`. Test the explicit two-step form first
and decide on shorthand independently. Normal discard rules still
apply to the visible R. `with _ := plan` deliberately runs the plan.
`_ := plan` merely discards a value.

Failure to acquire must settle partial resources **before returning
the error**. Merely deferring that work is observably too late for a
stored error or retry. The experiments use no-op callbacks on failure,
so an installed action does not imply a live resource. Unwind any older
entries on a propagating `try`.

### Combining requests

```tw
with result := left.both(right)
(a, b) := try result
```

The shared module starts the left request, then the right on success.
It settles partial construction before returning a failure. Success
delivers a pair and one private action that calls the two cleanups in
reverse order. The pair holds access only. This is a library operation,
with no recursive disposal of tuples. It supports independent requests
with a common error type. It cannot express arbitrary staged dependencies
or select a winner from existing registrations. Use two ordinary bindings
when the caller should be able to defer a marker between the operations.

## Evidence and limitations

Run from the repository root with clang and SQLite development headers.

```sh
python3 experiments/resources/requests/compare.py
```

The [driver](../../experiments/resources/requests/compare.py) expands
one-line bindings in known templates, formats and lints generated Twinkle,
then runs the portable programs through both Wasm and native. SQLite runs
only on native. The driver first checks that direct external calls to
private methods and access to the hidden field fail. It then temporarily
makes methods public in scratch copies to model privileged dispatch.
This is no implementation of contract resolution, hygienic expansion or
access enforcement. It uses ordinary method lookup, so a lookalike
`start` could fool the simulation. The templates use reserved test names.
Do not run them as ordinary Twinkle source.

Both expansions of the [common fixture](../../experiments/resources/requests/fixture.tw.in)
gave identical traces on both backends. `plan` records evaluation of the
factory. `+n` and `-n` indicate allocation and release of full capacity.

| Case | Observed trace |
| --- | --- |
| Store once, match twice, reuse plan, rebind to a prefix | `plan plan +4 +4 plan +5 -5 -4 read4 -4` |
| Last binding fails | `plan plan +3 +3 plan fail -3 read3 -3` |
| Continue, then break | `plan +1 -1 plan +2 iter2 -2` |
| Infallible scalar and explicit discard | `enter enter leave42 marker leave42` |

Returning a handle from the function left it expired. Both expansions
rejected binding that handle and its prefix as requests. The discarded
factory evaluated without allocation. The shared-only
[controls](../../experiments/resources/requests/control.tw.in) also ran
in each guest. Pair success produced `+2 +3 returned -3 -2`. Failure on
the left gave `fail returned`. Failure on the right gave
`+2 fail -2 returned`.

**A description type cannot prove freshness.** The good nested use
gave `+6 +6 -6 -6`. A deliberately faulty provider cached the first
page and issued it a second time. Its trace was `+6 -6`. The inner
release expired the outer handle, which was detected by its checked read.
The equivalent bug in a nominal witness would also satisfy the shapes.
A cache must issue independent leases or return ordinary checked access
with no new release action. Never treat opacity or a successful type
check as a proof of the provider law.

## Native binding and delayed dependencies

The [SQLite provider](../../experiments/resources/requests/sqlite.tw)
uses the shared representation for both database and statement requests
in one module. The [native fixture](../../experiments/resources/requests/native.tw.in)
opens an in-memory database, creates one statement description, binds
it twice and reads an integer from each. It checks that their sum is 42.

| Case | Trace |
| --- | --- |
| Repeated preparation | `open prepare prepare finalize finalize marker close` |
| Invalid SQL | `open prepare marker close` |
| Extra SQL after a valid statement | `open prepare reject-tail marker close` |
| Missing parent directory | `error close` already observed inside the block |
| Return a plan that captures a local database | `open close`, then an expired-database error with no further prepare |

An error connection was closed after copying its message. The driver
did not force a null result. A rejected SQL tail required immediate
finalization. As in the [earlier SQLite investigation](resource-destinations.md#which-c-patterns-fit),
C output direction cannot specify either rule. Retained buffers,
callbacks and special failure protocols remain provider work.

The last case shows why delayed construction changes the design. A
description can carry a dependency even though it carries no pending
cleanup. Check the parent at execution. For the synchronous lexical
subset, if it is live and the parent release is already registered on
the current call stack, a new binding exits before that release. This
includes a later registration in the same block and a nested call.
It relies on no public revocation, no action transfer to an outer scope,
and no concurrent release. A checked read cannot repair a wrongly
ordered native finalizer. Keep dependent plans out of longer-lived
groups unless the provider establishes that stronger relation.

## Decision

Use the shared type for the next compiler trial. It gives the same
observable behavior for the common cases and supports library composition
and two kinds of native resource in one module. Keep nominal descriptions
as ordinary configuration records with a conversion to a request.
Revisit a closed contract if measured closure costs, static generic
algorithms or provider ergonomics justify new conformance rules.

The remaining questions are the binding spelling, diagnostics for a
discarded request, whether the shorthand for failure reads clearly,
and enforcement of the provider boundary. A compiler trial should
resolve the standard type, reject a lookalike, keep the private start
operation inaccessible even as a function value, and compare the
generated code with direct calls. Trace equality does not answer these
questions.

The [subsequent compiler trial](resource-frontend.md) exercised that
private entry point in boot and inspected Wasm calls. It preserves this
experiment as the comparison between provider representations.
