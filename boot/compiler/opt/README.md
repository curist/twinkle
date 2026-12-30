# ANF Optimization Pipeline

The boot compiler's optimizer transforms ANF IR (Administrative Normal Form) to
remove dead bindings, propagate copies, fold constants, simplify constant-condition
branches, and eliminate `defer` nodes. All passes operate directly on the structured
ANF tree.

The optimizer never makes an update happen in place. Vectors are updated in place by a
check at run time (`backend/runtime_ownership.tw`), and inside one function by the
growable regions of `codegen/mutvec_region.tw` and `codegen/builder_region.tw`
(`twk ir --regions` lists them).

## Pipeline Overview

`pipeline.tw` orchestrates:

1. **`eliminate_defers` first, on the whole module** — runs before the peephole loop so that
   `branch_simplify` cannot hoist `ADefer` nodes out of constant-condition branches
   and break block-scoped defer semantics.
2. **Fixed-point peephole loop** per function (max 10 rounds): dead let elimination, copy
   propagation, constant folding, branch simplification — repeated until no pass
   reports a change (or the round cap is hit).
3. **`inline_helpers`** (`inline.tw`) copies small helpers to where a loop calls them, and the
   loop of step 2 runs again on the functions that changed. One with a match or an early return
   is copied only where that saves a record. `value_at_end.tw` first moves what follows an early
   return into the way that goes on, so that no jump is needed. A helper where several ways go on
   beside one that returns stays a call.

`module_vars.tw` runs before the optimizer, on the whole module: it keeps module variables in local
ones, for good or during a loop, so that the other passes and the backend see what they see in a
function.

`records_in_variables.tw` runs after the optimizer, on the whole module: it follows each record
that a function makes, keeps its fields in variables, and makes the record only on the ways that
need it whole. It walks branches and loops, so a record that a loop carries from round to round is
covered too. `record_facts.tw` gathers what it has to know of a function before, and
`unused_variables.tw` leaves out the variables that turned out not to be needed. The loop of step 2
runs again on the functions that changed.

Two passes before it make further versions of functions, which the walk then calls.
`record_parameters.tw` makes those that take the fields of a record, and `record_results.tw` those
that return the fields of a new one in place of the record.

```
AnfModule
  -> eliminate_defers            (runs first; see note above)
  -> per function:
       loop {
         dead_let_elim -> copy_propagate -> constant_fold -> branch_simplify
       } until stable (or 10 rounds)
  -> optimized AnfModule
```

If one function's ANF is nested deeper than `max_stack_safe_opt_depth` (512), the whole
module skips the peephole loop (only `eliminate_defers` runs) to avoid deep recursion. Each
binding nests the rest of its function one level deeper, so a long function counts too.

### Pinned locals

Module-level `$init` functions may bind locals that other functions reference
(module-scope variables). `compute_pinned` identifies these cross-function locals so
that dead let elimination and copy propagation never remove or inline them.

## Passes

### use_count.tw — Use Counting

Foundation for dead let elimination and copy propagation. Walks the ANF tree and
counts how many times each `LocalId` appears in operand/atom position.

- `count_uses(expr)` — counts all references including `AMakeClosure.free_vars`
- `count_uses_excluding_free_vars(expr)` — excludes closure free var positions
  (used by copy propagation, since inlining a literal into a free var slot is invalid)
- purity is decided via `is_pure` (from `use_count.tw`), so calls stay
  non-eliminable

Let binders and `AAssign` targets are not counted as uses.

### dead_let.tw — Dead Let Elimination

```
Let(t, pure_op, body)  where  uses[t] == 0,  t not assigned,  body pure  ->  body
```

Removes let-bindings whose bound local is never referenced and whose right-hand side
is pure (no side effects), if everything after them in the same body is pure as well. So a
dead binding before a call, an assignment or a `return` stays. Locals that appear as `AAssign` targets are preserved even
at zero use count, since the assignment itself may be meaningful. Pinned locals are
merged into the assigned set so they are never eliminated.

Recurses into `AIf`, `AMatch`, `ALoop`, and `ADefer` sub-expressions.

### copy_prop.tw — Copy Propagation

```
Let(t, AInit(atom), body)  where  can_propagate(atom, uses[t])  ->  body[t := atom]
```

Inlines the initializer atom directly at use sites and drops the let-binding.
Propagation rules:

