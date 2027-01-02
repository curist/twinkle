# C FFI and task-owned resource lifetimes: native spike

Related: [#9: C libraries and cffi](https://github.com/curist/twinkle/issues/9),
[#25: structured concurrency](https://github.com/curist/twinkle/issues/25),
[#86: resource cleanup](https://github.com/curist/twinkle/issues/86), and the
earlier [managed task and resource lifetime experiment](resource-task-lifetimes.md).

## Where the abstractions fit

A C pointer is not an ordinary Twinkle resource handle. The current
[spec](../spec.md#functions-of-c), [C guide](../calling-c.md), and
[src/stdlib/cffi.tw](../../src/stdlib/cffi.tw) expose C pointers through
nominal opaque extern types, optional pointers, and `Address`. They also provide
copying conversions (`Address.bytes`, `bytes_until_zero`) and fixed-address
`Buffer` memory. The header check checks the C ABI, not ownership or pointer
retention. The `out` modifier tells the compiler where an output value is
written. The same is true of the proposed `Returned<T>` and `RoundTrip<T>`
described in the earlier [provider study](resource-providers.md): direction of
data flow is not a lifetime policy. The `c-libraries` branch mentioned by #9
is not present among the remote's current branches, so this spike does not
implement or validate those proposed types.

A native provider can instead register its cleanup with a **task owner**.
The application sees only the provider's opaque checked handle; the raw
C pointer, any retained backing storage, and release function are private.
Passing a handle to a child does not add a lifetime, and a normal helper
does not end a task's resources. A child that needs to create a resource
that outlives its own task can be given the parent's registration capability
explicitly. This registers with the destination from the outset rather
than moving ownership later.

The example uses a small `owner.run(fn(owner) { ... })` prototype, with the
program body represented by a root invocation and a nested invocation
representing a shorter-lived real Task. That is an implementation stand-in,
not a new language abstraction or a production `Task.current()` API. Each
invocation spawns the body, observes its result or trap via `try_await`,
then seals its owner and drains handlers. It assumes serial registration
and explicit joining in this example; the runtime would have to implement
the lifetime protocol, including structured membership and concurrent
registration.

## Native fixture

[experiments/resources/task-cffi](../../experiments/resources/task-cffi)
links a small C file with a real allocated `specimen` handle. It does not
use SQLite or depend on system library headers beyond the C standard library.
The C function returns a status and an output handle, exposes a borrowed byte
address, and can retain a caller-supplied pointer until its last read during
close. A C live-handle and close counter independently check disposal.

| Case | Native assertion |
| --- | --- |
| Helper opens in root owner | Handle remains live after helper returns; root eventually closes it. |
| Child opens into explicit parent owner | Joined child returns live handle; root closes it, with no transfer of ownership. |
| Child reads parent-owned handle | Parent joins child before release; copied bytes match the original 3 bytes, including NUL. |
| Short task owns its own handle | When the invocation completes its returned handle is expired, but copied vector still equals original bytes. |
| C returns nonzero status plus allocated output | Provider synchronously closes partially acquired handle; no later double-close. |
| C returns error plus null output | Provider returns error; no C close. |
| C retains a Twinkle-side Buffer | Last C read in close yields checksum 6; only then is the Buffer freed. |
| Parent owner already sealed | Provider rejects acquisition and never calls C. |
| Task traps after open and bind | Supervisor reports trap, closes C handle, frees retained data; saved handle is expired. |

Actual output on Linux x86-64, Node 24.24.0, release Twinkle 0.24.0
and Zig 0.17.1, with the native build at `-O2`:

```text
open open open retain close:6 free-buffer close:0 close:0
partial:1 close:0
open retain close:6 free-buffer
all native C FFI lifecycle assertions passed
```

The binary asserts live count zero and exact cumulative C close count five.
This test includes genuine native C calls; the release compiler's Node
`twk run` cannot execute C externs, so native compilation is the intended
entry point here.

```sh
cd experiments/resources/task-cffi
# With the pinned compiler and Zig on PATH:
twk check main.tw
twk lint main.tw owner.tw specimen.tw
twk fmt main.tw owner.tw specimen.tw --check
twk build main.tw --native --c-options -O2 -o /tmp/twinkle-cffi-probe
/tmp/twinkle-cffi-probe
```

## Provider contract, not FFI-wide automatic cleanup

The main design fit is replacing hand-placed `defer` for *whole native
resources* with registration on the current or explicitly supplied task.
The current C guide already recommends private opaque wrappers, a closed
flag in a Cell, and explicit lifecycle checks; the owner capability
removes the responsibility for final disposal from normal app code while
preserving those boundaries.

- Acquire and interpret C's result privately. The provider must know
  whether a partial result is owned, borrowed or an error sentinel. Register
  exactly once before publishing a handle, and release locally if registration
  is rejected. Atomic registration / acquisition failure behavior needs a
  runtime design; this prototype does not cover a trap occurring between the
  C allocation and registration, or a trap in a cleanup handler.
- Never expose borrowed addresses as managed values. Copy a valid C range
  immediately, before the next invalidating call and before cleanup (here
  that gives independent GC-managed bytes). Neither a C header nor
  `Address.bytes` checks that a reported byte count is valid. Merely
  attaching a raw address to a task does not make later dereferences safe.
- C may keep a pointer only under an explicit provider contract. The C
  argument for `String` is valid only during its call. If C retains an
  address, the provider owns fixed-address storage such as `Buffer` and
  releases it only after C stops using it, or requests C to copy input.
  The fixture pins one buffer and has a single release handler that first
  closes C (including its final read) and then frees that buffer.
  Exposing the Buffer itself would let ordinary callers free it too soon.
- Resource dependencies still matter. A statement must finalize before
  its database (or the provider refuses closing a busy database);
  registered children must settle before parent-owned resources are
  finalized. C ownership adoption/consumption is not inferred from an
  `out` parameter or from pointer identity; wrappers must implement
  every result's contract.
- Native tasks migrate between threads. A task owner is not an OS-thread
  owner. Thread-affine libraries need a dedicated thread/executor or a
  C-side shim that performs call sequences atomically, including destruction.
  In particular, the cleanup supervisor may be on a different thread.
  Real C pointers need serialization/pinning/in-flight operation accounting
  to prevent close versus read races. A `Cell` null-check is not sufficient.
  This fixture uses joined children, serial access and no foreign threads.
- Today's C backend forbids callbacks into Twinkle or its runtime.
  If C keeps callbacks or starts asynchronous work, a provider must arrange
  native unregister-and-drain before releasing dependent storage. Future
  supported callbacks must keep roots/addresses valid and define how task
  cancellation interacts with them. A task having returned does not prove
  that C's own work has stopped.

A trap in C itself may crash or corrupt the entire process; the
`Task.try_await` demonstration covers a **Twinkle body trap after
safe acquisition**, not arbitrary native faults. Cancellation, concurrent
registration, foreign callbacks and thread affinity were not tested.

**Conclusion:** routine C resources fit a task-owned lifecycle especially
well, because their destruction is already dictated by provider-specific C
contracts. Keep the FFI low-level; add managed ownership at the audited
provider/runtime boundary, not by reinterpreting FFI argument or result
syntax. The example doesn't justify a new lifetime type system or a generic
automatic destructor for every pointer.
