# Live bugs, then the remaining AWFY patterns

**Status:** The correctness work is done, reviewed and on `main`. Of the tasks about speed, 4, 5, 15 and 31 were
replaced or answered by [runtime-uniqueness.md](runtime-uniqueness.md). Task 6 is to be looked at again, and 38 is open. [correctness-round-notes.md](correctness-round-notes.md) lists what changed for
users and what is left.

**Specs:** [review-bench-live-bugs.md](review-bench-live-bugs.md),
[param-sourced-thaw-followups.md](archive/param-sourced-thaw-followups.md),
[inplace-pattern-coverage.md](archive/inplace-pattern-coverage.md).

## Global Constraints

- Test-driven: write the failing test, record its failing output, then fix.
- The boot compiler in `boot/` is primary. Change Rust stage0 in `src/` only when
  bootstrap or correctness parity requires it.
- A value that anyone else can still see must never change. Soundness beats speed.
- Run heavy verification one command at a time: `make bundle-cli` (must reach the
  stage3 == stage4 fixed point), `make boot-test`, then `cargo test --release` for
  tasks that touch stage0 or emitted code.
- Run `target/twk fmt` on each edited `.tw` file and `target/twk lint` on its entry.
- Comments and file names describe intent, never task numbers or progress.
- Commit messages: imperative subject, body explaining what and why, no counts.

## Order

Tasks keep their numbers as new work is found. Run them as 1, 7, 9, 3, 13, 12, 16, 17,
18, 20, 21, 22, 23, 24, 25, 27, 11, 28, 29, 30, 34, 33, 19, 37, 35, 36, 10, 14, 26, 2, 32, 8, 39, 40, 41.

The in-place work (4, 5, 6) and the slowdowns (15, 31, 38) waited for
[runtime-uniqueness.md](runtime-uniqueness.md), which was adopted on 2026-12-26 and deleted the ownership
analysis. Each of these tasks says what became of it.

Release 0.20.0 has most of the defects. There, `TWINKLE_MUTABLE_PRODUCE=0` avoids those of the in-place
updates at a performance cost.

## Goal for the in-place work

Users should not have to write code in a certain fashion to avoid a performance
wall. Equivalent forms of a program should cost about the same: helper or inline,
loop or recursion, one name or two. Benchmark scores are a side effect.

## Task 1: `Vector.make<Byte>` literal fill boxes as Int

Spec: param-sourced-thaw-followups.md, E1. `xs: Vector<Byte> = Vector.make(4, 1)`
followed by `xs[0].to_int()` traps with an illegal cast; a fill bound to a
`Byte`-annotated name works.

- Pin it with an end-to-end run fixture, and cover the same contextual literal
  through other generic calls to establish how wide the defect is.
- Fix the root cause, not only `Vector.make`.
- Remove the `one_byte` workaround in `param_thaw_runtime_suite.tw`.
- Mark E1 fixed in the follow-ups document.

## Task 2: `redundant-record-prefix` anchors generic record fields

Spec: review-bench-live-bugs.md, section B, steps B1 onward, using B-conservative.
Update that document's status, including bug A, which landed in `6b92e68c`.

`twk lint` also takes every call written `error(..)` for one that never returns, so after an own
or imported `error` it reports "unreachable code" wrongly.

The unused-import rule does not count a use of an extern namespace. With
`pub extern Math { fn abs(x: Float) Float }` in `e`, a program that has `use e` and calls
`Math.abs` gets "unused import `e`", and the fix removes the line that makes it compile.

An import that is only there for what the module does when it is loaded is reported as unused.
Reporting it is fine, but no automatic fix may remove it.

**Outcome.** The three rules report only what is wrong, and no automatic fix changes what a program
does. The prefix rule says nothing where the type around the record is generic, which also loses
some right findings. An unused import whose module does something when it is loaded is reported,
but has to be removed by hand; a call in a top-level value counts as doing something.

## Task 3: `quartet_ok` ignores successor liveness

Spec: review-bench-live-bugs.md, "Follow-up surfaced by review".

- Write a source-level fixture first. If no source program can reach it, pin the
  defect at the raw-ANF analysis seam and record why.
- Extend the liveness condition already used by `reconstruction_projection_dead`.
- Confirm that existing in-place fixtures and AWFY checksums are unchanged.

**Fixed.** Both recognizers now require the record to be dead when the block ends,
including in successor blocks. No source program reaches the gap today, because every
record update that lowering emits is either rebound at once or made on a temporary. It is
pinned on raw ANF instead. Generated code for AWFY and for the compiler is unchanged.

## Task 4: In-place updates that do not depend on style

**Replaced** by the check at run time, see [runtime-uniqueness.md](runtime-uniqueness.md). What was planned:

Replaces the towers-only design. General mechanisms, in order: in-place append and
`drop_last` on ordinary vectors; deciding ownership where a value is updated instead
of where it is read; carrying ownership facts across calls; keeping flat storage
when the vector is later iterated. The design needs another revision after review,
and gets its own document before implementation.

## Task 5: Record allocation in `Vector<record>` update loops (`nbody`)

**Much faster already**: `nbody` takes 0.4x of its former time, because `Float` fields are stored bare. Each update still makes a
record. Nothing is planned. What was planned:

The ownership half moves into Task 4. What remains is a representation choice, with
its own spec.

## Task 6: Mutate-and-restore backtracking (`queens`)

**To be looked at again**: the text below assumes the deleted analysis. `queens` takes about 0.7x of its former time without it.

Needed a new transient outcome, because the old vectors really are read again.
Separate spec, last.

## Task 7: A field returned by a helper is still treated as unique

Found while designing Task 4. A callee that returns a parameter's field by alias
does not demote that field at the caller, so a later in-place update also changes
the returned value:

```tw
type P = .{ a: Vector<Int>, n: Int }

fn get(p: P) Vector<Int> { p.a }

fn go() Int {
  xs: Vector<Int> = collect i in 0..4 { i }
  p := P.{ a: xs, n: 0 }
  q := p.get()
  p.a[0] = 77
  p.a[0] * 1000 + q[0]
}

println(go())
```

Expected `77000`; prints `77077`. `TWINKLE_MUTABLE_PRODUCE=0` prints the correct
value. Reconstruction helpers such as `P.{ a: p.a, n: p.n + k }` fail the same way.

- Pin the getter, reconstruction, branch and loop forms with printed values, and
  assert that the callee summary publishes the shared field.
- Trace where the projected field's origin is lost, starting from
  `summarize_seeded` and `transfer_summarized_call` in `boot/compiler/ownership.tw`.
  A return field that originates from a parameter without a proven move must
  demote that field at the caller.
- Existing positive in-place fixtures keep their output. Compare self-build time.

**Cause and fix.** The callee summary was incomplete; the caller applied it correctly.
A borrowed read such as `p.a` has no ownership to prove, so the fixpoint drops its
link to `p`. The summary then had nothing to report about the returned field, and
callers read that silence as "not shared". The same gap covered fields stored in a
closure, cell or container, parameters handed back in two places, and parameters
stored into another record.

`boot/compiler/param_shares.tw` now computes, for each function, which parts of its
parameters the result or an escape may still alias. It only ever adds aliases, so a
missing proof can no longer pass for a missing alias. Callers demote exactly those
regions, and keep in-place updates after helpers that share nothing. When a function
has very many shares the set is coarsened, which can cost an in-place update but
never soundness.

The aliases in Task 9 have other causes: they fail inside a single function, before
any summary is involved.

## Task 8: Negating a `Byte` emits invalid Wasm

Found while fixing Task 1. `b: Byte = 1; c := -b` type-checks as `Byte` but
codegen produces an `Int`. Decide the intended rule from `docs/spec.md`, then
make the checker and codegen agree.

Also, with a `Byte` `b`, `if c { b } else { 1 }` is accepted and `if c { 1 } else { b }` is
not. The order must not matter, in vector literals and `case` too.

The same holds inside short forms: `[.Some(b), .Some(1), Option.None]` is accepted and
`[.Some(1), .Some(b), Option.None]` is not.

Task 37 settled the first part: unary `-` on a `Byte` is an `Int`.

`%` on two `Float`s passes the type checker and stops the backend with "emit_float_binop:
unsupported op". The two must agree. Wasm has no instruction for it, so either give it a correct
implementation in both compilers or make it a type error, whichever the spec calls for.

Also in this area:

- `~`, `&`, `|`, `^`, `<<` and `>>` as statements on operands of unknown type are rejected,
  although the result is `Int` either way. Release 0.20.0 accepted them.
