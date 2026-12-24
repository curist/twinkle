# Runtime uniqueness for in-place vector updates

**Status:** Spec for a spike. Nothing here is adopted yet.

## Goal

Equivalent forms of a program should cost about the same: inline or through a helper,
flat or nested in a record, direct call or closure. Today an update is made in place
only where the compiler proves ownership. Anywhere else, every write copies a path.

The spike asks whether a check at run time can replace most of that proof. It succeeds
if it lets us **delete analysis**. As one more layer on top, it is not worth having.

## Decision under test

[sound-uniqueness/architecture.md](sound-uniqueness/architecture.md) lists as non-goals
"No runtime uniqueness flags or refcounts" and "No speculative runtime 'maybe shared' COW
decision". This spec tests that choice. The non-goals stand until the spike is accepted;
only then is that document changed.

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

The static path stays for cases proven locally. It then saves a check, and is not needed
to avoid a copy.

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
| Old versions kept, few writes | What does the bookkeeping cost? |
| Read-heavy program, AWFY, the compiler building itself | Is there a regression? |

## Exit criteria

Proposed thresholds, to be confirmed or changed before the result is judged.

**Continue** if all hold:

- no difference in output between modes, and no failing aliasing fixture;
- the helper, nested, indirect and snapshot cases are at least twice as fast;
- read-heavy programs and the compiler are at most 5% slower;
- the report names existing passes that could be removed, and what still blocks each.

**Stop** if marking needs whole-program ownership facts of the kind it is meant to
replace, or if the gap turns out to be mostly boxing. In that case the work belongs to
representation, and this document records why.

## Progress

- [ ] Aliasing fixtures and benchmark, with a baseline
- [ ] Ownership state on headers and nodes, always-copy mode
- [ ] Clearing on aliasing, and borrowed parameters
- [ ] Vectors in record fields
- [ ] Measurements and recommendation

## Findings

None yet.
