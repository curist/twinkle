# How far can lexical cleanup go?

Independent argument for the strict alternative. This is an experiment alongside
the [permissive trial](resource-experiment.md), outside the language today.

## Take away the operation

Suppose no ordinary expression can consume **any** managed acquisition, even
a local one. The only way a scope can give up its registration is to exit.
Use a smaller block to close earlier. An invocation can't exit its caller's
block. During normal synchronous execution it therefore can't discharge the
caller's registration. This argument applies unchanged to a callback invoked
by a callback. It doesn't require knowing which aliases point where.

That proof needs more than marking parameters as borrowed.

```tw
saved := Cell.new(b)
f := fn() { saved.get().dispose() }
inspect_with(b, f)
```

Here `f` could kill the acquisition without a parameter. Deny access to the
disposer itself, including as a bound method and from deferred code. Deny
operations like the existing encoder's reserve that can invalidate a saved
handle. Hiding the fields of an opaque type helps only if every exported
operation respects the same rule. An exported closure with private release
authority defeats it. A reusable pool must issue a fresh lease, keep it
valid for its whole registered lifetime and prevent eviction through another
alias. If a provider cannot promise that, expose a separate manual protocol.

The argument requires trusted providers and task confinement throughout.
Publishing through a global cell can violate confinement without mentioning
tasks anywhere near an acquisition. An atomic liveness check before a load
still races a concurrent release. A failed task can skip cleanup and leave
a reachable token marked live. Start with single-task programs and reviewed
imports. Today's raw Buffer, C access and host callbacks cannot be freely
mixed into that guarantee.

## Keep the registration off the value

A direct call to a recognized provider factory registers a snapshot of the
original disposal value in the current block. Rebinding, generic identity,
a record update and swapping two variables need no compiler knowledge of
their acquisition origins. An ordinary call may retain a handle. A stored
handle can expire, and passing a cell doesn't promise that it still contains
the same handle afterwards. The promise applies to the original acquisition.
It says nothing about writes, peer failure or successful future I/O.

```tw
capacity := if small { 8 } else { 64 }
b := acquire(capacity)
consume_bytes(b.bytes())
```

Choosing the argument first matters. Under literal block ownership,
`if small { acquire(8) } else { acquire(64) }` leaves a dying result in
each arm. A regular function that picks an implementation can return a
recipe containing ordinary data, then the caller opens it. Another rewrite
uses a callback inside each arm. Either costs more when branches use
unrelated providers. This is a real limitation for composable factories.

