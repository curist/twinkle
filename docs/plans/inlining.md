# Inlining for our own machine code

**Agreed with the author, not built.** Its turn comes when `twk run` uses our machine code. V8 and clang inline for the Wasm and the C that we give them. Nobody does it for the code of our [native code generator](machine-code.md). What it could win, and what larger limits alone win and cost, is measured there under "Merging small functions into their callers".

## The rule

**1. Callees first.** A function is finished before its callers look at it. So `in_range` is already part of `is_upper` when `is_alpha` looks at `is_upper`, and there is no limit on how deep it goes. Of functions that call each other in a circle, one is never inlined. That breaks the circle, and the rest need no special case.

**2. What is always inlined:**
- a function that is no larger than the call to it
- a function with a single call in the whole program, if nothing else refers to it. It is not copied but moved, so the program gets smaller.

**3. What is never inlined:** a call on a way that ends in an error. It does not count as the single call of rule 2 either.

**4. In between, size against gain.** From the size of the function we take off the size of the call, and something for each thing that the caller knows and the function asks about:
- an argument that is a constant, a new record or a known function, if the function branches on it, reads its fields or calls it
- a result that is made in the function and taken apart by the caller, such as a tuple or an `Option`

What is left has to be below one limit. In a loop the limit is higher.

**5. A limit on growth,** for each function and for the program, so that compiling never gets out of hand.

What falls away for our own machine code: the limit of three levels, and that functions with a `case` or an early return are left alone.

## Where

| Step | What | Where |
| --- | --- | --- |
| 1 | The built-in functions of vectors and dicts | On SSA, since they only exist after linking |
| 2 | Small functions of the program, by the rule above | `opt/inline.tw`, with limits for each backend |
| 3 | The values for the limits | By measuring, see below |

Step 1 comes first because it is more than half of what clang wins in the compiler, `parser` and `awfy`, and because what is remembered on SSA then works across the former call: the length of a vector is loaded once and not once for each function.

**To find out in step 1:** whether inlining on SSA could do step 2 as well. Then there would be one mechanism for our own machine code. Against it: records that are only made to be taken apart go away on ANF today, and SSA cannot do that.

## What has to stay right

- **Stack traces** name an inlined function as before. Each place in the code gets the list of the functions it is in.
- **Tasks can still be stopped.** A loop keeps its check. An inlined function without a loop needs none of its own.
- **The order of effects, and traps.** Arguments are calculated before the body, also those that it never reads.
- **The depth of the stack.** A caller with many inlined functions may need a larger frame, which counts in recursion.

Each of these needs a test, with a mistake built in on purpose that the test notices. The evaluator of SSA compares each function before and after.

## When it is worth keeping

- The benchmarks and the compiler's own work get fewer cycles, and no benchmark gets clearly worse.
- Making the code of a small program costs no more than today, since `twk run` does it each time. What is inlined also leaves work out: a function that was moved is no longer translated on its own.
- Each part is measured alone. What is lost in the noise is removed again.

**The limits are found by trying values** over all benchmarks and the compiler, counted in cycles and in the work to compile. The script stays, so that it can be repeated when something in the compiler changes. No annotation for programmers: if somebody needs one, the rule is wrong.

## What the papers say

| Paper | What we take from it |
| --- | --- |
| Peyton Jones and Marlow, [Secrets of the Glasgow Haskell Compiler inliner](https://doi.org/10.1017/S0956796802004331), 2002 | Rules 2 and 4 nearly as they are, and breaking circles at one function. The call itself is the small part of the gain, the larger one is what the optimizer can do afterwards. Their programs got 30% faster with the default limits, and smaller before they got larger. |
| Hollenbeck, O'Boyle and Steuwer, [Investigating Magic Numbers](https://doi.org/10.1145/3546189.3549918), 2022 | The limits of GHC had hardly changed for 20 years. A single better set of them made programs 22% faster on average. One in five Haskell projects had annotations to help the compiler. So the limits are measured, with a script that stays. |
| Prokopec and others, [An Optimization-Driven Incremental Inline Substitution Algorithm](https://doi.org/10.1109/CGO.2019.8661171), 2019 | Functions that only help together should be inlined together or not at all. With callees first we get much of that for free. They also try the optimizations at each call to learn the gain. We leave that out, as it costs time to compile. |
| Theodoridis, Grosser and Su, [Understanding and Exploiting Optimal Function Inlining](https://doi.org/10.1145/3503222.3507744), 2022 | For the size of programs, the best choice mostly goes one level deep, and LLVM inlines too much. Each call can be judged nearly on its own. It is about size only, not about speed. |
| Appel and Jim, [Shrinking lambda expressions in linear time](https://doi.org/10.1017/S0956796897002839), 1997 | Inlining what is called once only ever makes programs smaller. Only the abstract was read. |
