# Resource lifetime experiments

The [current design direction](../../docs/design/task-lifecycle.md) is
that the task is the lifetime owner, including the conceptual root
task. These fixtures are experimental library/provider models, not
production Task, Executor, CFFI, or Buffer APIs. No managed Buffer
variant is added. The existing manual Buffer and raw CFFI semantics
remain unchanged.

Fixtures deliberately preserve the different designs as controls.
Do not interpret earlier explicit scope, owner, or lexical
experiments as proposed parallel public APIs, or combine their
implementations into the production compiler.

## Experiment index

| Probe | Entry or folder | Evidence and reproduction |
| --- | --- | --- |
| Earlier explicit destination control | [destinations/main.tw](destinations/main.tw), [native.tw](destinations/native.tw), [manual.tw](destinations/manual.tw) | [Destination experiments](../../docs/design/resource-destinations.md) |
| Supervised resource cleanup with a separate explicit group | [destinations/lifetimes.tw](destinations/lifetimes.tw) | [Resource and task lifetime comparison](../../docs/design/resource-task-lifetimes.md) |
| Task as the only public lifetime owner | [destinations/task_owner_cases.tw](destinations/task_owner_cases.tw), [task_owner_bench.tw](destinations/task_owner_bench.tw) | [Task-only lifetime and timing](../../docs/design/task-owned-resources.md) |
| Real SQLite task lifetimes | [destinations/task_sqlite_cases.tw](destinations/task_sqlite_cases.tw) | [SQLite stress cases and provider protocols](../../docs/design/task-owned-sqlite.md) |
| Result-independent TaskContext, typed completion, register/seal and failure aggregation | [destinations/task_context_cases.tw](destinations/task_context_cases.tw) | [Candidate API and native failure cases](../../docs/design/task-context-api-sqlite.md) |
| Candidate API with real SQLite | [destinations/context_sqlite_cases.tw](destinations/context_sqlite_cases.tw) | [Cleanup failure, transaction outcome and busy close](../../docs/design/task-context-api-sqlite.md) |
| Actual C FFI | [task-cffi](task-cffi) | [Native resource provenance and retained pointers](../../docs/design/resource-task-cffi.md) |
| Actual raylib | [task-raylib](task-raylib) | [Render executor and scene/resource lifetime](../../docs/design/resource-task-raylib.md) |
| Candidate API and process-main-thread raylib executor | [task-api-main-render](task-api-main-render) | [Main-thread execution and acquisition publication](../../docs/design/resource-task-api-main-render.md) |

The earlier compiler, frontend, group, provider, and request
experiments in this directory remain available as historical controls;
see [scoped resource experiments](../../docs/design/resources.md).
The [Wasm measurement CSV](destinations/measurements/task-owner-wasm-0.24.0.csv)
and [native measurement CSV](destinations/measurements/task-owner-native-0.24.0.csv)
are retained as originally measured; see the timing document for
the toolchain, work units, and methodology.

## Quick verification

With the seed release Twinkle 0.24.0 and Node 26 on PATH, from the
repository root:

```sh
dir=experiments/resources/destinations
for entry in main lifetimes task_owner_cases task_context_cases; do
  twk run "$dir/$entry.tw"
done
twk check "$dir/task_owner_bench.tw"
```

Use each evidence document's native build instructions for its CFFI
and SQLite controls, and real raylib and process-main rendering
tests. SQLite needs an actual compatible development library;
raylib needs the matching native library and a supported graphics
display. The Linux experiments used Zig 0.17.1, SQLite 3.55.0 and
raylib 6.0; exact setup is in the individual documents. The
[negative capability test](task-api-main-render/negative.tw) is
intended to fail typechecking. Do not run it as a positive example.
The runtime and compiler are unchanged by these experiments.