- A short form compared with an operand of unknown type is rejected inside a closure.
- The spec does not say how `/` rounds, which sign `%` has, or that `x + 1` followed by a method
  call takes `x` for an `Int`. Write down what the compiler does.
- The spec does not say what the smallest `Int` divided by `-1` does. `/` traps with "divide result
  unrepresentable" and `%` gives `0`. Keep both, add the trap to the list in "Traps", and pin them
  with a test. Check that stage0 agrees.
- The spec does not say what `Int` overflow does, except for `Int.abs`. `+` wraps: the largest `Int`
  plus `1` is the smallest. Decide whether wrapping is intended, although `/` traps on its one
  overflow. Then write the rule down for `+`, `-`, `*` and unary `-`, and pin it with a test.
- A value that never comes, given to a function with an `IntoIterator` bound, is rejected with a
  message that names `Int`.

**Outcome.** The parts of one expression decide together whether a literal is a `Byte`, in any order;
a later statement does not change an earlier literal. A method call or a `case` on such a literal
decides it early. `Float % Float` is exact, and the rules for `Int` overflow and division are in the
spec. Also fixed: some `Float` literals were off in the last bit, and a constant smallest `Int`
divided by -1 crashed the compiler. Stage0 still decides `Byte` literals by order.

## Task 9: Aliases the ownership analysis misses

Each program gives a wrong answer today. All expected values come from the
persistent path.

| Form | Program body | Expected | Actual |
|---|---|---|---|
| Rebinding to another name | `v := [1, 2, 3]; w := [4]; w = v; w[0] = 77; v[0]` | 1 | 77 |
| Branch result (`if` and `case`) | `v := [1, 2, 3]; w := if c { v } else { [9] }; w[0] = 77; v[0]` | 1 | 77 |
| Old base of a persistent update | `v := mkv(40); w := v.append(1); v[0] = 77; w[0]` | 0 | 77 |
| Element out of an `Option` | `v := d[0].unwrap_or([7]); v[0] = 77; d[0].unwrap_or([7])[0]` | 1 | 77 |
| Builder over an aliased vector | `w := v; for i in 0..2 { w = .append(i) }; w[0] = 999; v[0]` (40 elements) | 0 | 999 |

The third form also affects `Dict`: after `e := d.set(5, 1); d = .remove(0)`,
iterating `e` traps.

Pin each form first, checking updates through either name. Fix each at its cause.
Likely sites, not yet confirmed: `.AAssign`, block-edge arguments, `consume_base`,
the empty-origin case in summaries, and the `builder_from` semantics entry.

**Fixed**, one cause per form:

- Rebinding moves ownership only from a name that is dead afterwards.
- A block argument that keeps another name after the join is shared on that edge.
- A persistent update gives up ownership of a base that stays live. A record base
  keeps its shell and the replaced field, because the struct itself is copied.
- A returned value that is neither fresh nor a whole parameter is tracked as such,
  so a join with a parameter no longer hides it. Recursive return summaries start
  optimistic and count only if the fixpoint converges.
- Starting and freezing a vector builder pass their source's ownership on, instead
  of claiming a fresh vector.

Programs: `value_alias_suite.tw` and the `alias_*` ownership fixtures. The AWFY
programs compile to the same code as before. In the compiler itself, `clear_lines`
(`codegen/wasm.tw`) now copies its record. That update happened to be safe, but its
ownership claim had ignored a value of unknown origin.

Random programs found two unrelated defects, both older than this work and both
present with in-place updates disabled:

- Repeated `drop_last` on a concatenated vector traps when it is read. Build
  `mkv(3).concat(mkv(40))`, drop 11 elements, then iterate.
- `w := mkv(5).append(16); w[0] = w.get(2).unwrap_or(1); w[2] = 7` emits invalid
  Wasm: a boxed vector is read where an unboxed one is stored. Task 11 covers this
  family.

## Task 10: Randomized value checks for ownership

Generate small programs that alias, update and re-read vectors, dicts and records,
and compare compiled output with an independent value model, checking both names of
each alias. Comparing against `TWINKLE_MUTABLE_PRODUCE=0` alone would miss defects
common to both paths.

This task adds tests only. Fix wrong output it finds, but do not extend the analysis.

**Outcome.** `make fuzz` runs the generators of `tools/program_fuzz`: updates of shared values,
closures, order of evaluation, early exits, inference, modules, equality and tasks. Each compares
what a program prints, its error or its rejection with an independent model or an equivalent
program, and each finds a known bug in an older build. They found one more, now fixed: in an
import cycle, a module's own function that hides an import was linked as the imported one.

## Task 11: Two representations of one vector disagree

A `Vector<Int>` can be stored boxed, unboxed or as a flat mutable buffer. Valid
programs fail when two places that share a value choose differently:

- `v = id(a.set_at(0, 27))`, where `v` started as an unboxed `collect` result, is
  rejected at the assignment. Expected `5` from the pinned program.
- `v := collect ..; w := v.append(1); v[0] = 77; w[0]` is rejected: the base of an
  index is a flat buffer. Expected `0`.
- `w[0] = w.get(2).unwrap_or(1)` on an appended helper result emits invalid Wasm.
  Expected `2`.
- `w := v.append(9).drop_last()`, then updating `v`, traps with an illegal cast, with or
  without in-place updates. Expected `7`.
- `p.items = v`, where `v` is a top-level vector, is rejected. Expected `1`.
- A closure nested three deep that captures an unboxed vector is rejected.

The choice is made in and around `route_typed_vec.tw`. Fix how the choice is made or add
the missing conversion, so that every place a vector flows through agrees; do not patch
the listed forms one at a time. The verifier is right to reject this code and must stay
strict. Find out why it misses the invalid Wasm and the illegal cast, and make it catch
them. Cover `Float`, `Bool` and `Byte` elements as well as `Int`, and assignment, record
fields, captures, arguments, returns, branches and loops.

**Fixed.** There were four causes. Routing now decides for a vector, its copies and its
updated copies together, and leaves them all boxed when any use needs that. A global
stored into a record field counts as a boxed producer of that field. An update is done
in place only when its result goes straight back into the same variable; `w := v.append(x)`
keeps both vectors. An unboxed argument to an `extern` function is now boxed. The verifier
checks the vector form at calls, intrinsics, returns, branches, globals and erased storage,
and with the old routing it rejects the two programs it used to miss.

A vector bound by a tuple pattern counts as a read of that tuple field, at any depth, and
the verifier checks what a pattern binds. A closure that only indexes a captured vector
leaves it unboxed, whether it captures the record or a local that names the field, and
also through nested closures. Naming a field in a local does not change how it is stored.

## Task 12: A closure inside a closure cannot capture an outer variable

A valid program fails to compile when an inner closure captures a variable from
outside the closure that contains it:

```tw
fn f(n: Int) fn() fn() Int {
  fn() { fn() { n + 1 } }
}
g := f(41)
h := g()
println(h())
```

Expected `42`. The backend verifier instead rejects the inner lambda: "binary lhs has
incompatible repr OpaqueAnyref for Int op". A vector capture fails the same way, and a
callback inside a callback, such as `any` within `filter`, reports the captured
argument's type as `Void`. A single closure works. Release 0.20.0 is affected too.

- Pin Int, Bool, Float, Byte, String, vector, record and function captures, at two and
  three levels, including a middle closure that uses the variable itself and one
  that only passes it through. Check printed values.
- Likely cause, not yet confirmed: the middle closure's copy of the capture loses its
  type during closure conversion. Fix it there and leave the verifier strict.
- Check stage0 for the same defect, and report it without fixing it unless the
  bootstrap needs it.

**Fixed.** A middle closure that only passes a variable on has no declaration for it.
The type is known only from the middle closure's own capture list, and conversion read
that list before the function creating the middle closure had been processed. Top-level
closures worked because the variables involved were parameters of other closures, which
came later in the function list and so were processed first. Conversion now handles a
function before the closures it creates, whatever the list order.

Covering the listed forms exposed four more defects in captures and function values.
All but the first affected single closures or plain functions too, and all are fixed:

- A `case` on a captured value gave its pattern variables no type when a nested closure
  captured them.
- So did a `case` on a tuple or a module global. Closure conversion had an outdated copy
  of the pattern typing in slot assignment. Both now use `backend/local_monos.tw`.
- A function that builds and returns an unboxed vector (`collect i in 0..n { i }`)
  produced invalid Wasm when called through a function value.
- Closures over one unboxed vector could disagree about how it is stored: after a
  rename inside the closure (`w := v`), or when only some of the closures needed it
  boxed.

