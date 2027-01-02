# A task as a lifetime owner

The [native SQLite stress test](task-owned-sqlite.md) follows this
model through connections, transactions, prepared statements and
cached execution leases; it separates lifetime from library protocol.

The follow-up direction for [#86](https://github.com/curist/twinkle/issues/86)
is to make the **task itself** the resource lifetime owner. Conceptually
the main program entry already runs in a root task. A short-lived child
task supplies a shorter resource lifetime; no separate first-class scope
is needed. The [earlier garden spike](resource-task-lifetimes.md)
demonstrated the supervision protocol on top of a separate explicit
scope. This follow-up tests what happens when the task is the only
lifetime abstraction exposed to the client.

## Candidate surface

Twinkle's ordinary values still have ordinary value semantics. An
identity-bearing task owns a release log; a handle to an external entity
references that entity, not its cleanup obligation. A freely copied
opaque registrar for a task is a view of the same task identity. It is
not a second scope, and need not depend on the task's result type `T`.
A provider may register new cleanup in it, but cannot cancel another
registration or close the task.

One possible runtime surface (illustrative only):

```tw
// Existing typed Task<T> handle for waiting on asynchronous work.
// Task.current() is a non-result-typed view of the same logical task.
parent := Task.current()
result := Task.run(fn() {
  local := try files.open(Task.current(), path)
  retained := try files.open(parent, another_path)
  // Return independent data; retained was registered in the parent.
  try local.read()
})
```

`Task.run` could be a convenient synchronous child-task operation,
with `try_run` or the existing await/try-await distinction for runtime
failure. The body forms an ordinary closure control-flow boundary:
`return` and `try` refer to that body, `break` and `continue` refer to
loops inside it, and ordinary blocks and function calls do not create
a resource lifetime. `defer` still belongs to a lexical block; our
resource protocol deliberately gives it no implicit place in the task's
release log. It is the **task completion** event that drains the log.

For ordinary synchronous resource-consuming code, the destination can
be the current task. A helper that creates resources for another task
receives that task's registrar explicitly. Moving an ordinary handle
through a function return, struct, closure, or task result neither
adopts nor keeps a resource alive. If the task ends, checked access to
its handle expires. A parent that wants its own fresh resource must
register it there from acquisition; there is no implicit transfer.

## Implemented library simulation

The [prototype](../../experiments/resources/destinations/task_owner.tw)
uses an opaque `Owner` explicitly threaded to a body in place of a
hypothetical `Task.current()`. It exposes `root`, `run`, `spawn`,
`on_release`, and provider operations taking the owner. It reuses
the previous library scope internally without exposing it to the caller.
This is proof with the existing runtime, not new Twinkle syntax,
production Task APIs, or a claim that production task cleanup exists.

```tw
task_owner.root(fn(root) {
  root.run(fn(child) {
    p := child.open_file(path, "child", events).unwrap()
    q := root.open_file(other_path, "parent", events).unwrap()
    (p.text().unwrap(), q)
  }).unwrap()
}).unwrap()
```

A real runtime would create the root implicitly; this simulation makes
it explicit. The `run` call pauses the parent until a supervised child
computes, joins its registered children and releases its own resources.
`spawn` creates a logical child in an asynchronous supervisor task,
which launches the worker task. The second raw task is needed here so
the supervisor survives the worker's trap. A synchronous `run`
uses its suspended caller as the supervisor, so it launches only one
raw worker task. A native runtime with the same lifetime and failure
semantics may be able to optimize the synchronous fast path without
scheduling another worker; that is a hypothesis, not measured here.

A child's completion is independent of whether the parent has awaited
its handle. Parent completion waits for all owned descendants before
releasing parent resources. The root acts the same way in the model.
On a task trap, the surviving supervisor still joins registered children
and drains cleanup. A recoverable result returned by a body is merely
a value and must not be conflated with runtime failure.

## Measured semantic cases

[Task owner cases](../../experiments/resources/destinations/task_owner_cases.tw)
assert the same results in Wasm and native programs using today's Task
runtime. The file example uses actual file contents loaded into a
manual Buffer, not an open descriptor. The earlier SQLite and C
provider trials address native handle protocols separately.

| Scenario | Asserted trace or outcome |
| --- | --- |
| Root and synchronous child's file buffers | `open-child open-parent helper-return child-defer free-child root-read free-parent`. A child-local handle expires before return to the parent; explicitly parent-registered file remains readable; copied text survives root completion. |
| Child returns a recoverable error, then child traps | `+1 +2 -2 +3 child-trap -3 parent-continues -1`. A nested Result remains a regular value; a trapped child releases locally and root keeps working. |
| Async child and synchronous grandchild | `+4 root-return +5 +6 -6 child-return -5 -4`. Root joins the child (and its descendants); result 42 survives and both handles expire. |
| Root worker traps with outstanding child | `+7 root-trap +8 child-finishes -8 -7`. Supervisor sees root failure, drains child then parent. |
| No implicit block lifetime; child cleans without awaiting | `+9 +10 child-end -10 root-continues -9`. Bare block's page remains live. Child releases before signaling the parent, without requiring parent await. Parent's page stays live until its own exit. |
| Retained owner | Registration and starting another child are rejected when root ends. |

## Cost of narrowing a lifetime with a task

[Benchmark entry](../../experiments/resources/destinations/task_owner_bench.tw)
compares a direct calculation, ordinary callback scope, raw scheduled
task, and the synchronous task-owner model. The work per iteration is
the same within each group. All cases run in the same logical root. They
return and sum independent results; checksums agreed between matching
workloads in every round. There is no trace logging in timed code.

- Empty: return the loop-dependent integer (5,000 timed operations).
- Buffer: allocate 64 bytes, register a deferred free, write/read one
  byte, return the byte (3,000 timed operations). The same provider
  function receives a release-registration callback in both cases.
- File: read the same 32 KiB ASCII file to a manually managed buffer,
  register its free, copy bytes and validate UTF-8 to return length
  (500 timed operations). The file is created once in a temp directory
  before measuring; this is a warm/page-cache read, not disk latency.

Each case has an untimed warmup (500, 300, or 50 operations, respectively),
then seven measured rounds, rotating the case order each round. A
monotonic stopwatch covers the entire loop, including child start,
wait, cleanup, and result transfer. Compilation and process startup
are excluded. The timing data are
[Wasm CSV](../../experiments/resources/destinations/measurements/task-owner-wasm-0.24.0.csv)
and [native CSV](../../experiments/resources/destinations/measurements/task-owner-native-0.24.0.csv).

Measured on a shared Linux x86_64 AMD EPYC 9V74 cloud machine, pinned
npm Twinkle 0.24.0 (not a new self-hosted compiler build), Node 26.15.1,
Zig 0.17.1, and the native build at `-O2`; reported
`Task.parallelism()` was 1 for Wasm and 9 native. These are warm local
measurements of the library simulation, **not** macOS timings, fixed
runtime guarantees, or a benchmark of a future Task.run intrinsic.

Median microseconds/operation (min–max across the seven rounds):

| Workload | Wasm/Node | Native |
| --- | ---: | ---: |
| Direct integer | 0.012 (0.008–0.019) | 0.002 (0.002–0.003) |
| Empty callback scope | 0.046 (0.026–0.630) | 0.020 (0.017–0.157) |
| Raw Task.spawn + await | 19.54 (13.34–28.34) | 0.449 (0.361–0.879) |
| Raw Task.spawn + try_await | 17.47 (14.37–31.75) | 0.719 (0.385–1.176) |
| Empty task-owned run | 20.59 (18.89–35.30) | 0.658 (0.215–5.629) |
| Scope, 64-byte buffer | 0.223 (0.091–0.369) | 0.067 (0.047–0.183) |
| Task-owned run, 64-byte buffer | 23.35 (13.42–52.01) | 1.093 (0.444–6.359) |
| Scope, 32 KiB file | 72.18 (39.93–97.25) | 58.40 (43.51–154.99) |
| Task-owned run, 32 KiB file | 100.80 (73.17–142.34) | 77.28 (56.80–113.56) |

The empty-task controls isolate the cost of the current scheduler and
recovery path from actual file work. At this granularity task creation
dominates tiny allocation work, by well over an order of magnitude
compared with a local callback on these runs. The very short direct
and scope loops can be optimized and are especially prone to noise;
the exact ratios are not universal. For the file workload, the ratio
of medians is about 1.40x Wasm and 1.32x native. There is substantial
spread and no isolation from shared-machine load, GC, JIT, or scheduler
variation; in particular the raw await/try_await ordering in Wasm is
not a meaningful comparative claim.

**Implication:** a task lifetime is attractive at a natural unit of
work (one operation/transaction/request), not as the default scheduled
subtask for every small C allocation. Related resources can share the
task's cleanup log, with retention until that task ends. Smaller
lifetimes are useful but the scheduler overhead matters on hot paths.
An optimized synchronous `Task.run` could give the same lifetime
boundary without the full scheduling cost; that possibility needs
runtime-level measurement rather than extrapolation from this library.

## Boundaries

The ownership state is private but the library's protocol is not
enforced. Only the body, or its synchronous child while the body waits,
writes the parent's log. Concurrent calls adding to a shared parent
registrar need a linearized register/seal protocol. A task's early
availability check cannot prove registration will succeed later.

The runtime still has to coordinate membership, cancellation, failure
propagation, and quiescence as in [#25](https://github.com/curist/twinkle/issues/25).
The prototype joins children even after failure, reports a failed child
again at owner exit even if its value was observed, and does not cancel
or provide timeouts. A child waiting on a failed parent could deadlock.
No claim is made about competing native reads and frees, hooks that
trap, partial initialization before registration, unstructured workers
outside this API, foreign callbacks, or process termination. Providers
must still establish pointer validity for the actual operation (not just
check a live flag), handle partial acquisitions and respect foreign
cleanup protocols. A runtime could implement cleanup for main without
spawning an actual extra root worker; the explicit root wrapper in the
spike is not a proposed overhead for all programs.

## Reproduce

From the repository root, with Node 26 and pinned npm Twinkle 0.24.0
on PATH, and the repository's supported Zig on PATH for native:

```sh
dir=experiments/resources/destinations
for file in task_owner task_owner_cases task_owner_bench; do
  twk lint "$dir/$file.tw"
done
twk run "$dir/task_owner_cases.tw"
twk run "$dir/task_owner_bench.tw" > /tmp/task-owner-wasm.csv
twk build "$dir/task_owner_cases.tw" --native --c-options -O2 -o /tmp/task-owner-cases
/tmp/task-owner-cases
twk build "$dir/task_owner_bench.tw" --native --c-options -O2 -o /tmp/task-owner-bench
/tmp/task-owner-bench > /tmp/task-owner-native.csv
```
