# Runtime uniqueness for in-place vector updates

**Status: adopted on 2026-12-26 by the owner's decision.** Whether a vector is updated in place is decided at run time, and
the analysis that proved it at compile time is deleted. The type alone decides how a vector is stored. AWFY runs at the
speed it had with the analysis, and the compiler builds itself in about a quarter of the time. Accepted with it: `permute` takes about 3x
of what it took, records in recursion 2.2x, and more code for local optimizations than was planned.

The document keeps the order in which the steps were done, on the branch `spike/runtime-uniqueness`. "Today" and `main` in
its tables mean the compiler with the analysis. Two spikes tried the check and flat storage as a run-time state. The third and fourth steps let
the type decide the storage, for `Int` and `Bool`, then `Float` and `Byte`. The fifth deleted the analysis. The sixth recovered speed with three
small local optimizations, the seventh gave flat vectors room to grow, the eighth fills new vectors without a builder, and the ninth builds
strings in the same way.

What comes next:

- Small records as fields, see the last section. Not built. `Option` and `Result` do travel as their parts, see
  [values-in-parts.md](../design/values-in-parts.md).

## Goal

Equivalent forms of a program should cost about the same: inline or through a helper,
flat or nested in a record, direct call or closure. Today an update is made in place
only where the compiler proves ownership. Anywhere else, every write copies a path.

The end goal is to **remove the majority of the sound-uniqueness analysis and keep similar
performance**, with a check at run time in its place. As one more layer on top of the
analysis, the check is not worth having.

The spike decides whether that is possible. It deletes nothing itself: it runs with the
static proofs switched off to show what their removal would cost. Removal follows as its
own plan once the result is accepted.

## Decision under test

[sound-uniqueness/architecture.md](sound-uniqueness/architecture.md) lists as non-goals
"No runtime uniqueness flags or refcounts" and "No speculative runtime 'maybe shared' COW
decision". This spec tested that choice. With the adoption both were dropped there.

Why revisit it: the static approach was pushed as far as it would go, and each new shape
of code needed more analysis. Whether a write copies then depends on what the optimizer
recognizes, which a user cannot predict. With a check at run time it depends mostly on
whether the program kept another reference to the value. That is expected to be smaller
and easier to reason about; the spike has to show it.

The "in-place updates that do not depend on style" task in
`live-bugs-and-awfy-patterns.md` has the same
goal by static means and is replaced by this.

## Evidence

In a probe program, the generated code of an inline `xs[i] = v` loop calls
`rt_arr__set_in_place_i64`. The same update through a record helper, or on a vector in a
nested record, calls the persistent `rt_arr__set` on a boxed vector. The inline form ran
several times faster.

Two costs are mixed in that gap: copying the path, and boxing the elements. This work
addresses only the first. The spike must measure them apart.

## Design

An `owned` state that defaults to **not owned**. A write goes in place only if everything
from the vector's header to the written slot is owned; otherwise it copies what is not
owned, and the copy is owned. There are no counts and no decrements: Wasm GC frees memory,
and a stale "not owned" costs a copy, never a wrong answer.

- **Header.** Mutable state on `PVec`, covering the root and the tail separately, because
  a write to one leaves the other shared with the previous version.
- **Nodes.** A mask of owned children on `VecInternal`. A copied node starts with none
  owned except the child just copied. Leaves are bare arrays, so their parent holds the bit.
- **Aliasing.** A use that may keep or write the vector while the variable is still live
  clears its ownership. A last use moves it.
- **Borrowing.** Reads do not clear ownership. A call to a function that only reads its
  parameter must not either, or `xs[i] = f(xs, i)` would copy on every write. This needs a
  small summary per function. Unknown and indirect callees count as keeping it.
- **Structure sharing in the runtime.** Operations whose result shares nodes with an
  argument (`slice`, `concat`, `push`, `drop_last`, builders) must clear that argument's
  ownership of them. Otherwise a later write shows through the result.
- **Records.** Aliasing a record aliases the vectors in it. `g.cells[i] = v` moves `cells`
  out and back, which is only valid when `g` itself is not aliased.
- **Everything else.** A vector read out of a container, enum, cell, closure, global,
  task or host call counts as not owned.

What stays static is a small analysis within one function: last uses, and vectors created
and updated locally. It saves a check, and is not needed to avoid a copy. Flat mutable
storage (`MutVec`) is the open question, because it is chosen at compile time and relies
on ownership proofs. The spike must show how much speed depends on it, and whether the
local analysis is enough to select it.

### Why not a reference count

A count would notice when an alias goes away; this state does not. A value that was
aliased briefly costs one copy of each path written later, and is then in place again.
Avoiding that copy takes decrements at every exit, on traps and suspended tasks, and
through the children of each dropped value, on top of the garbage collector.

The cost stays small unless the alias is created again on every iteration. Ordinary code
does that:

```tw
for i in 0..n {
  t := v.append(i) // used briefly
  v[i] = t.len()
}
```

`t` is a new vector that shares nodes with `v`, so each `append` clears the ownership of
what they share, and the next write copies its path again.

### What static analysis is for

It keeps ownership from being cleared by an alias that is only temporary. When unsure, it
clears, and the program pays for a copy. A wrong claim that a use only borrows still
corrupts values, so each rule must be simple enough to check by hand.

| Alias | Handling |
|---|---|
| Last use of the variable | Move. In the spike. |
| Argument to a function that only reads it | Borrow, by function summary. In the spike. |
| Local alias, or a result that shares nodes, that never escapes and is dead before the next write to either name | Could be a borrow. Deferred. |
| Stored in a container or closure that is later dropped | Clears. Its last reference is not known statically. |
| Argument to an unknown function | Clears. |

Add the deferred rule only if measurements show real programs paying for those copies.
Adding one more case at a time is how the present analysis grew.

## Scope of the spike

`Vector<Int>` as a local, a parameter and a record field, including where it is stored
boxed. The boot compiler only, behind an environment switch, off by default.

Not in scope: nested vectors, `Dict`, in-place record shells, flat storage, stage0, and
deleting existing analysis. The mechanism on the vector does not depend on the element
type; `Vector<Vector<T>>` adds marking of elements and is the next step if this one passes.

## Correctness

A missed alias silently corrupts a value, so this comes before any timing.

- **Always-copy mode.** The switch has a setting in which the check always answers "not
  owned". Programs must print the same in both modes.
- **Aliasing fixtures**, with printed values, written before the implementation: old
  version kept, closure capture, two record fields, record copied then updated, a helper
  returning its parameter, `slice` / `concat` / `push` then a write to either side, loops
  and branches, tasks.
- The boot test suite passes with the switch off and on.

## Measurements

Same machine and session, repeated, with medians and spread, comparing off, always-copy
and on.

| Case | Question |
|---|---|
| Inline loop | Does the static path keep its speed? |
| Record helper, nested record, indirect call | Is the gap closed, and what does boxing leave? |
| Snapshot, then many writes | Is a path copied once instead of on every write? |
| Read-only helper called between writes | Does borrowing hold? |
| A short-lived result sharing nodes, made on every iteration (`t := v.append(i)`) | How much does the deferred local borrow rule matter? |
| Old versions kept, few writes | What does the bookkeeping cost? |
| All of the above and AWFY, with the static proofs off and the check on | What would removing the analysis cost, and which pass is each loss due to? |
| Read-heavy program, AWFY, the compiler building itself | Is there a regression? |

## Exit criteria

Proposed thresholds, to be confirmed or changed before the result is judged.

**Continue** if all hold:

- no difference in output between modes, and no failing aliasing fixture;
- the helper, nested, indirect and snapshot cases are at least twice as fast;
- read-heavy programs and the compiler are at most 5% slower;
- with the static proofs off, AWFY stays within 10% of today overall, and each larger loss
  on a single benchmark is traced to a pass worth keeping or to the limited scope of the
  spike;
- the report sorts the existing passes into remove, reduce and keep, and the majority of
  the analysis falls under remove.

**Stop** if marking needs whole-program ownership facts of the kind it is meant to
replace, or if the gap turns out to be mostly boxing. In that case the work belongs to
representation, and this document records why.

## Progress

- [x] Aliasing fixtures and benchmark, with a baseline
- [x] Ownership state on headers and nodes, always-copy mode
- [x] Clearing on aliasing, and borrowed parameters
- [x] Vectors in record fields
- [x] Measurements, including with the static proofs off
- [x] Recommendation, with each existing pass sorted into remove, reduce or keep

## Findings

### Recommendation

**Do not remove the analysis on the strength of this check.** The check does what it was
designed for: the forms that copied a path on every write are about ten times faster, with
no wrong value found. But it cannot replace what the analysis is mostly used for today,
which is choosing flat storage for a vector that is updated inside a helper. Without that,
AWFY is 1.42x slower, against a limit of 1.10x, and keeping it keeps the analysis.

Neither stop condition of this spec applies, but two of the continue conditions fail, so
the plan as written should not go on. The question that decides whether it can be taken up
again is about storage: can a helper such as `fn bubble(arr) { … arr }` get flat storage
without a proof that its caller gave up the vector? One untested idea is to copy the
parameter into flat storage on entry when the function loops over it. That needs no
ownership, but it costs a copy per call, which suits `bubble` and not `permute`, whose
`swap` is called for every exchange.

### What was built

`TWINKLE_RUNTIME_OWNERSHIP=on` or `copy` (always copy); off when unset.

- `codegen/runtime/owned_vec.tw` adds the state and `set_owned` / `retire`.
- `backend/runtime_ownership.tw` inserts them. It uses liveness and alias classes within a
  function. Its only fact across functions is one bit per parameter: whether it is ever
  more than read.
- `TWINKLE_STATIC_SKIP` turns off single static passes: `region`, `call`, `param`,
  `builder`, `vector`, `dict`, `record`.

With the switch unset, generated code differs from before only in the function numbers in
debug names.

A fresh vector is not owned, so the first write to each part copies it once.

### Results

Medians in ms, with the range over runs. "Today" is static passes on, check off.

Update forms, 5 runs:

| Case | Today | Always copy | Check on | Check on, no static passes |
|---|---|---|---|---|
| Inline loop | 6.5 [6.3-6.8] | 7.0 | 6.4 [6.3-6.5] | 7.3 [6.8-7.6] |
| Inline loop, stored boxed | 12.0 [11.9-12.7] | 13.6 | 12.0 [11.9-13.0] | 13.7 [12.4-14.8] |
| Record helper | 148 [134-169] | 148 | 12.5 [12.4-12.9] | 14.1 [13.1-15.2] |
| Nested record | 148 [117-155] | 124 | 14.7 [14.5-16.5] | 15.3 [14.4-17.2] |
| Indirect call | 147 [121-150] | 146 | 13.2 [12.9-13.3] | 13.1 [12.5-14.2] |
| Snapshot, then many writes | 74.7 [73.2-80.0] | 75.3 | 8.0 [7.5-8.5] | 8.2 [7.8-9.3] |
| Read-only helper between writes | 835 [813-859] | 841 | 845 [817-855] | 851 [841-859] |
| Old versions kept, few writes | 46.9 [40.3-49.4] | 42.2 | 43.6 [40.2-49.8] | 47.3 [39.8-48.4] |
| Append, then write | 91.1 [86.6-97.2] | 96.8 | 90.3 [89.6-94.8] | 91.3 [89.6-99.7] |
| Same, without the append | 3.3 [3.3-3.6] | 3.4 | 3.4 [3.3-3.4] | 3.9 [3.7-4.5] |
| Same, without the write | 13.3 [12.9-14.6] | 14.3 | 13.5 [13.1-13.5] | 13.2 [13.0-15.3] |
| Read-heavy | 26.0 [23.0-34.9] | 23.8 | 22.9 [22.7-23.6] | 23.5 [22.9-25.5] |

The gap was path copying, not boxing. Boxing explains the step from 6.5 to 12 ms; path
copying the step from 12 to 148.

*Read-only helper* does not answer its question. The vector is stored unboxed and the
helper takes it boxed, so every call converts all of it, today as well. That cost is large
and exists without this work. A separate probe keeps the vector boxed in a record field and
passes it to a reading helper before each write. It takes about 28 ms with the check and
107 ms without, and its loop contains no `retire`, so borrowing holds.

AWFY, ratio to today, all 17 benchmarks in the geometric mean:

| Setting | Geometric mean | Losses above 10% |
|---|---|---|
| Check on, static passes on (5 runs) | 0.95x | `storage` 1.12x |
| Check on, only the local flat-storage and builder passes (3 runs) | **1.42x** | `bubble` 18.8x, `sieve` 6.9x, `permute` 6.7x, `bounce` 1.17x, `storage` 1.17x |
| Check on, only the builder pass (3 runs) | 1.99x | as above, and `bubble_direct` 14.6x, `sieve_direct` 9.4x, `queens` 1.21x |
| Check off, only the local flat-storage and builder passes (3 runs) | 2.21x | `bubble` 98x, `sieve` 44x, `permute` 15.5x, `bounce` 9.0x, `queens` 1.17x |

`nbody` runs in 0.4x of its time with the check on. Without `bubble`, `sieve` and `permute`
the second row would be 0.94x.

The compiler building itself, 8 interleaved runs per setting: 32.7 s [29.8-43.2] today,
34.8 s [29.4-36.8] always copy, 34.1 s [30.1-37.0] with the check, 34.4 s [29.3-48.0] with
the check and only the local passes. The medians differ by up to 6%, but comparing runs
made next to each other gives 0.98x to 0.99x. Another session kept the machine busy, so
this shows no slowdown and does not prove there is none.

### What each loss is due to

- `bubble`, `sieve`, `permute`: flat storage across calls. Removing the `call` and `param`
  passes alone, or `variant_specialize` alone, costs 8x to 32x on each, with every other
  pass on. `bubble_direct` and `sieve_direct` are the same programs without the helper and
  lose nothing, because the local pass handles them.
- `bubble_direct`, `sieve_direct`: the local flat-storage pass, which uses no ownership
  facts. An owned tree is still 9 to 15 times slower than a flat array here, so the check
  cannot make up for storage.
- `storage`: the larger header. It allocates many small vectors, and the loss is there in
  always-copy mode with the static passes on.
- `bounce`: not isolated. The check recovers most of its 9x.

The runs with one pass removed at a time were disturbed by other work on the machine.
Only the losses of several times are used here; smaller ones say nothing.

### What the switch-off measurement does not show

- `TWINKLE_MUTABLE_PRODUCE=0` disables only the in-place decisions for vector writes, dict
  writes and record updates. Flat storage, builders and specialization stay on. The rows
  above use `TWINKLE_STATIC_SKIP` and `TWINKLE_VARIANT_SPECIALIZE=0` instead.
- AWFY hardly uses `Dict`, so it says little about the in-place dict decisions.
- Skipped passes do not produce results, but parts of the analysis may still run. The
  compile time saved by removing it was not measured.

### Short-lived append

`append` copies a tail that has room, so only the tree stays shared and only its ownership
is cleared. A full tail becomes a leaf of the result, and then both are cleared.

The case runs in 90 ms with or without the check. Its two halves cost 3.4 and 13.5 ms, so
the deferred local borrow rule could make it about five times faster at best. It is no
slower than today.

### Correctness

- No difference in printed values between off, always-copy and on, with static passes on or
  off: the new fixture `vector_versions.tw`, every program in both `sound_uniqueness`
  fixture directories, and AWFY and benchmark checksums.
- Random aliasing programs agree in all modes, and random `concat` / `slice` / `drop_last`
  / `append` programs also agree with a separate model of the values. These generators are
  not in the repository.
- Taking out any one rule of the ownership pass makes the fixture or the random programs
  fail. This found that vectors in globals had no test; the fixture now covers them.
- The compiler built in each mode reaches a fixed point and emits the same bytes as today's.
- The boot suite passes with the switch off. **With `on` four tests fail, and with `copy`
  one of the same four.** All four look for a call named `rt_arr__set` in the generated
  code, which is now `set_owned`; none checks a value. They are left failing.

### Exit criteria

| Continue if | Result |
|---|---|
| No output difference, no failing aliasing fixture | Met. The four failing tests above check code shape. |
| Helper, nested, indirect and snapshot at least twice as fast | Met, by 9x to 12x. |
| Read-heavy programs and the compiler at most 5% slower | Read-heavy: met. Compiler: no slowdown found, but the noise is wider than the 5% limit. |
| Static proofs off: AWFY within 10%, larger losses traced | **Not met**: 1.42x. The large losses are traced; `bounce` is not. |
| Majority of the analysis falls under remove | **Not met.** See below. |

| Stop if | Result |
|---|---|
| Marking needs whole-program ownership facts | Does not apply. One read-only bit per parameter is enough. |
| The gap is mostly boxing | Does not apply. |

### Existing passes

Lines are of the file, to show scale.

| Pass | Sorted | Evidence |
|---|---|---|
| In-place vector writes, part of `mutable_produce` (1.4k) | Remove | The check matches it on every update form, and brings `bounce` from 9x to 1.17x. |
| In-place dict writes and record updates, rest of `mutable_produce` | Keep for now | Out of scope: nothing here replaces them. AWFY and the compiler lost little without them, so whether they earn their place deserves its own test. |
| `mutvec_region` (0.9k) | Keep | 9x to 15x on the direct benchmarks. Local, needs no ownership. |
| `mutvec_call_*`, `mutvec_param_*`, `mutvec_aggregate_*`, `mutvec_propagate` (7.3k) | Keep | 7x to 19x on `bubble`, `sieve`, `permute`. The four parts were not separated. |
| `variant_specialize` (0.9k) | Keep | The passes above are built on its result. |
| `ownership`, `summary`, `param_shares`, `cfg`, `ownership_verdicts` (15.5k) | Keep, perhaps reduce | They feed the two rows above. How much only vector writes need was not determined. |
| Builder regions | Keep | Different purpose; not affected. |

The only part that can go is a fraction of `mutable_produce`. Against that, the check adds
about 1.9k lines.

## Follow-up: flat storage at run time

The spike left one question: can a vector stay flat across a call without a proof? A
vector without a root already keeps all its elements in the tail. If the tail may have any
length, flat becomes a state of the vector. A last use hands it on unchanged, and a write
goes in place while it is owned.

`examples/performance/compiler/flat_storage/bench.mjs` on `spike/runtime-uniqueness` tests
this in hand-written Wasm GC. **It measures a model, not the compiler.** Ratios are of the
fastest runs, over three repetitions, because the machine was busy.

| Case | Proven flat | Owned tree | Flat at run time |
|---|---|---|---|
| `bubble` in a helper | 1x | 11-14x | 2.2-2.3x |
| `sieve`, writes in a helper | 1x | 5.7-6.5x | 1.2-1.3x |

`permute` has six elements and never becomes a tree, so flat storage is not what it needs.
Against proven flat, unboxed elements without the state record take 1.6x, with the record
2.0-2.1x, and boxed elements with the record 3.3-4.1x. Its loss is boxing and allocation.

Reading a tree costs no more that could be seen. The branch on the root takes the place of
the present one on the length.

### Writing a shared flat vector

| Case, against the owned tree | Convert to a tree | Copy flat |
|---|---|---|
| `bubble` after one share | 1.1-1.3x | 0.2x |
| Snapshot, then write all | 1.2x | 0.25x |
| Share before every write, 100 elements | 0.8-1.0x | 0.8-1.1x |
| The same, 1000 | 0.7-1.2x | 5-7x |
| The same, 10000 | 1.0x | 28-29x |
| The same, 100000 | 0.9-1.0x | 65-72x |

Converting is the safe rule. It must rewrite the shared header itself, which no program can
observe. Otherwise writing repeatedly to one old version would convert it every time.
Copying flat is faster when many writes follow, but the cost of a bad guess grows with the
length. It suits only vectors of about a hundred elements.

### What it means

Putting these ratios for the three benchmarks into the AWFY result gives about 1.05x to
1.08x. In the real compiler the tree lost up to twice as much as in this model; allowing
for that gives about 1.15x. The limit is 1.10x, so this is **promising and not settled**.

Not covered: append and spare capacity, `slice` and `concat` on flat vectors, element types
other than `Int`, and code size from the wider inline paths.

## Second spike: flat storage in the compiler

**Status:** Done, on `spike/runtime-uniqueness`. It works and is much faster in most forms, but
not every criterion holds. See the findings below.

Build the design above into the compiler, behind the same kind of switch, to decide
whether the analysis can go. It is only worth adopting if the result is **simpler** than
what it replaces, at similar or better performance.

Scope: `Vector<Int>` and `Vector<Bool>` (`sieve` needs the second), stored unboxed in
record fields too, because `permute` loses to boxing. Every operation must accept a flat
vector; one without a flat path may convert it to a tree first. A shared flat vector that
is written becomes a tree, unless it is short. Other element types, nested vectors and
`Dict` stay as they are, and nothing existing is deleted.

"Static passes off" means without in-place vector decisions, flat storage across calls and
variant specialization. The local flat-storage pass and the builders stay on, since they
need no ownership facts.

**Early gate.** With flat `Vector<Int>` working and static passes off, `bubble` must be at
most 4x slower than today. The owned tree was 18.8x. If it is not, stop and say why.

**Adopt** if all hold:

- no difference in output between modes, and the test suite passes apart from tests that
  only look for a function name;
- static passes off: AWFY at most 1.10x of today overall, and every single loss above 1.5x
  explained;
- the record helper, nested record, indirect call and snapshot forms stay at least twice
  as fast as today;
- sharing before every write is at most 1.5x slower than today, at every length;
- reading trees, and the compiler building itself, are at most 5% slower, measured on a
  quiet machine;
- the code that could then be removed clearly outweighs the code added.

**Stop** if any of these fails for a reason that belongs to the design. The analysis then
stays, and the ownership check alone becomes a separate decision.

- [x] Flat `Vector<Int>`, and the early gate
- [x] `Vector<Bool>`
- [x] Unboxed vectors in record fields
- [x] Measurements and recommendation

### Findings of the second spike

**Recommendation: do not adopt it as it stands.** Flat storage as a run-time state gives
the right output and makes most forms of an update cost the same, which was the goal. Two
criteria fail, one was not measured, and the ownership analysis itself would stay:

- Reading a tree is 1.6x slower at a place in the code that also reads flat vectors. This
  comes with the design: one read now serves two layouts, and V8 leaves out the one it has
  not seen by the time it optimizes. By the rule above that means **stop**. Whether this
  case matters enough to stop for is a decision for the reader, not a measurement.
- A new vector that is shared and then written once is up to 1.65x slower at one length.
- What could go is the flat storage *across calls*, about 8,200 lines, and only once
  `Float` and `Byte` vectors have the same state. `ownership`, `summary`, `param_shares` and
  `cfg`, about 14,800 lines, must stay for `Dict` and record decisions.

If it is taken further, the first three things to settle are the mixed reads, `Float` and
`Byte`, and the grouping rule described under "What the losses are due to".

#### What was built

`TWINKLE_RUNTIME_OWNERSHIP=flat` turns it on, and `flat_copy` is the same but never writes in
place. With the switch off the generated code is the same as before both spikes, apart from
the numbers in function names.

- **State.** A vector is flat when its root is null; the tail then has exactly as many
  elements as the vector. Flat and owned is one value of the ownership word, so generated
  code writes in place after one comparison and a range check.
