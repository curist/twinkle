# The largest AWFY gaps: `towers` and `bounce`

**Status:** not started. The first step is a profile of both, not a fix.

These two are the furthest behind Node in the AWFY suite. `json`, `nbody` and `queens` are at about twice the time of
Node, and everything else is closer or ahead. The
[AWFY README](../../examples/performance/awfy/README.md) has the full table and explains how to run the suite.

| µs per run, 2026-12-29 | Twinkle | Node | Go | Behind Node | One step of the program |
| --- | --- | --- | --- | --- | --- |
| `towers` | 37 913 | 7 029 | 3 079 | 5.4x | A disk moves: about 23 ns |
| `bounce` | 11 760 | 3 550 | 2 862 | 3.3x | A ball moves: about 6 ns |

## What the programs do

**`towers`** (`examples/performance/awfy/twinkle/towers.tw`) keeps three stacks, each a `Vector<Int>`, in a record
`Pegs`. A move reads one stack, stores it back after `drop_last`, reads another and stores it back after `append`. It
makes three `Pegs` for that. The vector taken out of the record is still in the record when it is changed, so the
check at run time sees a second owner.

**`bounce`** (`examples/performance/awfy/twinkle/bounce.tw`) has a hundred `Ball` records in a vector. A step reads one,
makes a new `Ball` and a `BounceResult` around it, and writes the ball back with `set_at`. The vector holds references,
so it is a tree and not a flat array.

They may need different fixes. `nbody` also has its records in a vector, so what helps `bounce` may help it too.

## What was tried

Details are in [runtime-uniqueness.md](runtime-uniqueness.md), in the sections named here.

| Idea | `towers` | `bounce` | Why it is not on main |
| --- | --- | --- | --- |
| Write into the old record if it has one owner ("Reuse of records in place") | 0.83x in the suite, 0.99x alone | 1.06x, 1.02x | Records get larger, other code gets slower, and compiling takes longer. In `bounce` only 4% of the records qualify. |
| Pass small records as their fields ("Not built: small records travel as their fields"), on the branch `small-records` | 0.81x | 0.90x | A large change that decides over the whole program. Small edits, such as a seventh field, lose the gain. |
| One check for several accesses in a row (on main) | no gain | no gain | It helps `permute`. |

Neither of the first two would close the gap.

## What is known

- `bounce_mut`, the same program with `@std.buffer`, takes 3 672 µs, close to Node. So the arithmetic is not the
  problem. What is left is the records, and reading and writing the vector.
- The old static ownership analysis did not make `towers` fast either. It never was.
- `towers` gave different results in the suite and alone, and nobody found out why. Measure both ways.

## What is not known

- How the time of each divides between making records, copying vectors, checks, and calls.
- In `towers`: whether `drop_last` and `append` copy the whole stack each time, and what that costs for stacks of at
  most 13 elements.
- In `bounce`: what the tree costs on each read and write, compared with the two records that each step makes.
- What V8 does for the Node versions, for example whether it removes the result object of a bounce.

## First step

1. Read the code that the compiler makes:
   `target/twk wat examples/performance/awfy/twinkle/main.tw --func move_top`, and the same with `bounce_step` and `run`.
2. Take a profile of each program alone, with enough iterations that V8 has optimized the code.
3. Change the generated Wasm by hand to take out one cost at a time, and measure. That gives the most that a fix for this
   cost can bring, before anything is built.
4. Write the split into this document. Then choose what to build, if anything.

Ideas to check against the split, none of them measured:

- `towers`: take a vector out of a record that is about to be replaced, so that it has one owner while it changes. This is
  a common way to write a stack in a state record.
- `bounce` and `nbody`: store small records of numbers in a vector by their fields, without an object for each. This is a
  large change of representation.
- `bounce`: do not make a result record that the caller takes apart at once, where the function can be inlined.

## Rules for a fix

The rules in [runtime-uniqueness.md](runtime-uniqueness.md) hold. A fix has to help a kind of code and not one program,
code that means the same should gain alike, the gain has to be above the noise, and nothing else may get clearly slower,
compile time included. More lines are fine for a general gain. The static ownership analysis does not come back.
