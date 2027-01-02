# Which way a branch goes

**Optional example for [native compiler experiments](../design/native-policies.md).**
This note explores one way to estimate the value of changing block order. The
scope, score and interface below are hypotheses for this example. Any of them
can change or be set aside.

[Moving failures to the end](machine-code.md#what-mostly-happens-goes-straight-on)
saved cycles with almost no change in instructions retired. Could a static rule
help ordinary branches too? Both orders can be studied from one profile. The
cost of a branch depends on more than how often it is taken, so this can only
give an estimate.

## Evidence available offline

1. Read finished SSA and block counts with [`ssa_facts.read`](../../tools/bench/native/ssa_facts.py).
   Reuse `Function.before`, `fails`, `loops` and `made`. For each `Branch(v, yes, no)`
   verify that its targets are distinct and each has only that incoming edge, as
   [native SSA](../../src/compiler/codegen/native/ssa.tw) requires. Each target's
   visits then count that edge. Their sum can be below the parent count if a call
   exits early. Reject a sum above it. Skip unvisited sites.
2. Report coverage by program, both sites and executions. Separate guaranteed
   failures, loop sites, nested branches, empty arms and other exclusions. Show
   how much would qualify if only the loop restriction were lifted.
3. For each eligible shape report the cost of today's order, the simple baselines
   below and the best of the two orders at each site. Show how much of that gain
   is still possible with just the facts a policy may see. If almost nothing is
   left, stop. A small result applies only to the shapes and score studied.

### Inputs and provenance

[`make_whole_program.tw`](../../src/tests/make_whole_program.tw) writes SSA after
inlining and instruments a separate build. [`known_facts.py`](../../tools/bench/native/known_facts.py)
leaves `target/known_facts/NAME.ssa` and `NAME.counted`. It currently writes no
manifest. For reproducible comparisons record the clean compiler revision,
target, input and arguments, schema version and file
digests together after a successful run. Validate these and the block counts
before scoring. Unverified pairs may be inspected for exploration only.

Index-check elimination changes which branches survive. The work on `inlining`
around `a44d30796` is one example. Match profiles to the revision being studied.
Without counts, the shapes below still tell us where the order can matter.
Leave frequencies and missing hints unknown.

## One possible scope

At the end of [`make_ssa.last_steps`](../../src/compiler/codegen/native/make_ssa.tw),
after failure placement and before instruction selection, consider adjacent siblings
only. Use the original order for every decision.

- The next two blocks are the two targets. Neither has parameters or is a failure.
  Each ends in a return, a tail call or a forward `Go` past both arms. If both jump,
  they share a destination. Exclude a `Go` with no steps **and** no jump arguments.
  Record argument-only jumps separately. Register moves may remain in them.
  [`passes_on`](../../src/compiler/codegen/native/arm64/encode.tw) sees the actual
  code after allocation, so the SSA estimate can miss a block that disappears.
- For this trial exclude any branch or arm in a backward-edge interval. This keeps
  the experiment independent of loop-end copying and fall-through changes on back
  edges. A separate trial can consider forward siblings inside the same loop if
  the report justifies checking those interactions.
- The compiler alone exchanges positions. Use one permutation and `End.renumbered`
  on every end. The true edge still reaches the original true block. Preserve all
  arguments, steps and source positions. Leave branch inversion and distances to
  the encoder. Keep the pass linear in steps, blocks and edges.

## Offline scoring

Let `a` and `b` be visits to the original first and second arms. Charge one for
each taken conditional branch and one for each direct jump executed by a `Go`
that cannot fall through. Assume short jumps, both arms emitted and visits reaching
their ends. Flag arms with calls that can invalidate the last assumption.
A terminal arm returns or tail calls. A near join is the block immediately after
the pair. A far destination is any later block.

| Original order | Keep | Swap | Best saving over Keep |
| --- | --- | --- | --- |
| Both jump to the near join | a + b | a + b | 0 |
| Terminal, then Go to near join | b | a + b | 0 |
| Go to near join, then terminal | a + b | a | b |
| Both terminal | b | a | max(0, b − a) |
| One or both jump far | b + J | a + J | max(0, b − a) |

`J` is the visits to arms with far jumps, unchanged by swapping. In the first row,
putting a busier arm first adds exactly as many direct jumps as it saves taken
conditional branches. Track direct jumps separately as an instruction estimate.
For the mixed near case put the terminal arm first regardless of traffic. No
predictor is needed there.

For each site the ceiling is `cost(current) − min(cost(yes first), cost(no first))`.
Sum by shape. Also calculate the remaining ceiling relative to each baseline.
Normalize by **all** executed conditional branches in the program, skipping zero
denominators. Average programs equally. Score a rule by substituting its chosen
cost for the minimum. Higher savings are better. Prefer the baseline on a tie.

For this estimate assume a deterministic policy of the supplied facts. Apply the fixed near rules
first and set those sites aside. To bound what the policy can gain on the rest,
normalize per program first, then sum each answer's weighted cost across all sites
and programs with identical facts **before** taking the minimum. Include `Keep`.
Reuse these totals to score each rule once per distinct input. Keep raw counts,
names and other identifiers in the evaluator.

Test every row, both biases, zero counts, ties and reversed yes/no positions.
Include identical facts with opposite traffic, mismatched files, a shared target
and a branch that fails. Verify that grouped evaluation agrees with scoring each
site for a fixed rule.

## Possible baselines

The counts settle which order minimizes the estimate at a profiled site. The
question is whether cheap static facts generalize to other programs.

1. Keep today's order. Then apply just the terminal-first rule for mixed near
   pairs. Leave the near diamond alone in every prediction experiment.
2. On the remaining shapes try existing hints first. [Growing arrays](../../src/compiler/codegen/emit/growing_arrays.tw)
   and [cell updates](../../src/compiler/codegen/emit/cell_update.tw) emit
   [`Unlikely`](../../src/compiler/codegen/wasm_ir.tw) for the true arm of the
   following `If`. Wasm and C use it. Native [`make_ssa`](../../src/compiler/codegen/native/make_ssa.tw)
   drops it. Existing dumps cannot establish hint coverage. Start with fixtures.
   To measure it, preserve the hinted edge through lowering and inlining in a
   separate reviewed change, follow inversions, drop ambiguous mappings and
   collect matching data. Count lost and ineligible hints. A hint never proves failure.
3. Compare simple predictions adapted from Ball and Larus,
   [Branch Prediction for Free](https://ftp.cs.wisc.edu/pub/techreports/1993/TR1137.pdf).
   Try the non-null edge, unequal references, an integer differing from a constant and
   the false edge of signed `x < 0` or `x <= 0`. Compare avoiding a call on
   one arm. Measure each rule's coverage and incremental gain over hints.
   Keep the order when evidence is absent or conflicts.

## Example interface

If a predictor proves useful, its inputs might look like this. In this example
the caller handles near joins and asks only about the remaining choices.

```tw
pub type Ending = { Returns, CallsAtEnd, GoesOn }

pub type Arm = .{ ending: Ending, steps: Int, has_call: Bool }

pub type Edge = { Yes, No }

pub type Test = { IsNull, SameReference, EqualsZero, EqualsConstant, Negative, NonPositive }

pub type BranchFacts = .{
  yes: Arm,
  no: Arm,
  yes_first: Bool,
  test: (Test, Edge)?,
  unlikely: Edge?,
}

pub type Preference = { Keep, YesFirst, NoFirst }

pub fn prefer(facts: BranchFacts) Preference {
  .Keep
}
```

`Yes` follows a nonzero condition. The edge paired with a test is where the
named predicate holds, even for an inverted comparison. Normalize operand order,
distinguish reference null from integer zero by SSA kind and leave uncertain
cases absent. `steps` and `has_call` describe the immediate arm before its end.
The optional hint identifies the rare edge. Test inversion and absent metadata.

This example assumes the compiler can ensure either answer is safe. One way to
test that assumption is to try always yes, always no and arbitrary seeded choices.
Validate SSA, undo the permutation and compare graphs. Use cases where the arms
have distinct effects, results and arguments to a join. Deliberately redirect a
true edge to the false arm to check that the tests catch it even in valid SSA.

## Checking the estimate

A small optional calibration could compare the existing order, swapping eligible
pairs and the per-site minimum from a development profile. Remove counters and
check what the encoder actually emitted. Repeat the comparison at different code
placements. [Earlier runs](machine-code.md#first-numbers) varied by about 4% on
`awfy` from placement alone. Repeating identical runs measures only part of that
noise. If the rankings reverse or disappear across placements, revisit the score.

[`machine_code_cycles.py`](../../tools/bench/native/machine_code_cycles.py) can compare
frozen versions. It includes the compiler and `awfy`, which matters when reserving
independent workloads. [`machine_code_cost.py`](../../tools/checks/native/machine_code_cost.py)
measures the work to generate code. The [overall performance goal](../design/native-policies.md#performance-goal)
uses execution time against Clang.