- **Sharing.** The first write to a shared flat vector longer than 64 elements makes it a
  tree in its own header. A shorter one is copied.
- **Creation.** Builders, `Vector.make` and the end of a local flat region make flat vectors.
- **Append** has no spare capacity: past 32 elements it makes a tree. The append rows of the
  benchmark are unchanged from today.
- **Bare elements.** `vector_storage.tw` puts all places that exchange a vector into one
  group: variables, parameters, results, captures, record fields and enum payloads. A
  group is stored bare unless some member needs the boxed form. It replaces the typed
  parameter analysis and the eligibility part of routing while the switch is on.

#### Results

Fastest-to-slowest range in brackets, medians otherwise. Today is the compiler from before
the first spike. "Flat" has the static passes off as defined above, with `Dict` and record
decisions on. The variants ran interleaved. The load average was 4 to 7, because another
session kept using the machine.

| Early gate, AWFY (ms) | Today | Flat | Ratio |
| --- | --- | --- | --- |
| `bubble` | 21.4 [21.0-43.4] | 36.8 [36.4-39.4] | 1.72x (gate: 4x) |
| `sieve` | 0.8 [0.7-1.7] | 1.1 [1.0-1.7] | 1.50x |
| `permute` | 85.2 [83.0-225.7] | 269.7 [267.3-272.9] | 3.17x |
| `permute_mut` | 96.5 [95.8-222.1] | 118.5 [111.9-122.4] | 1.23x |
| `bounce` | 228 [224-371] | 263 [258-265] | 1.15x |
| `storage` | 1002 [774-2815] | 1107 [870-1185] | 1.10x |
| `queens` | 243 [240-568] | 216 [212-224] | 0.89x |
| `nbody` | 90.6 [86.4-261.7] | 34.4 [34.1-35.1] | 0.38x |
| all, geometric mean | | | **1.08x** |

The mean depends on `nbody`, whose `Float` fields are now stored bare. Without it the mean is
1.15x. Leaving out `Dict` and record decisions as well gives 1.08x too. With all static passes
on, flat gives 0.97x.

| Update form (ms) | Today | Flat | Ratio |
| --- | --- | --- | --- |
| inline loop | 6.3 [6.3-6.3] | 0.9 [0.9-0.9] | 0.15x |
| record helper | 135.6 [132.3-136.7] | 1.5 [1.5-1.5] | 0.01x |
| nested record | 129.2 [124.3-130.3] | 3.3 [3.3-3.4] | 0.03x |
| indirect call (boxed) | 135.4 [132.5-135.4] | 12.5 [12.3-12.7] | 0.09x |
| snapshot, then writes | 68.1 [67.9-68.2] | 7.1 [6.9-7.1] | 0.10x |
| append, then write | 79.4 [78.0-80.8] | 79.7 [78.2-80.0] | 1.00x |
| append only | 11.9 [11.7-12.0] | 12.1 [11.8-12.3] | 1.02x |
| mostly reads | 22.4 [22.0-23.0] | 3.1 [3.0-3.1] | 0.14x |

| By length, ratio to today | 4-32 | 33-64 | 65-200 | 1000-1100 | 10000-100000 |
| --- | --- | --- | --- | --- | --- |
| the version before each write is kept | 0.86-1.00x | 0.40-0.75x | 1.06-1.20x | 1.03-1.11x | 0.99-1.07x |
| every write starts from one old version | 0.89-0.96x | 0.37-0.68x | 1.07-1.14x | 1.00-1.06x | 1.01-1.05x |
| new vector, shared, written once | 0.93-1.07x | 0.95-1.11x | 1.34-1.42x | 1.43-**1.65x** | 1.09-1.19x |
| read a flat vector | 0.43x | | 0.27x | 0.23x | 0.06-0.09x |
| read a tree, where only trees are read | | | 0.78x | 0.79x | 0.37-0.47x |
| read a tree, where flat ones came first | | | **1.62x** | **1.69x** | 0.49-0.76x |

#### What the losses are due to

- **`permute`.** Today every record around the vector disappears: the whole recursion runs on
  a flat buffer that is proven safe across the calls. With flat storage it allocates two
  records per round and checks each access. The vector never loses its ownership. The gain
  today depends on the exact form: the same recursion written with a plain loop and
  indexed writes takes 192 ms today and 50 ms with flat storage.
- **`bubble` and `sieve`.** The same proof across calls is replaced by a comparison and
  reading the header on every access.
- **Trees where flat vectors came first.** A program that reads only trees is faster than
  today, so the walk itself is not slower. Moving the check into the called function
  helped at one length, did nothing at another, and slowed `bubble`, so it was dropped.
- **One boxed use boxes a whole group.** If one caller of a shared constructor puts its
  vector into a container, a stored closure or a function value, every vector from that
  constructor is boxed, anywhere in the program. An inline loop then took 11.9 ms against 6.3
  today, and append 1.4x to 1.9x as long. The benchmark had exactly this shape at first; each
  form now has its own constructor. The speed of a loop can thus still depend on
  unrelated code, which is the kind of surprise the spike set out to remove.
- **`Float` and `Byte` vectors** have no flat state yet. A `Float` vector passed through a helper
  took 4.0 ms against 0.2 today, about 25x. In a record field it was faster than today.

#### Correctness

- The compiler builds itself to a fixed point with the switch off, `on`, `flat`, `flat` without
  static passes, and `flat_copy`. Each of those compilers emits today's bytes.
- The test suite passes with the switch off. `copy` and `on` fail only the tests known
  from the first spike.
- With `flat` the suite stops early, because some tests end the whole run when they do not
  find a call by its name. In a scratch copy without those stops 21 tests fail. They look for a
  function name, for a given form of a vector, or for a line of the audit table; none
  compares what a program prints. Those tests would have to be rewritten on adoption.
- All single-file fixtures and examples print the same in every mode, apart from timings.
  When an index is out of range, the message and trace match today's, or today's for the
  same code without the static passes.
- Random programs that alias and resize vectors agree in seven modes.
- Taking out any one rule of the ownership pass is caught by a fixture, except the
  one about other live names of a consumed vector, which only the random programs catch.

Defects found and fixed on the way: `Vector.get` and Bool `append` on bare vectors were
rejected by the backend verifier, the modes of the first spike asked for functions that only
flat storage has, and planning failed on a closure with the wrong number of captures.

**A defect in the bootstrap compiler, not fixed.** The Rust stage0 took a constant of one
module (`-1`) for one of another (`rt_BITS`, 5). The compiler it built emitted wrong shifts for
vectors longer than 64 elements, so programs printed wrong values. The code here avoids the
constant. Any new module constant can meet the same defect.

#### Criteria

| Criterion | Result |
| --- | --- |
| Early gate: `bubble` at most 4x | met, 1.72x |
| No output difference; suite passes apart from tests that look for a name | met for output; 21 tests need new expectations, some on the form of a vector and not on a name |
| AWFY at most 1.10x, losses above 1.5x explained | met, 1.08x; 1.15x without `nbody` |
| Record helper, nested record, indirect call, snapshot at least twice as fast | met, 10x or more |
| Sharing before every write at most 1.5x at every length | met for repeated writes, at most 1.20x; **not met** for a new vector written once, 1.65x at 1100 elements |
| Reading trees at most 5% slower | **not met**: 1.6x where the code reads flat vectors too; faster than today otherwise |
| Compiler building itself at most 5% slower | not measured: the machine was never quiet. Two disturbed rounds gave 31.3 and 28.9 s today, 31.7 and 32.6 s flat, 34.0 and 30.7 s flat without static passes. Flat was slower in both, by 1% to 13%, so this may well fail |
| Removable code clearly outweighs added code | met only with `Float` and `Byte` covered: about 3,900 lines added by both spikes, about 10,100 removable |

#### Existing passes

| Pass | Lines | If adopted | Evidence |
| --- | --- | --- | --- |
| `mutvec_call_*`, `mutvec_param_*`, `mutvec_aggregate_*`, `mutvec_propagate` | 7,331 | remove, after `Float` and `Byte` have the state | off in the AWFY and form results; 25x loss for a `Float` parameter until then |
| `typed_param_abi` | 853 | remove | not used with flat storage; only `prepare` imports it |
| eligibility part of `route_typed_vec` | about 1,900 | remove | replaced by `vector_storage.tw` for every element type |
| `variant_specialize`, `variant_route` | 936 | not decided | off in the results, but it also serves `Dict` and records, which were hardly measured |
| vector part of `mutable_produce`, `ownership_verdicts` | part of 2,160 | reduce | vector decisions are off in the results |
| `ownership`, `summary`, `param_shares`, `cfg` | 14,755 | keep | `mutable_produce` decides `Dict` and record updates from them |
| `mutvec_region`, builder regions, `mutvec_repr` | about 2,850 | keep | local, need no ownership facts, and stayed on throughout |

#### What was not tested

- The compiler building itself on a quiet machine, and how much memory flat storage uses.
- `Dict`-heavy programs without variant specialization. One small test was too noisy to use.
- Wasm engines other than V8.

## What the ownership core earns

The second spike kept `ownership`, `summary`, `param_shares` and `cfg` because `Dict` and
record updates are decided from them. This measures what those decisions are worth.
Compared: today; flat storage with the core in use; and flat storage without it, so
without `Dict` and record decisions and variant specialization as well. The generated code
was checked to differ as intended. The machine was loaded, so ratios are of the fastest
of several interleaved runs, and small ones mean little.

**`Dict`: next to nothing.** `boot/bench/dict_record_updates_bench.tw` builds, counts,
passes through helpers and records, and keeps snapshots. Without in-place writes these take
0.97x to 1.09x of today, and inserting with removing 1.27x. Building 200000 keys is equal,
and overwriting in a dict of 100000 is faster without them. The reason is in the runtime:
`rt_dict__set_in_place` calls the copying `node_set` and reuses only the small header. The
proof is made, and then hardly used.

**Records: real, but small in absolute terms.**

| Case | Without record decisions |
|---|---|
| Record in a loop | 6.3x |
| Record through a helper | 4.9x |
| Record in recursion | 2.2x |
| Nested record | 1.4x |
| Records in a vector | 1.0x |

The first is about 2.5 ns for each update, the price of a small allocation. It shows where a
loop does nothing else.

**Real programs do not notice.** On AWFY, flat storage is at 1.11x of today with the core and
1.12x without it, leaving out `smoke`, which takes no measurable time. Only `queens` moves,
from 0.78x to 0.86x. Both are slightly above the limit of 1.10x; the earlier run gave 1.08x.
The compiler built without `Dict` and record decisions builds itself in the same time
(63.1 s of processor time against 63.9 s).

**The analysis costs half of the compile time.** The compiler building itself, in pairs run
side by side:

| | Today | Without the core |
|---|---|---|
| First pair, elapsed / processor | 65.9 / 52.4 s | 45.8 / 28.3 s |
| Second pair | 33.8 / 45.7 s | 15.2 / 23.3 s |

The second pair's "today" is the compiler built without `Dict` and record decisions, which
runs at the same speed. The right column includes the passes both spikes added. This also
settles the criterion on the compiler building itself, which could not be measured before:
with the analysis gone it is much faster, not up to 5% slower.

### What changes

The core need not stay for `Dict`, and for records its gain is confined to small loops. The
reason given above for keeping it no longer holds, so its lines move from keep to
**remove, if flat storage is adopted**. That is about 28,000 lines with the passes that
only consume its facts, counted by file and not tried by deleting them.

Still open before adoption:

- one boxed use boxes every vector from the same constructor;
- `Float` and `Byte` vectors need the flat state;
- reading trees in code that also reads flat vectors, and a new vector shared and written
  once, still miss their limits;
- records updated in tight loops: accept the loss, or reuse them by a rule within one
  function.

## Third step: storage decided by the type alone

**Status:** Done, on `spike/runtime-uniqueness`. The rule holds; findings below.

The direction is to adopt flat storage and then remove the static analysis. The boxing
problem comes first, because it could still sink the design: one vector kept in a container,
a closure or a function value boxes every vector from the same constructor.

Rule to try first: **`Vector<Int>` and `Vector<Bool>` are always unboxed**, in locals,
parameters, fields, containers, closures and generic code. After monomorphization the
element type is known where a vector is used. Where it is not, as in the runtime and at
the host boundary, the value itself says which struct it is. This should replace the pass
that chooses the storage, not add to it.

**Continue** if all hold:

- whether a vector is kept in a container, closure or function value does not change the
  code generated for any other function that uses vectors of that type;
- the update forms of the second spike keep their speed when they share a constructor with
  a vector that is kept in a container;
- no conversion of a whole vector on storing it, reading it back or calling a function;
- programs that keep vectors in containers take at most 1.2x of today, and AWFY does not
  get worse than flat storage is now;
- output is the same in every mode;
- the compiler gets smaller, counting what the rule makes unnecessary.

**Stop** if it needs whole-vector conversions on ordinary paths, or another analysis of the
whole program.

### Findings of the third step

**The rule holds. Recommendation: continue**, with `Float` and `Byte` next. `Vector<Int>`
and `Vector<Bool>` have one form everywhere and nothing on an ordinary path converts them.
One criterion is met only in part: the compiler gets smaller once `Float` and `Byte` follow
the same rule, not before.

#### Why vectors were boxed, and what each place needed

| Place | Why it boxed | Now |
| --- | --- | --- |
| Containers, `Cell`, channels, tasks, function values, generic enum payloads | the helpers that store into an `anyref` converted first, and those that read cast to the boxed struct | stored as they are; the reader's type names the struct |
| Closure captures | already stored as they are; the closure's arguments and result were not | as above |
| Globals, record fields, results | the layout of a vector type was always the boxed struct | the layout follows the element type |
| `slice`, `concat`, `drop_last`, `append` to an uneven tree, continuing a builder | existed for boxed vectors only | typed copies, made from the boxed ones by replacing the names of the element array and the vector struct (`retype.tw`) |
| `sort`, `Dict.keys`, the positions given to `gather` | took or returned boxed vectors | typed forms |
| Comparing values inside containers | compared elements of boxed vectors only | tests for the typed structs, and a loop for each |
| Generic code | none is left after monomorphization; the operation chosen was still the boxed one | `typed_vector_ops.tw` replaces it, looking at the type of one operand and nothing else |
| Exported library functions | the host reads and builds boxed vectors | see below |

Nothing in this list needed a whole-program analysis.

#### Remaining whole-vector conversions

- **Host boundary of a library**, where a vector becomes an array of host values anyway: once
  boxed on the way in and out. `Int` and `Bool` vectors cannot be passed to extern functions,
  today or now.
- None elsewhere. The backend verifier now rejects a conversion between the two forms of
  these vectors, and the generated code of AWFY, the fixtures, the container benchmark
  and the compiler calls none.

Two costs that are not conversions but look alike: a flat vector longer than 64 elements still
becomes a tree in its own header when it is cut, joined, or written while shared; and `Dict.keys`
copies the keys into a new vector, as it does today.

#### Results

All static passes that use ownership facts are off for flat storage, `Dict` and record decisions
included. "Before" is flat storage as the second spike left it. Median, with the range in
brackets; ratios are to today.

| Vectors kept in containers (ms) | Today | Before | By type | Ratio |
| --- | --- | --- | --- | --- |
| read a grid | 9.4 [9.3-10.1] | 9.4 | 5.6 [5.5-5.8] | 0.59x |
| read a grid by rows | 10.2 [9.9-10.8] | 10.1 | 2.5 [2.5-2.7] | 0.25x |
| write a grid | 63.6 [56.3-69.7] | 61.4 | 39.1 [38.6-43.7] | 0.62x |
| take a row, write it, put it back | 12.6 [12.4-15.2] | 12.7 | 9.2 [9.0-10.3] | 0.73x |
| game of life | 15.5 [14.9-16.6] | 36.7 | 9.5 [9.4-10.4] | 0.62x |
| group into a `Dict` | 25.8 [24.3-27.2] | 26.0 | 22.0 [21.8-25.3] | 0.85x |
| read groups | 24.3 [23.9-26.1] | 23.8 | 22.8 [22.5-29.3] | 0.94x |
| adjacency lists | 35.0 [34.6-38.0] | 35.6 | 24.0 [23.7-38.0] | 0.69x |
| sort groups | 3.4 [3.2-3.6] | 3.4 | 1.7 [1.7-1.9] | 0.50x |
| cut rows and join them | 66.9 [66.3-73.0] | 37.4 | 51.9 [50.7-56.7] | 0.78x |
| compare grids | 4.2 [4.1-4.3] | 4.2 | 0.7 [0.7-0.9] | 0.18x |
| records in a vector | 52.9 [51.6-60.3] | 52.6 | 29.4 [29.1-36.0] | 0.56x |
| captured by closures | 5.9 [5.8-11.8] | 3.2 | 3.2 [3.1-3.8] | 0.54x |

| Update forms sharing one constructor (ms) | Today | Before | By type | Own constructors, by type |
| --- | --- | --- | --- | --- |
| inline loop | 6.4 [6.2-7.1] | 12.5 | 0.9 [0.9-0.9] | 0.9 |
| record helper | 136.5 [126.2-156.1] | 12.9 | 2.1 [2.1-5.5] | 2.1 |
| nested record | 125.0 [121.1-141.7] | 14.3 | 3.3 [3.3-5.4] | 3.3 |
| indirect call | 129.0 [125.3-174.6] | 12.1 | 2.1 [2.0-2.2] | 2.1 |
| snapshot, then writes | 70.8 [67.7-81.5] | 12.3 | 7.2 [7.1-13.4] | 7.1 |
| append, then write | 82.9 [78.5-97.2] | 122.7 | 81.5 [78.9-113.1] | 79.3 |
| append only | 12.6 [11.7-17.3] | 22.3 | 11.8 [11.3-17.9] | 11.3 |
| mostly reads | 22.4 [22.1-34.6] | 22.1 | 2.6 [2.6-4.5] | 3.1 |

**AWFY: 1.07x of today, against 1.09x before** (geometric mean of medians, seven runs, load
average 5 to 11). A first set of nine runs under a load of 15 to 20 gave 1.16x and 1.07x, with ranges
of a factor of two or more. What settles it is the code: `bounce`, `storage`, `json`, `permute` and
`nbody` have the same instructions before and after, and the rest differ in the shape of
unused locals or have fewer instructions. The losses against today stay those of the
second spike: `permute` 3.05x, `bubble` 1.83x, `sieve` 1.49x.

**The compiler building itself: not measured.** Other work kept disturbing the runs. The two or
three runs of each took 36 to 69 s compiled as today, 31 to 41 s with flat storage before,
and 35 to 56 s by type, which says nothing about a difference.

#### Correctness

- The compiler builds itself to a fixed point with the switch off, `on`, `flat`, `flat` without
  static passes, and `flat_copy`, and each of those compilers emits today's bytes. With the
  switch off, generated code is unchanged for the 69 programs compared.
- The suite passes with the switch off. Compiled with flat storage and without static passes, and
  then run, it passes too, without the five tests of `dict_builder_shapes`: they call a test-only
  runtime function that takes boxed vectors, which the verifier rejects. Running the suite with
  the switch on for the programs it compiles still needs new expectations, as found in the second
  spike.
- `vector_containers.tw` keeps vectors in each kind of value, reads them back, updates, compares,
  prints and iterates them. All fixtures and examples print the same in every mode, apart
  from timings and the trap text discussed in the second spike.
- Random programs agree in eight modes: aliasing, resizing, and `containers.py`, which is new and
  checks `Int` and `Bool` vectors in vectors, dicts, enums, records and closures against a model.
- `independence.py` compares the code of a program with and without unrelated code that keeps a
  vector somewhere. Before, 22 of its cases changed other functions; now none does.
- A library with vector parameters and results, nested in vectors, records and dicts, gives the
  host the same values with the switch off, `flat` and `flat_copy`.

No wrong value was found. Two defects showed up as rejected programs while building this: the
operation on a vector bound by a pattern was not replaced, and a record field kept the wrong
ownership shape. The bootstrap compiler builds this branch; it does not specialize some
functions that the self-hosted one does, before these changes as well.

#### Criteria

| Criterion | Result |
| --- | --- |
| Keeping a vector does not change other functions | met: 0 of the cases, 22 before |
| Update forms keep their speed with a shared constructor | met: the same as with constructors of their own |
| No whole-vector conversion on storing, reading back or calling | met; the verifier enforces it |
| Container programs at most 1.2x of today, AWFY not worse than flat storage | met: 0.18x to 0.94x; AWFY 1.07x against 1.09x |
| Output the same in every mode | met |
| The compiler gets smaller, counting what the rule makes unnecessary | **not met for `Int` and `Bool` alone**; expected to be met with `Float` and `Byte`, see below |

Neither stop condition applies.

#### Code

This step adds about 1,170 lines net to the compiler, of which about 450 are runtime operations for
flat vectors, 200 the choice of operation and 180 the retyping. For `Int` and `Bool` vectors it
makes `vector_storage.tw` (519 lines) and all of `route_typed_vec` (2,954) unnecessary with the
switch on: neither finds anything left to do for them. Both files stay for `Float` and `Byte`.
Of `route_typed_vec`, the second spike had already counted about 1,900 lines as removable, so
what the rule adds to that is about 1,050 lines and `vector_storage.tw`, together some 1,570
against the 1,170 added. This is counted, not tried by deleting.

**`Float` and `Byte`** are not covered at almost no cost, so they are left for next. They need the
ownership word in their headers, `set`, `append` and the in-place forms, which the generic
runtime family can generate, and a decision for the byte operations on strings, which take the
boxed form today. Containers, closures and comparison would then need nothing new.

#### What was not tested

- `Float` and `Byte` under this rule, and engines other than V8.
- How much memory is used, and compile time on a quiet machine.

## Fourth step: `Float` and `Byte` vectors

**Status:** Done, on `spike/runtime-uniqueness`. The rule holds for every unboxed element type, and
the passes that choose storage are not needed with it. One observable difference remains, for
`NaN`; findings below.

Give `Vector<Float>` and `Vector<Byte>` what `Int` and `Bool` vectors have: one unboxed form
everywhere, decided by the type alone, with ownership and flat storage as run-time state. This is
what makes `vector_storage.tw` and `route_typed_vec` unnecessary, so it decides whether the
compiler gets smaller.

`Float` comes first, since it should need only what the generic runtime family can generate.
`Byte` needs a decision first: string and byte operations take boxed vectors today. List each of
them, and what it would take to accept the unboxed form, before changing any.

Continue if all of these hold:

- Keeping a `Float` or `Byte` vector somewhere does not change the code of other functions.
- The update forms on `Float` and `Byte` vectors cost about what they do on `Int` vectors, and none
  is slower than today by more than 1.2x.
- No ordinary path converts a whole vector between forms, string operations included. Making a
  string from bytes, or bytes from a string, copies once, as it does today.
- Programs heavy in strings and bytes take at most 1.2x of today, and AWFY is no worse than after
  the third step.
- Output is the same in every mode, `NaN` and negative zero included.
- With the switch on, `vector_storage.tw` and `route_typed_vec` find nothing left to do. Show this
  by leaving both out of the pipeline in that mode, not by counting.

Stop and report if `Byte` needs two forms of the vector to coexist, or another whole-program
analysis. `Float` can be kept without `Byte`; say what would then have to stay.