Programs: `nested_closure_capture_suite.tw`. The AWFY programs and the compiler itself
compile to the same code as before. Stage0 handles the nested forms correctly, but traps
on a `case` over a module-global `Option` inside a function, with no closure involved.
The programs listed under Task 11 have other causes and still fail.

## Task 13: `drop_last` breaks a concatenated vector

Valid code traps, with or without in-place updates, so this is a runtime defect and
not an ownership one. Release 0.20.0 is affected.

```tw
fn mkv(n: Int) Vector<Int> { collect i in 0..n { i } }
v := mkv(3).concat(mkv(40))
for v.len() > 0 {
  s := 0
  for x in v { s = s + x }
  println("${v.len()} ${s}")
  v = v.drop_last()
}
```

Expected: every length down to 1, with the matching sum. Actual: "array element access
out of bounds" while iterating at length 32, when `drop_last` has emptied the tail and
must take its next leaf from a trie with uneven node sizes.

- Check `drop_last`, `append`, `set_at`, `get`, iteration and `slice` in random
  sequences on concatenated and sliced vectors against a plain list, around lengths 0,
  1, 31 to 33, 63 to 65 and 1023 to 1057, for each element family.
- Fix the runtime operation in `boot/compiler/codegen/runtime/arr.tw`. Report whether
  stage0's copy has the same defect.

**Fixed.** The tail was not the problem. A vector of at most 32 elements must keep all
of them in its tail, and `get` skips the trie on that basis. An evenly filled trie runs
out exactly at 32, so `drop_last` never checked. A concatenated one can reach 32 with
elements still in small leaves, and then `get` either trapped or silently returned the
wrong element. `drop_last` now rebuilds such a vector without a trie when it shrinks to
32 elements.

`drop_last` was the only operation that broke the rule. `vector_model_suite.tw` checks
random sequences of joins, slices, appends, removals, writes and reads against an
independent model, for each element family. Stage0 had the same defect and the same fix.
On ordinary vectors, appends, reads and iteration cost the same as before. Each
`drop_last` now also checks the length, which is measurable only when draining a large
vector.

## Task 14: Unsupported `Dict` key types pass the type checker

`docs/spec.md` limits `Dict` keys, and so `Set` elements, to a closed set of types.
`d: Dict<K, Int>` with a record `K` is accepted, then `d[k] = 1` traps with an illegal
cast. Report a clear error at the type or at the first use, including when the key type
is only known after a generic function is specialized.

**Outcome.** A `Dict` key or `Set` element that is not `Int`, `String` or `Byte` is an error now,
`Bool` included. It is reported at the written type, at the call that an inferred type comes from
or, for generic functions, at the use that chose the type, across calls, contracts and modules.
The editor does not show the generic case, because it does not specialize functions. A generic
function with an `IndexRead<E>` bound that never reads an element no longer stops the compiler.

## Task 15: A short-lived second version makes every later write copy

**Mostly solved** by the check at run time. A vector that has shared its elements is copied once, at the next write, and then
updated in place again. 200,000 writes to 10,000 elements took 17 to 24 ms in each of these forms with the analysis. Now a plain loop takes 0.15 ms, as does the
one after `m := if c { a } else { b }`, and one after `s := v.append(9).len()` 0.8 ms. A second version made **in every round** stays
slow, 17 ms, since the vector is shared again before each write. What was planned:

The Task 9 fixes are correct but permanent: once a vector has shared its structure, it
stays persistent even after the other version is dead. These forms were safely in
place before:

- `s := v.append(9).len()`, then a loop that writes `v[i]`
- `t := v.append(i)` or `e := d.set(i, 1)`, used briefly in a loop, then `v[i] = ..`
- `m := if c { a } else { b }`, read once, then a loop that writes `a[i]`

Review measured about 11x on a loop over 10,000 elements. That is a wall caused by
style, so it must not wait for the Task 4 redesign if a small sound fix exists.

- Pin the forms above as in-place, next to negatives where the other version is read
  later: in a successor block, on the next iteration, on one branch, or through a
  record field, a helper result or a third name.
- Options: let the base regain ownership once every version sharing with it is dead, or
  make one private copy before the writes. Prefer the smaller soundness argument.
- If neither can be proven sound as a contained change, leave the behaviour as it is,
  record why, and carry the forms into the Task 4 acceptance matrix.

## Task 16: Repeated `concat` and `slice` make a vector too tall to read

Found by review of Task 13. A small vector that has been joined and sliced many times
returns wrong elements without an error, then traps. In-place updates are not involved,
and release 0.20.0 is affected. The sequence repeats a 45-element slice 32 times, then
slices across the root's first boundary; by the third round nearly every read of a
1440-element vector is wrong.

Reported cause: a slice across that boundary keeps the full trie height, so each round
adds a level. Once the shift reaches 30, `1 << (shift + 5)` in `vi_nav` wraps.

- Pin the sequence, and extend the random vector tests with repeated join and slice
  windows that cross the root boundary. Keep every older version and re-check it at the
  end, not just the version before each edit.
- Bound the height that `slice` and `concat` can produce, relative to the length.
  Masking alone is not enough, because the extra levels also slow every read.
- Correct the header line in `arr.tw` saying extra height costs only time, and state
  the limit.
- Assert that results of `concat`, `slice` and `drop_last` are never updated through
  `rt_arr__set_in_place` while that operation is untested on uneven tries.
- Apply the same fix to stage0, which uses the same expression.

**Fixed.** The reported cause was right, and there was a second way in: a join longer
than 2^30 elements also needs shift 30, and also returned wrong elements.

The height is now bounded by the trie's length instead of its history. `concat` joins
neighbouring nodes at the seam when they fit into one, and `concat`, `slice`, `append`
and `drop_last` drop root levels that hold too few nodes. Each repair touches one path
from the root, so no operation rebuilds a vector. The rules and the resulting limit are
in the header of `arr.tw`. Index arithmetic is also safe at the tallest trie the limit
allows. Stage0 has the same fix.

`vector_model_suite.tw` steers joins and cuts onto the root split for each element
family and re-checks every version at the end. A tall trie now reads correctly, so a
program cannot notice one; the stage0 test makes `get` trap on it instead. A fixture
keeps writes to joined, cut and shortened vectors off `rt_arr__set_in_place`.

## Task 17: A closure in a generic function forgets captured type parameters

When a type parameter reaches a closure only through a captured variable, the program
is rejected. All of these are valid and fail in release 0.20.0:

```tw
fn one<T: Eq>(ids: Vector<Int>, xs: Vector<T>, w: T) Int {
  ids.filter(fn(j) { xs[j] == w }).len()
}

fn count<T: Eq>(xs: Vector<T>, w: T) fn() Int {
  fn() { xs.filter(fn(x) { x == w }).len() }
}

fn g<T, U>(x: T, f: fn(T) U) fn() fn() U { fn() { fn() { f(x) } } }

fn keep<T>(x: T) fn() Int {
  fn() {
    y := x
    1
  }
}
```

`keep` fails when it is called with two different types. Reported cause: `is_func_generic`
and `collect_type_params` in `monomorphize.tw` look at a lambda's own signature and not
at its captures. The cause of the `count` form is not traced.

- Pin each form with several element types and at two depths, and add them to the
  nested closure suite.
- Count type variables from captured locals, including those passed through to an
  inner closure.

**Fixed.** All the forms had one cause, including `count`. A closure was specialized by
the type variables in its own signature, and their types were guessed by matching that
signature and the captures it reads directly. A variable that only a capture or the body
mentions was missed. In `count` the outer closure therefore looked concrete, stayed
unspecialized, and asked for a `filter` over a type variable. Two closures with the same
signature but different capture types also shared one copy.

A closure has no type parameters of its own; it uses those of the function around it. It
is now specialized by every one it mentions, including through closures inside it, and
takes the types directly from the enclosing specialization. One that ignores a type
parameter still gets a single copy across it. The compiler's own output is unchanged.

Stage0 has the same defect: these forms compile there, then trap with an illegal cast or
fail in ANF lowering. Boot sources must not use them.

## Task 18: A capturing closure created inside `defer` is rejected

```tw
fn call(f: fn() Int) Void { println("${f()}") }
fn d(n: Int) Int {
  defer call(fn() { n })
  n
}
println(d(3))
```

Expected `3` twice. The verifier reports an unknown module global. Reported cause:
`opt/defer_elim.tw` renames the closure's capture list to the snapshot local while the
lambda body keeps the original name. Pin capture by value at the `defer` statement,
rebinding afterwards, several defers, and early return.

