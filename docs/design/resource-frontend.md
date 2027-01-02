# Checking managed bindings in the boot compiler

**Keep one opaque request type for now.** A compiler can recognize the
request and use its private entry point without adding a contract to each
provider. There is still a language hook. The hook belongs to a binding
and one standard type. There is no lookup for a destructor on a value.

This is an isolated follow-up to the [representation comparison](resource-requests.md).
Run it from the repository root with the bundled CLI, a Wasm GC capable
Node, Python, patch, Clang and SQLite development files available.

```sh
python3 experiments/resources/frontend/run.py
```

The [driver](../../experiments/resources/frontend/run.py) builds a disposable
copy of boot with a [parser and checker patch](../../experiments/resources/frontend/compiler.patch).
It embeds the original [opaque module](../../experiments/resources/requests/acquisition.tw)
in that compiler's standard library. It fills the old fixtures' provider
placeholders and adjusts imports. The compiler sees the actual bindings.
All private methods stay private. The production CLI cannot run these
templates directly.

## What the programmer sees

```tw
fn query(t: Cell<String>, sql: String) Int!String {
  with d := try sqlite.open(":memory:", t)
  defer t.update(fn(s) { s + "marker " })
  request := d.prepare(sql)
  with a := try request
  with b := try request
  .Ok((try a.read()) + (try b.read()))
}
```

One database, two statements. Both statements finish before the marker
and the database closes last. The second binding executes the request
again. To inspect one result more than once, use the longer form.

```tw
with stored := request
a := try stored
alias := try stored
```

The binding provides the lifetime boundary familiar from a scoped open.
Ordinary control flow stays in the current function. The shorthand
saves a name, but puts `try` next to an expression whose type is
`Acquisition<Query!String>`. That expression alone cannot take `try`.
Keep the long form as the teaching rule. Decide on the shorthand
separately from the provider representation.

## How the trial works

At a statement boundary the parser recognizes `with` followed on the
same line by a binding name, then `:=`. A function named `with` still
works, including in `with n := with(t)`. The parser builds the equivalent
of the following internal steps for `with a := try request`.

```tw
(outcome, finish) := request.start()
defer finish()
a := try outcome
```

The temporary names and the call marker cannot be written as identifiers
in source. Without leading `try` the last binding takes the full outcome.
The checker expands aliases and checks the nominal type's recorded
origin against the embedded standard declaration. Only that generated
call on that type may invoke the private method. Ordinary method
resolution, type inference, pattern binding, `try` and defer lowering
do the remaining work. The compiler never asks which variable now
points to the acquired page.

This is deliberately early desugaring. It loses the original syntax for
formatting and tooling. The trial uses an internal path for identity,
assumes trusted module resolution and tests a narrow binding grammar.
A production design would preserve the statement through source tooling
and resolve a standard declaration by compiler identity. No new rule
for discarding requests was implemented. A local lint could flag a bare
request expression using its resolved outer type. Explicit discard,
storage, and escape through another function require separate decisions.

## Observations

* The portable programs produced identical Wasm and native traces.
  They exercise repeated execution, repeated extraction, rebinding,
  ignored output, failed propagation, nested blocks, loop exits,
  composition and a top-level binding. A deliberately observable action
  ran even when `try` propagated `.None`. This probes registration order.
  A real provider must already have settled partial acquisition on failure.
* Native SQLite produced `open prepare prepare finalize finalize marker close`
  on success. Bad SQL and rejected trailing SQL still closed the database.
  A failed open with a native error handle closed it before exposing the
  error. Starting a plan after the parent closed failed before calling C.
  These checks live in the [provider](../../experiments/resources/requests/sqlite.tw).
* The checker rejected a local module named `acquisition` with its own
  opaque `Acquisition<R>` and public `start`. It rejected an ordinary
  scalar as a request, access to the hidden field, calling or saving
  the private method and taking the module function. Inappropriate
  propagation points at `try`. An unresolved request gives just the
  original name error. The driver checks the diagnostic location and
  rejects leaked synthetic names.
* The deliberately faulty provider still produced `+6 -6` across two
  nested starts. The outer page had already expired on inner exit.
  A valid provider produced `+6 +6 -6 -6`. Opacity protects access to
  the action. It cannot prove that separate starts are independent.
  Public construction remains open in this trial. A provider can also
  keep a copy of its own closure. The strong borrowing guarantee still
  depends on isolating raw release authority and auditing providers.

## Cost and next decision

The [ticket comparison](../../experiments/resources/frontend/calls.tw.in)
keeps both functions inside the provider so direct calls are legal.
Both return the same integer and log `enter leave42`. In the generated
Wasm the direct body calls `new`, `acquire` and `release`. The managed
body calls `new`, `shared`, standard `start<Int>` and an indirect
`call_ref` for cleanup. Inspect the function body because a listing of
named call targets misses that last instruction. This establishes a
difference in emitted code. It gives no allocation count, native code
comparison or timing estimate.

Before adding a second provider protocol, measure repeated small starts
and a realistic I/O loop against the direct version. Separate constructing
a plan per iteration from reusing one. Check whether a known local
request can inline through the private call while preserving registration
order. A nominal contract would also have to justify what to do with
heterogeneous factories and composed requests. Independently, try a
restricted provider surface with adversarial callbacks and captured raw
authority. That is the open safety question even if dispatch becomes free.