No existing analysis is deleted in this step, and the switch stays off by default. Deleting the
analysis on the spike branch, to replace the counted figures with real ones, comes after it.

### Where byte vectors come from and go to

Listed before anything was changed for `Byte`. "Host array" is the flat `$Array` of boxed values
that every import and the JS bridge use; it is not a vector. (Bytes have come to cross as a packed
array since, see [vector-byte-buffer-interop.md](vector-byte-buffer-interop.md).)

| Place | Today | Needed for the unboxed form |
|---|---|---|
| `String.utf8_bytes` | string to host array, one element at a time, then `from_array` | Copy the string into a byte leaf (both are arrays of `i8`), and make that the flat vector |
| `String.from_utf8` | `to_array`, then a check and a copy that read the host array | The same check and copy reading a byte leaf. A flat vector has that leaf already; a tree is copied into one |
| `extern` parameter `Vector<Byte>` (`fs.write_bytes`, `stdout`/`stderr` `write_bytes`, `proc.run_wasm`, user externs) | `to_array` at the call | A `to_array` that reads a byte leaf |
| `extern` result `Vector<Byte>` (`stdin.read_chunk`, `read_timeout`, user externs) | `from_array` at the call | A `from_array` that fills a byte leaf |
| `extern` result `Result<Vector<Byte>, String>` (`fs.read_bytes`) | `from_read_file_result` changes the payload to a `PVec`; a generated helper builds the `Result` | The same with the other `from_array`; the helper names the type of the payload |
| Library exports, both ways (`__lib_vec_to_array`, `__lib_vec_from_array`), and closures handed to JS | Boxed | The per-family forms that `Int` and `Bool` use. JS picks one by element type |
| `Vector` operations and indexing, `collect`, literals, `Dict<Byte, _>.keys`, equality, `Channel`, `Task`, `Cell`, generic code | Boxed, or typed where the analysis allows it | Generated for the family, as for `Int`. Leaves are packed, so reads must be `array.get_u` |
| `Vector<String>.join` in the prelude, `lib.json`, `@std.crypto`, `@std.buffer` `from_bytes`/`to_bytes`, the compiler's own Wasm writer | Twinkle code over the operations above | Nothing |
| `String.get`, `slice`, `from_byte`, `from_char_code`, `builder_*`, `from_mem`, buffer loads and stores | Take or return single bytes or strings | Nothing |
| Builtins `host_read_file`, `host_write_bytes`, `host_stdin_read_*`, `host_stdout_write_bytes`, `host_run_wasm` | Older form of the externs; no source name leads to them | Nothing |

Every place knows from its type that it has a byte vector, so each can be decided by itself. No
operation needs both forms of the vector, and none needs to know about the rest of the program.
`Byte` can therefore go ahead.

### Findings

#### What changed

- `Float` needed an entry in the family tables and nothing hand-written: the ownership word, `set`,
  `append`, the in-place forms, flat state, `sort`, cutting and joining all come from the family or
  from retyping the boxed code. The places that named `Int` and `Bool` now go through the family.
- `Byte` needed the same entry, reads that do not extend the sign of a packed element, and the
  conversions in the list above. A string now becomes a flat vector by one bulk copy. Reading a
  string from bytes checks and copies the leaf of a flat vector directly; from a tree it copies
  twice, as it does today.
- The arrays given to and taken from a host are made straight from the unboxed vector, for `Int` and
  `Bool` in library exports as well. The two conversions through a boxed vector that the third step
  had left there are gone.

#### The pipeline without the storage passes

In flat mode, `prepare.tw` no longer calls `vector_storage.tw`, `route_typed_vec`, `typed_param_abi`
or `tailify`. Nothing in them is still needed for code generation:

- The compiler, the fixtures, the examples, AWFY and the benchmarks compile and pass.
- The code is the same as with the passes in 74 of 76 programs compared, the compiler included. In
  the other two, `tailify` had written a `return` where there is now a branch to the end of the
  function.
- What is left of `route_typed_vec` is one record type, `SwappedSetSite`, which
  `typed_vector_ops.tw` uses to report the updates it chose. It would move there.

The switch-off path still uses all four passes, so deleting them means making flat storage the only
one.

#### `NaN` in vectors that share content

Two vectors that hold a `NaN` at the same place can compare differently than today:

| Expression, with `a` holding a `NaN` | Today | Flat |
| --- | --- | --- |
| `a == a`, or a copy of `a` that was not updated | true | true |
| `a == b`, built separately | false | false |
| `a == a.append(x).drop_last()`, or `a` after an update that restored it | true | false |

Today an element that both vectors share is one box, and `==` accepts a box as equal to itself.
Unboxed elements have no identity, so they compare as numbers.

Today's answer is not a fixed one either. It is false when both vectors happen to be stored unboxed.
In this program the result of `r == s` changes from false to true when an unrelated `keep := [r.xs]`
is added at the end:

```tw
type R = .{ xs: Vector<Float>, k: Int }
r := R.{ xs: with_a_nan, k: 1 }
s := bump(r)      // changes `k` and changes it back
println("${r == s}")
```

The `Eq` contract in `docs/contracts.md` already covers this. `nan == nan` is false, a value compared
with itself *may* skip its parts, and programs should not rely on either result. Both answers are
within it, so this is a change in what some programs print, not a broken promise.

With the type alone deciding, the answer no longer depends on other code. Matching today for all
programs is not possible without boxes. Leaving `NaN` out, no difference was found; the bits of
`NaN`, negative zero and subnormal elements are kept.

#### Results

All static passes that use ownership facts are off for flat storage. Median, with the range in
brackets. Ratios are to today, on the same machine in interleaved runs.

`boot/bench/vector_element_types_bench.tw` runs the same loops for each type, on 10,000 elements.
Five runs, load average 13 falling to 9:

| Form (ms) | `Int` today | `Int` flat | `Float` today | `Float` flat | `Byte` today | `Byte` flat |
| --- | --- | --- | --- | --- | --- | --- |
| inline loop | 7.3 | 1.1 [1.1-1.1] | 18.5 | 1.1 [1.1-1.7] | 10.2 | 1.1 [1.1-3.2] |
| record helper | 153.1 | 2.1 [2.1-5.2] | 129.7 | 2.1 [2.0-3.7] | 119.4 | 2.0 [2.0-2.2] |
| nested record | 161.0 | 3.4 [3.2-7.3] | 187.1 | 3.7 [3.2-4.4] | 116.0 | 5.8 [3.2-9.6] |
| indirect call | 149.1 | 2.7 [2.6-3.5] | 143.6 | 2.6 [2.6-2.8] | 94.9 | 2.6 [2.5-2.7] |
| snapshot, then writes | 79.4 | 9.3 [7.6-13.6] | 174.3 | 7.9 [7.7-13.7] | 88.3 | 7.8 [7.3-11.9] |
| append, then write | 86.6 | 96.4 [81.3-152.5] | 172.3 | 97.2 [84.7-137.3] | 120.3 | 76.6 [74.5-122.1] |
| mostly reads | 27.1 | 3.1 [3.1-6.3] | 27.8 | 3.1 [3.1-6.0] | 27.2 | 3.1 [3.1-5.8] |
| append in a helper | 3.0 | 3.1 [2.3-3.2] | 2.8 | 2.4 [2.3-3.2] | 2.8 | 2.1 [2.1-7.0] |

After the third step the forms without an append took 12 to 25 ms for `Float` and `Byte`. The worst
case against today is `Int` with an append before each write, 1.11x with overlapping ranges.

`boot/bench/string_bytes_bench.tw`, seven runs, load average 7 to 8:

| Case (ms) | Today | After the third step | Now | Ratio |
| --- | --- | --- | --- | --- |
| to bytes and back | 81.4 [79.7-84.8] | 80.0 | 4.0 [3.9-4.0] | 0.05x |
| short strings | 11.9 [11.8-12.2] | 12.1 | 9.5 [9.4-9.6] | 0.80x |
| scan bytes | 38.4 [37.9-40.7] | 38.5 | 2.5 [2.5-2.6] | 0.07x |
| rebuild a string byte by byte | 80.9 [80.1-83.3] | 81.6 | 34.0 [33.7-34.5] | 0.42x |
| lexer with bytes in a record | 36.0 [35.7-40.2] | 38.4 | 4.5 [4.4-5.2] | 0.12x |
| cut and join | 49.1 [48.2-64.9] | 48.6 | 41.8 [41.3-42.3] | 0.85x |
| join strings | 116.4 [115.2-122.9] | 119.6 | 89.7 [89.0-90.5] | 0.77x |
| base64 | 27.8 [27.1-32.1] | 27.6 | 12.9 [12.5-13.8] | 0.46x |
| SHA-256 | 25.4 [25.1-31.1] | 25.7 | 8.2 [8.1-8.7] | 0.32x |

**Containers** (`Int` and `Bool`): 0.48x of today, the same as after the third step.

**AWFY: unchanged from the third step.** Its 184 functions, runtime included, compile to the same
code as before this step, once numbers in names are ignored. `nbody` had unboxed `Float` fields
already. The timings of this step were too noisy to add anything.

**The compiler building itself**, which the third step could not measure: compiled as today it takes
37.8 s [32.9-40.0], and compiled flat without static passes 34.9 s [31.2-37.4]. In processor time
that is 51.7 s [45.9-52.1] and 47.6 s [44.0-50.1]. These are six alternating runs of each at a load
average of 6 to 10, both doing the same work with the same output. The ranges overlap, so the
finding is that it is not slower. An attempt under a higher load was discarded.

#### Correctness

- Fixed points with the switch off, `on`, `flat`, `flat` without static passes, and `flat_copy`;
  each of those compilers emits today's bytes. With the switch off, the code of the 70 programs
  compared is that of the compiler before the spikes.
- `twk test` with the switch off: 4128 passed. The suite compiled flat without static passes,
  leaving out the five `dict_builder_shapes` tests as before: 4123 passed.
- `vector_containers.tw` now also covers `NaN`, both zeros, infinities and a subnormal by their
  bits, bytes 0 and 255, and lengths 64, 65 and 1056. `vector_bytes.tw` is new: strings, UTF-8
  validation on flat vectors and trees, buffers, base64, hex, SHA-256 and streams, with updates
  afterwards.
- The random programs cover the four element types and agree in all eight modes, 40 of each kind in
  the last round. The generated container programs are shorter than before: long ones exhausted the
  stack of the compiler in every mode, today's included.
- `independence.py` has a second program without updates and asks for the unboxed form in flat
  modes. Before this step, 16 checks each failed for `Float` and `Byte`; now none does.
- 192 out-of-range reads and writes give today's messages. Files, standard input and library exports
  with `Float` and `Byte` vectors give the same results with the switch off, `flat` and `flat_copy`.
- 796 fixtures and examples print what they print today, apart from timings and the function names
  in the two traces already discussed in the second spike.

One defect showed up, as a rejected program: the verifier expected byte vectors to be handed to an
extern boxed. No wrong value was found.

#### Criteria

| Criterion | Result |
| --- | --- |
| Keeping a vector does not change other functions | met: 0 differences for all four types, 32 failed checks before |
| Update forms cost what `Int` ones do, none above 1.2x of today | met: equal within the noise; 0.02x to 0.83x of today for `Float` and `Byte` |
| No ordinary path converts a whole vector; strings copy once | met: no conversion in the generated code of AWFY, the fixtures, the container benchmark and the compiler. The verifier rejects one |
| String and byte programs at most 1.2x of today; AWFY no worse than after the third step | met: 0.05x to 0.85x; AWFY has the same code |
| Output the same in every mode, `NaN` and negative zero included | **not met for one case**: comparing vectors that share a `NaN`, see above. Met for everything else |
| The two storage passes have nothing left to do | met: left out of the pipeline, along with `typed_param_abi` and `tailify` |

Neither stop condition applies.

**Recommendation: continue** with deleting the analysis on the spike branch. The `NaN` difference is
allowed by the `Eq` contract, so it does not stand in the way; mention it in the release notes on
adoption.

#### Code

This step adds 311 lines net to the compiler: 84 for `Float`, 227 for `Byte` and the pipeline. All
steps together add about 5,180. The four passes left out, with the plan type they share, have 4,540
lines, and the seven test suites written for them 2,745. That is counted, but unlike before the
compiler was shown to work without them.

#### What was not tested

- Engines other than V8, and memory use.
- User-written externs outside the standard library; they take the same path as `@std.fs`.
- The async host (`stdin` and `run_wasm` under JSPI), whose arrays have the same form.
- `twk test` with the switch on for the programs it compiles, which needs the new expectations found
  in the second spike.

## Principle: analysis is local and contained

The run-time check gives correct and reasonably fast code by itself. Analysis may make it faster,
under these rules:

- **Local.** It looks at one function at a time, after inlining. The one fact that crosses
  functions is the bit that says a parameter is only read.
- **Contained.** No other pass depends on its result for correctness, and it can be switched off
  or deleted alone.
- **Cheap to miss.** Where it does not apply, the program is slower by a small constant factor and
  prints the same.
- **General.** It helps a kind of code and not one program, and equivalent forms gain alike: inline or in a helper,
  in a variable or in a record. If an ordinary small edit loses the gain, it is fragile and needs a much better reason.
- **Measured.** The gain is above the noise, and nothing else gets clearly slower, compile time included. One whose gain
  is lost in the noise is removed.

One that breaks these rules is left out, and its cost is accepted.

*Changed on 2026-12-28 by the owner.* "General" and "Measured" replace a limit of 1,500 lines for all such optimizations together
and a gain of at least 1.3x on what each is aimed at. More lines are no reason against a general gain. The steps
below were judged by the old limits and keep their wording.

## Fifth step: delete the old analysis

**Status:** Done, on `spike/runtime-uniqueness`. Findings below.

Make flat storage the only form on the branch, then delete what it replaces, in stages: the storage
passes, the passes that select `MutVec` across functions, variant specialization, the static
in-place decisions, and last the core (`ownership`, `summary`, `param_shares`, `cfg`). Each stage
is one commit that builds itself and passes the suite, so that it can be reverted alone. If another
pass still needs something from a file, move that part or name the reason to keep it.

Tests that check behavior stay. Tests of generated code get new expectations. Tests that only
describe a deleted pass go with it, and are listed.

Keep a build of today's compiler as the baseline for all comparisons. Report the lines really
removed and added, the time and memory of the compiler building itself, and AWFY.

Stop and report if output changes other than for `NaN` as described above, or if a large part of
the core turns out to be needed.

### Findings of the fifth step

**The analysis is gone and nothing of its core had to stay.** The compiler builds itself in about a
quarter of the time. No program prints anything else, apart from `NaN` as described above and the
text of two traps. AWFY measures 1.11x of today, just above the limit of 1.10x that the second spike
set, with the same code as after the fourth step.

"Today" is the compiler built from `7117c38a` with every switch unset: static passes on, flat storage
off. All comparisons are with that build.

#### Lines

| Stage | Compiler | Tests |
| --- | --- | --- |
| Storage passes, flat storage always | +231 −5,811 | +194 −1,646 |
| Record what the fixtures print | | +342 −1 |
| `MutVec` across functions | +37 −7,891 | +37 −5,375 |
| Variant specialization | +11 −1,181 | −576 |
| Static in-place decisions | +68 −3,829 | +57 −3,789 |
| Core | +66 −16,488 | +43 −9,069 |
| Shared slots for retiring | +41 −17 | |

Compared directly, the step removes 35,181 lines of the compiler and adds 418: from 131,993 lines to
97,274 with the README in `opt/` left out. In the test code it removes 19,977 and adds 349. Against the compiler before the first
spike it is 34,495 lines removed and 4,911 added, about 29,600 fewer. `boot.wasm` shrinks from 8.00 to 6.61 MB.

#### The core

`ownership`, `summary`, `param_shares`, `cfg`, `field_facts` and `projected_borrow` had no reader
left outside the deleted passes and their debug output. With them went:

- `opt/semantics`, the table of what each builtin retains. Dead-let elimination took it as an
  argument, but its answers did not depend on it; what is left is `is_pure` in `opt/use_count`.
- The id maps and sets, which only the analysis or nobody used.
- `set_in_place` and `remove_in_place` of the runtime. Nothing updates without a check any more.
- `twk ir --cfg`, `--census` and `--sites`. `twk ir --regions` lists the growable regions.

Kept, and not part of the stages:

- **Growable regions inside one function** (`mutvec_region`, `mutvec_repr`, `builder_region*`), 2,604
  lines. They are local and use no ownership facts, but they alone are above the 1,500 lines that the
  principle allows for all such optimizations. Whether they still earn their place next to the
  run-time check was not measured. This needs a decision before the sixth step adds to them.
- **`backend/runtime_ownership`**, 1,517 lines, which places the marks of the run-time check. It is
  needed for correct results, so it is not an optimization in the sense of the principle. Its one
  fact across functions is whether a parameter is only read.
- The flag on record updates that lets them write in place. Nothing sets it now; the second part of
  the sixth step would.

`TWINKLE_ALWAYS_COPY=1` stays as a debugging aid. All other switches of the earlier steps are gone.

#### The compiler building itself

Five alternating runs of each, load average 5 to 22. The second round fell into the loaded time and
gives the upper ends. Memory is the largest resident size.

| | Elapsed (s) | Processor (s) | Memory (GiB) |
| --- | --- | --- | --- |
| Today's compiler builds its own sources | 30.4 [28.3-45.3] | 42.1 [38.9-46.7] | 2.62 [2.43-2.71] |
| The new compiler builds its own sources | 7.8 [7.7-20.7] | 13.4 [13.2-19.9] | 2.06 [2.06-2.07] |
| Today's compiler builds the new sources | 20.5 [20.3-57.0] | 29.3 [29.2-46.5] | 2.69 [2.68-2.69] |
| The new compiler builds the old sources | 10.8 [10.2-28.1] | 17.1 [16.6-25.4] | 2.57 [2.57-2.57] |

On the old sources the new compiler takes 0.36x of the time and 0.98x of the memory, on the new ones
0.38x and 0.77x.

#### Speed of programs

AWFY, seven runs, load average 9 falling to 6. `smoke` takes no measurable time.

| (ms) | Today | Now | Ratio |
| --- | --- | --- | --- |
| `permute` | 86.5 [84.9-95.8] | 270.8 [268.6-275.2] | **3.13x** |
| `bubble` | 21.4 [21.3-21.4] | 37.5 [36.5-39.9] | **1.75x** |
| `sieve` | 0.8 [0.7-1.1] | 1.2 [1.1-1.6] | **1.52x** |
| `storage` | 923 [916-1036] | 1185 [1075-1303] | 1.28x |
| `sieve_direct` | 0.7 [0.6-1.0] | 0.9 [0.6-1.0] | ranges overlap |
| `bounce` | 226.9 [226.3-227.9] | 263.1 [262.2-266.3] | 1.16x |
| `nbody_mut` | 50.2 [49.6-58.9] | 52.5 [52.2-53.2] | 1.05x |
| `towers` | 828 [825-872] | 843 [834-875] | 1.02x |
| `json` | 126.8 [125.1-127.7] | 124.5 [123.2-126.4] | 0.98x |
| `queens` | 247.9 [238.6-256.4] | 232.9 [226.2-241.2] | 0.94x |
| `nbody` | 88.2 [87.2-90.7] | 34.7 [34.3-35.3] | 0.39x |
| all 17, geometric mean | | | **1.11x** |

`bubble_direct`, `mandelbrot`, `permute_mut`, `bounce_mut` and `list` are at 1.00x. The three losses
above 1.5x are those of the second spike. **This step did not change AWFY:** its functions, runtime
included, compile to the same code as after the fourth step with the static passes off. That code
has now measured between 1.07x and 1.12x, so the limit of 1.10x lies within the spread.

| Benchmark, geometric mean | Ratio | Worst case |
| --- | --- | --- |
| Update forms | 0.08x | 1.00x, append before each write |
| Element types | 0.10x | 1.04x, the same with `Int` |
| Strings and bytes | 0.29x | 0.83x |
| Containers | 0.56x | 0.96x |
| Dicts and records | 1.48x | **6.6x**, a record in a loop |

In the last row dicts take 0.99x to 1.04x, except inserting with removing at 1.31x. Records take 6.6x
in a loop, 5.1x through a helper, 2.2x in recursion, 1.5x nested and 1.1x in a vector. That is the
loss that the section on the core predicted.

#### Differences in output

721 programs from the fixtures, examples and tests were compiled and run by both compilers. Two
differ, both on purpose out of bounds, and both stop at the same place with exit code 1:

- `trap_write.tw` writes at index −1 and now stops with `unreachable` instead of `index -1 out of
  bounds for length 3`. Today's compiler already says `unreachable` for such a write unless it can
  use a growable vector. **Fewer writes get the better message now.**
- `trap_read.tw` names the function in the trace `read_after_write`, not `read_after_write_mv`,
  the name of a specialized copy.

`NaN` in vectors that share content compares as described in the fourth step.

#### A regression, found by the fuzzers and fixed

After the core was deleted, 20 of 40 random programs with long functions no longer compiled in every run:
the compiler ran out of stack. Each vector that is given up for updates in place was read into a local variable of its
own, which doubled the locals of some recursive functions of the compiler. These variables are now
shared. The flaw came with the run-time check, but the baseline compiler is itself built without it and
does not show it. Afterwards 80 programs of this kind compiled.

A single function with a long chain of `if` statements compiles up to about 440 of them, against
about 120 today, because the deleted passes ran out of stack first.

#### Correctness

- Each stage builds itself to a fixed point. The suite passes after the storage, `MutVec` and core
  stages. In the two between, the full run failed on three tests of deleted copies and on one wrong
  expectation in a new test; after correcting the tests only the affected suites ran again for those
  commits. At the end 3,687 tests pass, also with `TWINKLE_ALWAYS_COPY=1`. Stage0 builds the branch, and the compiler it builds produces the same
  `boot.wasm` as the self-hosted one.
- The fuzzers now compare with a second compiler, the Python models and a run in which every update
  copies: 80 programs that resize, 60 with containers and 80 with aliases, no difference. The code of a
  function does not depend on unrelated code.
- 192 programs that read or write out of bounds stop alike under both, message included. Library
  exports give the same values to JavaScript.
- What 124 fixtures print under today's compiler is recorded in `boot/tests/fixtures/expected_output.txt`,
  and the suite compares it.
- The verifier now also rejects a call that takes a vector in the wrong form.

#### Tests removed

They describe only deleted passes. Some compile programs, none runs one:

- Whole suites: `cfg_field_facts`, `cfg_lattice`, `cfg_ownership`, `cfg_ownership_facts`,
  `cfg_return_paths`, `cfg_sound_uniqueness_fixtures`, `cfg_summary`, `dry_run`,
  `field_backed_collection`, `fixresult_reuse`, `mutable_produce`, `mutable_select`, `mutvec_call`,
  `opt_semantics`, `param_thaw`, `phys_plan`, `projected_borrow`, `return_field_ownership`,
  `route_typed_vec`, `semantic_id_maps`, `typed_param_abi`, `uniqueness_census`, `variant_specialize`.
- In `codegen_emit`: the tests that select or carry a static decision, and those that expect
  `set_in_place`, `remove_in_place` or `struct.set` or their absence. For vectors, tests that a vector
  is or is not given up for updates in place replace them. For dicts and records nothing replaces
  them, since these always copy.