Try a closed set of direct factory operations first. Publish factory status
in the API and bind it to resolved identities. A name like `make` or a
return type like `Region` proves nothing. Reject converting a factory to
a plain function value. This deliberately limits [function values](../spec.md#78-functions-as-values).
The benefit is that no generic map or indirect call acquires silently.
As a small extension, a separately registered wrapper can return exactly a
provider call. The provider delivers straight through to the caller's
registration. No local cleanup ever needs to be detached. This extension
alone buys little beyond a rename.

Fallible providers could capture a whole result with a cleanup action that
disposes only a success. The provider must settle partial failure internally.
The follow-up below tests repeated extraction. Selecting a local
winner *after* acquiring both alternatives instead needs an association
between the result and one pending action. Early release by handle needs
one too, including a proof that the caller can exercise it. Refuse both
until the cost of rewriting real programs warrants that machinery.

## Definition-side experiment

Run from the repository root.

```sh
python3 experiments/resources/compiler/run.py strict
```

The [driver](../../experiments/resources/compiler/strict.tw) uses an overlay with
the original [provider](../../experiments/resources/boot/provider.tw), a
[client](../../experiments/resources/boot/strict_input.tw) and imported
[helpers](../../experiments/resources/boot/strict_helpers.tw). Running the
client directly bypasses registration. The driver preserves bare blocks via
the earlier overlay helper, keeps the disposer available for specialization,
and inserts an ANF defer immediately after each direct acquisition in the
checked bodies. It records void temporaries for the defer and its call.
There is no cleanup cell, stale-alias map, loop fixed point or inferred
callee summary here. The provider still allocates validity state and
defer elimination can snapshot locals and duplicate exit code.

Both the optimized and defer-elimination-only guests checked this event sequence. Numbers
identify requested lengths. A plus acquires and a minus releases.

```text
+4 +5 read live live +6 live -6 expired +7 read +9 -9 expired +8 -8 -7 -5 read -4
```

* The direct forwarding factory delivers 4. Swapping the bindings for 4 and
  5 and saving a record alias leave the exit order intact.
* A cell retains 6 across a bare block. Its probe switches from live to
  expired. The unnamed argument 7 lasts to the enclosing exit.
* A deferred acquisition of 8 cleans up inside the deferred expression.
  An older deferred inspection still reads 4 between releases.
* The ordinary helper `hidden` returns `identity(provider.acquire(n))`.
  Its 9 expires **before delivery**. The caller's probe observes expiry.
  An ordinary return type alone cannot promise a live result.

Recompiling with only helper bodies edited gave these diagnostics.
The caller required no subsequent use to reveal a violation.

| Edit | Observed rejection |
| --- | --- |
| Reader disposes directly, through a function value or in a defer | `strict_helpers::read managed code cannot use provider::dispose` |
| Reader captures the argument in a closing closure or binds its dispose method | Same violation in the generated `read.fn1` body |
| Prefix helper calls reserve | `strict_helpers::policy managed code cannot use provider::reserve` |
| Prefix helper directly returns an acquisition | `strict_helpers::policy local acquisition expires at exit` |
| Reader binds acquire as a function value | `strict_helpers::read factory requires a direct call` |
| Registered wrapper returns a prefix of a new acquisition | `strict_helpers::fresh factory must directly return provider acquisition` |

The direct escape diagnostic is intentionally shallow. The `hidden` result
above is a counterexample to treating it as a guarantee. An implementation
edit can ruin the usability of a returned handle while preserving all
caller-owned acquisitions. To promise a live alias, a visible API would
need to specify a dependency and verify its origin. Otherwise keep checked
access even for an ordinary result whose type matches its input. Prefer
diagnosing definite mistakes and treating uncertain escapes as checked.

The pass checks selected specialized definitions by module name and a fixed
table of resolved fixture operations. It trusts initialization, the provider,
imports and the available set of function values. It does not validate all
uninstantiated definitions, hidden imports, raw memory access, callback
sources or confinement. A language implementation should reject privileged
references during resolution in every managed definition, point at the
source use rather than a generated function name, and require audited
provider exports. None of these experiments establishes a general verifier.

## Follow-up with fallible delivery

The same driver now also maps [delivery.open](../../experiments/resources/boot/delivery.tw)
to a private-in-the-trial finisher accepting the entire `Result<Region, Int>`.
The provider simulates failure before allocation for a zero request.
The driver inserts the same kind of defer as for a direct region. It knows
nothing about matching or `Result` layout. Only the finisher switches on
the tag at exit. The failure path has a no-op call and no disposal.

Both guest paths asserted these traces for propagated failure and success.

```text
+1 read read +2 -2 +3 -3 +4 -4 marker -1
+1 read read +2 -2 +3 -3 +4 +5 done -5 -4 marker -1
```

The first result was read twice **after** registering the marker.
Its release still came after the marker, proving registration preceded
either extraction. The loop exited via `continue` and `break`. The
discarded success 4 stayed live through the later call. Once that call
succeeded, 5 was released first. This is simpler than the baseline's
stored resize case because neither outcome can change an existing duty.
An Option opener is a prediction by analogy. No Option opener was compiled.

The `branch` control chose the outer size before opening and used a
separate allocation in each arm. Early return gave `+1 +3 read -3 -1`.
Fallthrough gave `+2 +4 read -4 read -2`. Editing the imported prefix
helper to `if n > 0 { provider.acquire(n) } else { r }` failed at
`strict_helpers::policy` with the same dying-local diagnostic as an
unconditional direct acquisition. No implicit promotion out of an arm
was needed.

## Retention edit

With the original query store, the driver edited only `read` to save
`fn() Void { r.probe() }` in a module cell before inspecting its argument.
Both versions passed the original lifetime assertions on both Wasm paths.
After the caller exited, `replay()` changed from `empty` to `expired`.
A guest argument selects the expected trace. The last reader captured
the unnamed 7, which still closed at its original exit. Contrast the
[unknown call](resource-permissive.md#change-only-the-imported-module)
for a similar retention edit and the rejected closing callback above.
