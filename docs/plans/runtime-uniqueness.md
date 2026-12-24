# Runtime uniqueness for in-place vector updates

**Status:** Spike done; the check works but cannot replace the analysis. See Findings.
Nothing here is adopted.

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
decision". This spec tests that choice. The non-goals stand until the spike is accepted;
only then is that document changed.

Why revisit it: the static approach was pushed as far as it would go, and each new shape
of code needed more analysis. Whether a write copies then depends on what the optimizer
recognizes, which a user cannot predict. With a check at run time it depends mostly on
whether the program kept another reference to the value. That is expected to be smaller
and easier to reason about; the spike has to show it.

The "in-place updates that do not depend on style" task in
`live-bugs-and-awfy-patterns.md` (branch `fix/live-bugs-and-awfy-patterns`) has the same
goal by static means. Do not start its implementation before this spike has a result.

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

**Status:** In progress, on `spike/runtime-uniqueness`.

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

- [ ] Flat `Vector<Int>`, and the early gate
- [ ] `Vector<Bool>`
- [ ] Unboxed vectors in record fields
- [ ] Measurements and recommendation