- In `backend_prepare` three and in `wasm_plan` one test of the table of decisions; in `runtime` three
  tests of the deleted operations; in `helper_alias` one of the summaries; in `opt_pipeline` one of
  the semantics argument; in `backend_repr` one of choosing an operation by physical type; in
  `tail_match_result_typing` one that compared accessors before and after a deleted pass; in
  `param_thaw_runtime` three audits of specialized copies.
- `typed_record_fields` and `typed_vector_write` keep their programs, and expect the unboxed form
  where some expected a boxed one.
- Fixtures that print nothing and that no test uses any more.

#### What was not tested

- Whether the growable regions still pay, as said above.
- Memory of programs other than the compiler.
- `make` with the playground and the web and node bundles; only library exports through `loadLib`.

**Recommendation: go on with the sixth step**, after a decision about the lines of the growable
regions. Records are the largest loss, and `permute` the largest in AWFY.

## Sixth step: recover speed locally

**Status:** Done, on `spike/runtime-uniqueness`. AWFY is at 0.99x of today, within the goal, but
`permute` stays at 3.25x and the line limit is missed. Whether the vector regions go is open.

First find out from generated code and profiles what each loss
is due to; the causes given here are assumptions.

1. **Check once per loop.** Where a loop neither shares nor resizes a vector, check before it that
   the vector is flat and owned, and use the array directly inside. Otherwise run the normal loop.
   Limit the size of loops that are duplicated. Aimed at `bubble` (1.83x) and `sieve` (1.49x).
2. **Records in local variables.** Keep the fields of a record that does not escape in variables,
   and build it only where it is needed whole, after inlining small helpers. Aimed at records in
   loops (6.3x) and helpers (4.9x), and `permute` (3.05x).

No ownership state is added to records. Updates through recursion (2.2x) are accepted. This had no measurement behind
it at first. It was reopened on 2026-12-28, tried and confirmed, see "Reuse of records in place" at the end.

(The limits of 1.3x and 1,500 lines used here no longer hold, see the principle above.)

Keep an optimization only if it follows the principle above, gives at least 1.3x on what it is aimed
at, makes nothing else more than 5% slower, and does not make the compiler noticeably slower to
build itself. The goal is AWFY at most 1.05x of today, and no single program above 2x. If that is
missed, report what remains instead of adding a third optimization.

The growable regions inside one function (2,604 lines) are local, but alone exceed the limit of
1,500 lines. Before adding anything, measure what they gain next to the run-time check by leaving
them out. Checking once per loop aims at the same loops, so it may replace them. Report the
numbers with a recommendation; removing them is decided afterwards.

An out-of-range write should name the index and the length, as a read does. Deleting the analysis
made the poorer message more common. Fix it if the normal path does not get slower.

### Causes, from generated code and profiles

Measured with each benchmark alone, against the compiler from before this work ("today"). The gain
to expect comes from editing the generated code, or the source, by hand.

| Benchmark | Cause | After the change by hand |
| --- | --- | --- |
| `bubble` | Every access loads the state, the root, the array and its length again; V8 does not move that out of the loop. | 221 to 122 ms, as today, with the array loaded once |
| `sieve` | The same, in the prelude function `set_at` that the inner loop calls. | Not tried by hand. Needs `set_at` inlined |
| `permute` | `swap` does two reads and two writes, each with its own check, and has no loop. The rest is the record that the recursion takes and returns. | 1,715 to 1,254 ms with one check per `swap`; 710 ms if the record also crosses calls as separate values; today 915 ms |
| Record in a loop | Every update of a field allocates all ten fields. | 3.2 to 0.5 ms with the fields in variables |
| Record through a helper | The same, in the function called. | 3.0 ms with the function inlined, 0.6 ms with the fields in variables as well |
| `storage` | Building and collecting nodes. A longer run alone gives 1.02x, so the 1.28x is mostly the timing of the garbage collector. | |
| `bounce` | 1.11x alone. The vector holds records, is a tree and is checked per access. | |

Two assumptions were wrong. Keeping the record of `permute` in variables gives nothing (1,737 ms),
because V8 already does so within one function. Passing it as separate values would cross
functions, which the principle excludes. `bounce` does not use flat storage, so there is no array
to load once.

### Growable regions, measured by leaving them out

Four builds of one source: with both kinds of region, without the vector regions, without the
builder regions, without either. Interleaved runs, load 4 to 8.

| Measurement | No vector regions | No builder regions | Neither |
| --- | --- | --- | --- |
| AWFY `bubble_direct` | 1.95x | 1.01x | 1.95x |
| AWFY `sieve_direct` | 2.06x | 1.04x | 2.00x |
| Other AWFY programs | no difference | no difference | no difference |
| Update forms, element types, containers | no loss | no loss | no loss |
| Build one large string with `concat` in a loop | 1.0x | 129x at 20,000 steps, 251x at 40,000 | the same |
| Append 300,000 `Int`s in a loop | 1.0x | 10.3x | 10.3x |
| Append 100,000 records in a loop | 1.0x | 2.0x | 2.0x |
| Write a vector made in the same function | 1.8x | 1.0x | 1.8x |
| Compiler builds itself | within noise | within noise | within noise |

`storage` (0.90x to 1.06x) and the string benchmark were too noisy to tell. The first three and the
compiler itself hardly use these regions, so `boot/bench/accumulator_loops_bench.tw` has the loops
that they exist for.

- **Builder regions** (1,445 lines) are needed. Without them a string built in a loop takes
  quadratic time, and nothing at run time replaces that.
- **Vector regions** (1,159 lines) gain at most 2x, on loops that checking once also covers.

### The merge of the correctness fixes

The numbers above were measured before the merge of `a76418e8`, the tip of
`fix/live-bugs-and-awfy-patterns`. Everything below is measured on the merged tree, and "today" is
from here on the compiler built from `a76418e8` itself: the old analysis with their fixes.

The three optimizations were already committed when the request to merge first arrived, so the merge
(`ef029a66`) comes after them. Conflicts:

- `insert_boundaries.tw`: their loop over statements stays, and in it our rule that a read from an
  unboxed vector needs no unwrap.
- `module_compiler.tw`: their limit on nesting is checked first, then the optimizer runs, then records
  are split.
- `tests/main.tw`: both lists of suites.
- `runtime/core.tw` merged as text but did not compile. Their check whether two fields are the same
  vector is left out, because our comparisons of unboxed vectors start with it.

What the merge changed for us:

- **Records in variables gave a wrong answer under their rule for equality.** Two references to one record are
  now equal without a look at its fields, even if a field's own `eq` says that it is not equal to
  itself. A record taken apart and built again is another reference. Such records now stay whole when
  something needs them whole, like those with a `Float`. `docs/contracts.md` advises against relying on this,
  but the optimization should not be what makes it visible.
- Two test programs and one fuzzer assigned to variables from outside a function, and one fuzzer used
  `Bool` as a key. Both are errors now, and the programs were changed.
- Shared slots for retiring vectors (`51d7cdba`) and their larger stack are both kept. The larger stack
  does not exist in browsers. On the default stack a `cond` compiles with up to 156 arms, 125 without
  the shared slots, and 167 with today's compiler. A function of `if` statements compiles with 443, against 246.

The merge by itself left AWFY as it was (0.99x to 1.01x where the machine was quiet enough to tell).

### What was built

| Commit | What | Compiler lines |
| --- | --- | --- |
| `3ce8bc90` | Out-of-range writes name the index and the length | |
| `b353bea4` | **Small helpers in place.** A helper of at most 16 operations without a loop, match or early return is copied to where a loop calls it, at most 256 operations per function. `x = f(x)` then works on `x` itself. | +315 −9 |
| `1b33bb37` | **Check once per loop.** A loop of at most 100 operations is emitted twice. The first copy runs if all its vectors are flat, and owned where it writes them, and keeps their arrays in variables. | +480 −94 |
| `c2c5af5f`, `ece8f625`, `c47d57e0` | **Records in variables.** A record whose fields a loop updates, and which that loop does not need whole, is taken apart before the loop and built after it. | +500 −5 |

All three look at one function at a time. The first copies the bodies of other functions into it, as
the principle allows. Nothing else depends on them, and each was left out alone below; all fuzz
programs still printed the same. No exception to the principle was needed.

One design was tried and dropped: a single loop that uses the array and falls back inside. It gained
nothing, because the calls on the slow path make V8 load everything again.

### Results

Each optimization is judged by leaving it out of the final compiler. "None" is without all three.

| AWFY (ms) | Today | None | All | Without helpers | Without check once | Without records |
| --- | --- | --- | --- | --- | --- | --- |
| `permute` | 85.6 [83.8-86.1] | 3.24x | **3.25x** | 3.27x | 3.18x | 3.25x |
| `bounce` | 226.9 [224.9-228.5] | 1.17x | **1.17x** | 1.20x | 1.17x | 1.20x |
| `sieve` | 0.8 [0.7-1.2] | 1.61x | 1.09x | 1.61x | 1.01x | 1.32x |
| `bubble` | 21.3 [20.8-21.4] | 1.76x | 0.95x | 0.96x | 1.88x | 0.96x |
| `towers` | 838.8 [820.9-850.9] | 1.02x | 0.99x | 1.03x | 1.00x | 1.01x |
| `queens` | 251.6 [245.9-260.3] | 0.92x | 0.64x | 0.93x | 0.73x | 0.66x |
| `nbody_mut` | 51.2 [50.0-52.1] | 1.02x | 0.42x | 1.02x | 0.42x | 0.42x |
| `nbody` | 87.8 [86.9-93.8] | 0.40x | 0.40x | 0.40x | 0.40x | 0.41x |
| 16 programs, geometric mean | | 1.10x | **0.99x** | 1.10x | 1.04x | 1.02x |

Seven rounds were run, each meant to wait until the load fell below 6. In three it did not fall in time.
The table has the runs that started at a load below 12, four or five for each entry. With all runs the
mean is 1.02x instead of 0.99x. `smoke` takes no measurable time and is left out. `mandelbrot`, `list`, `json`, `bubble_direct`, `permute_mut`
and `bounce_mut` are between 0.97x and 1.03x.

Two programs moved for no reason of ours. `storage` measured 1.41x with all optimizations and 1.16x with
none, `sieve_direct` 1.32x and 0.92x, but compiled alone their code is **the same in both cases**. What
they show is the spread. `sieve` is short as well. A hundred times as many rounds, measured before the merge, gave
391 ms today, 583 without the optimizations, 376 with them.

| Other benchmarks | None | All | Without helpers | Without check once | Without records |
| --- | --- | --- | --- | --- | --- |
| Record in a loop | 6.62x | **0.99x** | 0.99x | 0.99x | 6.60x |
| Record through a helper | 5.08x | **1.00x** | 5.20x | 1.03x | 5.09x |
| Nested record | 1.47x | 0.76x | 0.75x | 0.78x | 1.45x |
| Record in recursion | 2.16x | 2.18x | 2.16x | 2.18x | 2.18x |
| A lexer | 0.13x | 0.04x | 0.13x | 0.04x | 0.13x |
| Dicts and records, mean | 1.47x | 1.07x | 1.22x | 1.07x | 1.48x |
| Update forms, mean | 0.071x | 0.057x | 0.066x | 0.063x | 0.065x |
| Element types, mean | 0.10x | 0.09x | 0.09x | 0.09x | 0.10x |
| Containers, mean | 0.57x | 0.55x | 0.56x | 0.57x | 0.55x |
| Strings and bytes, mean | 0.30x | 0.24x | 0.29x | 0.24x | 0.27x |
| Loops that build something, mean | 0.88x | 0.90x | 0.89x | 0.90x | 0.89x |

Five interleaved runs, load 4 to 20. The loops that build something compile to the same code with and
without the optimizations, so the differences in their row are noise.

| Criterion | Helpers in place | Check once | Records in variables |
| --- | --- | --- | --- |
| At least 1.3x on its target | **met**: record through a helper 5.2x, `sieve` 1.5x | **met on `bubble`**, 2.0x; nothing on `sieve` | **met**: record in a loop 6.7x; nothing on `permute` |
| Nothing else more than 5% slower | no loss found | no loss found | no loss found |
| Building the compiler | within noise | within noise | within noise |
| Also faster | `nbody_mut` 2.4x, `queens` 1.5x, a lexer 3.7x, a hash 1.4x | `queens` 1.1x, scanning bytes 1.25x | a lexer 3.6x, nested records 1.9x |
| Decision | keep | keep | keep |

**The compiler building itself:** in five rounds at a load of 8 to 30, without the three optimizations it took 16.6 s of processor time
[14.0-20.8] and with them 17.0 s [13.1-21.3], and 2.27 and 2.28 GiB. Before the merge, on a quieter machine, 7.7 s
[7.6-8.1] and 7.9 s [7.5-8.3] elapsed. Today's compiler takes 38.6 s of processor time for the same sources. `boot.wasm` grows by 1.6%.

### Goal

- **AWFY at most 1.05x: met**, 0.99x (1.02x with the noisy runs).
- **No program above 2x: missed.** `permute` is at 3.25x and none of the optimizations helps it.

What remains slower than today:

| | Ratio | Why |
| --- | --- | --- |
| `permute` | 3.25x | `swap` checks four accesses and has no loop. One check for all four gives at most 1.4x. The rest is a record that crosses a recursive call, which the principle excludes. |
| Append and write in turns | 2.8x | Not looked into. The benchmark is new in this step, and it was as slow before it. |
| Record in recursion | 2.2x | Accepted. |
| Insert into and remove from a dict | 1.3x | Not looked into; as before this step. |
| `bounce` | 1.17x | Its vector holds records and is a tree. |
| Many short appends | 1.2x | Not looked into; as before this step. |

### Growable regions: recommendation

The vector regions were left out again, now with the optimizations in place:

| | With | Without | Without, before the optimizations |
| --- | --- | --- | --- |
| `bubble_direct` | 0.99x | 0.98x | 1.95x |
| Write a vector made in the same function | 0.99x | 0.98x | 1.8x |
| `sieve` | 1.09x | 1.76x | not affected |
| `sieve_direct` | 0.9x to 1.3x | 2.34x | 2.06x |
| AWFY, mean | 0.99x | 1.05x | |
| Other benchmarks, building the compiler | | no difference | |

**Checking once covers two of the three loops that the vector regions are for, not `sieve`.** The loops of `sieve` are
checked once, and with a vector from `Vector.make`, or with only the part that builds the vector,
there is no difference. Only building by `append` and then writing in one function is slower, and why
was not found. Over a hundred times as many rounds, before the merge, it is 500 ms against 350.

- **Keep the builder regions** (1,445 lines). They are the difference between linear and quadratic
  time, so they are not "cheap to miss" and do not fit the principle in that point either.
- **Remove the vector regions** (1,159 lines) if `sieve` at 1.4x to 1.8x is acceptable; AWFY would
  then be just at its limit. Otherwise find the cause in `sieve` first. Nothing was removed in this step.

**The limit of 1,500 lines is missed either way.** The three optimizations add about 1,190 lines. With the
builder regions that is about **2,630**, with the vector regions as well about 3,790. The builder
regions alone nearly fill the limit. Either they are not counted, since they prevent quadratic
time, or the limit has to be about 2,700.

### Two wrong results found on the way

- A loop checked once kept the array of a vector that a `case` inside the loop binds anew each round,
  and stopped with a null pointer. The container benchmark found it, before the commit was final. The
  fixtures and the loop fuzzer now have such loops.
- `r = r` on a record in variables gave `r` back the fields it had before the loop. The fuzzer for
  shared vectors found it. The loop fuzzer could not, because all its records had a `Float` field and
  were never taken apart; now half of them do not.

Both were in our own new code, and neither was found by the first tests written for it. The
optimizations are small, but not free of risk.

### Correctness

On `2911d6d1`, against the compiler built from `a76418e8`:

- The self-host build reaches its fixed point, and stage0 builds a compiler that produces the same one.
- 3,852 tests pass, and the same with `TWINKLE_ALWAYS_COPY=1`. 87 tests of the JavaScript side pass.
- Fuzzers: 300 programs each that share, resize and use containers, and 200 with loops, all in normal
  and always-copy mode; the generators from the fix branch with 80 seeds of each kind in both modes. No difference. The merge
  commit alone passed the same, except for the generators of the fix branch, which ran only on the later commit.
- With each optimization left out, and without the vector regions, 60 programs with loops and 60 that
  share vectors. No difference. The commits `b353bea4` and `1b33bb37` themselves were not checked in
  full one by one.
- 192 programs that read or write out of bounds stop at the same place and all name index and length.
- 734 programs from fixtures, examples and tests: three print another error. One names an index
  beyond 32 bits in full, and two no longer show the name of a specialized copy in the trace.

A helper that was put in place is missing from the trace of an error inside it: the line is right,
but it is listed under the function with the loop, and the position of the call is lost. If a function calls the helper
twice, the trace does not tell which call failed:

| `t = t + lib.deep(100 - i)  t = t + lib.deep(50 - i)` | Trace |
| --- | --- |
| Before | `helper`, `deep`, `run3 (m3.tw:18:13)` |
| Now | `run3 (lib.tw:9:25)`, a function under a file that it is not in |

To repair it, the code that was put in place would have to keep the position of its call.

### What was not tested

- The playground and the `make` targets for it; other engines than V8.
- Memory of programs other than the compiler.
- How large functions grow in programs unlike the benchmarks. The limits (16, 256 and 100 operations) were
  chosen once and not tuned.

### Vectors that grow and are written

A separate probe after the step looked at the loops that build stacks and heaps, on `Vector<Int>`,
against the same baseline. Fastest of three runs in ns per step, load 10 to 15, with wide ranges:

| Loop | 30 elements | 1,000 | 20,000 | 200,000 |
| --- | --- | --- | --- | --- |
| Append only | 0.91x | 0.43x | 0.20x | 0.13x |
| Append twice, drop one, write the last | 0.67x | 0.66x | 0.68x | 0.59x |
| Append, then write in the middle | 1.12x | **3.0x** | **3.7x** | **2.8x** |
| Push onto a binary heap | 0.95x | **2.3x** | **2.1x** | 1.4x |

The likely cause is in `flat_vec.tw`: the tail of a flat vector is exactly as long as the vector, so
an append beyond the first leaf makes a tree, and each write after it walks that tree. Every
vector that grows by `append` outside a builder region is affected. AWFY has no such program.

**Proposed next: room to grow.** Let the tail of an owned flat vector be longer than the vector, and
double it when it is full. This is a change of the runtime form, not an analysis. To be checked:

- Only an owner may use the spare room. A shared vector that is appended to must not write into it.
- Operations that take the length of the tail for the length of the vector.
- Memory of vectors that stop growing, and an append to a vector that is shared each time.

It may also explain why `sieve` still needs the vector regions, since only building by `append`
and then writing in one function is slow there. That is a guess. If it holds, 1,159 lines more can go.

## Seventh step: room to grow

**Status:** Done, on `spike/runtime-uniqueness`. One criterion is missed: some tight loops take 7% to 15%
more instructions than before the step. The vector regions stay.

The tail of an owned flat vector may be longer than the vector, and doubles when it is full. This
changes the runtime form only. The pass that inserts the ownership checks learns that `append` and
`drop_last` may update their vector, by the rule it already has for writes; it gets no new facts.

### Design

**What owns the spare room.** The header does. A flat array is reached through exactly one header,
as before, so "owned" keeps its meaning: one live reference to the header. Only then are the room,
the array and the length changed, all in place. Nobody writes into the room of a shared vector, and
no second header is ever made for an array, not even for a shorter prefix. Sharing a prefix would be
safe, but each new header would later be turned into a tree by itself. A loop that starts from the
same large vector every time would then copy it every time.

**Append.**

| Vector | What happens |
| --- | --- |
| Owned and flat, room left | Store the element and raise the length. Returns the same header. |
| Owned and flat, full | The same, after moving to an array of twice the length, at least 4. |
| Shared or still in use, flat, up to 32 elements | A flat copy of exactly the new length, which is owned. |
| Shared or still in use, flat, longer | Becomes a tree in its own header, once. The append then copies one leaf. |
| Tree with room in its last leaf | As before: the leaf is copied. |
| Tree whose last leaf is full | The leaf is hung into the tree directly. Before, two trees were joined, which was slow. Trees made uneven by `slice` or `concat` are still joined. |

A vector shared before every append is thus copied while it is short, and is a tree afterwards. Only
a new flat vector can be turned into a tree, and making it already cost its length, so the total
stays linear. Like after a shared write, a tree does not become flat again.

**`drop_last`.** On an owned flat vector it lowers the length and keeps the array and the room. The
four kinds of element hold no references, so nothing is kept alive. Otherwise a short flat vector is
copied and a long one becomes a tree.

**When the new operations are used.** `append` and `drop_last` on unboxed vectors are replaced by
`append_owned` and `drop_last_owned` where the vector, and every other name that may lead to its header,
is not used afterwards. That is the rule for writes. If one of them is, the old operation stays, and
it never changes its argument.

**Who takes the length of the tail for the length of the vector**, from the code:

| Place | Change |
| --- | --- |
| Reads and writes in generated code (`emit/arrays.tw`) | Compare with the length in the header |
| Loops that check once | Keep the length in a second variable, next to the array |
| `get` | Must check the length itself: it relied on the bounds of the array |
| `short_set`, `sort`, `leaf_of` (strings, `to_array`, the host) | Use the length. `leaf_of` gives an array of exactly the length, and moves the vector to it. |
| `append`, `drop_last`, `slice`, `concat` for up to 32 elements, where flat vectors and trees looked the same | No longer the same. Vectors with room are copied or cut to their length first |
| `retire_appended` | The rule on the length of the tail is for trees |
| `to_tree`, `join_flat`, writes in place, equality, `gather`, iteration, the builders | Use the length already |
| `Vector.set`, literals, `Dict.keys`, `make`, builders and regions when they finish | Make arrays of exactly the length |
| The JavaScript runtime | Sees only arrays made by `to_array` |
| The verifier | Knows the types of operations, not their content. Gets the two new names |

**Memory.** At most half of the array is unused after growth, and a vector that shrinks keeps its
largest array. A vector that is finished and stored keeps its room. Builders cut to
the exact length, as before (since the eighth step, only builders of strings and boxed elements do). Sharing a vector does not cut its room: the measured memory did not ask for it.

**Boxed vectors.** Not built in this step. Later they got room in another way, without an owner, see
[vector-tails.md](../design/vector-tails.md). They are always trees. Appending to an owned one could write into a
tail with room for 32 elements instead of copying the tail each time, which is the same idea on a
smaller scale. `drop_last` would have to clear the slot, since the elements are references.

**Builder regions.** A builder is a flat array with room, and finishing it copies the array to the exact length.
With this step an owned vector of unboxed elements is the same thing, so for those a region is no longer needed
to avoid quadratic time. Strings and boxed vectors still need regions, and the code that
finds them is shared.

### The cause, confirmed

Writes to a vector of 1,000 to 200,000 elements took 41 to 378 ns each if it was built by `append`, and 1.4 to
42 ns if it was built by `collect`. The first is a tree, the second flat. (Load about 50.)

Two more things came up while building it:

- **Joining trees for one element.** An append to a tree with a full last leaf went through the general code
  that joins trees. Hanging the leaf in directly is why appends beside a live version no longer cost 2x to 3x.