- **Literals and global funcs** (`ALitInt`, `ALitFloat`, `ALitBool`, `ALitStr`,
  `ALitVoid`, `AGlobalFunc`): always safe to duplicate, propagated at any use count >= 1.
- **Local-to-local** (`ALocal(u)`): propagated only when `t` is used exactly once and
  neither `t` nor `u` is reassigned (`AAssign` target), to avoid observing stale values.
- **Module globals** (`AGlobalLocal(g)`): propagated at any use count unless top-level code
  assigns `g` after its definition, because a later read could see the newer value.

Uses `count_uses_excluding_free_vars` so that closure free var positions (which cannot
accept arbitrary atoms) don't inflate the use count.

Provides `subst_atom(expr, target, replacement)` as a general-purpose atom substitution
utility, with a shadow-stop guard: if a nested `Let` rebinds the target, substitution
stops in that scope.

### const_fold.tw — Constant Folding

Evaluates `ABinOp` and `AUnOp` with literal operands at compile time, rewriting the
result to `AInit(literal)`.

Supported folds:
- **Int**: `+`, `-`, `*`, `/` (skip if b=0), `%` (skip if b=0), `&`, `|`, `^`, `<<`,
  `>>`, `==`, `!=`, `<`, `<=`, `>`, `>=`
- **Float**: `+`, `-`, `*`, `/`, `==`, `!=`, `<`, `<=`, `>`, `>=`
- **Bool**: `and`, `or`, `==`, `!=`
- **Unary**: `-` on Int/Float, `!` on Bool

Division and modulo by zero are intentionally left as-is (runtime trap is the correct
behavior).

After folding to `AInit`, the next copy propagation round eliminates the wrapper.

### branch_simp.tw — Branch Simplification

```
Let(t, AIf(ALitBool(true),  then_e, _), body)  ->  splice(then_e, t, body)
Let(t, AIf(ALitBool(false), _, else_e), body)  ->  splice(else_e, t, body)
```

When an `AIf` condition is a literal bool, selects the known branch and splices it
into the continuation. Splicing walks the branch's let-chain:

- If it ends in `Atom(a)`, rewrites to `Let(t, AInit(a), body)`.
- If it ends in a terminal (`Return`/`Break`/`Continue`), drops the unreachable
  continuation.

### defer_elim.tw — Defer Elimination

Removes all `ADefer` nodes by rewriting exit points to execute deferred expressions
in LIFO order before transferring control. Runs **first**, on the whole module
(see Pipeline Overview) so the peephole passes never see `ADefer`.

Threads two defer lists through the walk:
- `fn_defers` — active between current point and function boundary; fired on `Return`
  and normal function exit
- `loop_defers` — active within current loop iteration; fired on `Break`, `Continue`,
  and end-of-iteration

Rewrite rules:
- `ADefer(d)`: registers `d` into `loop_defers` and continues
- `ALoop(body)`: folds `loop_defers` into `fn_defers`, resets `loop_defers = []` for
  the loop body
- `Return`: prepends all defers (fn + loop, LIFO)
- `Break`/`Continue`: prepends only loop defers (LIFO)
- Terminal `Atom`: prepends scope-appropriate defers depending on context

**Own locals per copy**: every copy of a deferred expression binds fresh locals. Codegen keeps
what it knows about an operation by the slot of its result, so no slot may be bound in two
places. The backend verifier rejects a function where one is.

**Capture-by-value**: at registration time, free locals in the deferred expression are
snapshot-bound to fresh locals (`let snap = init(src)`). The deferred body is remapped
to use the snapshots, ensuring it observes values at declaration time, not execution
time. A closure created by the deferred expression is a function of its own whose body
names what it captures, so the same snapshots are renamed there and in the closures
nested in it. When several specializations of a function or several exits create the same
closure, each capture list gets its own copy. Fresh locals start above `analysis.tw`'s `next_local_id`
of every function, because a snapshot can be named in more than one.

## Support modules

### analysis.tw — Fresh local minting

`next_local_id(func)`, which `defer_elim` uses to mint fresh locals for snapshot captures and
copies, and `bound_locals(expr)`, the locals that a copy has to rename.

### Peephole decision: why these stay ANF-local

`dead_let`, `copy_prop`, `const_fold`, and `branch_simp` reason only about local use
counts, syntactic purity and literal operands. None needs control-flow facts.
