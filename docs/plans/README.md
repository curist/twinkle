# Twinkle Implementation Plan

The open work is in the GitHub issues (`gh issue list --state open`). This page
says which of it comes first, and what each document explains.

## What is next, in order

1. #1 Run the rest of the complete check on `no-deno`: `suite`, `make test TEST=seed`, Linux
2. #2 tidy-tools: clean up `tools/` and move `boot/` to `src/`
3. #3 One complete run over everything, with Linux; then `main` moves there
4. #4 int-overflow: build the merged table and run the full checks
5. #5 plain-machine-code: finish the machine-code steps, measuring each step alone
6. #6 Release 0.24.0: publish the npm package and grammar 0.3.0, then pin the published seed

## Documents

| Document | What it is for |
| --- | --- |
| [branch-layout.md](branch-layout.md) | An optional example of the branch layout for the native compiler experiments |
| [compiler-stack-safety.md](compiler-stack-safety.md) | Hand-converting recursive IR walks to explicit stacks; the fallback, paused in favour of the transform |
| [correctness-round-notes.md](correctness-round-notes.md) | What the last round changed for users, known limits and leftovers: raw material for release notes |
| [data-layout.md](data-layout.md) | Where values lie in memory; an idea, nothing measured yet |
| [inlining.md](inlining.md) | Inlining on SSA: the rule, what it brings and costs, what is next |
| [known-facts.md](known-facts.md) | What the compiler knows about values in SSA: ranges, pure calls, types, objects nobody else has |
| [lighter-tasks.md](lighter-tasks.md) | Lighter waiting tasks: stack addresses shared beyond 1024 and copied aside when in use |
| [lint-rebinding-fixers.md](lint-rebinding-fixers.md) | The `twk lint` and `fix` rules for rebinding ceremony: A and B landed, C partly |
| [live-bugs-and-awfy-patterns.md](live-bugs-and-awfy-patterns.md) | Live bugs, then the remaining AWFY speed patterns |
| [lsp-code-actions.md](lsp-code-actions.md) | Function type annotations and lint rewrites in the editor |
| [lsp-enhancements.md](lsp-enhancements.md) | Document symbols, references, rename, signature help, semantic tokens, inlay hints, folding |
| [machine-code.md](machine-code.md) | Machine code of our own: what is built, the roadmap, what is still missing |
| [mutdict-dense-freeze-input.md](mutdict-dense-freeze-input.md) | The dormant `MutDict` re-entry point, hard-gated on an update-dense region appearing |
| [native-boundaries.md](native-boundaries.md) | What the remaining parts of the native backend promise each other, and which files each may change |
| [native-cleanup.md](native-cleanup.md) | Shortcuts and unchecked agreements in the native backend, to settle before several threads |
| [native-collector.md](native-collector.md) | The collector written in Twinkle, and how the compiler builds itself with it |
| [native-speed.md](native-speed.md) | A list of speed and memory ideas to pick from, mostly for the C backend |
| [native-tests.md](native-tests.md) | The findings of two reviews of the native tests and what happens with each |
| [parallel-compiler.md](parallel-compiler.md) | Dividing the compiler's work between tasks so a native `twk` uses all cores |
| [parallel-tasks.md](parallel-tasks.md) | Tasks and channels on all cores: what is built, and what may come if measurements ask |
| [per-module-compilation.md](per-module-compilation.md) | Reuse between builds: generate code and check modules again only when they changed |
| [random-testing-next.md](random-testing-next.md) | What to add to the random program tests |
| [runtime-uniqueness.md](runtime-uniqueness.md) | Updating a vector or dict in place is checked at run time, so equivalent forms cost about the same |
| [stack-safety-transform.md](stack-safety-transform.md) | Rewriting unbounded recursion into a driver loop over a heap shadow stack |
| [task-channel-api-maturation.md](task-channel-api-maturation.md) | `select`, structured task lifetimes, cancellation, timeouts, channel ownership |
| [tidy-tools.md](tidy-tools.md) | The clean-up of `tools/`, and `boot/` becoming `src/` |
| [tooling.md](tooling.md) | Formatter, linter, language server, package manager |
| [towers-and-bounce.md](towers-and-bounce.md) | The two AWFY programs furthest behind Node: what is known and where to start |
| [tuple-followups.md](tuple-followups.md) | What is left of tuples: patterns in parameters, case arm bodies, parentheses on the left |
| [typecheck-speed.md](typecheck-speed.md) | Where the time of `twk check` goes, and the stages that were done |
| [vector-byte-buffer-interop.md](vector-byte-buffer-interop.md) | How `Vector<Byte>`, `String` and `Buffer` store bytes, what a conversion costs, what remains for `Buffer` |

## Performance

Start at [performance/README.md](performance/README.md): compiled-program
performance, updates in place at run time, and compiler throughput.

## History

A plan that is finished or dropped is deleted, not archived. It stays in git:
`git log -- docs/plans`, or by the issue number in the commit that closed it,
`git log --grep "#12"`. The same holds for links in older documents that point
at plans no longer here.