- **The limit for copying.** Copying up to 64 elements, as for writes, made shared appends 1.6x to 1.9x slower at
  24 to 40 elements. For `append` the limit is therefore 32.

### Results

"Today" is the compiler from `a76418e8`, "before" is the end of the sixth step. Fastest run of three; load 8 at the start,
falling from 34 over the five minutes before.

| Loop, against today | 30 | 1,000 | 20,000 | 200,000 | Before, worst |
| --- | --- | --- | --- | --- | --- |
| Append only | 0.83x | 0.43x | 0.19x | 0.11x | 0.82x |
| Append in a called function | 0.14x | 0.07x | 0.06x | 0.04x | 0.78x |
| Append, then write in the middle | 0.16x | 0.11x | 0.08x | 0.05x | 2.63x |
| The same with `Float` | 0.19x | 0.11x | 0.08x | 0.04x | 2.72x |
| The same with `Byte` | 0.16x | 0.07x | 0.06x | 0.03x | 2.78x |
| The same in a record | 0.14x | 0.11x | 0.06x | 0.03x | 2.77x |
| Stack | 0.06x | 0.06x | 0.04x | 0.03x | 0.78x |
| Push onto a binary heap | 0.24x | 0.14x | 0.08x | 0.05x | 2.35x |
| Fill and empty a heap | 0.07x | 0.02x | 0.02x | 0.01x | 0.48x |

| An earlier version stays in use, against today | 4 to 100 elements, worst | 1,000 | 20,000 | 200,000 | Before, worst |
| --- | --- | --- | --- | --- | --- |
| Shared before each append | 1.22x | 1.21x | 1.13x | 0.97x | 1.98x |
| Shared before each append and write | 1.16x | 1.06x | 1.02x | 1.01x | 1.25x |
| Shared before each write | 1.15x | 1.14x | 1.08x | 1.01x | 1.17x |
| Stack that is shared each time | 0.99x | 0.88x | 0.52x | 0.45x | 0.92x |
| Each round starts from the same old vector | 0.85x | 0.80x | 0.14x | 0.15x | 0.91x |
| Append whose source is still used | 1.07x | 1.04x | 1.03x | 1.04x | 3.01x |
| Shared once, then grown | 0.90x | 0.11x | 0.10x | 0.05x | 3.13x |

**Other benchmarks**, five runs, load 6 to 9:

| Mean, against today | Before | Now |
| --- | --- | --- |
| AWFY, 17 programs | 0.96x | 0.97x |
| Dicts and records | 1.07x | 1.08x |
| Loops that build something | 0.82x | 0.38x |
| Update forms | 0.064x | 0.065x |
| Containers | 0.49x | 0.34x |
| Strings and bytes | 0.24x | 0.12x |
| Element types | 0.074x | 0.055x |

Many short appends, 1.2x in the sixth step, are now at 0.35x.

**What got slower than before the step.** Where a vector can have room, V8 no longer knows that an index
below the length is inside the array, so it checks a second time.
`==` on short vectors lost most, 1.37x in instructions. Its loop compares the index with the length anyway, so it now uses a
read without the check and is back at 1.00x (commit `ae10316c`). The tables above were measured without that commit.

| Program | Instructions, against before | Time, against before | Time, against today |
| --- | --- | --- | --- |
| Read-heavy loop | 1.15x | 1.10x | 0.10x |
| `towers` | 1.10x | 1.00x | 1.00x |
| Record helper | 1.07x | about 1.1x | 0.01x |
| `queens` | 1.07x | 1.02x | 0.67x |
| Nested record | 1.03x | about 1.1x | 0.02x |
| Game of life on a grid | 1.01x | 1.11x | 0.62x |
| Short strings | not measured | 1.07x | 0.84x |

`towers` appends to stacks held in a record that stays in use, so it pays for giving up ownership and gets nothing
for it. "Record in recursion" measured 2.6x instead of 2.1x, but its code is the same as before.

**The compiler building itself**, five rounds: 167 to 168 billion instructions against 177 to 179 before (0.94x) and 415 to 419
today. Processor time was 21 to 26 s against 21 to 28 s, at a load of 8 to 25. The highest peak memory was 2.28 GiB in both.

**Memory of vectors with room**, 16 million `Int`s in many vectors, grown and written:

| Elements each | Today | Before | Now |
| --- | --- | --- | --- |
| 30 | 651 MiB | 283 MiB | 285 MiB |
| 1,000 | 630 MiB | 260 MiB | 238 MiB |
| 5,000 | 636 MiB | 264 MiB | 329 MiB |

An unlucky length can take twice what the elements need; the middle of a doubling, as with 5,000, costs a quarter more.

### Criteria

| Criterion | Result |
| --- | --- |
| Heap, stack, append and write, append only at most 1.1x of today at 30 to 200,000 | **met**, worst 0.83x |
| Shared before every append or write at most 1.5x of today | **met**, worst 1.22x |
| No faster growth with length than today | **met**, the ratio falls with length |
| AWFY not more than 5% slower than before | **met** in time (worst: `queens` 1.02x; `sieve` shows 1.06x at 0.7 ms, but executes the same number of instructions); in instructions `queens` 1.07x and `towers` 1.10x |
| Other benchmarks not more than 5% slower than before | **missed** in the loops listed above, up to 1.15x in instructions and 1.11x in time. All stay faster than today |
| Building the compiler not slower, memory at most 5% higher | **met**, 0.94x instructions, same memory |
| Same output in all checks | **met** |
| No new analysis | **met**. `append` and `drop_last` follow the rule for writes |

### The vector regions, once more

Left out again, on the result of this step. The guess was that building by `append` and then writing was slow
because it made a tree. It does not hold.

| | Time | Instructions |
| --- | --- | --- |
| `sieve` | 0.7 to 1.4 ms, **1.8x** | 1.22x |
| `sieve_direct` | 0.6 to 1.4 ms, **2.3x** | 1.22x |
| Records in a vector | 1.14x | 1.17x |
| All other AWFY programs and benchmarks | no loss found | |

They stay, since these lose more than 5%. This time the cause is known, by taking `sieve` apart:

| Part of `sieve`, without the regions | Instructions |
| --- | --- |
| Marking the multiples in a vector from `Vector.make` | 1.00x |
| Only filling the vector with `collect` | 1.92x |
| Both | 1.57x |

**The loop that writes is as fast as with the regions. It is the filling that is slow.** A `collect` adds to a builder,
which is a generic array of references: each element reads the data array from it with a type check, and
unpacks and packs the count. Finishing copies the elements to the exact length. The regions replace all of that with a typed handle.

A try-out that lets the builder hold an owned vector with room brought the filling to 1.47x and `sieve` to 1.04x in
instructions, but still 1.2x in processor time. It was not kept. To remove the regions, `collect` would have to fill an owned
vector in a variable, without a builder. That removes the reads through the generic array, and is the next thing to try.

### Lines of this step

| | Lines |
| --- | --- |
| This step, compiler | +419 −80 |
| Three optimizations of the sixth step | about 1,190 |
| Vector regions | 1,159 |
| **Counted against 1,500** | **about 2,350, missed** |
| Builder regions, not counted under the new reading | 1,445 |

This step is a change of the runtime form and not an optimization by analysis, so it is not counted. Without the vector
regions the limit would be met.

### Correctness

The table lists what ran on each commit alone, in a copy of its files. Fuzzers compare with the compiler from `a76418e8`,
in normal and always-copy mode.

| Check | `a2f3283f`, tests | `43a3a498`, the change | `d52ac39d`, the end |
| --- | --- | --- | --- |
| The compiler builds itself identically | yes | yes | yes |
| `make bundle-cli`, from stage0 on | not run | fails, see below | **passes**, stage3 == stage4 |
| Test suite, normal and `TWINKLE_ALWAYS_COPY=1` | 3,854 pass | 3,855 pass | 3,855 pass |
| Tests of the JavaScript side | 87 pass | 87 pass | 87 pass |
| Share, resize, containers: 200 programs each | no difference | no difference | no difference |
| Grow and shrink, against a model: 300 programs | no difference | no difference | no difference |
| Loops: 200 programs | no difference | no difference | no difference |
| Generators of the fix branch: 80 seeds of each of 8 kinds, both modes | not run | no difference | no difference |
| 192 accesses out of bounds | same place, all name index and length | the same | the same |
| 736 programs from fixtures, examples and tests | the three known differences of the sixth step | the same | the same |

`ae10316c` was not checked alone, only as part of `d52ac39d`. The first run of the suite on the change failed two tests of generated code: the
new one expected too much, and the other is described under "Tests changed". The compiler was not changed for them.

**A fault of the sixth step, found here.** `make bundle-cli` failed on this branch since `b353bea4`: the compiler built by stage0
stopped with an illegal cast as soon as it put a helper in place. A constant passed directly to `Cell.new` gets a
wrong type from stage0. The sixth step only had that compiler build the next one, never run a program, and so missed it.
`d52ac39d` worked around it. Stage0 did not know the types of module variables outside of the code that sets them. It does now, and
the workaround is gone.

**Tests changed.** The code test for vectors that lend their nodes no longer covers `drop_last`: a source that is not
used afterwards now gives up its storage. A new test covers the case where it is still used.

**Do the tests catch mistakes?** Six were put in on purpose, one at a time, and each was caught:

| Mistake | Caught by |
| --- | --- |
| Update in place although the vector is still used | fixture, `aliasing.py` |
| Take a function that resizes its parameter for one that only reads it | fixture, `growing.py` |
| Compare with the length of the array in reads | tests for the end of a vector, `growing.py` |
| The same in loops that check once | the same |
| Do not cut the room before the array is used elsewhere | `slice` never ends; `growing.py` |
| Take every tree for an even one | `growing.py`, `resizing.py` |

The first version of `growing.py` missed the first mistake in 20 programs. It was extended and then found it in each of 8.

### What was not tested

- Other engines than V8, and the playground.
- Memory when large vectors shrink and stay alive: they keep their largest array.
- `growing.py` on boxed vectors in particular; they take the old path.
- Timings of the last two commits, except instruction counts for `==` and the update forms.

## Eighth step: collect without a builder

**Status:** Done, on `spike/runtime-uniqueness`. New vectors of unboxed elements are filled without a
builder. With that, the vector regions are hardly needed for unboxed elements any more. They stay,
because loops over vectors of records lose a lot without them.

### Design

**What holds the vector.** While it is filled there is no vector. The function keeps the array and the
number of elements in two variables of its own, and stores each element itself, without a call. Finishing makes
the header. This applies to `Int`, `Bool`, `Float` and `Byte`. Vectors of strings and of other boxed elements kept the builder until later (see "Collecting boxed elements"),
since they are trees. Strings themselves got a form of their own in the ninth step.

`collect`, and a loop that only appends to a new vector, are both lowered to the same three operations:
make a builder, push, finish. So they get the same code, also if the append is in a helper that is put in place.

**Where the loop may append.** Anywhere: under `if` or in a `case`, after `continue`, in an inner loop, several times per
round, and to several new vectors. The loop must not mention the vector in another way. Any other read, capture or assignment
in it leaves it as it was. This held for new vectors of unboxed elements only, since the ninth step for strings, since "Collecting boxed elements" for all new vectors, and
since "Loops that go on from an existing vector" for every vector.

**Where the vector may be declared.** In any body: of the function, a loop, an `if` or a `case`, at any depth. In this step the loop had to be the first statement that mentions
the vector. Now neither the declaration nor what comes before the loop matters.
If the append is in a loop inside a loop, the outermost one that does nothing else with the vector counts: the array is made once
before it and goes on from round to round.

These still append one by one, with an ownership check each time:

- an `if` or `case` as a value, `out = if c { out.append(x) } else { out }`, 1.28x of the same as a statement
- a helper that appends in some cases only, `out = add_if(out, x)`, also 1.28x. A helper that always appends is fine
- a vector in a field of a record, `r.xs = .append(x)`
- `xs.fold([], fn(acc, x) { acc.append(x) })`
- a loop that looks at the vector, as in `if out.len() >= max { break }` or a `return` of the vector
- a vector built in a `defer` of a function with several exits. The deferred body is copied to each exit, and the copies cannot be told apart. The region
  report shows them as `NOT REWRITTEN`

Two appends in one expression, `out = out.append(a).append(b)`, were on this list until the ninth step.

**Which builders.** One scan of the function's own body, when its code is written out
(`codegen/growing_arrays.tw`). The array lives in variables if the builder is only
pushed to, finished, or copied to another name for the same builder. Any other use leaves it a builder. No source program was
found where that happens. It decides nothing about ownership.

| Question | Answer |
| --- | --- |
| Nested `collect` | Each builder has its own two variables. One inside a loop starts again with a new array each time, so a finished vector never shares its array with the next. |
| `break`, `continue`, `return`, `try` | Nobody else knows the array. Leaving the function drops it; `break` finishes with what is there. |
| A body that waits in a task | Variables belong to the call, as everywhere else. |
| A body that captures the variable | The vector has no name before it is finished, and a closure takes the finished one. An accumulator that a closure uses is not lowered to a builder. |
| Elements whose representation is decided later | Does not happen. Generic functions have been specialized by then, and the type alone decides since the third step. |
| A loop that goes on from an existing vector | Kept the builder in this step. Now see "Loops that go on from an existing vector". |

**Room.** None before the first element, so a loop that never appends makes no array. Then for 4 elements, then twice as many each time,
as for a vector that grows in place. The length is not estimated in advance, so no estimate can be wrong or too large
(`collect i in 0..far` with a `break`). Room for 8 at first and then 32 was faster for 5 and for 20 to 40 elements, 0.45x of the old time instead of 0.6x.
But a loop that builds many vectors of one element took up to 1.30x, since those were copied to give the room back.

**The finished vector keeps its room.** It takes the array over. At first it was copied to its
exact length, as builders do. That copy takes about two cycles per element, a third of
filling a long vector, and a loop with a conditional append had not paid it before, since a vector that grows in place
keeps its room. The price is up to twice the memory of the elements, or 24 bytes for a vector of one `Int`, for as long as the vector lives. See "Memory" below.

### By hand first

Without the regions, against the compiler with them (`baseline3`), before anything was built into the compiler:

| `sieve` | Instructions | Processor time |
| --- | --- | --- |
| `collect` as it was | 1.22x | 1.46x |
| An owned vector that `append_owned` extends | 1.01x | 1.13x to 1.18x |
| Array and count in variables | 0.95x | 0.93x |

The first idea, an owned vector in a typed variable, was not enough. The length is read from the header and
written back for every element, and each push is a call. An own push without the ownership check took fewer instructions, but
for `Bool` 1.7x the cycles. Keeping array and count in variables removes the header altogether.

### Results

The first three tables were measured on `8c6995e9`, before loops could append anywhere and before finished vectors kept
their room. "With" is the compiler of this step. "Boxed only" and "without" are the same compiler with the vector regions limited to
boxed elements, or left out. All against `baseline3`, the compiler before this step. Load 2 to 3.

**The three programs that kept the regions**, repeated until a run takes 0.4 s:

| | With | Boxed only | Without | Without, before this step |
| --- | --- | --- | --- | --- |
| `sieve`, instructions / cycles | 1.00x / 1.00x | 0.92x / 0.93x | **0.92x / 0.93x** | 1.22x / 1.46x (processor time) |
| `sieve_direct` | 1.00x / 1.00x | 0.92x / 0.93x | **0.92x / 0.93x** | 1.22x / 1.46x |
| Records in a vector | 0.88x / 0.88x | 0.88x / 0.88x | **1.15x / 1.12x** | 1.17x / 1.13x |

The AWFY program itself still shows `sieve` at 1.42x to 1.77x without the regions or with boxed ones only. It times runs 11 to 50, 0.7 ms
in all, and V8 replaces its quick first code after 10 to 20 runs with the regions and after 20 to 30 without. That first code
is faster than before, 73 instead of 112 µs per run. The first 60 runs together take 1.09x.

**Vectors by length**, without the regions, times; worst of the forms measured:

| Elements | 0 | 1 | 4 | 30 | 1,000 | 20,000 | 200,000 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `collect`, all four types, over a range or a vector | 0.94x | 0.58x | 0.39x | 0.73x | 0.53x | 0.62x | 0.60x |
| Loop with `append` | 0.73x | 0.49x | 0.31x | 0.72x | 0.47x | 0.54x | 0.48x |
| `append` in a helper | 0.74x | 0.50x | 0.31x | 0.70x | 0.46x | 0.53x | 0.47x |
| `Vector.make`, then write each element | 0.57x | 0.59x | 0.49x | 0.32x | 0.32x | 0.34x | 0.32x |

This table was measured with room for 4 elements and doubling, as in the final compiler, but with a copy at the end. Filling and then writing in one function
was at 0.75x to 1.02x for 5 to 30 elements with room for 8 at first, and at most 1.07x for 50 to 50,000 with room for 4.

`Vector.make` gains because a region has to copy the vector when it leaves the function.

**Other benchmarks**, with the regions, as this step leaves them:

| Mean | Against `baseline3` | Against today, `baseline2` |
| --- | --- | --- |
| AWFY, 17 programs | 1.00x | 0.96x |
| Growing and shared vectors | 0.93x | 0.31x |
| Dicts and records | 0.99x | 1.08x |
| Loops that build something | 0.90x | 0.35x |
| Update forms | 1.00x | 0.068x |
| Containers | 0.99x | 0.39x |
| Strings and bytes | 1.00x | 0.13x |
| Element types | 1.00x | 0.065x |

Final compiler against `baseline3`: AWFY 1.01x in its own short times, growing and shared vectors 0.94x, dicts and records 0.98x,
loops that build something 0.78x, update forms 0.99x, containers 0.97x, strings and bytes 0.96x, element types 0.95x. "Collect Int" takes 0.35x,
"append Int" 0.37x, "append Int, if" 0.78x and "append short", vectors of a few elements built in a loop, 0.59x. Single programs below 1 ms scatter up to 1.7x. Those
above 1.2x were run alone, and take the same instructions and at most 1.01x the cycles.

**Slower inside the larger program only.** On `8c6995e9` two programs of 1 ms or more were slower in every run:
`bubble_direct` at 1.14x (20 ms, still so with ten times the rounds) and `record_helper` at 1.10x. Their loops are the same code. Run alone, neither
takes more instructions, 1.000x and 0.971x, or more cycles, 1.000x and 0.988x. So it depends on what else is in the program, perhaps
on where code or data are placed. The cause is not proven. With the final compiler, which changed neither loop, neither is above 1.05x.
Growing a stack of 200,000 varies between 0.8x and 1.3x from run to run with the same code.

### Appends in some rounds only

Before, only a loop with one unconditional append got the new code. Under `if` each append was a call with an ownership check, about
1.2x to 1.5x of a plain append. Time against `baseline3`, new vectors of `Int`:

| Elements or rounds | 1 | 5 | 30 | 1,000 | 50,000 |
| --- | --- | --- | --- | --- | --- |
| Plain append | 0.58x | 0.51x | 0.61x | 0.35x | 0.35x |
| Under `if`, always true | 0.88x | 0.63x | 0.71x | 0.67x | 0.65x |
| Under `if`, every third round | 0.90x | 0.55x | 0.72x | 0.73x | 0.59x |
| After `continue` | 0.80x | 0.58x | 0.60x | 0.55x | 0.56x |
| Twice per round | 0.67x | 0.69x | 0.67x | 0.48x | 0.48x |
| Under `if`, one round in 200 | 0.75x | 0.78x | 0.93x | 0.92x | 0.94x |
| Under `if`, never true | 0.75x | 0.78x | 0.96x | 0.98x | 0.97x |

Measured with the final compiler, so with the branch hint described below.

Two vectors in one loop take 0.45x to 0.99x, also if one or both get few elements.

### Vectors declared in the body of a loop or branch

The detector looked into these bodies from the start, but the rewrite followed only the outermost statements of the function and dropped the rest silently. So a
vector for each row took 2.1x to 2.7x the cycles of the same `collect`. Time against `baseline3`, new vectors of `Int`, ten rounds of the outer loop:

| Elements or rounds | 1 | 5 | 30 | 1,000 | 50,000 |
| --- | --- | --- | --- | --- | --- |
| In a loop | 0.94x | 0.70x | 0.70x | 0.63x | 0.42x |
| In an `if` in a loop | 1.01x | 0.73x | 0.72x | 0.60x | 0.60x |
| In a `case` in a loop | **1.11x** | 0.74x | 0.70x | 0.60x | 0.59x |
| Two loops deep | 1.00x | 0.77x | 0.68x | 0.60x | 0.61x |
| In a loop, append every third round | 0.93x | 0.55x | 0.70x | 0.73x | 0.74x |
| In a loop, append one round in 200 | 0.65x | 0.77x | 0.99x | 0.93x | 0.95x |
| Declared outside, appended to in the inner loop | 0.69x | 0.69x | 0.61x | 0.63x | 0.65x |
| `collect` in a loop | 0.39x | 0.52x | 0.59x | 0.35x | 0.40x |

Measured with the final compiler, so with the branch hint described below. Without it the first two columns are better, 0.85x and 0.56x in the first row, see there.

Against the `collect` in the last row, in time and not relative to before, the plain append in a loop takes 1.48x at one element, 1.25x at 2, 1.18x at 5, 1.02x at 30 and
1,000, and 0.64x at 50,000. For a short one the `[]` shows: it still makes an empty vector that nobody uses.

"Declared outside" had the new code before. Of the forms with one element, the slowest is 1.11x with the hint, 1.04x without.

**Not for strings and boxed elements in these bodies**, with the builder of that time. Both have it now, see the ninth step and "Collecting boxed elements". Tried as well: at 1 element vectors of strings took 2.6x to 3.0x and at 2 1.6x to 1.9x, strings built by `concat`
1.4x to 1.6x at up to 5 rounds. So the detector rejects them there. That has a high price for long ones: with a builder, vectors
of strings would take 0.2x to 0.3x at 30 to 1,000 elements. And a string built by `concat` in the body of a loop or branch still took quadratic time, as before this step: 50,000 rounds
took 80 ms, with a builder well below 1 ms. A builder that costs nothing until the first element, or only after a few, would solve both. Strings
got one in the ninth step.

**Visible in the report.** `twk ir --regions` now says `NOT REWRITTEN` for a region that was accepted and then not rewritten, and a test checks that this does not happen for
five kinds of loops in five places. In the compiler itself 1 of 78 accepted regions is not rewritten, down from 35 of 111, because its loop has a builder already.

**Loops that are left from within.** `for true { if i == n { break }  out = .append(i)  .. }` was not found at first: the search for appends looked only beside the exit test. Now
the whole loop is searched. Time against `baseline3`, `Int`:

| Elements | 1 | 5 | 30 | 1,000 | 50,000 |
| --- | --- | --- | --- | --- | --- |
| Exit first | 0.92x | 0.59x | 0.65x | 0.60x | 0.62x |
| Exit last | 0.92x | 0.61x | 0.65x | 0.59x | 0.62x |
| Exit between two appends | 0.66x | 0.67x | 0.59x | 0.41x | 0.42x |
| Append in the `else` of the exit | 0.60x | 0.48x | 0.54x | 0.34x | 0.42x |
| The same as `for i < n` | 0.58x | 0.48x | 0.54x | 0.34x | 0.42x |