**Fixed.** The reported cause was right. `defer` copies what it captures into snapshot
locals, and a closure body names its captures by the outer function's locals, so
pointing the capture list at a snapshot broke the match. Defer elimination now works on
the whole module and renames the same locals in the closure's body and in the closures
nested in it. Snapshot ids are unused in every function, because a snapshot is now named
in more than one.

A second cause appeared once the names agreed: a snapshot of a variable bound by a `case`
pattern had no recorded type, so its closure was typed Void. A copy now takes the type of
its source.

Deferred closures see the values at the `defer` statement, as the spec requires, also
when a vector, record or dict is updated in place afterwards. `defer_closure_suite.tw`
pins this.

A `defer` inside a deferred block, as in `defer { defer a(); b() }`, was also rejected.
The pass copied the inner one to the exits without rewriting it. It now runs when the
deferred block ends.

Stage0 has both defects. It either rejects the program or traps with an illegal cast, so
boot sources must not create a capturing closure or another `defer` inside `defer`.

Review then found valid programs still rejected in generic functions. A closure that
depends on no type parameter is shared by every specialization, and each one named its
own snapshots, so only one creator could match the shared body. The first now keeps the
closure, and each creator with a different capture list gets a copy of it and of the
capturing closures nested in it.

## Task 19: Functions and programs of moderate size exhaust the compiler stack

A function of 100 statements like `s = s * 3 % 1009 + v[0]` fails with "compiler stack
exhausted while walking deeply nested IR"; 80 compile. At top level, twenty lines of
`println("0 ${t(collect i in 0..6 { i })}")` fail and fifteen compile, and so does a
40-line program with long string interpolations. Splitting a function to satisfy the
compiler is a wall users should not meet.

[compiler-stack-safety.md](compiler-stack-safety.md) and
[stack-safety-transform.md](stack-safety-transform.md) cover the general problem. Measure
which passes overflow first and how much stack each statement costs. Then choose between a
larger host stack, flatter or iterative walks in the passes that overflow, and the general
transform. Statement count alone should not decide whether a program compiles: aim for
thousands of statements in one function and at top level, and state the limits that remain.

`==` on an enum of about 200 variants without payload fails in the same way, because it is
expanded in place. Enums with payload are compared by generated functions and are fine.

**Outcome.** The compiler ran on V8's stack for suspendable Wasm, about 1 MB, whose size is the
smaller of two flags. Both are now 128 MB in the CLI and the npm package, so thousands of
statements in a function or at top level compile in seconds. Nesting ends in an error after 1000
branches or loops. Remaining: about a hundred loops in one function take seconds and a few hundred
take a minute (in the ownership analysis, since removed; not measured again), and browsers keep the engine's stack.

One function with more than 512 bindings used to turn off the optimizer for the whole program.
Task 38 removed that limit.

## Task 20: A slice of 32 or fewer elements copies the whole source

`slice` copies the entire source vector when the result has at most 32 elements, so
its cost depends on the source and not on the result. Taking 2,000 slices of a
300,000-element vector took about 500 ms at 32 elements and about 5 ms at 40. Release
0.20.0 behaves the same. Small windows, chunks and prefixes are natural code.

Copy only the leaves the window touches. Compare values with a list model for windows
of 0 to 33 elements at leaf and node boundaries, on strict and uneven tries, for each
element family. The cost of a small slice must not grow with the source length beyond
the trie's depth. Check `drop_first`, string and `View` paths for the same shortcut, and
stage0's copy.

**Fixed.** The short path turned the whole vector into an array and cut the window out
of it. `slice_small` now finds the leaves under the window by descending the trie, and
copies only the wanted elements into a new tail, in boot and stage0. `take`, `drop`,
`drop_first` and windows of unboxed vectors all go through `slice`, so they gain too.
`String` slices and `View` never had this copy. A range outside the vector still traps.

## Task 21: Closures and defers do not capture top-level variables by value

`docs/spec.md` 7.7 says a closure captures each variable's value where it is defined,
and that `defer` captures the same way. Inside a function that holds. At top level it
depends on how the variable is updated later:

| Top-level program | Spec | Actual |
|---|---|---|
| `y := 1; g := fn() { y }; y = 2; g()` | 1 | 1 |
| `y := 1; g := fn() { y }; if true { y = 2 }; g()` | 1 | 2 |
| `y := [1]; g := fn() { y[0] }; y[0] = 2; g()` | 1 | 2 |
| `x := [1, 2, 3]; defer println(x[0]); x[0] = 2` | prints 1 | prints 2 |

Release 0.20.0 does the same, with in-place updates on or off. Named functions are not
closures: settle from the spec and existing tests what they see when a top-level
variable they mention is rebound, pin it, and do not change it by accident. Cover
closures passed to functions, stored in globals, nested, and created in loops, and
variables imported from another module. Search boot sources, the standard library,
examples and tests for code that relies on the current behaviour.

**Fixed.** A top-level variable is a module global. A top-level `y = 2` makes a new global,
so a closure that reads the old one stays correct. A rebinding inside a block, or an
index or field update, writes the existing global, and the closure read it when it ran.
Lowering now copies such a global into a local where the closure or `defer` is created,
and from there it is an ordinary capture. A global that is never written again is still
read directly, and the output for such programs is unchanged.

A second cause gave the same wrong values without a closure. After
`if true { a := y; y = 2 }`, reading `a` gave 2, because copy propagation replaced `a`
with the global. It no longer does that for a global that is written again.

`top_level_capture_suite.tw` pins this. Random programs also gave the same output at top
level and inside a function, with in-place updates on and off. Nothing in the boot
sources, standard library, examples or tests relied on the old behaviour, and stage0
already captured by value.

Release note: closures and `defer` written at top level now keep the values their
variables had when they were created, as they already did inside functions; use a `Cell`
where a closure should see later changes.

Named functions still read the module's variables when they run, and so do the closures
they create. Still open:

- `y := [1]; fn mk() fn() Int { fn() { y[0] } }; g := mk(); y[0] = 2; g()` gives 2, and
  7.7 read literally says 1. Capturing there is not a plain fix: `mk` may run before `y`
  has a value, where reading it late works today.
- A named function uses the last top-level binding of a name. Called before that
  statement runs, it reads an unset variable: `y := 1; fn f() Int { y }; f(); y = 2`
  gives 0, and a vector traps with a null pointer.
- An importing module can update an imported value with `y[0] = 2`, and the exporting
  module then sees it, although exported names cannot be rebound.
- `y[0] = 2` or `y = 2` on a module variable inside a named function is accepted and has
  no effect.
- An argument is read after a later argument's block has run: `f(n, { n = 5; n })`
  passes 5 twice, also inside a function.

## Task 22: A `defer` in a bare block runs at function exit

`docs/spec.md` ties a `defer` to the nearest enclosing `{ ... }`.

```tw
fn f() Int {
  {
    defer println("in")
    println("x")
  }
  println("after")
  1
}
```

Expected `x`, `in`, `after`; prints `x`, `after`, `in`. Release 0.20.0 does the same.
Cover bare blocks used as values, nested blocks, early return, `try`, `break` and
`continue` out of the block, and top level.

**Fixed.** Lowering to ANF merges a bare block into the statements around it, so
`defer_elim` never saw where the block ended. `lower_core` now lowers a bare block
that contains a `defer` to a single-arm match, which already is a scope for `defer`,
and `defer_elim` splices the arm back afterwards. Stage0 still runs such a defer
late; no boot source, stdlib module or example has one.

Release note: a `defer` inside a bare `{ ... }` block now runs when that block ends,
as the specification says, instead of when the enclosing function, branch or loop
iteration ends.

## Task 23: A function reads an unset variable that is reassigned later

```tw
y := 1
fn get() Int { y }
println(get())
y = 2
println(get())
```

Expected `1`, `2`; prints `0`, `2`. With a vector the first call traps on a null pointer.
Release 0.20.0 does the same. Each top-level rebinding gets its own storage and named
functions read the last one, which is still empty when an earlier call runs.

A named function must read the variable's current value at the time of the call. Cover
`=` and `:=`, rebinding inside blocks and loops, several rebindings, records, dicts,
functions called through other functions, `pub` functions and importing modules. Decide
from the spec what a function sees when `:=` reuses the name at a different type, and
report it before changing results.

**Fixed.** All bindings of a top-level name at one type now share one module global,
so a function reads the current value. The spec did not say when a function reads a
module variable; §8.1 now does.

