# Open-ended optimization of Twinkle's native compiler

## Brief for the agent

**Prioritize the time it takes the compiler to rebuild itself.** On arm64
macOS, investigate both the [direct native generator](../plans/machine-code.md)
and the work the compiler does when building a program. Keep `twk run` fast.
Preserve the behavior of Twinkle programs.

Choose where to start and how to work. The [compiler architecture itself](#experimenting-with-the-pipeline)
is open to experiment. You can change representations, combine optimizations
across passes, or build new tools.
Look for advantages that follow from what Twinkle knows about a program.
Implement promising ideas, check their effects and use the results to decide
what to try next. Reconsider shared assumptions if different attempts keep
running into the same limitation.

Use a separate branch and worktree for each experiment. Run builds and
`make iterate` there. Keep all trial and tooling commits off `main` during
exploration. Only a confirmed winner can proceed to integration on `main`.
[Carry the selected compiler forward](native-generations.md#carry-the-compiler-forward)
for development while keeping the comparison reference fixed.
Use as little CPU as practical. Explore offline by
default. Return the best candidate you can justify, the evidence for it, what it
costs, and what you tried and discarded. If nothing earns its place, explain what
you learned and leave the default compiler alone.

For work across sessions, see [how one generation builds on the last](native-generations.md).
It covers selecting a parent commit, keeping evidence and handing off an unfinished idea.

## Exploration

The [published experiments in Beating Neural Nets with Code](https://trinkle23897.github.io/beating-neural-nets/)
gave the agent a target and room to invent a method. Here the agent chooses the
bottleneck, the algorithm, the experimental interface and how to get feedback.
No particular optimization, API, file layout or sequence of experiments is required.

Existing measurements are clues. They come from different revisions. Check which
changes have landed in the worktree before drawing conclusions. For instance, the
early estimate of how much inlining might help predates [our SSA inliner](../plans/inlining.md#what-it-brings).
[Branch layout](../plans/branch-layout.md) is one optional example of estimating an
opportunity cheaply. Skip it entirely if another idea looks more promising.

Choose or invent inexpensive ways to distinguish ideas. Reuse saved profiles,
inspect generated code, or model costs when useful. A candidate can expose a
flaw in a model. Revise or discard the model if that happens. Record what changed
and compare competing candidates on the same basis. Avoid rebuilding or running
the suite for each idea. Live profiling and benchmark runs are opt-in. When only
estimates are available, label the result experimental and say what remains untested.

## Improve the inspection tools as you go

When an experiment needs a pipe or a script to analyze IR output, implement
that analysis in `twk ir` during the round. Work from structured compiler
data, test the result on the motivating example and put the command in the
handoff. A fresh worktree should be able to answer the same question directly.
See [comparing function counts](native-generations.md#compare-function-counts).

Revisit the interface when a new question is awkward to express. Keep the
stage, the functions selected and the presentation independent where possible.
Document how an existing command translates if its spelling changes. Keep
tool changes in a separate commit so they survive a rejected optimization.
Use the same workload source and evaluator on both sides, especially when
the compiler itself is the workload. Keep execution, hardware counters and
correctness checks in the independent benchmark harness.

## Experimenting with the pipeline

Which facts does a rewrite need, and when is it cheapest to use them? An
experiment can change the intermediate representation, the order of passes,
which analyses they share, or how often they run. It can also change where
the compiler spends its time, for example by doing more work on a function
before deciding whether to inline it.

One option is to borrow the small steps of a **nanopass** compiler. Give each
rule a narrow job, an explicit precondition and a way to test it in isolation.
Several rules can run during the same walk. For example, removing `x + 0`
needs a constant, replacing signed `x / 8` with a shift needs proof that
`x` is nonnegative, and reusing a load needs proof that the value is still
available and the memory it read has not changed. The
[SSA walk](../../src/compiler/codegen/native/known_values.tw) can maintain
these facts once. A separate pass makes sense when an earlier rewrite exposes
new information that the current walk cannot see.

Here is one way to distinguish those effects.

| Comparison | What it tests |
| --- | --- |
| Parent versus the same rules extracted into one shared walk | Cost of organizing the rules. If the selection and order are unchanged, compare generated code, symbols and trace information byte for byte. |
| Turn one rule off and keep the others fixed | Where that rule helps, where it hurts and which later decisions depend on it. |
| Run local simplifications before reuse, then try the reverse | Whether one exposes opportunities for the other. Record which form the inliner sees. |
| Repeat the walk after dead code removal | Whether newly exposed work pays for rebuilding facts and visiting the remaining functions again. |

For a separate walk, say which facts survive and which must be recomputed.
In particular, an address into a movable object may be invalid after a
collection point. Keep the checks for effects, overflow, traps and source
traces. If an experiment replaces the record of omitted steps, describe
which steps the checking evaluator can still verify.

Measure the compiler and its output separately. For the same source, record
backend time, total generation time, peak memory and time to first output.
Then run the generated programs and compare checksums, per-case times and
code size. [Count instructions between rounds](native-generations.md#count-instructions-between-rounds).
Separate the work of generating an image from the work of running it.
Identical images give a useful estimate of timing noise. A smaller image
alone says little about execution time. A switch in an experiment driver
is enough to compare alternatives without adding a production CLI option.

## Performance goal

Select a parent by repeatable wall time for the native compiler rebuild
used by `make iterate`. Measure the Wasm self-build separately. Use AWFY,
typechecking, startup and independent programs to catch regressions. An
AWFY improvement alone cannot establish a faster compiler rebuild.

Consider three ways to shorten the build. Identify which one the experiment
targets and which measurements could disprove the explanation.

| Approach | Example | Evidence to check |
|---|---|---|
| Eliminate work | Share analysis between passes or skip unused output | Work avoided, retired instructions and elapsed time |
| Parallelize independent work | Prepare generated files concurrently | Elapsed time, total cycles, worker count and single-worker behavior |
| Improve generated code | Combine adjacent memory operations | Emitted instructions, retired instructions, cycles and elapsed time |

In round 27, [preparing generated C files](../../src/lib/native/build.tw)
in parallel cut the median paired warm rebuild time by 14.8% on an Apple
M4. All twelve pairs improved. Retired instructions rose 0.05% and cycles
rose 1.81%. Overlapping independent work shortened the wait even with
slightly higher aggregate CPU cost. The measurement covered a warm object
cache. It says little about a cold build or a machine with no idle cores.

Follow the [self-build protocol](native-generations.md#measure-self-compilation)
before promoting a change.

### Broader comparison with LLVM

Use the same Twinkle sources through the direct generator and through Twinkle's
C backend with Clang at `-O2`, including normal inlining. Pin the source revision,
workloads, inputs, Clang version, target, runtime settings and machine before the
comparison. Verify outputs and checksums. The `noinline` build of
[`machine_code_gap.py`](../../tools/bench/native/machine_code_gap.py) helps explain a gap.
It cannot establish a win.

Use the timing convention of [`machine_code_times.py`](../../tools/bench/native/machine_code_times.py). For each
case in the full [native suite](../../examples/performance/native/README.md), divide
our time per operation by the time through Clang. The goal is a geometric mean
below 1.0 across all cases, repeatably outside measurement noise. Publish the
per-program ratios and worst regressions alongside it. Report the compiler
checking and building itself separately with matching thread settings. Track
code generation cost and time to first output separately too.

The [January 1 trial after better instructions](../plans/machine-code.md#first-numbers)
took **1.72 times** Clang's time. That is a historical result. Compare a frozen
candidate with both the unchanged direct backend and Clang on matching inputs.
A change can help Twinkle even if the full suite still trails Clang.

Keep the final comparison independent of exploration. Reserve workloads or inputs
that do not guide development. If their results inform another edit, disclose that
and use fresh inputs for confirmation. Keep the reference compiler, benchmark
programs, expected answers and scoring method fixed for the comparison. Exclude
shortcuts that recognize the benchmark. Publish regressions and uncertainty.
Only repeatable timings establish a win over LLVM.

## Integration

A prototype can cross module boundaries and use temporary code. Once the effect
is understood, review what belongs in the compiler.

- **Explain correctness.** State the invariants that make the transformation safe
  and test them. Predictions can guide profitable choices. Removing a check still
  requires a proof. Compare behavior with the SSA evaluator, Wasm or C as applicable,
  including effects, traps, traces and references during collection.
- **Contain complexity.** Derive the smallest clear interface from the working
  solution. A reader should be able to verify correctness without understanding
  every tuning decision. If a heuristic chooses among legal alternatives, make
  it replaceable and test that even poor choices preserve behavior. Document how
  to reproduce any generated data.
- **Justify the cost.** Remove incidental machinery and simplify the candidate.
  Check that the gain survives simplification and holds on independent inputs.
  Account for code size, work to compile and startup as well as execution time.
  Keep the simpler implementation when results are indistinguishable.

Leave a reproducible comparison with the revisions, commands, inputs, environment,
results and remaining risks. Keep rejected ideas and why they failed available to
the next experiment.
