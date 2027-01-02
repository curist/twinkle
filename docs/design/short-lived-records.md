# Records that are never made

**Status:** done. All three steps and small helpers with branches are built, measured and stay, see [what they bring](../design/native-backend.md#optimizations-that-were-measured). What is left of these ideas is in [native-speed.md](native-speed.md).

A record that is made, read field by field and dropped should cost nothing. V8 removes many of them, clang removes none,
and today our own optimizer keeps even one that never leaves its function. That includes the `Range` of `for i in 0..n`.

The design comes from papers, not from the code of other compilers:

- **[P]** [Partial escape analysis and scalar replacement for Java](https://doi.org/10.1145/2544137.2544157), 2014
- **[C]** [Call-pattern specialisation for Haskell programs](https://doi.org/10.1145/1291151.1291200), 2007
- **[R]** [Constructed product result analysis for Haskell](https://doi.org/10.1017/s0956796803004751), 2004

## What there is to gain

The same loop with a record and, edited by hand, with variables. Time per round, natively with the new collector, on a machine
that was not quiet, so a rough guide only:

| | Record | Variables |
| --- | --- | --- |
| Two records that stay in the loop body | 4.7 ns | 0.6 ns |
| A record that is kept in one round of 1,024 | 2.1 ns | 0.6 ns |
| A record that goes from round to round | 2.5 ns | 0.3 ns |
| A record that goes through a recursion | 2.0 ns | 0.3 ns |

These loops do almost nothing else, so real programs gain less.

## Step 1: within one function

One walk over the code of a function, which keeps for each record it saw made: either **virtual**, with an atom for each field,
or **made**, with the variable that holds it. This is the algorithm of [P].

- Making a record makes nothing. The walk notes the fields, which are atoms already in our IR.
- A read of a field of a virtual record becomes the atom. An update `r.x = v` gives a new virtual record that shares the other atoms.
- Any other use needs the object: a call, a store into something that is made, a capture, `return`. The record is made just before it, and only on that path.
- Where branches meet, a record that is virtual in all of them stays virtual, with a variable for each field that differs. If one of them has made it, the others make it at their end.
- A loop starts from a guess, that what is virtual before it stays so. The body is walked again until the guess holds.

**Simpler for us than in [P]:** fields never change, there are no locks and no return to an interpreter, and code is a tree
without jumps into it.

**To take care of:**

- An atom may be a variable that gets a new value later. The walk then has to keep the old value in a variable of its own.
- **Identity.** A record made at two places is two objects. `==` shows that if a field is not equal to itself, such as a NaN.
  `record_vars.tw` has the rule: such a record is only taken apart if nothing needs it whole.
- A record must not be made more often than before. One needed whole in a loop but made outside of it is made before the loop.
- Traps keep their order. Making a record cannot trap, reading a field cannot either.

It should take over the work of `record_vars.tw`, which does this for records that a loop updates.

## Step 2: loops through calls

A function that calls itself gets a second version that takes the fields, used **only by calls that make the record right there** [C].

The [earlier study](runtime-uniqueness.md) rejected fields as parameters, because the function cannot know whether its callers have the
record already. If so, the change makes things slower, up to 1.4x. Here the call decides:

| | Fields for all calls, rejected | A second version |
| --- | --- | --- |
| The caller has the record already | slower | calls the first version, as today |
| The caller makes it | faster | faster |
| Function values, exports, externs | need a wrapper | use the first version |
| A line that needs the record whole | all or nothing | step 1 makes it on that path |

What remains is the last row: if that path runs often, the record is made there each time, after its fields were passed.
[C] names this as its main open problem and only specializes if the parameter is not used whole, or accepts the risk. We start with the strict rule.

**Limits:** small functions, one second version for each, and the function has to read a field of the parameter.
[C] reports 10% on average for its programs, and code that grows by a few percent.

**As built:** the strict rule. Making the record at the end of the recursion was built too and taken out: hardly any function gained, and
it was easy to get wrong who else has the record. Of the functions in the compiler that call themselves with a record, most pass one that
exists already, such as a part of a tree. So the step is for programs like `permute`, and costs next to nothing for others.

## Step 3: results

Returning the fields instead of a record is decided by the function alone [R], if each path makes the record or gets it from such a call. In the study
this gave the most for small functions, about 0.3x, but 1.41x for a walk that also takes a record, if the parameter does not follow. So not before step 2.
Functions that end in each other's calls have to agree, or `return f(x)` grows the stack.

**Counted before it is built.** Of all objects that a program makes, this many are records that a function makes and returns, and that its caller only reads:

| Program | Share of all objects |
| --- | --- |
| The compiler building itself | 9 % |
| `lint` / `fmt` of a large file | 12 % / 5 % |
| `permute`, `vec3_math`, `bounce` | 99 %, 50 %, 50 % |
| `json`, `storage`, `towers` | 32 %, 27 %, 14 % |

This is with a rule that the compiler can check: each path makes the record or gets it from such a function, functions that end in each other's calls agree,
and at most 6 values are returned. Then no record that exists already is ever taken apart. In the compiler little time is behind these objects, as making a small one takes about 1 ns.
So the step stays only if the benchmarks get clearly faster and the compiler does not get slower. Both are so, and the objects that went are as many as counted.

## More helpers put in place

Step 1 sees only what our inliner has put in place, and that leaves out every helper with a `case`, a loop or an early `return`.

- **Built:** small helpers with `case` or an early `return`, where a copy saves a record. What follows the return moves into the branch that
  goes on, so that no jump is needed. A helper where several ways go on to the same code stays a call.
- **Counted and left out:** functions with a single call, whatever they contain. Nearly all objects that this saves in real programs also go with step 3.
  MLton does the general form of this,
  [Contification using dominators](https://doi.org/10.1145/507635.507639), for whole programs like ours, in about 2% of the time of a compile.
- This needs a jump out of a block in the IR. [Compiling without continuations](https://doi.org/10.1145/3062341.3062380) warns that later passes must keep
  such jumps as jumps, so they get a form of their own and a check.

[Unboxed objects and polymorphic typing](https://doi.org/10.1145/143165.143205) decides by the type alone, as we do for `Option` and `Result`. For records the
study showed what that costs where the record exists already. It also keeps the elements of lists boxed for generic code, so records side by side in vectors are a project of their own.

## Order and gates

1. **Tests**, see below, before any change of the compiler.
2. **Records within one function.**
3. **More helpers put in place.**
4. **Loops through calls.**
5. **Results,** only if profiles still show records there.

Each is measured alone, on both backends, and dropped if the gain is lost in the noise:

- The programs with small records in `examples/performance/native` get clearly faster natively. No AWFY program and not the self-build is more than 2% slower.
- A compile takes at most 3% longer for each step. The compiler and what it writes may grow with helpers and loops through calls, if the gain is worth it. The growth is reported.
- For loops through calls, the table "What it costs" of the study has no row above 1.05x.

Records within one function go to main as soon as they pass, since Wasm gains too. So that step is built on a branch from main.

**Style must not decide the speed:** the same program as a loop, a recursion, with a helper, with a record field and with a closure is part of the
measurement. Helpers depend on what the inliner puts in place, so its limits may have to change with step 1.

## Tests

- Random programs that make, update, compare, keep and drop records in branches and loops, with NaN and types with their own `eq`, against the compiler without the pass.
- A count of the records made: never more than before.
- Mistakes put in on purpose: a stale variable, a record made on the wrong path, a missing second walk of a loop.