"Exit last" took 1.28x at first at 50,000 elements, with 0.80x of the instructions. V8 puts `more_room` into the loop and then kept the loop's own counter on the stack, so each round waited
for it. The compiler now marks that branch as unlikely in the standard section for branch hints. That also made appends in some or several places per round faster, up to 0.48x instead of
0.71x.

**Short vectors pay for the hint**, not only those of one element, since a short vector grows often for its length. Time against `baseline3`, `Int`, in inner bodies, without and with the hint:

| Elements | 1 | 5 | 30 | 1,000 |
| --- | --- | --- | --- | --- |
| In a loop | 0.85x, 0.94x | 0.56x, 0.70x | 0.65x, 0.70x | 0.64x, 0.63x |
| In an `if` | 0.97x, 1.01x | 0.63x, 0.73x | 0.67x, 0.72x | 0.60x, 0.60x |
| In a `case` | 1.04x, 1.11x | 0.63x, 0.74x | 0.63x, 0.70x | 0.60x, 0.60x |
| `collect` | 0.33x, 0.39x | 0.45x, 0.52x | 0.56x, 0.59x | 0.35x, 0.35x |

Over all forms and lengths in inner bodies the mean goes from 0.676x to 0.691x, and among the outermost statements from 0.686x to 0.667x. In cycles, measured apart, loops of 1 to 30
elements take 1.04x to 1.08x of the same without the hint, `collect` 1.10x to 1.11x. The forms with one element that are above the limit of 5%: in a `case` 1.11x in time, two loops deep
1.08x in cycles, before 0.96x.

**A wrong result found on the way**, in every compiler so far, also today's. In

    for true { if i == n { break } else { s = s.concat("a") }  t = t + s.len()  i = i + 1 }

`s.len()` gave the length from before the loop, and `return s` in that place the old string. The same went for vectors. The detector looked for other uses only in the branch beside the exit, not in what follows it. Now a
loop where the value is mentioned after that branch keeps its appends, or is searched as a whole for new vectors of unboxed elements. `main` has the correction too.

**Not for boxed elements and existing vectors**, nor for strings before the ninth step. Boxed elements followed later, see "Collecting boxed elements". Their builder is an object that is made in advance and has to be turned into a tree.
With the same rule loops of 1,000 rounds took 0.3x, but loops of one to five rounds that seldom append 3x to 7x. A new vector of
strings still costs 3.7x of a plain append if the append is under an `if` that is always true, at 1,000 elements, and 5.7x at 30. As
before this step. It needs a cheap way to start a boxed builder. For the same reason only one such vector per loop gets a builder.

**The compiler building itself**, five rounds: 152 billion instructions, 11.5 to 12.1 s of processor time and 1.79 GiB, all the
same as before, also with the final compiler. Today's compiler takes 419 billion, 28 s and 2.65 GiB.

**Memory** of 16 million `Int`s in collected vectors of 30, 1,000 and 5,000: 272, 231 and 230 MiB, before 268, 232 and
232, today 638, 636 and 626.

With room, in MiB for the whole process, including the compiler. 16 million `Int`s in vectors of one length:

| Elements in each | 1 | 5 | 30 | 1,000 | 5,000 |
| --- | --- | --- | --- | --- | --- |
| Before, `collect` or plain append | 1,750 | 647 | 417 | 377 | 384 |
| Before, append under `if` | 1,773 | 731 | 422 | 380 | 478 |
| Now, all forms | 2,155 | 735 | 422 | 380 | 471 |
| Today | 2,015 | 1,010 | 805 | 800 | 805 |

Vectors of one element are the only case above today's compiler.

### The vector regions: kept

Records in a vector lose 1.12x to 1.15x without them, so the criterion is missed. That one benchmark could be repaired: copying a
node of 32 references element by element instead of with `array.copy` brought it to 0.95x to 0.98x without the
regions. But it hides what the regions do for vectors of records. No benchmark had a loop over such a vector that
stays in its function. Added by hand, without the regions against with them:

| Elements | 20 | 100 | 1,000 | 5,000 | 20,000 | 200,000 |
| --- | --- | --- | --- | --- | --- | --- |
| Read each | 1.5x | 2.5x | 2.6x | 5.9x | 9.2x | 10.8x |
| Write each | 2.3x | 4.2x | 4.0x | 6.8x | 9.9x | 12.3x |
| Change a field of each | 1.5x | 2.9x | 2.9x | 5.4x | 8.1x | 5.9x |
| Read one, write another | 1.5x | 2.3x | 2.3x | 5.9x | 6.7x | 7.4x |

Boxed vectors are trees at run time, and the regions keep them in one array. Shorter paths for reads and writes of small
trees still left 1.7x to 2.9x at up to 1,000 elements. To delete the regions, boxed vectors need a flat form, as the unboxed ones got.

**For unboxed elements they are no longer needed.** Limiting them to boxed elements is one line (`mutvec_families`), gives `sieve` 0.93x and
`Vector.make` with writes 0.32x, and would let the runtime operations for four element types go. The price is the later switch to optimized code
described above. It was not done, because the goal of this step was to delete the regions or to leave them.

### Criteria

| Criterion | Result |
| --- | --- |
| No benchmark more than 5% slower without the vector regions | **missed** by records in a vector. Met for unboxed elements in instructions and cycles, not in the 0.7 ms that AWFY times |
| `collect`, a loop with `append` and helpers cost about the same | **partly met**. For new vectors of unboxed elements it holds wherever the loop appends and in whichever body the vector is declared, if the loop is in the same one. The exceptions are listed under "Where the vector may be declared". Boxed elements, and strings until the ninth step, cost several times a plain append under `if`, more than once per round, or declared in an inner body |
| No form of loop more than 5% slower than before | **met**, except for vectors of exactly one element in the bodies of two loops, 1.08x in cycles, or of a `case` in a loop, 1.11x in time |
| Analysis within one function | **met**, one scan that follows a builder |
| At most 1,500 lines | **missed** with the regions, see below |
| Finished vectors have the exact length | **given up** on purpose: up to twice the memory of the elements, for a third less time |

### Lines of this step

| | Lines |
| --- | --- |
| This step, compiler: scan, generated code, runtime, wiring | about 310 more, 50 of them for branch hints in the Wasm writer |
| Three optimizations of the sixth step | about 1,190 |
| Vector regions | 1,159 |
| **Counted against 1,500**, with all of this step | **about 2,660, missed**. About 1,500 without the regions, so exactly at the limit |
| Builder regions, not counted: 1,445 before, now they find appends anywhere in a loop, in any body | about 1,550 |

### Correctness

All of this ran on `8c6995e9`, before loops could append anywhere. The checks of the final compiler follow below.

| Check | Result |
| --- | --- |
| `make bundle-cli`, from stage0 on | passes, and gives the same compiler as building it from `baseline3` |
| `make boot-test`, normal and `TWINKLE_ALWAYS_COPY=1` | 3,979 pass each |
| `cargo test --release`, `make npm-test` | 664 and 92 pass |
| `tools/program_fuzz/run.py`, 600 s normal and 300 s always-copy | 222 and 112 seeds of each kind, none fails |
| Vector fuzzers of this branch, against `baseline3` | no difference: 300 programs that grow, 200 each of the others |
| `collecting.py`, new, against a model | 400 programs, no difference |
| Random programs over vectors with room, 200 seeds, both modes | no difference |
| Lint | no findings in the compiler |

New are the fixture `vector_collect`, a test that new vectors are filled without a builder, and `collecting.py`. The first
two and the fuzzer cover nested loops, every way to leave a body, captures, tasks and appends.

**Do they catch mistakes?** Four were put in on purpose. The fixture and `collecting.py` each caught all of them:

- the count does not start again when a loop makes another vector
- growing loses the last element
- two vectors share their variables
- a vector is resized in place although it is still used

Two more changes were not caught, rightly. Not cutting the room leaves a valid vector that takes more memory. Ignoring other uses of a builder
changes nothing, since the compiler makes no such use today: the check only guards against a later change. A second finish counts as such a use,
and a test builds one by hand.

**The final compiler**, `3b80f34b`: `make bundle-cli` reaches its fixed point, `make boot-test` passes normally and with `TWINKLE_ALWAYS_COPY=1`,
as does `make npm-test`. `collecting.py`, `growing.py`, the random programs over vectors with room in both modes, and
`tools/program_fuzz/run.py`, 200 s normal and 150 s always-copy, found nothing. The other vector fuzzers last ran on `0d9f1b68`. `cargo test` was not repeated, since nothing in `src/` changed.
`collecting.py` now needs the new compiler as its reference too, since `baseline3` fails on loops that are left from within. It checks against its own model in any case.

`collecting.py` could not notice before if two vectors that were built in a loop shared an array, because it looked at each only in its round. Now it keeps them,
and writes and reads them after the loop. It appends in some rounds, several times, in inner loops, to two vectors, and
to vectors that had elements. Some loops also read or return what they build. Its inner loops and their vectors are also
in branches. Three more mistakes were put in on purpose, and it caught each:

- a new builder keeps the array of the one before
- a loop that reads the vector is accepted
- a loop that returns the vector is accepted

The fixture also catches a start that is taken for new although it was empty only in the first round.

### What was not tested

- Other engines than V8, and the playground.
- The compilers with the regions limited or left out: they were only measured, and built themselves identically.
- Why V8 switches to optimized code later without the regions, beyond the times of single runs.

## Ninth step: strings built in a loop

**Replaced** on 2026-12-28, see "Strings with room": `concat` no longer copies a string that grows, in any form of code, and the
rewriting of loops over strings described here is gone. That for vectors stays.

**Status:** Done, on `spike/runtime-uniqueness`. A loop that only appends to a string takes linear time, wherever in a function or block the string is
declared and wherever the loop appends. A variable of the module is covered too, see "Variables of the module" under "What stays slow". Before, that held for one append per round, not under `if`, to a string declared among the outermost statements of the function.
Everything else was quadratic. The loop may also ask for the length of the string and return it. Loops that use the string in another way are still quadratic, see "What stays slow".

### Design

**What holds the string.** Three variables of the function, no object:

- `whole`, a string, at first the one that the loop starts from
- `piece`, an array with what follows it
- `count`, how many bytes of `piece` are used

**Appending a chunk:**

| Case | What happens | Copies |
| --- | --- | --- |
| `whole` is empty | it becomes the chunk | nothing |
| `piece` is empty | it becomes the chunk, `count` its length | nothing |
| the chunk fits into `piece`, with at least one byte left | it is copied there | the chunk |
| else, and `piece` is a chunk as it came: it or the new chunk is as long as `whole` | the three are joined to a new `whole`, and `piece` is empty | all of it, but the new `whole` is at least twice as long |
| else | `piece` moves to an array of twice the length | `piece` and the chunk |

The first three are written out in the loop, the other two are one runtime function, `rt_str__grow`. At the end `whole` and `piece` are joined, or `whole` is
the result as it is.

So a loop that appends nothing returns the string it started from, and one that appends once to `""` returns the chunk. For three short chunks one string is
made instead of the two that `concat` makes. A long string is copied a few times in all, and a long start only once, at the end.

**No string that anyone else can see is written to.** Chunks are taken as `piece` without a copy, and others may know them. They need no mark: a chunk fills its array, and only an array
with a byte left is ever written to. Those come from `grow` alone, which always leaves some, and none leaves the function: the result is a copy.

**Which loops.** Every loop that appends to a string from outside of it and, but for its length and `return`, does not mention it in another way. The append may be under `if` or in a `case`, after `continue`, in inner loops, several
times per round, and to several strings. The string may be a parameter or a variable of any body, start empty or not, have been appended to before, and be set anew in each round of a loop
further out. If several loops around each other qualify, the outermost has the variables.

These are the same to the compiler now, for new vectors of unboxed elements too, where they were on the list of slow forms:

- `s.concat(a).concat(b)`, a chain in one expression. Between its parts the code must not leave the round, as in `s.concat(a).concat(if c { break } else { b })`: then
  `s` would not have got `a`
- `"${s}${a},${b}"`, which is lowered to such a chain. Before, it began with `"".concat(s)`, for the empty text in front, and that was no append to `s`
- `add(add(s, a), b)` with a helper that is put in place. It left a copy of `s` that was used at once, which is now removed in any code

**The length.** `s.len()`, `s.is_empty()`, `s == ""` and `s != ""` may stand anywhere in the loop, also in its condition and in what is appended. The answer is the length of `whole` and `count`, so nothing is copied. A comparison with `""` is
lowered to `s.len() == 0` in all code. In a chain, as in `s.concat(a).concat("${s.len()}")`, the variables have got `a` already and `s` has not. There the loop is rejected as before.

**`return`** of the string finishes it at that place, also within variants, records and tuples, `return .Ok((s, n))`. The variables are not used again after that. All the same they are left in order,
so that an append after it would not add the last part twice. Another statement with the string before the `return` still rejects the loop.

What finds and rewrites the loops is the code that was there, `builder_region_detect.tw` and `codegen/builder_region.tw`. What fills variables instead of an object is that of the eighth step.
The builder object of strings and its three runtime functions are gone.

**Very long strings.** V8 makes no array longer than 1 GiB less 32 bytes. Doubling reached that at half the length, so a loop could stop with "requested new array is too large" for a string that plain `concat` could make.
900 chunks of 1 MiB did, for example. Now the array has the greatest length instead, and strings up to that limit work (tried: 900 and 1,010 MiB).
The same went for vectors of unboxed elements, already in `baseline3`: 70 million appended `Int`s stopped, which works on `main`, where long vectors are trees. They use the same rule now, and 130 million work. More than 134 million `Int`s
do not fit into a flat vector.

| Question | Answer |
| --- | --- |
| `break`, `continue`, `return`, `try` | The variables belong to the function. Leaving it drops them, `break` finishes with what is there, and so does `return` of the string. |
| A chunk that is the string itself | Another use of it, so the loop is left as it was. A chunk that is made from it as well. |
| One string appended to another in the same loop | The other one is only appended to and gets the variables. The first is read, and does not. |
| A body that waits in a task | Variables belong to the call. |
| A string that is made in each round | Not from outside of the loop, so the loop is not taken for it. |

### By hand first

Hand-written Wasm, chunks of 1 to 40 bytes, start `""`, time against plain `concat`:

| Rounds | 1 | 2 | 3 | 5 | 30 |
| --- | --- | --- | --- | --- | --- |
| The builder object | 1.4x to 1.9x | 1.2x to 1.6x | 1.4x to 1.6x | 1.1x to 1.3x | 0.36x to 0.44x |
| `whole`, `piece`, `count`, joined up to 16 bytes | 0.4x to 0.8x | 0.7x to 0.9x | 0.6x to 1.0x | 0.6x to 0.9x | 0.3x to 0.5x |

With a start of 1,000 bytes the object took 3x to 5x for one append, since it copies the start. Two variables, one array with an exact length while it is short, were worse than
three: each append copies the start again until the array has room.

When to join was the only choice that mattered much. In compiled programs, not joining short strings takes 1.2x at 3 rounds, as one more array is made. Joining everything up to 16 bytes repaired that, but took up to 1.35x of the old builder for 16 chunks of one byte, which were
joined seven times. Joining only if the new part is as long as `whole` needs no such limit and is good at both.

### Results

Cycles against `baseline3`, chunks of 2 bytes, start `""`. "In a loop" and the forms below it run ten rounds of the outer loop. The last column is time in ms for 50,000 rounds, before and now;
in the row "Declared outside" for ten times as many. Above 1.05x in bold. Load 2 to 3.

| Rounds | 0 | 1 | 2 | 3 | 5 | 10 | 30 | 1,000 | 50,000 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Plain append | 0.78x | 0.72x | 0.77x | 0.63x | 0.79x | 0.71x | 0.89x | 0.95x | 0.12, 0.07 |
| Under `if`, always true | 1.02x | 0.80x | 0.92x | 0.85x | 0.95x | 0.59x | 0.35x | 0.18x | 81, 0.08 |
| Under `if`, every third round | 1.01x | 0.81x | 0.81x | 0.82x | 0.95x | 0.99x | 0.77x | 0.59x | 11, 0.04 |
| After `continue`, every third round | 1.02x | 1.01x | 0.82x | 0.94x | 0.87x | 0.93x | 0.43x | 0.29x | 36, 0.06 |
| Under `if`, one round in 200 | 1.00x | 1.01x | 1.01x | 1.01x | 1.05x | 0.92x | 0.96x | **1.07x** | 0.03, 0.03 |
| Under `if`, never true | 1.01x | 1.01x | 1.01x | 1.02x | 1.03x | **1.05x** | 1.04x | 1.05x | 0.02, 0.02 |
| Twice per round | 1.02x | 0.94x | 0.92x | 0.83x | 0.56x | 0.35x | 0.21x | 0.07x | 442, 0.13 |
| `s.concat(x).concat(x)` | 1.02x | 0.95x | 0.96x | 0.83x | 0.56x | 0.36x | 0.21x | 0.07x | 440, 0.13 |
| `"${s}${x}"` | 1.01x | 0.68x | 0.64x | 0.49x | 0.49x | 0.25x | 0.11x | 0.07x | 246, 0.07 |
| `add(add(s, x), x)`, a helper | 1.02x | 0.94x | 0.92x | 0.83x | 0.56x | 0.36x | 0.21x | 0.07x | 448, 0.12 |
| `for true`, exit between two appends | 0.83x | 0.87x | 0.96x | 0.74x | 0.62x | 0.34x | 0.20x | 0.06x | 517, 0.13 |
| Start of 10 bytes, under `if`, always true | 1.02x | **1.07x** | 1.02x | 0.85x | 0.61x | 0.52x | 0.30x | 0.18x | 80, 0.09 |
| Start of 10 bytes, never true | 1.02x | 1.01x | 1.02x | 1.02x | 1.02x | **1.07x** | 1.05x | 1.04x | 0.02, 0.02 |
| Two strings in turn | **1.07x** | 0.92x | 0.87x | 0.79x | 0.81x | 1.04x | 0.53x | 0.29x | 44, 0.08 |
| In a loop | **1.07x** | 0.81x | 0.93x | 0.81x | 1.01x | 0.59x | 0.33x | 0.18x | 81, 0.07 |
| In an `if` in a loop | 1.05x | 0.83x | 0.92x | 0.87x | 1.01x | 0.65x | 0.39x | 0.28x | 41, 0.05 |
| In a `case` in a loop | 1.04x | 0.82x | 0.91x | 0.87x | 1.01x | 0.65x | 0.39x | 0.27x | 40, 0.05 |
| Two loops deep | 1.04x | 0.77x | 0.85x | 0.83x | 1.02x | 0.60x | 0.34x | 0.18x | 82, 0.10 |
| In a loop, every third round | **1.08x** | 0.82x | 0.88x | 0.89x | 0.97x | 1.01x | 0.73x | 0.60x | 11, 0.04 |
| In a loop, never true | **1.07x** | 1.04x | **1.06x** | **1.05x** | **1.06x** | **1.05x** | 1.04x | 1.04x | 0.02, 0.02 |
| Declared outside, appended to in the inner loop | **1.08x** | 0.69x | 0.48x | 0.39x | 0.31x | 0.23x | 0.13x | 0.02x | 18,600, 0.7 |
| Loop in an `if`, string outside | 1.01x | 0.80x | 0.93x | 0.87x | 0.96x | 0.58x | 0.33x | 0.17x | 79, 0.07 |
| Two loops, one after the other | 0.89x | 0.79x | 0.91x | 0.72x | 0.65x | 0.49x | 0.39x | 0.10x | 463, 0.24 |
| After an append before the loop | 1.01x | 1.03x | 1.03x | 0.83x | 0.61x | 0.49x | 0.29x | 0.17x | 81, 0.09 |
| Outside, set to `""` in each round | **1.08x** | 0.80x | 0.90x | 0.85x | 1.03x | 0.60x | 0.33x | 0.18x | 84, 0.10 |

All forms take about the same per append now, 1.2 to 2.5 ns at 50,000 rounds. The plain form was linear before.

**With reads of the length and `return`**, measured in the same way, and with the time for 50,000 rounds before and now. The separator is one byte:

| Rounds | 0 | 1 | 2 | 3 | 5 | 10 | 30 | 1,000 | 50,000 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `if s != "" { s = .concat(",") }`, then an append | 1.02x | 0.79x | 0.91x | 0.93x | 0.66x | 0.42x | 0.22x | 0.08x | 309, 0.16 |
| The same with `s.len() > 0` | 1.02x | 0.81x | 0.93x | 0.95x | 0.66x | 0.40x | 0.22x | 0.08x | |
| The same with `s != ""` in a loop | **1.08x** | 0.74x | 0.81x | 0.96x | 0.59x | 0.41x | 0.21x | 0.09x | 294, 0.13 |
| `if s.len() > max { break }` | 1.00x | 0.79x | 0.93x | 0.88x | 0.98x | 0.60x | 0.36x | 0.18x | 88, 0.08 |
| `for s.len() < max { … }` | 1.01x | 0.83x | 0.86x | 0.88x | 1.02x | 0.59x | 0.33x | 0.17x | 86, 0.07 |
| `"${s}${s.len()}"` | 0.98x | 0.75x | 0.70x | 0.66x | 0.67x | 0.56x | 0.31x | 0.09x | 415, 0.56 |
| `return s` | 1.03x | 0.82x | 0.85x | 0.80x | 0.84x | 0.50x | 0.29x | 0.17x | 89, 0.07 |
| `return .Some(s)` | **1.08x** | 0.88x | 0.98x | 0.94x | 0.98x | 0.60x | 0.33x | 0.17x | 85, 0.07 |
| `return (s, i)` | **1.07x** | 0.85x | 0.94x | 0.89x | 0.94x | 0.59x | 0.35x | 0.18x | |

Eleven forms of the first table were measured again with this, at 0, 1, 3, 10 and 100 rounds against the compiler before: 0.98x to 1.02x, but for loops that never append in a loop, 0.89x to 1.04x with the same instructions.

**Above the limit of 5%:**

- An inner loop that runs 0 rounds, and a function that returns from the first round, up to 1.08x. Three variables are set each time the loop is reached, 0.4 ns more on 1.3 ns when the outer loop does nothing else.
- A loop that seldom or never appends, up to 1.07x at some lengths. Such a round takes 0.36 to 0.39 ns in both compilers.
- One append to a short start, 1.07x.
- The plain form with chunks of 40 bytes at exactly 8, 16 and 32 rounds, 1.22x, and 1.03x at 15. The array of the old builder was full to the byte there and became the string. At 6, 7, 9 to 12, 17, 20, 24, 33 and 48 rounds it is 0.79x to 0.88x.

**Other chunks**, plain form, cycles:

| Rounds | 1 | 3 | 5 | 30 | 300 | 3,000 | 20,000 | 200,000 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 byte | 0.75x | 0.74x | 0.85x | 0.81x | 0.77x | | | |
| 2 bytes | 0.72x | 0.63x | 0.79x | 0.89x | | 0.75x | 0.76x | 0.65x |
| 40 bytes | 0.58x | 0.48x | 0.79x | 1.05x | 0.90x | 0.95x | 0.95x | 0.85x |
| 480 bytes | | | | 1.00x | | 0.81x | 0.73x | 0.81x |