A name bound again at another type still needs a second global. Functions are checked
against the last type, as before. Calling one while the variable holds a value of
another type now stops with an error that names the variable, where it used to read 0 or
a null pointer. A read before the first binding is unchanged: 0 for an `Int`, a null
pointer trap for a vector. A binding that reuses an imported name is also seen by
functions, which read the imported value until the binding runs.

Three more defects had the same root. Rebinding a local in a top-level block could
overwrite an unrelated variable of another module, or produce an invalid module, because
linked ids of globals and locals overlap; assignments to globals are now a separate
operation from linking on. A module that binds a name both with and without an annotation
could check functions against the wrong type. And `k = error("..")` on a captured or
returned variable failed to compile.

Still open: `pub y := 1` followed by `y := 2` is accepted although an exported name is
bound once, and importers now read 2. A record field set from a top-level vector
(`v := [1]; p := P.{ items: v.map(f) }; p.items = v`) is rejected by the backend verifier
in this and earlier releases. `y: Int = error("..")` at top level still fails to compile.

Release note: a named function that reads a top-level variable now always sees the
variable's current value; before, a call made ahead of a later rebinding read 0 or
trapped on a null pointer.

## Task 24: An argument read before a later argument rebinds it

`f(n, { n = 5; n })` with `n := 1` passes 5 twice, and `n + { n = 5; n }` gives 10.
Expected `f(1, 5)` and 6: an earlier operand is evaluated first and keeps its value.
Release 0.20.0 does the same. Cover call arguments, operators, method receivers, record,
tuple and vector literals, string interpolation, index bases and conditions, with locals
and top-level variables. State the left-to-right rule in the spec.

**Fixed.** Lowering to ANF keeps an operand that is a plain variable as a reference, and
the operation reads it only after all its operands have run. If a later operand assigns
that variable, the earlier one is now copied where it is evaluated. All operations with
several operands share this, and code without such an assignment is unchanged. The
left-to-right rule is in §7.5 of the spec.

Update statements follow the same rule, because `v[i] = x` stands for
`v = set(v, i, x)`: if `x` contains a block that also updates `v`, that inner update is
overwritten. Before, `v[0] = { v[1] = 7; 9 }` kept both. §7.6 says so now.

Stage0 still has this defect. No boot source has such an expression: the compiler built
from the same sources is byte-identical before and after the fix.

Found on the way and not fixed: a closure nested three deep that captures a vector can be
rejected by the backend verifier, in this and earlier releases.

Release note: the operands of an expression are now evaluated strictly from left to
right, so `f(n, { n = 5; n })` passes the old `n` first; an update such as
`v[i] = { ... }` whose block also changes `v` now discards that inner change.

Follow-up: an operand can also go out of date without an assignment in the same
function. A function that runs in a task may be suspended by a call in a later operand,
and top-level code then assigns the variable, so `total + wait()` used the new `total`.
In functions, a top-level variable that is assigned again somewhere and is followed by an
operand with a call is now copied where it is read. Top-level code needs no such copy:
nothing else can assign a top-level variable while it waits.

Release note: a function running in a task now uses the value a top-level variable had
when it was read, as in `total + wait()`, also if the variable changes during the wait.

## Task 25: `return g(a)` through a function value emits invalid Wasm

```tw
fn f(g: fn(Int) Int, a: Int) Int {
  return g(a)
}
println("${f(fn(q) { q + 1 }, 1)}")
```

Expected `2`. The module fails to load: "expected 1 elements on the stack for fallthru,
found 0". A local closure fails the same way, and so does `r := g(a)` followed by
`return r`. Leaving out `return`, or returning early from inside an `if`, works.
Release 0.20.0 is affected.

Pin every result type class (Int, Float, Bool, Byte, references, Void), with the call as
the last statement, inside the last `if` or `case`, and after a `defer`. The backend
verifier accepts the module, so add the check that would have caught it.

**Fixed.** The cause was wider than function values. A call, `if` or `case` whose result
is returned puts a `return` in every branch, but Wasm treats the end of an `if` or
`block` as reachable anyway, so a function ending there also needs `unreachable`.
`r := if c { 1 } else { 2 }` followed by `return r` failed the same way, as did a
function value whose type returns `Never`. Three related defects are fixed with it:

- `return log(x)` in a `Void` function never ran `log(x)`.
- `return error("...")`, and `return g(a)` in a generic function used at `Void`, were
  rejected by the backend verifier.
- Tail recursion through a function value kept one stack frame per call.

The verifier sees prepared IR, which has no operand stack, so the new check
(`codegen/stack_check.tw`) runs on the linked module and covers runtime functions and
trampolines as well. It counts values and does not compare their types.
`TWINKLE_VERIFY_LEVEL=basic` skips it. Stage0 never emitted the invalid module, but it
still drops the call in `return log(x)`; the compiler's own source has no such return.

## Task 26: Assignments the spec forbids are accepted

- Rebinding a captured variable inside a closure changes a local copy. The spec calls it
  a compile error, and one test relies on the current behaviour.
- Assigning a top-level variable inside a named function has no effect. The spec calls it
  a compile error.
- `y[0] = v` on an imported value changes the exporting module's variable, although
  `y = v` on the same import is rejected.
- `pub y := 1; y := 2` is accepted, although an exported name may be bound only once.

Report each as an error naming the variable, and suggest `Cell<T>` for shared state, as
the spec does. Shadowing with `:=` stays valid. Update code in this repository that
relied on the old behaviour.

A related check: a line after `break` is read as its value, so the program gets a
confusing parse error; the line break should end the statement.

A closure inside a function that updates a top-level value by index stops the compiler with
"assign_slots: missing slot". It must be the same error.

Spec 7.7 says that a closure captures by value. A closure made inside a named function reads a
top-level variable when it runs, because the variable is not a local of that function. Say so
there, and that the same closure written at the top level captures the value.

Imports have the same kind of gap. In release 0.20.0 too, `use e.{nope}` is only an "unused
import" warning when `e` has no `nope`, and `use e.{abs}` then silently means the prelude's
`abs`. Report it at the import, and say so if the name exists without `pub`. An imported value
with the name of an imported module, as in `use config` and `use a.{config}`, is a clash:
`config.size` silently means the module. A function with the name of its module stays allowed.

**Outcome.** Rebinding or updating an outer variable in a function, closure or `defer` is an
error that names the variable and suggests `Cell<T>`; so is binding an exported name twice.
Importing a name that the module does not export is an error, and an imported value may not share
the name of an imported module. A line break ends `return` and `break`, and the error for a value
on the next line says so. The editor shows the same help as the command line. In a `case` or
`cond` arm that returns a multiline string, the formatter puts the comma outside the string.

## Task 27: A nested update evaluates its index twice

```tw
w := [[1, 1], [2, 2], [3, 3]]
w[next(c)][0] = 9
```

`next` returns 0, 1, 2 in turn from a `Cell`. Expected `[[9, 1], [2, 2], [3, 3]]` and one
call. Prints `[[9, 2], [2, 2], [3, 3]]` after two calls: row 1 is read and row 0 written.
Lowering in `lower_core/lvalues.tw` lowers the base again for the write. Release 0.20.0
does the same.

Evaluate each index and key once, left to right, for every mix of index, dict key and
field at two and three levels, including the receiver shorthand (`w[i()] = .append(x)`).

Fixed. An index that is not a literal or a plain variable is now evaluated into a local
before the update, in order, together with the value it applies to, and both the read and
the write use that local. A variable in the target is copied first if a later index
assigns it, or if it is a top-level variable used as an index and a later index contains
a call that could suspend the task. The update itself keeps its form, so it still happens
in place where it did before. Spec 7.6 states the rule.

Release note: `rows[f()][0] = x` and `rows[f()] = .append(x)` now call `f` once; before,
they called it again for the write and could change the wrong row.

## Task 28: Branches that never produce a value, and constant conditions

Valid programs fail when a branch ends in `error`, `return`, `break` or `continue`, or
when a condition is known at compile time:

- `r := if true { error("no") } else { a }` and `return if true { error("no") } else { a }`
  are rejected: a dead placeholder is used.
- `if 9 % 3 == 0 { tr(77) }` as a statement, where `tr` returns `Int`, is rejected: the
  value should be dropped once the condition is folded.
- A bare block inside `collect` that always ends in `continue`, `break` or `return`
  crashes lowering with "terminal in operand position".
- A `case` whose first arm is a `cond` that always exits is a type mismatch in the
  checker. The type should come from the arms that do produce a value.
