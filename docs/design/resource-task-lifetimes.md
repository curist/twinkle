# Managed lifetimes, like tasks

The [task-owned resources follow-up](task-owned-resources.md) tests the
refined direction in which the task itself is the lifetime owner. This
document records the earlier explicit garden experiment as a control.

The design direction for [#86](https://github.com/curist/twinkle/issues/86)
is a resource-management boundary independent of ordinary Twinkle value
semantics. A copied `Task<T>` refers to the same execution, not a second
execution; similarly a copied resource handle refers to the same managed
entity, and a copied registrar does not create another cleanup obligation.
The runtime or an audited provider owns that obligation, not any binding
or record that contains the handle. This suggests explicit destinations,
not special assignment, transfer, borrow, or implicit destructor rules.

[Eio's Switch](https://ocaml-multicore.github.io/eio/eio/Eio/Switch/)
combines lifetime accounting for fibers and resources. Twinkle need not
adopt its API wholesale. In the first experiment, the scope belongs to an
explicit callback, the body can use ordinary Twinkle, and resources can
safely expire despite reachable aliases (with checked access). Structured
tasks and cancellation remain a separate runtime design in
[#25](https://github.com/curist/twinkle/issues/25).

## Surface and control flow

The existing [explicit-scope prototype](resource-destinations.md) already
has this shape. A new compiler hook is not needed to express it:

```tw
scope.run(fn(s) {
  input := try file_buffer.open(s, path, "input", events)
  input.text()
})
```

- A helper that opens for the caller receives its registrar. A helper
  that opens for itself calls `scope.run`. Both are ordinary functions.
  The registrar allows additions but not release of any prior action.
- The scope drains its actions in reverse registration order. Copying or
  returning a handle does not extend the resource's life. An expired
  checked handle returns an error; an independent copied data value survives.
- A callback's `return` or failed `try` returns from the callback, not
  from its caller. Loops inside it have normal `break` and `continue`;
  a per-iteration scope can instead return an ordinary decision to the
  outer loop. No implicit scope is attached to any language construct.
- Ordinary `defer` belongs to its lexical block. It is not the group's
  cleanup log. An explicitly registered `s.on_exit` hook can interleave
  with resource releases. The baseline traces document both orders.
- A scope's acceptance check is advisory, not proof that a subsequent
  registration is safe in concurrent code. The provider must not expose
  a newly acquired handle before securing its cleanup obligation.

There is no requirement for `Scope` or `Resource` to be a language
contract. The existing library is the single-task control. A runtime
implementation could use opaque objects and explicit calls as Task does.

## A Task boundary is a useful supervisor

The extended [lifetime experiment](../../experiments/resources/destinations/lifetimes.tw)
uses `task_scope.run` and `Garden` in ordinary Twinkle, with no changes
to the production language or runtime. It is an experiment in the
supervision protocol, not a proposed final API.

```tw
result := task_scope.run(fn(g) {
  p := allocate(g.resources(), 3, events).unwrap()
  child := g.spawn(fn() { p.read() }).unwrap()
  child
})
```

The supervisor creates the group, runs the callback using
`Task.spawn(...).try_await()`, seals child registration when the
body finishes, joins all registered children, and finally drains resources.
The task value that escapes can still be awaited: its result outlives its
execution. A recoverable `Result` returned by the body remains an ordinary
value, not a task failure. The supervisor catches traps from the callback
or children, waits for other registered children to finish, and reports
the first failure (the body's takes priority). No cancellation is attempted.

This is not a proposal to create a task for every resource. The extra body
task gives the experiment a failure boundary using today's runtime, and
shows why a resource owner that survives a trapped callback is important.
A built-in supervisor could adopt the same lifetime protocol without the
extra task, if runtime recovery and cleanup semantics support that.

## Measured cases

The [file provider](../../experiments/resources/destinations/file_buffer.tw)
loads actual file bytes into a manually allocated `Buffer`, not a live OS
file descriptor. It wraps that raw storage with checked access, registers
free in the explicit destination, and exposes only copied text. The
existing [SQLite provider](resource-destinations.md#which-c-patterns-fit)
covers actual native connections, statements, and retained-pointer
protocols. The following cases use the new entry and assert event order.

| Case | Observed result |
| --- | --- |
| Caller-provided registrar and helper's own registrar | Helper-local defer runs on helper return. Caller-registered bytes remain readable; locally registered bytes are already freed. Both aliases of the caller handle are expired at outer exit; copied text survives. |
| Second file fails after the first acquired | Propagated error releases the first buffer; no second release. The alias saved before the failure is expired. |
| Unstructured child escapes the scope | `+1 body-return -1 child-expired`: an ordinary captured handle gives no ownership. Channel gating avoids a race with release in the control. |
| Explicit join inside the scope | `+2 child-read joined -2`: the child reads while live, with no new API. |
| Supervised group | `+3 body-return child-read -3`: the child returns its result before scope release. Re-awaiting its retained task returns 42; the page handle is expired. |
| Ordinary callback traps | `plain-trap`: an exit action registered through the callback library does not run when the same task traps; no raw allocation is used in this control. |
| Supervised body traps | `+4 body-trap child-finished -4`: the supervisor observes the body failure, lets the registered child finish, and frees the resource. The alias is expired and the body error is reported. |
| One child traps | `+5 child-trap sibling-finished -5`: the sibling finishes before release and the trap is reported. |
| Retained group past its exit | Both registrar acceptance and late child spawning are rejected. |
| Ordinary recoverable result | `+6 -6`: the body returns `.Err("recoverable")`, and the group's outer result is `.Ok(.Err("recoverable"))`. |

## Boundaries exposed by the spike

- Checked access is not by itself concurrency safety. A thread could read
  the raw pointer from the cell, be descheduled, and then dereference it
  after a release on another thread. Real native providers must pin
  operations, serialize unsafe access, or prove their users are quiescent.
- `Garden` and `Scope` are opaque but their state updates are a protocol
  limited to the single body task. The children in this test read already
  allocated pages and never add registrations or children. This restriction
  is a convention, not enforced by the prototype. The supervisor's child
  snapshot and release log are not safe under arbitrary concurrent
  registration and sealing. There is no evidence for worker publication,
  asynchronous foreign callbacks, or cancellation.
- Joining without cancellation can wait indefinitely for a child whose
  progress depended on the failed body. This is intentionally not a
  structured-concurrency implementation. Nor does the experiment promise
  that traps during cleanup run remaining hooks, that a trap during an
  acquisition before registration cleans it up, or that process exit
  runs anything.
- A managed runtime boundary needs visibility of group membership,
  failure and join rules, and a linearized register-or-reject operation.
  Providers still settle partial acquisition and enforce foreign
  protocols. An independent handle's lifetime is not inferred transitively
  through an ordinary record, container, or closure.
- The explicit-scope experiment therefore does not settle #25, and the
  older lexical and managed binding experiments remain useful controls.
  The direct group API is now the preferred direction; a compiler syntax
  extension would need a demonstrated benefit rather than being a premise.

## Reproduction

Checked with the repository's pinned npm compiler `@twinkle-lang/twinkle@0.24.0`,
Node 26.15.1, and Zig 0.17.1 on Linux x86_64, using the experiment source
from main commit `1a8ec89` plus this change. This is release-compiler
evidence, not a fresh self-hosted build of that commit.

```sh
dir=experiments/resources/destinations
# With Node 26 and the npm release compiler on PATH:
twk run "$dir/main.tw"
twk run "$dir/lifetimes.tw"
for file in file_buffer task_scope lifetimes; do
  twk lint "$dir/$file.tw"
done
# With the pinned supported Zig on PATH (automatic toolchain selection):
twk build "$dir/lifetimes.tw" --native --c-options -O2 -o /tmp/twinkle-resource-lifetimes
/tmp/twinkle-resource-lifetimes
twk build "$dir/main.tw" --native --c-options -O2 -o /tmp/twinkle-resource-baseline
/tmp/twinkle-resource-baseline
```

The Wasm and native runs measure event order and checked outcomes, not
throughput, allocator usage, or thread-race safety. The native SQLite
fixtures were not rerun here (the environment has no SQLite development
headers).