The highest of the long ones are 1.06x with 1,000 chunks of 40 bytes and 1.10x with 14,000 of 480.

**The copy at the end is part of the loop's own function.** As a runtime function it was called once per string. If V8 optimizes the caller while its first loop still runs, it has not seen that call yet and leaves it out of line, and
the function itself is called too seldom to be optimized at all. Its quick first code sets a new array byte by byte. So strings of 480 to 800 KB took 1.4x to 2.0x. The old builder had the same problem from about 960 KB on, which is why
long strings of 40-byte chunks now take 0.58x to 0.85x.

**Memory.** The result has its exact length, as before. While it is built there are up to 2x of it in the array, and the copy. For one string of 80 MB the process takes 307 MiB, before 216, and
for one of 40 MB 116, before 155: it depends on where the doubling falls. A million strings of 60 bytes take 192 MiB, as before.

**Benchmarks**, time against `baseline3`, geometric means: `accumulator_loops` 0.31x to 0.36x for the rows that were there before this step, where it was 0.81x. The three rows that were added here take next to nothing of the time before, but for short strings, 0.90x. Then, `string_bytes` 0.95x, `vector_growth` 0.92x to 0.95x,
`vector_element_types` 0.94x, `vector_container` 0.97x, `vector_update_forms` 0.99x, `dict_record_updates` 1.00x, AWFY 1.00x to 1.03x. In AWFY `sieve` takes 1.20x to 1.32x and `towers` 1.03x. Both did before this step
(1.24x and 1.02x). In `string_bytes` no row is above 1.01x, and `rebuilt` takes 0.82x, `base64` 0.87x, `join` 0.88x.

Single rows of loops over vectors took 1.1x to 1.7x in one run and not in the next. Three of them that were higher than with the compiler before this step (`stack`, `append record`, `record Int`) have the same code as there but for the numbers in names,
and the last two, run alone, take the same cycles, 0.99x and 1.00x. The others were not looked into.
Very short stacks take 1% more instructions with the check for the longest array, and 0.8x of the cycles of `baseline3`.

**The compiler building itself:** 153.1 G instructions, before 151.8 (+0.9%), 11.7 s of CPU time against 11.6, and 1.79 GiB in both.

### What stays slow

**No longer true for strings:** of the table below, only appending in front is still quadratic, see "Strings with room".

Any other use of the string in the loop leaves it as it was, quadratic. Same cost as before, cycles 0.96x to 1.02x at up to 1,000 rounds. Time for 50,000 rounds, chunks of 2 bytes, where an append that qualifies takes 0.1 ms:

| Form | ms |
| --- | --- |
| A length in the middle of a chain, `"${s}${x}${s.len()}"` | 280 to 340 |
| A comparison with another string, `if s == x`, or `case s { "" => … }` | 12, and 56 for the `case`, which adds a separator |
| `return` of something made from the string, `return "${s}!"`, or after another statement that uses it | 12 |
| `return` of a list with it, `return .Ok([.Some(s)])` | 82 |
| A closure that captures it | 82 |
| `s = if c { s.concat(x) } else { s }`, the branch as a value | 11 |
| A helper that appends in some cases only, `s = add_if(s, x, c)` | 11 |
| A string in a field of a record, `r.s = r.s.concat(x)` | 82 |
| `xs.fold("", fn(s, x) { s.concat(x) })` | 81 |
| `s = x.concat(s)`, appending in front | 81 |

**Variables of the module.** Loops at the top level of a file run at the speed of a function, with two exceptions
below. This is the first form anyone writes, as a program has no `main` function, and a string that grew there was quadratic.

Only top-level code stores to such a variable. Named functions read it when they run; closures of top-level code have a
copy. So the pass `opt/module_vars.tw` keeps variables in local ones:

- A variable that a loop uses and that no function and no other module mentions is a local variable altogether.
- Any other one is held in a local during the outermost loop that stores to it, and stored back after that loop, if nothing
  that runs in the loop reads it. The module variable is empty meanwhile, so that the vector in it has one owner.

What runs in a loop is found by following calls. A call of an unknown function counts as a call of every function whose value
is taken anywhere, and so does an operation that may let another task go on. The host cannot see a variable half way, as it
gets no function before the top-level code has ended, and nothing runs after a trap in that code. Helpers are now put in
place and records taken apart at the top level as well.

| 100,000 rounds, ms | In a function | Top level before | Now | Now, if a function reads it elsewhere |
| --- | --- | --- | --- | --- |
| `s = s.concat("ab")` | 1.9 | 944 | 1.9 | 1.9 |
| `v = v.append(i)` | 0.71 | 2.9 | 0.75 | 0.88 |
| `v[i] = x` | 0.71 | 12.7 | 0.70 | 0.53 |
| `v[i] = x`, elements that are references | 0.93 | 14.1 | 0.89 | 4.2 |
| Record update | 0.52 | 1.3 | 0.51 | 0.51 |
| Nested loops | 0.97 | 11.4 | 0.93 | 0.63 |

What makes such a loop slow again. Each costs what it cost before, not more:

- The loop calls a function that reads the variable, directly or through others. A string is quadratic then, and a write to a
  vector copies a path. The same holds if it calls a function value, also through an iterator or `Cell.update`, and a function
  that reads the variable is used as a value anywhere.
- The program spawns tasks, the loop does something that may wait, and a function that reads the variable is used as a value
  anywhere. What may wait is awaiting, yielding, a send or receive on a channel, and any call of an `extern` function, which
  `time.sleep` and most of the standard library's host access are. Ranges, cells, `println` and `error` do not.
- The loop has a `return` at the top level, and a function reads the variable.
- The file has more than 500 variables that loops use. Those after the first 500 are held during a loop only, and after 500
  times not even that (`max_moved_variables`). The engine limits the locals of a function, and passes take longer with many.

Two forms are faster than before but not as fast as in a function: vectors with elements that are references, if a function
reads the variable, and vectors that a function reads in a program that spawns tasks. A suspended task may still have the
vector from before the loop, so the module variable is not emptied and the first write copies.

A possible next step is to write `v[i] = x` in place on the module variable itself, for loops that call a function which
reads it.

What it would take, none of it was built:

- **Any use just before a `return`**, such as `println(s)` or a closure: almost nothing. The string is finished there anyway, and the check of what stands between would only have to look for ways back into the loop.
- **`s == "abc"` and `s.starts_with("abc")`**: a small runtime function for each that reads both parts. No copy.
- **The branch as a value**: turning it into a statement.
- **`println(s)`, closures and other uses of the whole string in each round**: they need the string, which is a copy per round. Quadratic by nature.

### Criteria

| Criterion | Result |
| --- | --- |
| All forms take linear time and cost about the same | **met** for every loop that only appends, asks for the length or returns the string |
| No form more than 5% slower at any length | **met, with the exceptions above**: up to 1.08x for loops of 0 rounds, up to 1.07x where little or nothing is appended, 1.22x at powers of two of the plain form with chunks of 40 bytes |
| Interpolation behaves like `concat` | **met** |
| No other use of the string is allowed | **met**, but for the length and `return`. Within a chain not even these |
| Analysis within one function | **met** |
| Few lines | **met**, the compiler is 106 lines longer than before this step, 18 shorter without the length, `return` and the longest arrays, which take 111 and 13 |

### The limit of 1,500 lines

**It is exceeded, by about 1,160 lines**: 2,660 of what counts, namely the three optimizations of the sixth step, the vector regions and `collect` without a builder.
What makes strings linear is not counted, and neither are the builder regions, because without them time is quadratic. Without the vector regions it would be about 1,500, but they were kept for `sieve`. The limit
no longer holds, see "Principle".

### Correctness

On the final code: `make bundle-cli` reaches the fixed point, `make boot-test` passes, also with `TWINKLE_ALWAYS_COPY=1`, and so does `make npm-test`. No problems in 1,800 programs of
`tools/vector_fuzz` (400 of them from the new `strings.py`), in 200 of the generator for vectors with spare room in both modes, and in `tools/program_fuzz` with 86 seeds per kind of program, and 31 with copying forced.

New are the fixture `string_loops`, tests of the detector for each form and each place, `tools/vector_fuzz/strings.py`, and a test that notices quadratic time without a clock: it compiles 23 loops in 7 places each, and 6 that return the string, and looks for
`concat` in the generated code, of which nothing may be left. The fixture compares each result with one that is joined from bytes, for six kinds of chunks, six starts and up to 40 rounds, and checks that the start and the chunks have not changed. The
fuzzer prints a program as Twinkle and runs the same in Python. In 4 programs that were looked at 128 loops were rewritten and 532 left as they were.

**Do they catch mistakes?** These were put in on purpose:

| Mistake | Caught by |
| --- | --- |
| The start of the loop is written to | fixture, fuzzer |
| `count` does not start again when a loop makes another string | fixture, fuzzer |
| The parts are joined in the wrong order | fixture, fuzzer |
| The end forgets `piece` | fixture, fuzzer |
| `break` within a chain is accepted | fixture, detector test, fuzzer |
| A string that is made in each round is taken for one from outside | detector test and fuzzer. The detector test caught it only after it was corrected |
| A chain that appends the string to itself is accepted | detector test, and fixture and fuzzer since they have such a chain |
| An append to the string within another one, `s.concat(a).concat(if c { s = .concat("lost")  "b" } else { b })`, is accepted | fixture, detector test, fuzzer, all three only since they have this form |

| The length without `count` | fixture, fuzzer, other suites |
| The length is read after the first part of a chain | detector test, fuzzer, and the fixture since it has the plain form |
| The string is finished twice, and the last part added twice | fixture, fuzzer. With the variables left in order, as they are now, finishing twice changes nothing |
| `return` gives the string from before the loop | fixture, fuzzer |
| Other statements before the `return` are accepted | detector test. The rule is narrower than it needs to be, see above |

The append within another one was nothing that was put in on purpose at first. Without the check no test failed, so it was taken out as unnecessary, and gave wrong results in such programs: the inner append is lost, as
the outer one started from the string before it. Reading the code again showed it. The check is back.

One more changed no result, rightly: joining also when `piece` has room only costs time.

A mistake in how fast arrays grow would only show in the benchmarks. `accumulator_loops_bench.tw` has three more rows for strings.

### What was not tested

- Other engines than V8, and the playground.
- Strings above 1,010 MiB. The largest arrays were tried by hand only, no test does it, as it takes 3 GB of memory.
- Chunks of very different lengths in one loop, except for correctness.

## Vectors of a record in a record

`h.g.a[i] = v` in a loop copied the vector on every write if `g` had a second vector field. The pass that marks shared vectors told
the fields of `h` apart, but not those of `h.g`, so `a` and `b` counted as one vector that is still in use. Now a field that is a
record has its own fields told apart too. 200,000 writes to a vector of 2,000 `Int`s, in ms:

| Path | `main` | Before | Now |
| --- | --- | --- | --- |
| `h.g.a[i] = v`, `g` with one vector | | 0.6 | 0.6 |
| `h.g.a[i] = v`, `g` with several | 17 to 20 | 14 to 19 | 0.4 |
| `o.h.g.a[i] = v`, `g` with several | 16 to 20 | 14 to 18 | **14 to 18** |

The last form was slow because all vectors of a field counted as one from the third level on. Since dicts take part (next section), the
vectors and dicts of a record are told apart at any depth, up to 256 for one record. Those beyond that are marked as shared when they are stored.

## Dicts

A dict is updated in place under the same rules as a vector: a mark in its header says that nothing else leads to it, and the same pass
clears the mark. That is the case for a dict in a variable or in a field of a record, also through functions. A dict that is stored in a
vector, an enum, a cell, a closure or another dict is marked as shared, and its next update makes a new one.

A tree is slower to update and to read, also in place, because its nodes hold the hash and are found through several arrays. So a dict that nobody shares is
a flat table (`codegen/runtime/flat_dict.tw`): keys and values in one array, in the order in which they were added, and an index of
hashes. The tree is what older versions share.

| A shared dict is updated | What happens |
| --- | --- |
| up to 8 entries, or 16 for each update in place since the last copy | the flat table is copied |
| otherwise | it becomes a tree, once, in its own header, and the new version shares its nodes |
| a tree with a single owner has had as many updates as it has entries | it becomes a flat table again |

So a copy or a change of form is always paid for by earlier updates, and sharing a dict once does not make it slow for good.

This is not the `MutDict` that [mutdict-dense-freeze-input.md](mutdict-dense-freeze-input.md) stopped. That one was for regions found at compile
time and had to become a tree at the end of each region. Here nothing is converted unless a version is kept.

Decided against, with the self-build as the measure:

- **Following only the fields of records that some update in the program may reach.** 3% faster, but one line can then change the speed of code elsewhere.
- **Leaving out marks that an earlier one in the same function makes unnecessary.** No difference.
- **Tables of up to 8 entries without an index.** Twice as fast for many tiny dicts, 5 to 25% slower lookups in all others, no difference for the compiler.
- **Copying shared dicts of up to 16, 24 or 32 entries.** Slower than the tree in a loop that makes many versions of one dict.

### Loops over the entries

A loop used to copy the keys into a vector and look every key up again. Now it reads the array of the entries where it is, in the order of the
keys, and skips the removed ones. It hashes and compares nothing, and it reads only what the body uses. A loop over a `Set` does the same with
the dict in the set. The lowering is in `lower_core/iteration.tw`, for all forms of the loop and for `collect`.

The loop goes over the dict as it was when it began, so the array may not change below it. The loop holds the array only, not the dict, so it does
not count as a second reference: that would make the first update in the body copy the whole dict, or turn it into a tree. Instead
the array is lent (`own_LENT` in the header):

| The body | What happens to the array that the loop reads |
| --- | --- |
| changes a value or removes a key | The dict first takes a copy of the array, without the index. After that it is on its own, so this happens at most once for each loop that begins |
| adds a key | It is written behind the last entry that the loop reads |
| makes the table grow, closes gaps, or changes between table and tree | These always make new arrays |
| updates a dict that is shared | It is only read, for the copy or for the tree |

Nothing says when a loop is over, so the first change after a loop copies the array too. This is the price: a loop that leaves at
its first entry, followed by a change, costs time for all entries. A count of running loops would avoid it, but has to be right on `break`, `return`
and in tasks, and without any copy at all (which is wrong, but shows what is to gain) the compiler was not faster.

A tree has the values in its nodes. If the body uses them, the entries are put into a new array in one walk over the nodes, each at its place in the
order. For the keys alone the order is copied, as before.

In ns for each entry, medians and quartiles of 7 alternating runs on an M-series Mac with a load of 4 to 9:

| 5,000 entries | `Int`: before | now | `String`: before | now |
| --- | --- | --- | --- | --- |
| `for k in d` | 2.7 (2.5 to 3.0) | 0.7 (0.7 to 0.8) | 15.5 (15.3 to 17.3) | 1.1 (1.0 to 1.1) |
| `for _, v in d` | 6.0 (5.8 to 6.2) | 0.9 (0.9 to 1.0) | 27.3 (26.2 to 32.2) | 1.0 (1.0 to 1.0) |
| `for k, v in d` | 6.0 (5.9 to 6.1) | 1.2 (1.2 to 1.2) | 27.2 (26.0 to 29.5) | 1.7 (1.7 to 1.9) |
| `for x in set` | 4.2 (4.1 to 5.1) | 0.4 (0.4 to 0.4) | 20.1 (17.9 to 21.1) | 0.4 (0.4 to 0.4) |
| `d.values()` | 17.8 (17.7 to 17.9) | 5.1 (4.7 to 5.1) | 42.5 (41.2 to 58.2) | 5.0 (4.7 to 5.1) |
| `for k, v in d { d[k] = v + 1 }` | 40 (39 to 45) | 12 (11 to 12) | 86 (72 to 90) | 20 (18 to 20) |
| `for _, v in d`, a tree | 17.1 (16.7 to 17.5) | 3.7 (3.6 to 3.9) | 46 (39 to 48) | 3.7 (3.6 to 3.7) |
| left at the first entry, then a change | 1.5 (1.4 to 1.5) | **2.8** (2.7 to 4.9) | 10.8 (10.2 to 14.4) | 3.0 (2.8 to 5.4) |

With 100,000 `Int` keys the last case goes from 1.3 to 5.3, and loops that update the dict need more memory at their peak, because the array of
the entries is larger than a vector of keys. The compiler builds itself with 2% fewer instructions, `lint` and `fmt` did not change.

`==` on dicts and `Set.iter()` still go over the keys as before.

### Trees in place

After a dict was shared it is a tree, and until it has had as many updates as entries each update copied a path, even if the older version
was long gone. Now the nodes have marks like those of vectors (`codegen/runtime/owned_tree.tw`): one bit for each part of the hash that can lead
to a child. The first update after a version was kept copies one path and marks it, later ones write into what is marked.

| Update | In a tree with one owner |
| --- | --- |
| Value of a key | Written into the entry if that is marked, otherwise a new entry |
| New key | The parents stay. The array of the last node is still made anew, because it has no room, and the key is appended to the order |
| Removed key | The same, and the key is cleared in the order in place |
| Among keys with one hash | The list is copied, its parents stay |

What makes it sound is that the mark in the header of a tree now also says that nothing else leads to its root. Every update starts from the
header, and `retire` clears that mark. So it is enough that no other operation leaves a marked header above shared nodes:

- `set` and `remove`, which keep the dict they are given, retire it first. The new dict has a root of its own.
- A shared dict that is given up is not marked. The new header starts with a copied root, and the marks in the nodes that it takes over are out of reach,
  because a node only counts as owned if all nodes above it are.
- The order of the keys has a mark of its own in the header. A new version whose keys are the same shares the order and does not get it.
- Changing between table and tree and closing gaps in the order copy all nodes. Loops, `keys` and `==` hold no nodes while the dict can change: a loop reads an array of its own.
- An entry that is left alone in a list of keys with one hash may be shared, so its mark is cleared.

The pass in `backend/runtime_ownership.tw` did not change.

Against the commit before, in ms, median and quartiles of alternating runs on an M-series Mac with a load of 3 to 28:

| | Before | Now | Pairs |
| --- | --- | --- | --- |
| `twk lint` on the compiler | 849 (843 to 860) | 806 (798 to 814), **-5%** | 60 |
| The compiler building itself | 3,392 (3,355 to 3,524) | 3,368 (3,342 to 3,574), no clear difference | 14 |
| `twk fmt` | 1,002 (988 to 1,044) | 990 (983 to 1,043), no difference | 14 |

`lint` allocates 21% less and the build 6% less. Peak memory is the same. The compiler is no larger, a program that uses dicts grows by about 3 KB.
AWFY is unchanged.

One update of a tree with 10,000 entries, in ns:

| A version is kept | `Int`: value | new key | remove | `String`: value | new key | remove |
| --- | --- | --- | --- | --- | --- | --- |
| never | 121 to 36 | 145 to 73 | 274 to 123 | 135 to 59 | 165 to 94 | 317 to 151 |
| after every 100 | 118 to 61 | 146 to 87 | 281 to 137 | 135 to 84 | 174 to 106 | 321 to 167 |
| after every 10 | 121 to 82 | 147 to 111 | 282 to 175 | 131 to 108 | 165 to 127 | 306 to 203 |
| after every 3 | 122 to 93 | 149 to 123 | 286 to 228 | 136 to 118 | 167 to 139 | 308 to 252 |
| after each | 122 to 117 | 149 to 148 | 282 to 278 | 139 to 141 | 169 to 166 | 309 to 296 |

Reads measured up to 17% slower in one build, but the same with unrelated code in front of the program: it is where the code lies. One
case did not go away in six such layouts: `has` in a table of 100 `String` keys, 11.3 to 12.1 ns, although its code is the same instruction for instruction.


## Collecting boxed elements

A new vector of strings, records, enums or other references is filled in variables of the function too, like the unboxed ones of the
eighth step. It is still a tree with leaves of 32 elements, so there are three variables: the last leaf, the number of elements in it, and
the vector of the full leaves before it. `codegen/growing_arrays.tw` finds these vectors by the same scan. The runtime is called only when
the leaf is full (`more_leaf_room`) and at the end (`with_last_leaf`).

Before, every such `collect` made a builder object and a leaf of 32 slots in advance, and most results are empty or have one or two elements.
Now nothing is allocated before the first element. The first leaf has room for 4, then 12, then 32 elements; every later one has 32 at once.
Because the length of a last leaf is the number of its elements, a leaf with room left is copied to its exact length at the end.

| Records in a `collect` | 0 | 1 | 3 | 8 | 16 | 31 | 33 | 1,000 | 100,000 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Time, before is 1 | 0.30x | 0.54x | 0.57x | 0.67x | 0.92x | 0.80x | 0.86x | 0.85x | 0.96x |

Of the AWFY programs `storage` takes 0.71x, as it collects many vectors of vectors, and the others are the same.

The compiler building itself takes 1% less, which is hardly more than the noise. It makes 6 million such vectors, more than half of them empty, and filling them did get faster.
But V8 decides from the amount of allocation when to look through the whole heap, and now does so once more. With a heap that is large from the start
the build takes about 3% less. Peak memory is about 15% lower.

What still uses the builder object:

- `concat`, which starts with a full leaf of 32 slots
- the runtime itself, in `make`, `gather` and `sort`

### Appends in some rounds only

A new vector of boxed elements may be appended to anywhere in the loop, like an unboxed one: under an `if`, in both branches, several times per round, in
an inner loop, and in a loop that is itself in a body. One loop may fill several. Before, a loop that collects 30 elements
took 6.5x of the time if it appended in both branches of an `if` instead of without one, as every element was then appended to a finished vector.
Now it takes the same.

Records, time against the version before, which had only `collect` and unconditional appends. "Half" and "few" are the rounds that append, 1 of 8 for few:

| Elements | 0 | 1 | 2 | 3 | 5 | 8 | 16 | 30 | 33 | 100 | 1,000 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Every round | 1.01x | 0.89x | 0.90x | 0.89x | 0.92x | 0.88x | 1.01x | 1.01x | 0.99x | 1.03x | 1.01x |
| Half | 0.84x | 0.89x | 0.63x | 0.47x | 0.54x | 0.37x | 0.45x | 0.19x | 0.20x | 0.24x | 0.30x |
| Few | 0.89x | 0.97x | 0.74x | 0.66x | 0.73x | 0.57x | 0.59x | 0.31x | 0.33x | 0.41x | 0.47x |
| Both branches | 0.85x | 0.88x | 0.71x | 0.51x | 0.56x | 0.35x | 0.42x | 0.16x | 0.17x | 0.19x | 0.25x |
| In an inner loop | 0.91x | 0.80x | 0.76x | 0.77x | 0.45x | 0.39x | 0.46x | 0.19x | 0.17x | 0.22x | 0.26x |
| Vector and loop in a loop | 0.76x | 1.00x | 0.68x | 0.53x | 0.52x | 0.35x | 0.42x | 0.16x | 0.17x | 0.19x | 0.25x |
| Two vectors | 0.62x | **1.11x** | 0.67x | 0.55x | 0.61x | 0.42x | 0.48x | 0.17x | 0.19x | 0.21x | 0.26x |
| Three vectors | 0.63x | 1.03x | 0.73x | 0.54x | 0.60x | 0.47x | 0.47x | 0.18x | 0.19x | 0.21x | 0.26x |
| 1 round of 64 | 0.69x | 0.76x | 0.69x | 0.73x | 0.77x | 0.75x | 0.71x | 0.58x | 0.58x | 0.57x | 0.57x |