- At top level, `y = error("..")` and `y: Int = error("..")` are rejected.
- `return { println("x"); return n }` is rejected.
- An index that never returns, as in `w[1][{ return 8 }] = 5`, crashes with "atomize:
  Return in operand position". `break`, `continue` and `error` fail in related ways.

The type of an expression that never returns must fit any expected type, in the checker
and in every later pass, and folding a condition must leave the code as well typed as it
was before.

**Outcome.** The programs had five separate causes, fixed one by one: folding a constant
`if` did not convert the value of the chosen branch, ANF lowering needed a value from
every operand, `break` and `continue` in a slice bound or a loop condition reached the
wrong loop or skipped the index step, the checker accepted `Never` only in some
positions, and a top-level variable took its type from a store that never happens. An
expression that never completes now fits any type in every position, and what follows it is
dropped. That includes function values that never return, whose type could leak into
another branch and make a valid call trap. The spec states the rule in section 12.

The rule also needed its other half. Where `Never` is expected, only an expression that
never completes fits, so `fn f() Never { 5 }` and a value for a parameter of type `Never`
are type errors. A type nested in another one must match exactly. A variable that is first
bound to a function that never returns, and bound again later, has an open result type, so
it can hold functions that do return. `Never` works as a type argument: compiled code uses
`Int` for it wherever a value would be stored, so later passes only see `Never` where
control stops.

The type of such an expression no longer depends on where it stands. Top-level statements
used to be checked before the functions, so the first use of a function without a result
annotation decided its type. The checker now finds these result types first, callees before
callers. A result that depends on a top-level value, on a cycle of such functions, or on a
container with an open element type, such as `[stop]` or `[]`, is still decided by use. Top-level values are checked twice, and both times now share the
types that their uses decide, so `hs := [fn() { for true { .. } }]` works there as it does
in a function. If nothing in a module decides the result type of a function that never
returns, it is `Void`.

Programs without such expressions compile to the same code as before. Left as they were: a
value on the line after `break` is still parsed as its operand, and an operand that is a
block or a branch is still bound to its local twice, because in-place updates are decided
by that shape.

## Task 29: Functions used as values

- `c.set(inc)`, where `c` is a `Cell` holding a function and `inc` is a named function,
  emits invalid Wasm: the function is not wrapped as a closure. Expected `2`. Check every
  other builtin that takes a generic value, such as `append`, `Dict.set` and `Vector.make`.
- `(if c { inc } else { inc })(n)`, a named function chosen by a branch and called, emits
  invalid Wasm.
- `f := String.len` is rejected as "not closure-materializable yet". Expected `3`. Cover
  the other builtin methods, or report the ones that cannot be values as a normal
  compile error at the source location.
- `type_key` in `monomorphize.tw` gives `fn(Int, fn(Int) Int) Int` and
  `fn(Int) fn(Int, Int) Int` the same key, so one generic function used with both types
  is rejected. Including the parameter count separates them. Expected `11` then `123`.
- Failures in the backend verifier and `stack_check.tw` should say that they are internal
  compiler errors, and `stack_check.tw` should state what it does not check.

**Outcome.** A function named without arguments is now a value everywhere. One rule at the
end of the pipeline turns the name into a closure wherever it is not the function being
called, in place of rules for particular positions, so direct calls stay direct. Builtins
and extern functions have no body for a closure to call; used as a value, each gets a small
function that calls it, and none of them is left that cannot be a value. Constructors with
a payload, `from_tag` and methods from a contract bound work the same way. The bounds of a
generic function used as a value are now checked, where they used to fail inside the
compiler.

There was a silent error too: a function used as a value was
analyzed as if only its direct calls existed, so it could change its argument in place while
the caller still held it. Type keys now carry the parameter count, in the names of Wasm
types as well, and the checker's proof cache no longer mixes types of the same name from
two modules or type parameters of two functions.

Left as they were: a type that is no valid `Dict` key, such as a function, a `Cell` or a
record, is accepted by the checker and traps at run time.

## Task 30: Indexed assignment through `IndexWrite` is rejected

In a generic function with `C: IndexRead<E> + IndexWrite<E>`, `c[i] = e` is rejected with
"cannot index into `C`". Spec 7.6 says it lowers through `set_at`. Accept it, together with
the receiver shorthand and nested targets where the contracts allow them, and evaluate
each index once as for concrete types.

Two more defects in the same area:

- `x.eq(y)` for `x: T` with `T: Eq` is rejected with "monomorphize: unresolved contract
  call" when the equality of the type is derived, and so is `x.eq` as a value. `==` works.
  Check the methods of every other contract the same way.
- The Wasm symbol of a generic record or enum can equal that of a user type whose name
  looks like it, such as `Aa_t25`. Make the symbols unambiguous.

**Outcome:** `c[i] = e` on a type parameter needs `IndexWrite`, and `IndexRead` too where
the target or the shorthand reads. It goes through the same target machinery as concrete
code, and an error names the missing bound. On a `Vector`, `at` and `set_at` now become the
builtin index operations when the function is specialised, so it compiles to the same
operations as a function written for that vector, updates in place included.

The two forms of generic equality disagreed: `x.eq(y)` failed for a derived equality, and
`==` ignored a type's own `eq`. An own `eq` was also ignored on parts of a larger value, in
concrete code too, such as `[a] == [b]`. All of them now use the rule of each value's own
type. The methods of the other contracts already worked, as calls and as values.

A `Cell`, `Channel`, `Task` or `Iterator` is equal only to itself, wherever it occurs. The
runtime had compared a cell by content if the program also had a record of the same shape,
so `Cell.new(1) == Cell.new(1)` could be true.

A record, enum, collection or tuple compared with the same reference is equal, and its parts
are not looked at. Without that, comparing a value whose parts share parts of their own takes
exponential time. Enums had this problem before, because the runtime compared copies of them;
they now get a generated comparison. Two values built apart still take as long as there are
paths through them. A type's own `eq` is called also for the same reference.

A generated comparison compares the numbers and strings of a value first and ends in a tail
call where it can. If several parts can recurse, they are compared a few at a time in
functions of their own. So the size of a stack frame, and with it how deep a value may be, does
not depend on how many variants or parts the type has. An enum with several hundred variants
can be compared if some variant has a payload. `==` on one without any payload is expanded in
place when it is lowered, and still exhausts the compiler's stack at about 200 variants.

Struct symbols mark where the type name ends (`Aa$t25`), and the helpers that libraries
export for records are named by type instead of by the bare name, which two modules can share.

Release note: `==` and `Vector.contains` can give another result for values that contain a
type with its own `eq`. Assigning to an element of a slice, `xs[1..3][0] = x`, is now a
compile error; it crashed the compiler before.

## Task 31: Ordinary vector operations slow down unrelated reads

**Answered**: the type of the elements alone decides now how a vector is stored, so no operation can change it elsewhere in the
program. The problem was:

Taking two slices of a record's vector stores that field boxed in the whole program, so a
function elsewhere that only reads it takes about 2.3 times as long at 100,000 elements.
One slice, storing the vector in an `Option`, or joining it with itself does the same when
the vector is also returned. An operation in one function should not decide the cost of
reads in another. Give these operations an unboxed form, or convert at the operation and
keep the field unboxed when its other uses gain from it. Compare whole-vector conversion
cost against the reads it saves, so that a loop of slices does not get slower.

## Task 32: The formatter repeats comments in a right operand

A comment anywhere inside the right operand of a binary operator is printed again in front
of the operator each time `twk fmt` runs, so the file keeps growing:

```tw
x := 1 + case 1 {
  // A comment.
  _ => 2,
}
```

Print each comment once, where it stands. Check every operator, nested operands, blocks,
calls and closures, comments at the end of a line and at the end of the operand, and that
a second run changes nothing.

The formatter also drops a `///` comment before a top-level value, as in `/// Doc.` above
`pub x := 1`. Formatting must keep every comment, exactly once; test the comment forms before
each kind of top-level item.

It deletes comments too, also in release 0.20.0:

- at the end of a `case` or `cond` arm: before the comma, at the end of a braced arm body, and
  after the last arm;
- between `return` and a multiline string on the next line.

Check every place where a comment can stand, rather than only these.

It also breaks two programs that have no comments: a statement that starts with a closure in
parentheses, as in `(fn(a: Int) { .. })(3)`, loses them and no longer parses, and `extern m {}`
becomes `/* error */`.

**Outcome.** `twk fmt` keeps every comment and no longer changes or breaks a program that compiles, as
far as generated programs and the repository show. If it cannot print something it stops and leaves
the file alone. Left as they are: a comment above `extern` items that get merged can move, and files
with CRLF line ends come out mixed.

