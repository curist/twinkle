# Stress the proposed Task API: native C FFI + real main-thread raylib

Related: [task resource lifetimes #86](https://github.com/curist/twinkle/issues/86),
[structured concurrency #25](https://github.com/curist/twinkle/issues/25),
[C libraries #9](https://github.com/curist/twinkle/issues/9),
[earlier C FFI cases](resource-task-cffi.md), and
[earlier raylib cases](resource-task-raylib.md).

This extends the earlier tests with **different API capabilities and real
new failure cases**, not another explicit scope abstraction.

## API being tested

The production proposal uses one logical task lifecycle, with a typed
completion handle `Task<T>`, a result-independent, registration-only
`TaskContext` obtained from `Task.current()`, and an unrelated
`Executor` capability for choosing where foreign operations run.
`Task.run` / `try_run` synchronously await a child. No value ownership
rules are introduced.

Today's compiler has no `Task.current()` or same-task trap recovery, so
[task.tw](../../experiments/resources/task-api-main-render/task.tw) exposes
a deliberately explicit callback stand-in:

```tw
start<T>(body: fn(TaskContext) T) Task<T>
run<T>(body: fn(TaskContext) T) T
try_run<T>(body: fn(TaskContext) T) T!String
TaskContext.on_release(action: fn() Void) Void!String
```

`start` returns an actual typed completion Task. A supervisor runs the body
as a Task, catches its trap, seals registrations, drains LIFO hooks (each
observed through a recovery Task), then produces the typed value or traps
with a reported failure. `run` / `try_run` join that completion handle,
so the caller never resumes before all releases have been attempted.
An escaped context cannot register after sealing. The same registrar type
works regardless of the body's result type. The separate native
`Executor` has no release-registration, join, or cancel operation.

The [negative Twinkle fixture](../../experiments/resources/task-api-main-render/negative.tw)
fails type checking, as intended:

```text
type `TaskContext` has no method `await`
type `Task<Int>` has no method `on_release`
```

Example (actual fixture API, abbreviated):

```tw
e := render.main_executor().unwrap()
task.run(fn(root) {
  window := e.open(root).unwrap()
  common := window.texture(root, 0).unwrap()
  completion: Task<Int> = task.start(fn(child) Int {
    asset := window.texture(child, 1).unwrap()
    // ... use asset ...
    42
  })
  _ := completion.await()
})
```

An explicit parent registrar passed into a child deliberately allows the
child to acquire directly for its parent; returning a child-owned asset as
an ordinary value does not extend its lifetime.

## Real process-main executor

The [earlier raylib spike](resource-task-raylib.md) routed operations
through a dedicated native pthread. It worked on Linux but GLFW's documented
[main-thread restrictions](https://www.glfw.org/docs/latest/intro.html#intro_thread_safety)
mean it is not a valid portable architecture. A logical Task may migrate
between OS threads and does not serve as a main-thread Executor.

In [main_executor.c](../../experiments/resources/task-api-main-render/native/main_executor.c)
the build renames only the generated native program entry with
`-Dmain=twinkle_spike_main`. The C fixture exports a true `main` symbol
using an assembly label (the native compiler preprocesses hand-written C
twice). That process entry runs a synchronous command dispatcher on the
actual process main OS thread; a pthread runs the generated Twinkle entry
and ordinary task runtime. Each native dispatcher request asserts both
`pthread_equal(pthread_self(), real_main)` and Linux
`gettid() == getpid()`. Graphics allocation, drawing, readback,
unloading and window destruction pass through the queue, including calls
from supervisor cleanup Tasks. No FFI callback into Twinkle is needed.

This ran real raylib 6.0/GLFW on Linux x86-64, hidden Xorg dummy display,
Mesa llvmpipe OpenGL. A complete frame bundles Begin/EndTextureMode plus
Begin/EndDrawing and verifies two actual render-target pixels. It is not
just a simulated executor. The process entry/adaptation is an isolated
Linux experiment, not an assertion that Twinkle's production runtime can
be embedded this way on macOS or other platforms. The main dispatcher
blocks waiting for requests when idle rather than running a full GUI
event loop. Program exit still terminates the process, so abandoned
supervisors / forced process exits are not covered.

## New provider-level acquisition and alias protocol

Previously, a provider could open a C resource, get its raw pointer, and
then trap before registering cleanup. Merely calling `on_release` after
a successful foreign result is not sufficient to close that window.

The [new provider](../../experiments/resources/task-api-main-render/render.tw)
first reserves an ordinary unique integer key and registers a release
for it while no C resource exists, then invokes C. C maps the key to the
newly allocated window/texture/render target **on the main executor before
returning**. The release refers to the key, not to a later Twinkle value.
A nonexistent key releases as a no-op. This avoids a raw pointer
crossing the FFI and covers a Twinkle trap even before its checked handle
is published.

For partial C failure (a deliberate failure mode of the test shim after
a real GPU allocation), the provider eagerly drops that key and returns
an ordinary recoverable error while the task is still active. The
eventual registered hook consequently does nothing. The genuine raylib
missing-file path is also tested separately.

The asset manager's replacement is performed in one native dispatcher
command: reserve the new asset, leave the old alive on failure, and on
success replace the keyed registry entry with a new generation and drop
the previous allocation. Raw IDs never enter app code; a stale handle's
generation is rejected inside the main executor even if Twinkle traps
after C commits the replacement but before publishing the new handle.
No stale raw pointer is ever dereferenced in the stale-frame probe.

This is a provider transaction, not an inference about pointer direction
or a promise that arbitrary C calls are abort-safe. It depends on native
registration committed before returning, the executor remaining available
through cleanup, idempotent removal, and the provider's release semantics.

## Actual result

Pinned Twinkle 0.24.0, Node 24.24.0, Zig 0.17.1, official raylib 6.0 Linux
amd64 build, native -O2, same software-rendered setup as the earlier spike.
The actual fixture output, excluding intentional missing-file warnings:

```text
pre-registration: unpublished window closed on true main thread
pre-registration: trap after C load reclaimed unpublished texture
partial output: eager release, later hook idempotent
cleanup trap: after -> failure -> before -> native release
replace: failed load keeps old; commit+trap invalidates stale alias
assets released=23 frames=16 peak=5
main-thread checks=117 dispatched=118
all TaskContext/completion/Executor assertions passed
```

Counter reads themselves dispatch commands, so the final two counters
are sampled sequentially rather than representing the same instant.
Every command asserts real main-thread identity before executing.

Additional assertions: a typed completion returns 42 only once its child's
asset is expired; four scene Tasks each render three frames then release
their texture and render target, leaving the parent's common texture
alive; a scene load error releases prior acquisitions; a trapped release
hook does not prevent older LIFO hooks or upcoming native cleanup; an
explicitly parent-registered child acquisition remains live until root
completion; root closes with exactly 23 app-asset releases, no live
assets/window, and root-held aliases and registration context rejected
after completion. A render pass is still protocol, not a Task lifetime.

## Limits and necessary production guarantees

- No new compiler or runtime code. There is no real implicit
  `Task.current()` here: explicit callback injection is an approximation.
  The nesting adds supervisor/body and per-hook recovery Tasks; it does
  not measure the cost of a production cleanup implementation. It is not
  a same-logical-task recoverable call.
- Registration and unique key allocation in the Twinkle prototype are
  serial; concurrent registration, structured child membership,
  cancellation, cleanup failure aggregation, and cleanup deadlines
  remain runtime design work. The supervisor reports body failure first;
  otherwise the first cleanup trap in reverse-registration order. It
  waits for every hook it starts, but a never-completing hook could hang.
- Native registry lookup, replacement and graphics release are serialized
  on the main executor, not validated by an unsynchronized raw-pointer
  null check. This test does not establish general concurrency safety
  for arbitrary providers, nor does it implement event pumping or
  executor cancellation/close races. A real executor must survive until
  all its dependent release work has completed; it cannot itself shut
  down just because its owning computation returned.
- The partial-error mode really allocates a raylib texture then returns
  failure, but this is synthetic provider behavior, **not** a claim
  that raylib's ordinary LoadTexture does so. C crashes and native
  asynchronous writes outside the registry are not recoverable using
  Task traps. SQLite, actual audio device/callbacks, macOS, and
  non-Linux main-thread identity were not tested in this fixture.

## Reproduction

Source: [experiments/resources/task-api-main-render](../../experiments/resources/task-api-main-render).
Use the official [raylib 6.0 release](https://github.com/raysan5/raylib/releases/tag/6.0)
Linux amd64 archive unpacked outside the repository. Set `RAYLIB` to the
absolute folder containing `include` and `lib`; put the npm Twinkle 0.24.0
and Zig 0.17.1 tools on PATH.

```sh
cd experiments/resources/task-api-main-render
twk fmt main.tw task.tw render.tw negative.tw --check
twk check main.tw
twk lint main.tw task.tw render.tw
# Expected to fail (checks capability separation).
twk check negative.tw
twk build main.tw --native --system x86_64-linux-gnu \
  --c-options "-O2 -Dmain=twinkle_spike_main -I$RAYLIB/include -L$RAYLIB/lib -Wl,-rpath,$RAYLIB/lib" \
  -o /tmp/task-api-main-render
LIBGL_ALWAYS_SOFTWARE=1 /tmp/task-api-main-render
```

Run on a supported Linux X11 display; Xvfb may be suitable if installed.
The measured environment used a private Xorg dummy display. The explicit
glibc target is required by the official raylib dynamic library.

**Conclusion:** the API separation is meaningful. TaskContext supplies
lifetime authority only; Task<T> supplies completion; Executor supplies
main-thread execution. A provider can close the acquisition-before-registration
gap with pre-registration plus a committed native key, and prevent stale
native access with generation-aware executor registry operations. Neither
requires adding move semantics to ordinary Twinkle values.