Unchanged code varies by up to 10% between two programs, depending on where it is placed.

**What a single element cost.** At first one loop that filled two or three vectors with one element each took up to 1.4x. The first array was made by the general step that
copies what is there, here nothing, and `array.copy` is a call out of the compiled code in V8 even then. Now the function makes the first array
itself, and up to 4 elements are copied one by one. `collect` gained from it too, up to 12% for 1 to 5 elements.

Vectors of one element still made an array for 4 that was thrown away at the end. That is gone too, see the next section, and so are the loops that
went on from an existing vector and appended one by one.

The compiler building itself takes 1% to 2% less, with 5% less memory, and its code is 0.6% larger. `storage` takes 0.85x and `bounce` 0.95x.

Not done:

- **Doubling the first leaf from 4.** With one `array.copy` per step. One array more, and vectors of 17 to 30 elements became up to 1.15x slower than with the builder.
- **A first leaf of the exact length when it is known**, as for `collect` over a vector without `continue`. Not tried. The copy that it would save
  takes a few nanoseconds for a short vector.

### Loops that go on from an existing vector

`a := base` followed by a loop that only appends to `a`, in any rounds and any number of times, is filled in variables as well. `base` can be a parameter, a
field, a result, a slice, or what an earlier loop filled. Before, only a loop with a single unconditional append was, with a builder object. Every other one
appended to a finished vector: 30 records took 500 to 600 ns, against 70 ns for a new vector.

**Nothing happens before the first append.** The function keeps `before`, the vector that the loop starts from, and a loop that appends nothing gives back
just that. A new vector is the case where `before` is empty, so there is one mechanism, and `builder_region_detect.tw` has one rule for vectors and strings.

**The first element stays in a variable.** The second one makes the array for 4. If the loop ends with one element, it is a plain append to `before`. So a vector of one
element makes no array that is thrown away, and a large base with one or two appended elements costs what it did before.

**The last leaf of `before` is not touched.** It is joined with the new elements when their first array is full, or at the end (`after_tail`), always into a new array. After
that `before` is without a last leaf and the loop is the same as for a new vector. If the first new element fills the last leaf, or that is full already, the element is pushed at
once, since the two would end up in different leaves.

**Unboxed vectors that nothing else has** are the exception. The loop takes over their array at the first append and stores into it, and the end writes array and length back.
Whether nobody else has the vector is asked at run time, as for `append`. So the start of such a loop counts as a use that may change the vector (`runtime_ownership.tw`),
and gives up the claim of any other name that is still in use. A vector of up to 32 elements that is shared is joined flat. A longer one becomes a tree when the new part is
not longer than it is.

Time against the version before, both branches of an `if` append. "Shared" is a base that is used again, "own" one that nothing else has:

| Elements appended | 0 | 1 | 2 | 3 | 5 | 30 | 1,000 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Records, shared, 1 element | 2.19x | 1.24x | 1.12x | 0.77x | 0.69x | 0.17x | 0.25x |
| Records, shared, 33 | 2.38x | 1.16x | 1.09x | 0.74x | 0.67x | 0.17x | 0.26x |
| Records, shared, 1,000 | 2.24x | 1.18x | 0.97x | 0.68x | 0.91x | 0.34x | 0.38x |
| Records, shared, 100,000 | 2.30x | 1.05x | 1.05x | 1.05x | 1.02x | 0.63x | 0.57x |
| Records, own, 1 | 1.99x | 1.06x | 0.78x | 0.57x | 0.65x | 0.21x | 0.24x |
| Records, own, 33 | 2.00x | 1.08x | 0.82x | 0.64x | 0.65x | 0.32x | 0.25x |
| Records, own, 1,000 | 1.96x | 1.05x | 0.84x | 0.72x | 0.74x | 0.52x | 0.43x |
| `Int`, shared, 1 element | 1.84x | 1.31x | 1.21x | 1.13x | 0.95x | 0.83x | 0.67x |
| `Int`, shared, 33 | 1.87x | 1.24x | 1.08x | 0.75x | 0.59x | 0.18x | 0.10x |
| `Int`, shared, 1,000 | 1.94x | 1.14x | 0.90x | 0.61x | 0.49x | 0.29x | 0.11x |
| `Int`, shared, 100,000 | 1.94x | 1.06x | 1.11x | 1.04x | 0.92x | 0.35x | 0.15x |
| `Int`, own, 1 | 2.02x | 1.42x | 1.08x | 0.90x | 0.76x | 0.63x | 0.49x |
| `Int`, own, 33 | 1.93x | 1.33x | 1.02x | 0.89x | 0.74x | 0.56x | 0.57x |
| `Int`, own, 1,000 | 1.87x | 1.38x | 1.02x | 0.89x | 0.76x | 0.70x | 0.61x |

With one append in 64 rounds the times are 0.6x to 0.9x for nearly all of these, also for no and for one append. New vectors keep what they had, against `collect` as it was before the last
section: two vectors with one element each take 0.8x instead of 1.1x, three 0.9x to 1.0x instead of 1.0x to 1.3x, and plain loops of 3 to 11 elements 0.8x to 1.0x.

The compiler building itself takes about 5% less time and instructions than the version before, although its code is 1.3% larger. The AWFY programs together are 7.5% larger.

**What got slower:**

- **Loops of a few rounds that append nothing or once**, called all the time: 1 to 2 ns per loop. They take 2 to 3 ns instead of 1 to 1.5, and 5 to 9 ns instead of 4 to 8. The work
  is the same, and without inlining in V8 the times are too. The function with the loop is now too large to be put into its caller.
- **`storage`** takes 0.88x to 0.95x of the time before "Appends in some rounds only", and took 0.80x to 0.86x with that alone. It collects 1 to 10 elements, a random number each time. The first two
  elements take different paths now, which is probably harder to predict. The array for 4 at the first element would bring that back, and with it the loss for vectors of one element.
- A round that does not append is the same code as before, but V8 assigns registers differently, and such rounds took between 0.7x and 1.2x in different programs.

**Tried and not kept:**

- Putting the second element directly into the new array instead of storing it afterwards. 3% for `storage`, but rounds without an append then took 1.3x to 1.7x.
- Asking for the own array of an unboxed vector before the loop. 1 to 2 ns for every loop that appends nothing.

**Not done: room at the end of boxed leaves,** so that a plain `append` to an owned vector copies nothing, as unboxed ones do. By the times of unboxed
vectors that would bring 30 records from about 500 to an estimated 80 to 90 ns, still more than in variables, and does nothing for a shared base. It would help appends outside of loops. It
touches everything that takes the length of a last leaf for the number of its elements.

## Not built: small records travel as their fields

**Status:** Not built. It was measured by hand, and the recommendation was not to build it in this form, see "By hand first".
The study that followed led to parts for `Option` and `Result` only, decided by the type alone, see
[values-in-parts.md](../design/values-in-parts.md).

`permute` (3.25x of today) and records in recursion (2.2x) allocate a record per call only to hand
its fields on. Let a function take and return such a record as separate values.

Each function decides this **from its own body and signature**: a record parameter or result is
passed as its fields if the function never needs it whole. Callers follow the signature. This is
the second fact that may cross functions, next to "this parameter is only read". Recursion needs
no treatment of its own, and no group of functions is analyzed. A limit on the size of recursive
groups was considered and rejected: one more function in a group would make all of them slower for
no reason that a reader can see.

- Only records with few fields, at most 4 to 6, to be settled by measuring.
- A function that needs the record whole, to store, capture, compare or print it, keeps it whole.
- Function values, exports and externs use the ordinary form, through a wrapper where needed.
- A record that has its own `eq`, or a part that has, must not show that it was rebuilt.

Alone this was thought not to be enough for `permute` (it is, see the results below). By hand, with 1,715 ms now and 915 ms for today's compiler:
one check for the four accesses in `swap` gives 1,254 ms, and passing the fields as well 710 ms. The
single check for straight code belongs to the experiment, as an extension of checking once per loop.

Keep it only if `permute` is below 2x of today, nothing else is more than 5% slower, output is the
same in every check, and all local optimizations together stay within 1,500 lines. Even without the
vector regions nothing is left. With them, as it is now, the limit is exceeded by more than 1,100. Otherwise accept `permute` as it is.

### By hand first: the simple ending in the caller

Before any code is written for this section, measure one more idea by editing programs only. A
recursive function often starts with a short ending, such as `if n == 0`. If the caller checks it
and handles it on the spot, the calls at the bottom go away. In `permute` with 6 elements these are
5,040 of 8,660 calls, 58%. Copying the whole function into itself once would remove only 32%, and
the code grows with each level, so that is not planned.

Edit `permute` and a walk over a tree, and measure four versions of each: as they are, with the
ending in the caller, with the fields passed as separate values, and with both. Use one check per
`swap` in all versions of `permute`, and in addition the unchanged program.

Report the numbers. Building it is a separate decision: passing fields comes first, and both have
to fit into the same 1,500 lines.

**Results.** The fields were passed by rewriting the WAT that the compiler writes: a record that is only read field by field becomes one local, parameter or result per field, with several results per
function. The single check was put into the WAT as well, with the old code as the other branch. The ending was moved in the source. No compiler was changed, all versions of a program print the same,
and the load was 2.4 to 4.4. Medians of 5 to 7 interleaved runs, less an empty program.

#### `permute`

| | ms | Of today | Cycles |
| --- | --- | --- | --- |
| Today's compiler | 960 [940-1210] | 1.00x | 1.00x |
| Unchanged, this branch | 2,870 [2,820-3,110] | **2.99x** | 2.95x |
| Ending in the caller only | 2,540 [2,510-3,590] | 2.65x | 2.64x |
| Fields only | 1,440 [1,390-1,620] | **1.50x** | 1.50x |
| Fields and ending | 1,210 [1,200-1,360] | 1.26x | 1.26x |
| One check per `swap` | 2,320 [2,310-2,580] | 2.42x | 2.40x |
| One check, ending | 2,050 [2,020-2,070] | 2.14x | 2.12x |
| One check, fields | 1,040 [1,010-1,080] | 1.08x | 1.08x |
| One check, fields and ending | 770 [740-940] | 0.80x | 0.79x |

- **The fields decide it.** Alone they take half the time and bring `permute` below 2x. It was wrong above that they are not enough alone.
- The single check alone takes 19% off, the ending 11%. Neither gets below 2x, nor do both together.
- There is a way without crossing functions: the ending in the caller, and the fields of `st` in variables between the calls. That gives 1.90x, and 1.21x with the single check. The variables alone give nothing, 2.97x.

#### A walk over a tree

1,000 nodes. The first walk returns a sum and a depth, the second takes and returns a sum and a count. Today's compiler takes the same time as this branch.

| | Returns a record | Takes and returns one |
| --- | --- | --- |
| As it is | 400 ms | 290 ms |
| Ending in the caller | 0.82x | 0.79x |
| Fields | 0.57x | 0.72x |
| Both | 0.35x | 0.38x |
| Fields for the result only | | **1.41x** |

#### Other programs

Fields only, against this branch. "Unchanged" is this branch against today.

| | Unchanged | Fields | |
| --- | --- | --- | --- |
| `towers` | 1.03x | 0.81x | Four fields, taken and returned. The ending in the caller alone gives 1.00x |
| `storage` | 1.09x | 0.84x, cycles 0.70x | Four fields, returned |
| `bounce` | 1.33x | 0.90x | |
| `json` | 0.9x | 1.00x, cycles 0.96x | |
| A parser with `.{ value, pos }`, written for this | 0.6x | 0.92x | |
| Rays with vectors of three `Float`, written for this | 1.0x | 0.75x, cycles 0.79x | 1.11x in cycles if only functions that also return the record take it as fields |
| `nbody`, `list`, `queens`, `dict_record_updates` | | not affected | No parameter or result qualifies: the records are in vectors, needed whole, have more fields, or do not cross a call |
| **The compiler building itself** | | **1.00x** | 153.0 G instructions in both, 1% less in an earlier series; the output is identical |

By calculation from these numbers AWFY would be at about 0.93x of this branch, half of that from `permute`.

The compiler was converted by the same script. It allocates 31.0 GiB, with the fields 30.6. Of 1,045 results with at most 4 fields 675 can travel as fields, of 3,930 parameters 1,501. With 6 fields it is 983 of 1,390 and 1,862 of 4,596.
In all 1,722 of 11,786 functions change. This counts functions after inlining and specialization, tuples included and `Option` and `Result` not. It is exact in that the
converted compiler passes the validator and builds the same compiler. With `Option` and `Result` as fields as well it takes 0.99x.

#### What it costs

Time with fields against the whole record, small functions that do little else, `Int` fields:

| Fields | 1 | 2 | 3 | 4 | 6 | 8 |
| --- | --- | --- | --- | --- | --- | --- |
| New record passed in each call | 0.74x | 0.71x | 0.66x | 0.64x | 0.67x | 0.70x |
| New record returned from each call | 0.35x | 0.28x | 0.32x | 0.33x | 0.31x | 0.27x |
| Both | 0.40x | 0.32x | 0.33x | 0.28x | 0.29x | 0.44x |
| The same record handed down unchanged, two fields read | 1.00x | 1.03x | **1.06x** | **1.11x** | **1.31x** | **1.40x** |
| Returned from a vector, one field read | **1.06x** | 1.00x | **1.17x** | **1.28x** | **1.34x** | **1.30x** |
| Handed on to a function that compares it, so built again there | **1.12x** | **1.15x** | **1.21x** | **1.25x** | **1.36x** | **1.48x** |
| Each result stored in a vector, built by the caller | 0.93x | 0.95x | 0.96x | 0.95x | **1.15x** | **1.20x** |
| Through a function value, with a wrapper | 0.94x | 0.97x | 0.98x | 1.00x | 1.00x | **1.88x** |

**The number of fields is not what decides.** A record that is made for the call gains with 8 fields too. One that exists already loses from 3 fields on. Up to 4 fields the loss is at most 1.3x here.

#### What V8 removes itself

A function that takes and returns a record of two fields, called in a loop, counted by the runs of the garbage collector:

- V8 inlines functions of up to 500 bytes, within a budget that depends on the size of the caller. With four calls per round, at 128 bytes all four are inlined and three of the four records go. From 224 bytes on only one call is, from 416 none.
- The record that goes from one round to the next always stays, even with one small call. Our own inliner does not change that. So does every record that goes through a recursion.
- A record costs 1.5 to 1.7 ns. With 16 multiplications in the function that is 9% of the time, with 64 it is 3%.

#### Can one function decide it?

**That it may pass the fields: yes. That it pays: no.** The body shows whether the record is needed whole, and callers can follow the signature. But it does not show what gain and loss depend on:

- **Whether the callers have the record already.** The record handed down unchanged in the table is the context record that our own guidelines recommend. Its functions look like those that gain.
- **Whether a function it hands the record on to needs it whole.** If handing on counts as needing it, `permute` cannot pass its own record on, unless recursion is treated after all, for whole groups.
  If it does not count, the record is built again at each such call. In the compiler the two rules give 1.00x and 1.01x.
- **A call at the end of a function that replaces it.** Both functions must return the same form, or the stack grows. So the results of functions that end in each other's calls have to be decided together.

A safer rule, to take fields only where the same record is returned, keeps the gain of `permute` (1.49x of today), `storage` and `bounce`, and half of that of `towers` (0.89x). It loses 1.11x on the rays.

Small changes that make a program suddenly slow. The first was measured, the others follow from the rules:

- **One line that needs the record whole, even if it never runs.** `permute` with `if st.count < 0 { kept := [st] … }` in its ending takes 2,340 ms instead of 1,390, 2.5x of today instead of 1.5x. Building the record only
  on that path would avoid it, but then a path that does run often pays for it each time.
  Without fields the line costs nothing, 2,840 ms with and without. Today's compiler goes from 940 to 12,660 ms with it.
- A fifth field, with a limit of four.
- One branch that returns a record that exists already, such as a default from a module variable.
- A function called at the end that needs the record whole.

Without the optimization none of these matters: a record costs the same wherever it is made.

#### Recommendation: do not build it

- It gains on programs whose recursion does little but hand on a record, and nothing on the largest program there is, the compiler.
- It misses the criterion that nothing gets more than 5% slower, by 1.1x to 1.3x with up to 4 fields, and no local rule was found that avoids it.
- Speed would depend on details like those above, which people should not have to know.
- The limit of 1,500 lines is already exceeded by more than 1,100. The fields need an estimated 500 to 700 lines: the decision, functions with several results from the IR to the Wasm writer and its verifier, building records at
  the borders, wrappers. The single check needs 200 to 250, about as much as the one per loop, and has no other known use. (It has: see "One check for accesses in a row". It was built later.) The ending in the caller needs 150 to 200 and copies code. These are guesses, nothing was tried.

If `permute` at 3x is not acceptable, build the fields alone, with at most 4, and neither of the others. That meets the goal of 2x.

**What was not tested:** other engines than V8; how much deeper or less deep a recursion can go with larger frames; records in records, taken apart more than one level; fields of the types `Float` and references, beyond the programs above.

## Reuse of records in place

**Status:** tried on 2026-12-28 on the branch `record-reuse`, and dropped.

A record carried an ownership mark, as vectors do. Where a new record replaced one of the same type that was no longer
used, the mark was checked, and the changed fields were written into the old object if it had one owner.

**How often it applies.** Of the 65 million records that the compiler makes when it builds itself, 24% could reuse one.
In `permute` and `towers` it is all of them, in `bounce` 4%, in `nbody` none, as those records are in vectors.

**What it gave.** Median against the same compiler without it. "Suite" is the time in a run of all AWFY programs, "alone"
the processor cycles of a program run on its own.

| | Limit | All places | Only numbers and updated versions of the old value |
| --- | --- | --- | --- |
| `permute`, suite / alone | 0.60x | **0.65x / 0.63x** | **0.65x / 0.66x** |
| `towers`, suite / alone | 0.85x | 0.83x / **0.99x** | **0.93x / 0.97x** |
| `bounce`, suite / alone | 1.05x | **1.06x** / 1.02x | **1.07x** / 1.01x |
| `nbody`, suite / alone | 1.05x | 1.04x / 1.03x | 1.04x / 1.03x |
| Formatter | 1.05x | 1.04x | **1.05x** |
| Loop that stores a new object each round | 1.05x | **1.33x** | the same code |
| The compiler building itself, two series | 1.02x | 1.00x, 1.01x | 0.99x, 1.01x |

Bold is over the limit. With only records of 4 or more fields nothing gets clearly slower, but `permute` has 2 fields
and gains nothing. Why `towers` differs so much between the suite and a run alone was not found out.

**What it costs.** Most of it is the larger record, 8 bytes more, and not the clearing of the marks. The analysis adds
15% to the time of a compile. Joined with the one for vectors it might be 5% to 8%, an estimate. The compiler gets
nothing back for that.

**Correctness was not the reason.** Compilers built with it gave identical output, the boot tests passed, and the random
programs found no wrong value.

## One check for accesses in a row

**Status:** built on 2026-12-28. `codegen/access_runs.tw` finds the runs, `emit.tw` writes them.

Two or more accesses to one unboxed vector in straight code, up to 100 operations with other statements between them, share
one test: flat, owned if one of them writes, and all indices in range that are known at the start. An index that is not
is checked at its access. If the test fails the old code runs, so a trap keeps its place and message.

| Best time against before, 8 / 4,096 elements | |
| --- | --- |
| `swap` | 0.67x / 0.66x |
| A step of a heap | 0.72x / 0.67x |
| Read and write one element of a vector in a nested record | 0.77x / 0.78x |
| Two reads in a comparison | 0.92x / 0.93x |
| `v[i] = v[i] + 1` | 0.93x / 0.94x |
| Append, then write | 0.91x / 0.87x |
| **The same heap on a vector that is never flat** | 1.02x to 1.04x |
| `permute` | 0.83x |
| The compiler building itself | no difference beyond the noise |

The code of the other AWFY programs is the same as before. The compiler is 1.3% larger, and the pass takes about 1% of a compile.

**Alike:** in a helper or not, `set_at` or `v[i] = x`, a variable or a field, with `print`, `if` or `case` in between.

**Not covered,** each as fast as before:

- `v[i] > 0 and v[j] > 0`, as the second read is in a branch, and one access before a branch with the rest inside.
- An append between two single accesses.
- Writes after a call that is given a record which may hold such a vector.
- Some writes at the top level outside of loops.

## Strings with room

**Status:** built on 2026-12-28. The layout is in `codegen/runtime/string_layout.tw`, `concat` in `codegen/runtime/str.tw`.

A string was a bare array of bytes, so each append made a new one. Now it is an object with an array and a length, and the
array may be longer than the string. An append writes into the room behind the string and makes only a new object.

**No ownership is needed,** as the bytes of a string never change. Only one string may go on in the same array, and a mark
in the array itself tells which: the byte behind the longest string is `0xFF`, which UTF-8 never contains. An append that finds it behind its
string writes there and moves it. Any other append makes a copy. A chunk that begins with `0xFF`, which only a buffer can
make, is never written behind a string.

| Limit | Why |
| --- | --- |
| No room for strings shorter than 12 bytes | There is too little to copy. With 64, loops that build texts of 20 to 100 bytes took up to twice as long as with 12. A single append to 30 or 60 bytes takes a fifth longer with 12. |
| A quarter of the length the first time | It is not known whether more follows. One append to 1,000 bytes takes 1.3x as long as a plain copy, and 1.7x with as much room as text. |
| Twice the length after that | All copies together stay in proportion to the text. |
| Never more than the longest array of V8 | Longer strings than that work as far as V8 allows, without room. |

The compiler, the linter and the formatter are as fast with any of the limits tried.

**What it gave.** 80,000 appends of 2 bytes, for each of the forms in the table of "What stays slow": 0.1 to 0.5 ms, before 116 to 595, and 2.4 with `fold`.
The code that kept a growing string in variables of the function was removed. A plain loop takes about 1 ns more per append without
it, and up to 3 for texts of 10 to 30 bytes.

**What it costs,** against the bare array:

| | |
| --- | --- |
| The compiler building itself | 1.02x to 1.03x in the median, up to 1.05x comparing best times |
| Linter | 1.02x to 1.04x, 1.05x of the memory |
| Formatter | 1.04x, 1.09x of the CPU time, 1.12x of the memory |
| AWFY programs | no difference beyond the noise |
| Joining short strings, `Int` to string, dict lookup by string, `==` | 1.05x to 1.1x |
| Joining to 1 KB | 1.2x |
| Keeping 200,000 short strings | 1.2x of the time |
| A slice of one ASCII byte, compared | 0.8x, as there is one string for each such byte |

**What stays slow:**

- Appending in front, `s = x.concat(s)`. All access to the bytes goes through `string_layout.tw`, so that a start within the array could be added there.
- Several strings that go on from the same long one: the first takes the room, each other one copies it once.
- Chunks that begin with the byte `0xFF`.

**Memory:** a string that something was appended to can hold up to its own length in unused room, and a short string keeps the
array of a longer one alive that went on from it. A slice is always a copy.

**Modules built before** do not run with the new runtime, nor new ones with an old runtime, as strings cross to the host in this form.