## Task 33: `Task` across modules, and checks that depend on order

- A program fails to link with "imported FuncId .. targets missing function" when only an
  imported module uses `Task`. Check the other builtins that are linked on demand.
- `x: fn(Int) Int = fn(a: Int, b: Int) { a + b }` passes the checker and fails in the
  backend verifier. Report a type error, also for too few parameters and in every position
  where a function type is expected.
- `Task` does not work across modules. An exported function that returns `Task<Int>` gives
  "expected Task<Int>, found lib.Task<Int>" in the importing module, and an exported
  `Task` value fails to link. Check the other builtin types in the same positions.
- `fn f<D: IndexRead<Int>, C: IndexRead<D>>(c: C)` is rejected, although it is accepted
  with `C` declared before `D`. The order of type parameters must not matter.
- Annotated top-level statements are checked once, before all open types are known, and the
  one error a later use reports is then dropped. This compiles a valid program wrongly:
  with `fn f() { base[0] }`, `base := "abc".utf8_bytes()` and `x := f()`, a following
  `if x < 98 { c := Cell.new(x) .. }` traps with "illegal cast", because `x` was taken for
  an `Int`. It also accepts wrong ones, such as `y: String = x` after `x := f()` where `f`
  returns `[stop]`, a top-level `Int`, or the result of a cycle of functions. The same code
  must be accepted or rejected alike at top level and in a function. Checking the top level
  again once the functions are done may be enough; that is untested.

**Outcome.** These were five separate causes.

- `Task`, `Set` and `SendError` were missing in a list of the builtin types, so a module
  exported a second type of the same name. An alias of any builtin type exported its methods
  as well. One list now serves all of it, and a test compares it with the builtin environment.
- A closure with the wrong number of parameters is reported where it is checked.
- Bounds are proved in the order in which types become known, not as declared, and
  specialisation follows a chain of bounds to its end.
- `"${c[0]}"` with a `c` of a type parameter kept only one of its two contract methods.
- Checking the top level again was not enough. The two visits of a statement gave an open
  value two types, and only some of them were linked, so `y := f()` could be a `Vector<Int>`
  while the value that `f` returns was a `Vector<String>`. The statements are now checked
  once, in order, before the functions, and every error and constraint is kept. A function
  whose result depends on an open value gets its type where a statement first uses it, as a
  closure there would. If a statement lacks a type, the bodies of the functions are asked.
  The rule: a statement can use a type that a statement before it or the body of any function
  tells, and in a function a top-level value has the type that it has in the end. So the
  annotation of another value makes no difference. What a body tells is a condition that
  must hold anyway, because every body is checked in full afterwards; an error that it has by
  then is no verdict. Only the functions that share an open type with the statement are asked
  at first, and only again if something that they use has changed. If a module has an error,
  it is checked again, and functions see the types that the first check found for later values.
  The result counts only if the values really get these types.
- `Q.{ .. }`, `Q.Some(1)` and patterns with the name of an alias `Q` were an internal error or
  an unknown name. An alias now stands for its target there too, within one module as well.
- An alias that goes from one module of an import cycle to another was not expanded. The
  members of a cycle are now resolved a second time, when the targets of all aliases are
  known, and an alias that stands for itself across modules is an ordinary error.

Reading a top-level value before its binding is now an error of the checker. It failed later
in the compiler before.

**Outcome.** A top-level statement needs its types from the statements before it. Function bodies
are checked after all statements and decide what is still open then. If only a body tells the type
that a statement needs, that is one error, which names the value and shows the annotation. Asking
the functions was tried and dropped: a body that is asked early guesses types, so an unrelated
annotation could decide whether a program was accepted.

## Task 34: Short forms in vector literals, and the missing-arm hint

Both are in 0.20.0 too.

1. `[Shape.Circle(1.0), .Rect(2.0, 3.0)]` is rejected with "cannot synthesize type for this
   expression", although the first element gives the type. `if` and `case` already accept the
   short form in a later branch. The same holds for records: `[P.{ x: 1 }, .{ x: 2 }]`.
   - Any element that names the type must be enough, wherever it stands, so
     `[.Rect(2.0, 3.0), Shape.Circle(1.0)]` works too. Order must not matter.
   - Cover nested literals, `Option`/`Result`, top level and in functions, generic element
     types, and later elements that need the type inside (`[Shape.Circle(1.0), if c { .Dot } else { .Dot }]`).
   - Check the reversed order in `if`, `case`, `cond` and `==` as well; make them agree
     where the same mechanism serves, and report any that would need a different one.
   - `[.Dot]` alone stays an error, with a message that names the fix. A wrong element is
     still a normal type error at that element.
   - Element evaluation order and generated code for programs accepted today do not change.
2. The missing-arm hint always suggests `.Dot => {}`, which does not type check where the
   `case` gives a value (boot/lib/source/diagnostics.tw:296, both the text and any LSP quick
   fix built from it). Where a value is needed, suggest an arm that type checks as pasted;
   keep `{}` where the result is Void. Test that applying the suggestion makes the program
   check, for Float, String, record, Void and unknown result types.

Update docs/spec.md where it describes contextual short forms. TDD, full gate, commit.

Checked before starting:
- Work today: `case n { 1 => .Dot, _ => Shape.Circle(1.0) }`, `.Dot == s`, named-first `if`
  and `case`, `collect` with a named-first `if`, `.append(.Circle(1.0))`, annotated literals.
- Rejected: `if c { .Dot } else { Shape.Circle(1.0) }`, `[Option.Some(1), .None]`,
  `[[Shape.Dot], [.Circle(1.0)]]`, and every mixed literal, at top level and in functions.
- `if` must therefore accept the reversed order as `case` already does. This is in scope.
- `missing_arm_text` feeds `fixes`, the one source for both the terminal hint and the LSP
  quick fix, so fix it there.

**Outcome.** A short form whose type is not known yet now waits, and is checked once, when
another part of the expression has given the type. That one rule covers vector
literals, `if`, `case`, `cond`, comparisons, arguments that share a type parameter, and the results of functions without an annotation, at any
depth. No part is checked twice. A form left without a type is reported once, with the
name to write, and no longer brings "cannot infer type" errors with it. The spec states
the rule in section 14.

The suggested arm is `error("TODO: handle .Dot")` where the `case` gives a value. The fix
also adds the comma that a last arm can lack, and writes `false`, not `.false`, for a
`Bool`. A module that defines its own `error` can still get an arm that does not fit.

The result type of a function without an annotation comes from its body alone. Before
anything else is checked, `settle_results` infers these functions together with the
top-level values they read, in groups that use each other, callees first. In a group every
function starts with a result that fits everywhere; it is inferred again until nothing
changes. If the types keep growing, the calls in the group share one type instead, and if
that has to contain itself, it is an infinite type. A part that stays open becomes a type
parameter of the function, with a name that is no identifier, so it clashes with nothing in a
program; hover and signature help show an ordinary name. Lowering and monomorphization treat it like a declared one: they
already take type arguments from the type of each use. A function whose result comes only
from calls in its group is `Never`. So names of type parameters and the order of
declarations have no effect, and no type of a caller can reach the body.

Modules that import each other are settled together, by `settle_cycle`, before any of them is
checked. Before, an unannotated function imported through a cycle had no type at its uses,
and a wrong use gave invalid Wasm. A type that stays unknown there is an error at the use.

Not generalized, and an error if a generic caller needs it: a part tied to an open top-level
value, and a short form, whose type the body has to name.

Arms of `case` and `cond` that end in a short form are checked after the others, so that the
statements in them can use what the other arms tell.

An integer literal is still a `Byte` only where one is already expected, so `if c { b } else
{ 1 }` works and `if c { 1 } else { b }` does not. That needs a different mechanism.

**Outcome.** Done, including inference of results across import cycles. Two limits are accepted: a
function without a result type that calls itself at two types and passes values down through more
than four calls can be rejected, and the cost of checking follows the size of the type, so types
that double more than about 14 times are slow.

## Task 35: A false deadlock after a task is received from a channel

This prints 3, as it should, then stops with "task deadlock: remaining tasks are all blocked
awaiting each other" and exit code 1. Release 0.20.0 does the same.

```tw
c: Channel<Task<Int>> = Channel.bounded(2)
c.send(Task.spawn(fn() { 3 }))
case c.recv() { .Some(t) => println("${t.await()}"), .None => {} }
```

