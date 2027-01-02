# Open-ended optimization of Twinkle's native compiler

## Brief for the agent

Improve Twinkle's [direct native code generator](../plans/machine-code.md) on arm64
macOS. **Aim to beat LLVM `-O2` on execution time while keeping `twk run` fast.**
Preserve the behavior of Twinkle programs.

Choose where to start and how to work. You can question the current architecture,
change representations, combine optimizations across passes, or build new tools.
Look for advantages that follow from what Twinkle knows about a program.
Implement promising ideas, check their effects and use the results to decide
what to try next. Reconsider shared assumptions if different attempts keep
running into the same limitation.

Work in an isolated worktree. Use as little CPU as practical. Explore offline by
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

## Performance goal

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
