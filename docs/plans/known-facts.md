# What the language knows, for the native code generator

**Agreed with the author, not started. The next work on speed after [inlining](inlining.md).**

The SSA of the [native code generator](machine-code.md) is made from the linked program. There a value is a number or "some reference", and most of what the type checker and the language know is gone. One fact is kept: a read of something that never changes (`Changes.Never`). This is about more of them.

Other compilers have to find such facts out, and often cannot, since anybody could change a value meanwhile. In Twinkle many of them follow from the language.

| | Fact | Where it comes from | What can go away |
| --- | --- | --- | --- |
| 1 | **A number lies in a range,** or below the length of a certain array | Lengths are never negative. Conditions of loops and branches. Constants | Index checks, also a single one before a loop in place of one for each round. Checks of sums for the size of a vector |
| 2 | **A call is pure,** or only reads | Effects only come from `Cell`, `Buffer`, tasks, channels and what is outside, see [pure functions](native-speed.md#what-immutable-values-still-allow) | The second of two equal calls, and forgetting everything at each call |
| 3 | **A reference has this type and is not null** | The type checker, and the operation that made it | Checks for null and type |
| 4 | **It is this variant** | The branch of the `case` that the code is in | Asking again |
| 5 | **Nobody else has this object yet** | It was made here and did not leave | Writes in an order that others can see, or the object itself |

**Why in this order.** In `int_read_by_index` clang needs a fifth of our cycles, because it proves the index from the limits of the loop. That is row 1. Row 2 is also needed for work at compile time and for a `collect` on several cores. Row 5 may win much, but it is the most work.

## Rules

- **Count first.** For each row: how many checks, calls and reads it would remove, weighted by how often they run, in the benchmarks and the compiler, after inlining. Removing repeated reads sounded good as well, and brought nothing for the C backend. A fact that nobody uses is not kept.
- **One place for each fact.** It follows from the operation that made the value, the block that the code is in, or the function that is called. It is not copied from pass to pass by hand.
- **A wrong fact gives a wrong result, and nobody would see it.** So the evaluator of SSA checks each fact while it runs: the number is in its range, the reference is not null and has its type, two equal pure calls have the same result. Each kind of fact gets a deliberate mistake that this has to notice.
- **An error stays where it is.** A check before a loop must not fail for a round that would never have come, and what the program did before an error has to have happened. So if the check before the loop says no, the loop runs with its checks.
- **A pure call can still fail or never end.** It can be made once in place of twice, but not earlier than the program makes it.
- **The work to compile counts.** `twk run` does it each time.

## Steps

1. Count all rows after inlining, and put them into a new order if the numbers say so.
2. Ranges, first without loops: from constants, lengths and the questions that were answered on the way.
3. Ranges in loops, for a variable that goes up by a fixed step to a limit.
4. Pure functions, worked out once for the whole program, and equal calls.
5. Types, null and variants, as far as the count shows that checks are left.
6. Objects that do not leave, after a design of their own.