Find the cause first; it may be in the scheduler of the JS runtime or in the generated code.
Test tasks sent through bounded and unbuffered channels, awaited by the receiver, by another
task and by nobody. A real deadlock must still be reported.

**Outcome.** The scheduler took the short pause of a send, receive or await that has its answer
at once for the end of a task's turn, started a second task beside the first and did not count
the executing one. That gave false deadlocks, and programs that ended with exit code 0 while a
task still had work. A task now keeps its turn until it waits, completes or fails. Real
deadlocks are still reported. Open: a deadlock after a failed task that nobody awaits does not
show that failure.

## Task 36: Names that clash across modules, and private methods

Release 0.20.0 does all of these too.

- A module that imports a top-level value and defines a function of the same name, then calls
  it, builds invalid Wasm: `use e.{x}` with `pub x := 5` there, and `fn x() Int { 1 }` here.
- The compiler exhausts its stack when `a` declares `T`, `b` has `pub type T = a.T`, and `a`
  imports `b.{T}`.
- In modules that import each other, a method with the same name on a type and on an alias of
  it is taken from either one, by the order of the imports. Without a cycle this is the error
  "duplicate method".
- A function without `pub` can be called as a method from another module: `d.mk().secret()`.
  The spec says that `pub` exports a name, so this must be an error that says so. Check
  field access through a private name and contracts as well, and add `pub` in the boot
  source, stdlib and prelude where a method is really meant for other modules. A contract
  such as `to_string`, `eq` or `compare` that the compiler calls itself needs a decision:
  follow what the spec says about contracts, and stop to ask if it says nothing.

- With `type S = Set<Int>`, `S.new()` is an undefined variable.

**Outcome.** Such names now have one meaning, whatever the import order, the entry module or a
cycle. Own functions and values hide imported ones, imports hide the prelude, and a variable
hides a module of its name. Clashing types, one name given to two imported things and one method
from two modules are errors. Private functions cannot be called as methods from other modules,
while contracts still find them. Static functions work through an alias of a built-in type.

## Task 37: Operators on operands of unknown type, and what the "not known here" error says

**A. Operators (soundness).** An arithmetic operator whose operands are both still open unifies
them and is never looked at again (`synth_arith_op`, and unary `-`, `<` and friends to check).
Once the type is known, a wrong program is accepted, or a valid one breaks in the backend.
Programs: (all fail on 71e0067d):
- valid, must run: p1 (Byte + Byte, prints 194 with an annotation), p3 (the same in a closure whose
  vector gets its type later; 366f8ec5 printed [97]);
- wrong, must be the ordinary type error: p5 (`+` on strings prints `ss`), p6 (`-`/`<` on Bool),
  s2, s5 (`<` on records), s7, s8, s9 (internal errors in the backend).

Requirement: every operator is checked against the final types of its operands, whatever tells
them and wherever that is. A top-level statement whose operands are still open when it ends follows
the rule of spec 8.1 and gets the "not known here" error. Inside a closure or function the check
waits until the type is known. `Byte + Byte` is `Int`, so the result type may not be fixed to the
operand's type while the operand is open. Cover all binary and unary operators, both operands open
and one open, in statements, closures, functions, generic functions and across an import cycle.
The same guess can depend on the order of functions;
fix that if the same change covers them, otherwise leave them as they are.

**B. The error message.** - nm2, nm3: the error names `other`, but the result depends on `c`. Name the value that must be
  annotated; if that can't be told, name every candidate in one error.
- imptyp, imp2, imp3: the suggested annotation leaves out the module of an imported type
  (`Pt<Int>` where `shape.Pt<Int>` is needed). A suggestion must compile when pasted.
- iter, set, gen, twice: no suggestion is better than a wrong one (`Void`, an unbound `T`, the type
  of another binding).
- k3: `fn mk() { n := other[0].len()  1 }` returns a number that does not depend on `other`, but
  counts as unknown. Accept it if that is simple, otherwise leave it.

Tests apply every suggestion they expect and check that the program compiles. No change to the
ownership analysis. Keep the change small: if part A needs a general system of deferred
constraints, stop and report the options first.

**Outcome.** Every operator is checked against the final types of its operands. One whose operand
type is not known waits and is then checked by the same rules. A top-level statement with only open
operands gets the "not known here" error, so p1 needs an annotation. That error names the value the
result depends on, and shows an annotation only if it compiles when pasted.

## Task 38: One long function slows down the whole program

**Done.** A function with more than 512 bindings made the optimizer give up on the whole program.
No pass of it uses the stack for each statement any more, so the limit is gone. Only nesting still
uses the stack, and that has its own limit.

By then the limit cost little: arrays update in place without the optimizer, and typed vectors no
longer depend on it. Measuring it showed something else. A program that spends its time in one
long-running loop can be slower with the optimizer: calling two small helpers on a record 200
million times took 2.8 s with it and 2.1 s without, but about the same when the loop was split over
many calls. The likely reason is that V8 does not switch a loop that is already running to its
optimized code, while a helper that is called often gets that. Not confirmed, and open.

## Task 39: `.None` of an optional extern type is rejected

The spec lets `ExternType?` stand for a host value that may be null. Returning `.None` as one, or
passing it to a host function, stops the compiler with "variant result has non-sum layout":

```tw
extern Math { type C }
fn give() C? { .None }
```

`Result` and own enums that hold an extern type work. Test `.None` and `.Some` of such a type as a
result, an argument, a record field, a vector element, a branch of `if` and `case`, a `try`, a
captured variable and a top-level value, with a host function on both sides.
`tests/run/extern_types_nullable.tw` fails to build for this reason or a close one.

**Outcome.** `.None` and `.Some` of an optional extern type work everywhere, also in a `Dict`. A host null
or undefined is `.None`; it used to arrive as `.Some`. For an extern type that is not optional, a null
from the host fails at the call. This needs the new JS runtime.

## Task 40: an unused closure crashes the build of a file without top-level statements

`twk build` and `twk run` stop with "internal compiler error ... unknown module global L2" on
tests/typecheck/pass/method_value_ref.tw and method_value_ref_annotated.tw. Old: 0.20.0 does it too.

    type Foo = .{ n: Int }
    fn double_x(foo: Foo) Int { foo.n * 2 }
    pub fn main() Int {
      foo := Foo.{ n: 4 }
      f := fn() { foo.double_x() }
      3
    }

It takes a closure (or a method used as a value) that captures a variable, whose value is never used,
in a file with no top-level statement. A file that only exports functions is the realistic case. With
any top-level statement the same function builds.

Evidence so far: in `twk ir --opt` the creation of the closure is gone from `main`, but the function
of the closure is still there and reads the captured `L2`, which nothing defines now. Files with a
top-level statement presumably drop unreachable functions, and files without one do not. Confirm that
first. Do not weaken the verifier: a function that nothing creates should not be emitted.

Test by building and running such files, with exported functions called from the host as well, and
build the files of tests/typecheck/pass in a test so that none of them can crash the build unseen.

**Outcome.** The body of a closure that nothing creates is dropped in files without statements too. A test
builds every file of `tests/typecheck/pass`.

## Task 41: a warning keeps a program from running

    s :=
      \\one
    println(s)

The parser only warns here ("single-line multiline block"), but `twk check`, `run` and `build` print
the warning, stop, and exit with 1. 0.20.0 does it too. A warning must be shown and must not change
what the command does or its exit code. Check every command and every phase that can warn, also for a
warning in an imported module and for a warning next to a real error, which must still fail.

**Outcome.** Only errors stop a command. `twk lint` had the same fault and reported no findings for such a
file, even with type errors in it.

## Noted for later

Found by the same reviews, and none gives a wrong value in a valid program that does
not already break a rule:

- `defer { if n == 1 { return 9 } }` is accepted and replaces the function's result.
- Storing an enum in a vector copies the whole enum value, once per path to a shared part.
  With many shared parts that runs out of memory.
- Joining vectors past 2^31 - 1 elements overflows the length without an error.
- A closure created inside a named function reads a top-level variable's current value
  and does not capture it. Read literally, 7.7 says it should capture. Capturing would
  break programs that create the closure before the variable is set, so the behaviour
  stays, pending a decision, and the spec needs a sentence either way.
- A function called before the top-level value it reads is bound reads 0 for a number and
  stops with a null reference at the read for all other types, except values of the host. The spec only says that programs must not
  rely on it. Open question: should this stop with an error at run time?
- In a library, `pub x` next to `pub fn __get_x` exports one name twice and gives invalid
  Wasm. The getter name is part of how a host reads an exported value.
