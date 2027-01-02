# How one generation of compiler experiments builds on the last

A fresh agent should be able to improve the compiler without reading the last
agent's conversation. Give it a working Git commit, evidence it can inspect
and the [same objective](native-policies.md#brief-for-the-agent). Leave the
choice of method open.

In the [ImageNet experiment](https://trinkle23897.github.io/beating-neural-nets/),
independent sessions improved the same program. The next round started with the
selected version. The [second round's inputs](https://trinkle23897.github.io/beating-neural-nets/prompts/imagenet/6.3/round-2/task.md)
included source, configuration, cached computations and predictions. In Twinkle,
the equivalent of a prediction might be the code emitted for a function beside
the work it does on a particular input. That gives the next agent something to
investigate even when the last agent's explanation was wrong.

## The smallest useful loop

One generation runs from choosing a starting commit to recording which commit
the next session should use. A person or a coordinating agent can do this with
Git and a journal. It needs no service or parallel runners.

1. **Start.** Record the parent commit, the evaluation conditions and what work
   the CPU budget allows. Give a fresh session a worktree at that commit.
2. **Explore.** The agent can try, measure, discard and combine ideas within
   the session. It may build its own tools. It returns a candidate commit and
   evidence, or a finding that explains why it kept the parent.
3. **Compare.** The coordinator checks the candidate against the unchanged
   parent on the same inputs. [Count instructions](#count-instructions-between-rounds)
   for each candidate, including the ones set aside. The parent is always an option.
4. **Hand off.** Record the decision and the next parent, preserve the relevant
   commits and start a fresh session when another experiment is worthwhile.

If the candidate loses, the next session still inherits the finding. For example,
knowing which programs got slower and where saves more work than a note saying
that a particular optimization failed.

For a [pipeline experiment](native-policies.md#experimenting-with-the-pipeline),
the same commit can produce several candidates. Record the exact configuration
alongside the commit for each one, including the parent used for comparison.
For example, a first walk can simplify a function before the inliner decides
whether to copy it into its callers. A second walk can reuse expressions in
the functions left after inlining. Reversing those walks also changes the
inliner's input. To attribute a difference to rule order alone, hold the
inlining decisions fixed or compare the same saved SSA after inlining.

## What survives a session

| What | Where to keep it | What the next agent gets |
| --- | --- | --- |
| Implementation | A named Git branch or tag for each candidate worth revisiting | An exact parent commit, including changes and tests needed to reproduce it |
| Evidence | A run directory outside the candidate worktree | Matching profiles, generated code, individual results and the commands that produced them |
| Research history | A journal kept by the coordinator, separate from candidate commits | Decisions, failed ideas, counterexamples, unresolved questions and links to evidence |

Record the baseline, candidate and evaluator by commit ID. A branch name can move.
Keep the journal and evidence available before retiring a worktree. A local
`target/` directory is a cache and may disappear. Preserve small reproductions
and enough information to regenerate large inputs. Never rely on uncommitted
changes in a previous session's directory.

There are two useful ways to brief a fresh agent. Give it the full journal when
continuing an investigation. To get an independent approach, give it just the
parent, development evidence, constraints and objective. Withhold previous
interpretations in that case. Both sessions need to know about unresolved
correctness issues and which evidence is out of date.

## What counts as progress

Keep two commit IDs in the journal. Initially both point to the chosen baseline.

- **Next parent** is where exploration resumes. A promising prototype can be
  worth building on before we know whether it runs faster.
- **Last confirmed version** is the fallback. Advance it only after correctness
  checks and a repeatable measured gain against the previous confirmed version.
  Record the initial baseline as the starting point, with no claim of improvement.

This distinction lets the work continue cheaply. It also prevents a succession
of estimated wins from becoming a performance claim.

| Evidence at the end of the round | Decision |
| --- | --- |
| Wrong output, a changed trap or another correctness failure | Keep the parent if sound. Save a reproducer and identify the earliest affected commit. |
| A promising estimate or an enabling change with a specific follow-up | The candidate may become the next parent. Mark it provisional and name what would disprove the idea. |
| No clear advantage, or candidates measured on incompatible scales | Keep the parent. Preserve interesting alternatives for a comparison on common ground. |
| A repeatable gain with correct behavior and acceptable compile and startup costs | Advance the confirmed version. Review it separately for integration. |
| A later check overturns the estimate | Resume from the last sound confirmed version. Recheck any useful descendant changes independently. |

If several provisional rounds accumulate, compare the whole result with the
last confirmed version as well as its immediate parent. Check the original
baseline occasionally to catch gradual regressions. A new upstream compiler
revision starts a new comparison. Replay the candidate on it and compare with
that revision unchanged before attributing any gain.

## Measure self-compilation

Start each trial in its own worktree with the latest selected compiler.
Retain a copy of the parent for comparison. Build both versions with the
same toolchain and point them at one frozen compiler source tree. For
each pair, run the following commands with each compiler in turn. Use
the same output paths for both, outside the source tree.

```sh
"$compiler" build "$source/src/main.tw" --native --verbose -o "$out/twk"
"$compiler" build "$source/src/main.tw" -o "$out/compiler.wasm"
```

Warm the native object cache before timing. Check the verbose report on
every run and separate cache misses from warm samples. A warm rebuild
still emits C, looks up objects and links the executable. Track cold
builds separately. Verify outputs against a reference outside the timed
interval. Use identical filenames because executable metadata can depend
on the path. Record the compiler revision, target, worker and job limits,
cache state and the exact commands.

Run one timed process at a time and alternate which compiler runs first.
Save each elapsed time, cycle count and retired instruction count alongside
its launch order. Report each version's median and range, the median of
the paired percentage changes and how often the candidate won. If the
same binary varies more than the gain, repeat in a different order.
Use phase timings to investigate the cause outside the scored runs.

For parallel changes, check output order, diagnostics and serial execution.
A lower wall time can justify higher aggregate CPU use. State the tradeoff
and check whether it is worthwhile for the [performance goal](native-policies.md#performance-goal).

## Count instructions between rounds

Use the same AWFY harness and compiler source throughout a series. Record
absolute counts and changes from the actual parent. At a milestone also
compare with round zero. Keep the two kinds of counts separate.

- **Emitted instructions** measure the size of the generated functions.
  Use `twk ir --counts` for arm64 words in the bodies. The saved image
  extent up to the first C stub or data symbol also includes alignment
  padding. Use `--layout` to account for that difference.
  A loop body counts once, even if it never runs.
- **Retired instructions** measure work done on a fixed input. With live runs
  enabled, record them alongside cycles for AWFY, typechecking the compiler
  and rebuilding it as a native executable and as Wasm. Include the launcher, runtime, GC and warmup.
  The whole AWFY process weights cases by work. A per-case timing geometric
  mean weights them equally. Check individual cases when the two disagree.

### Inspect one native program

Use `twk ir` to inspect a candidate without running the program. For example,
start with the AWFY table, then narrow both views to the same function.

```sh
file=examples/performance/native/awfy.tw
target/twk ir "$file" --summary
target/twk ir "$file" --summary --func bubble::
target/twk ir "$file" --ssa --asm --func bubble::bubble
target/twk ir "$file" --asm --calls --func bubble::bubble
target/twk ir "$file" --layout --func bubble::
target/twk ir "$file" --counts > awfy.tsv
```

`--summary` totals the matching functions. `--counts` prints tab-separated
rows without a total for later comparison. Both show SSA operations and arm64
instructions by default. Add `--ssa` or `--asm` to select one stage.
Each SSA block has one terminator, so SSA operations equal steps plus
blocks. The arm64 column counts words in the encoded function, including
its prologue and epilogue. It excludes C stubs and data.

Use `--ssa --list` to find names after inlining. The substring filter
applies to native functions only. SSA shows the input to instruction
selection. Assembly uses the original addresses after placement, with
symbolic annotations for references. Printing assembly, including
`--asm --calls`, uses Clang and LLVM objdump with macOS arm64 support.
Counting and listing need neither tool. Native stages are explicit even
with `--all`. The default `twk ir` view remains optimized ANF.

Use `--layout` when a function moves without changing size. It shows the
byte offset from the start of the placed code, the remainders modulo 16
and 64, and the padding immediately before each body. The total includes
only matching bodies and their own padding. Padding occupies space but
is excluded from body instruction counts. An offset alone cannot identify
the cause of a timing difference.

### Compare function counts

Save the parent's complete table before changing the generator. Use the
same input file, project root and build settings in both runs. For a
self-build comparison, point both compilers at the same frozen source tree.

```sh
file=examples/performance/native/awfy.tw
target/twk ir "$file" --counts > parent.tsv
# After building the candidate
target/twk ir "$file" --compare parent.tsv --top 10
target/twk ir "$file" --compare parent.tsv --func bubble::
target/twk ir "$file" --top 10
```

`--compare` reads the stages from the snapshot and matches full function
names. It reports current minus parent, hides unchanged rows and marks
additions and removals. A rename appears as a removal and an addition.
Save all functions and apply `--func` at comparison time. A filtered snapshot
cannot distinguish an omitted function from a new one.

`--top N` shows the largest absolute changes, or the largest functions in a
standalone summary. Ranking uses arm64 instructions first, then SSA operations
when available. Totals always include every match. These counts describe
generated code. They cannot identify which functions run most often.

When a round needs further IR analysis, [teach the tool to do it](native-policies.md#improve-the-inspection-tools-as-you-go)
and record the invocation alongside the result.

### Compare saved images

Use [machine_code_cycles.py](../../tools/bench/native/machine_code_cycles.py)
with a fresh shared directory per series. Run each `--keep` in its own
worktree with the corresponding compiler. The first snapshot freezes the
input sources. Use unique names for different configurations.

```sh
export TW_CYCLES_DIR=/absolute/path/to/series
python3 tools/bench/native/machine_code_cycles.py --keep parent
python3 tools/bench/native/machine_code_cycles.py --keep candidate
python3 tools/bench/native/machine_code_cycles.py --static parent candidate
# With live measurements enabled on macOS arm64
python3 tools/bench/native/machine_code_cycles.py --json round.json parent candidate
```

The live comparison alternates order on one thread, checks benchmark
checksums and Wasm hashes against the first run, and reports the minimum
of each counter. Keep the raw samples and verify the parent against an
independent reference. Repeat an identical image to gauge noise. For an
offline round or a missing image, mark unavailable counts and give the
reason. A reduction in either count alone cannot establish a speedup.

## Spend CPU where it changes a decision

Default to offline exploration. Reuse matching evidence and let agents devise
inexpensive estimates. Record which revision, input, flags and target produced
each artifact. A change to inlining can invalidate the block counts used to
score a layout. If an input no longer matches, mark the estimate unavailable
or explain the approximation. Missing data never triggers an automatic rerun.

Agents can change their own diagnostics. The coordinator keeps the comparison
inputs, expected results, reference compiler and scoring method independent of
candidate changes. When a better estimate replaces an old one, rescore the
parent and contenders together or leave the comparison open.

Live profiling and benchmarking remain opt-in. When available, spend that budget
on comparisons that could change the choice. Include the cost to compile and
time to first output. Keep individual regressions visible. Repeated comparisons
used to select parents are development evidence. Reserve fresh inputs for
confirmation and keep the [full comparison with LLVM](native-policies.md#performance-goal)
for a frozen milestone. Report any overlap with development workloads.

## More than one candidate

Independent attempts can run sequentially from the same commit. If several
sessions run together, give each its own worktree and share a total CPU budget.
Keep their build outputs separate and give each the same starting evidence.
Avoid competing for the machine during timing runs.

Two candidates can help in different places. Try a combined commit when the
evidence warrants it. Compare the parent, each candidate alone and the combination.
For example, an inliner might expose more opportunities for a selector while also
causing spills. Adding the gains measured in isolation would miss both effects.
Keep a reference to each contributing commit even if the combined patch needed
manual changes.

## Example handoff

Suppose a candidate changes instruction selection. The emitted code is shorter
on the development inputs. No program was timed. The next agent starts from that
candidate and discovers that it keeps more values live across calls. It can fix
the problem, try a different approach or go back to the confirmed version. It
does not have to defend the earlier choice.

The coordinator can use this journal entry for each round. Bracketed fields are
filled in at handoff.

```text
Generation       [name]
Started from     [commit]
Candidates       [commits and their relationships]
Pipeline         [when varied, rule sets in order, shared walks, analysis reuse and configuration commands]
Comparison       [evaluator revision, inputs, target and commands]
IR inspection    [replayable twk ir commands, saved parent counts and tool revision]
Instructions     [emitted and retired by workload, parent deltas, cycles, raw samples or reason unavailable]
Evidence         [location, estimated and measured results kept separate]
Correctness      [checks run, failures, reproducers and checks still pending]
Decision         [what survived, why, and what would change the decision]
Next parent      [commit and whether provisional]
Last confirmed   [commit and evidence, or original baseline]
Open questions   [uncertainties, rejected ideas and when to revisit them]
Resources        [work already done and remaining budget]
```

Use a new branch name and worktree path for each attempt. For example, from
the repository root with `PARENT` set to the recorded next commit, the coordinator
can prepare a worktree and verify its starting point.

```sh
git worktree add -b native-trial-02a .worktrees/native-trial-02a "${PARENT:?set PARENT to the recorded commit}"
git -C .worktrees/native-trial-02a rev-parse HEAD
```

Start a fresh session in that directory with a message like this.

> Follow the brief in `docs/design/native-policies.md`. Your starting commit is
> [commit], currently [status]. The last confirmed version is [commit].
> Development evidence is in [location]. [Budget and reserved inputs.]
> Choose your approach. Leave a reproducible candidate commit or explain why
> you kept the parent. Report the evidence, regressions and remaining uncertainty.

If the parent predates these documents, supply the brief separately. Stop when
the budget is spent, the goal is met or the next decision needs unavailable
evidence. Selecting a commit for the next generation leaves the default compiler
unchanged. Merging it is a separate decision after [integration review](native-policies.md#integration).
