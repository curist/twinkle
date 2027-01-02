# Random testing: what to add next

**Status: ideas, not started.** [tools/program_fuzz](../../tools/program_fuzz/README.md) already
writes random programs and compares them with a known outcome. These are the gaps that recent
bugs showed, in the order in which they seem worth doing. The ideas are those of property-based
testing (QuickCheck) and of random testing of compilers.

## To do

- [ ] **Layout.** Print the same program in different ways: several statements on one line where
  the grammar allows it, blank lines, comments, line breaks inside expressions, and once through
  `twk fmt`. The outcome must stay the same.
  *Why:* the generators seem to put each statement on its own line, so they missed that
  `if c { return .{ x: 1 } }  .{ x: 2 }` on one line lost its `if` without an error.
  *Worth keeping if* it finds that bug in a compiler from before the fix (`4daae587`).
- [ ] **Edits that must not change the outcome.** Add a line that never runs, turn `if`/`else`
  into an early `return`, move code into a helper, rename a variable, add an unused field.
- [ ] **The same edits, checking speed.** An edit of this kind must not make a program much
  slower. Count instructions or allocations rather than time, so that a busy machine does not
  matter, and use loops long enough to hide start-up.
  *Why:* the review of returning small records as fields found two such edits by hand, an early
  `return` and a line that never runs.
  *Worth keeping if* it finds both in the first version of that work (`196c2f08`).
- [ ] **Shrink a failing program automatically.** Delete statements, functions and fields as long
  as the failure stays the same. Today this is done by hand, as the README describes.
- [ ] **Count what the generated programs contain,** to see which combinations never occur.

## Rules

- Each addition must find a bug that is known, with the fix taken out.
- `make test TEST=fuzz` stays at about a minute, and outside the default `make test`.
