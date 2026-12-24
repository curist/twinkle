# Runtime uniqueness for in-place vector updates

**Status:** Spec for a spike. Nothing here is adopted yet.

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

- [ ] Aliasing fixtures and benchmark, with a baseline
- [ ] Ownership state on headers and nodes, always-copy mode
- [ ] Clearing on aliasing, and borrowed parameters
- [ ] Vectors in record fields
- [ ] Measurements, including with the static proofs off
- [ ] Recommendation, with each existing pass sorted into remove, reduce or keep

## Findings

None yet.
