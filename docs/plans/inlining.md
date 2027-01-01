# Inlining for our own machine code

**Agreed with the author. Built on SSA, for the functions of vectors and dicts and for those of the program.** "What was built" says where it differs from the rule, and has the numbers. V8 and clang inline for the Wasm and the C that we give them. Nobody does it for the code of our [native code generator](machine-code.md). What clang wins with it, and what larger limits on ANF alone win and cost, is measured there under "Merging small functions into their callers".

## What was built

| File in `boot/compiler/codegen/native/` | What |
| --- | --- |
| `inline_order.tw` | Callees first, and which function breaks a circle |
| `inline.tw` | A function goes in place of a call |
| `inline_choice.tw` | Which ones do, and which functions are left behind that |
| `sites.tw` | Where each step comes from, for stack traces |

`parts.after_with_rest` makes the functions in parallel, each one behind those that it calls. A function that is in place of all its calls is not compiled. Whether anybody still needs it is known only at the end, so those that are left come last.

**What is different from the rule:**

- **One limit for copies, in loops and elsewhere.** A lower one outside of loops saved 1% of the work to make code, and cost 1% to 2% of the speed of four benchmarks and of the compiler. A higher one in loops costs more than it brings, see below.
- **What the caller knows does not count.** With less size for each question about an argument that is a constant, nothing changed, whatever a question was worth. Functions that ask such questions are small enough already. A known function as an argument brings nothing either, as long as SSA does not turn the
  call of a closure into the call of its function. That part is not in the code.
- **No limit for the whole program.** Each function has one, and what is copied has at most 20 instructions more than the call. So no chain of copies can get out of hand. No program that we have comes near the limit for a function, it is only there for safety.
- **A function that is moved has a limit too,** of 200 instructions. Larger functions cost more for each instruction when registers are given out.

### What it brings

Against the same compiler without it, on January 1, 2027. Both have [failures behind the rest](machine-code.md#what-mostly-happens-goes-straight-on), and what fails in a function that is in place goes behind its caller. Instructions, and cycles from runs with other jobs on the machine, where a difference of up to 5% says little:

| | Instructions | Cycles | Its code |
| --- | --- | --- | --- |
| `tail_calls` | -25.1% | -21% | -6.4% |
| `strings` | -22.7% | -34% | -5.9% |
| `records` | -14.6% | -17% | -6.5% |
| `awfy` | -12.7% | -12% | -5.8% |
| `vector_updates` | -8.4% | -8% | -5.6% |
| `parser` | -5.5% | -6% | -6.8% |
| `number_loops` | -4.0% | -6% | -4.9% |
| `sorting` | -3.7% | -4% | -4.8% |
| `dict_updates_int` | -1.8% | -2% | -4.9% |
| `string_search` | -1.7% | -4% | -5.8% |
| `dicts` | -1.7% | -4% | -4.9% |
| `calls` | -1.5% | -2% | -5.6% |
| `dict_updates_string` | -0.8% | -1% | -5.4% |
| The compiler checks its source | -6.8% | -9% | -0.4% |
| It makes Wasm of its source | -5.0% | -2% | the same |

### What it costs

Instructions from the source to the code, with one thread and without the collector, whose start would be noise:

| | Before | Now |
| --- | --- | --- |
| A program that prints one line | 343 M | 343 M |
| `records` | 989 M | 1,034 M, +5% |
| `strings` | 1,002 M | 1,046 M, +4% |
| `parser` | 1,158 M | 1,218 M, +5% |
| `awfy` | 1,323 M | 1,380 M, +4% |
| The compiler, with the collector and all threads | 121,700 M | 140,300 M, +15% |

**The condition that making the code of a small program costs no more than today was not met.** It is 4% to 5% more, and 15% for the compiler. That was accepted for what the programs gain. Only the smallest programs cost no more than before. One with about 300 functions costs 4% to 5% more. More than half of that is for what goes in place, and the rest for the order and for the questions about each function. The next tables show what each part costs and brings, so that one can choose otherwise.

### The limits

`tools/native/inlining_limits.py` tries others. This is the mean of all benchmarks and the compiler. In the first table copies could still have 20 instructions in loops and 10 elsewhere, and 0% is that:

| | Runs | Its code | To make it |
| --- | --- | --- | --- |
| No larger than the call only | +6.7% | +5.7% | -3.7% |
| Those, and functions with one call | +3.8% | -0.2% | -1.4% |
| 10 in loops | 0 | -0.3% | -0.3% |
| 40 in loops | -0.5% | +3.5% | +3.3% |
| 80 in loops | -2.3% | +8.8% | +7.8% |
| 5 elsewhere | +0.2% | -0.1% | -0.2% |
| **20 elsewhere, as in loops** | **-0.8%** | **+0.7%** | **+0.8%** |
| 40 elsewhere | -1.0% | +7.5% | +7.1% |
| Functions with one call up to 50, and not 200 | +1.8% | +4.0% | -1.7% |
| Up to 1000 | -0.4% | -1.3% | +2.8%, the compiler +6.3% |
| A function may gain 50% or 1000%, and not 200% | 0 | 0 | 0 |

And with one limit for all copies:

| | Runs | The compiler | Its code | To make it |
| --- | --- | --- | --- | --- |
| 15 | -0.2% | -0.9% | -0.1% | -0.1% |
| **20** | **-0.8%** | **-2.3%** | **+0.7%** | **+0.8%** |
| 25 | -0.6% | -1.4% | +2.0% | +2.2% |
| 30 | -1.0% | -2.3% | +7.2% | +6.8% |
| 20, and functions with one call up to 100 | +0.2% | -2.0% | +2.6% | -0.3% |
| 20, and up to 400 | -1.1% | -3.1% | -0.2% | +2.6% |

Differences below 1% are noise for a single program.

### What was tried and removed

- **Discounts for arguments that are constants,** as said above.
- **`get` of vectors in two functions,** one for short vectors and the last elements, and one for the tree. What is asked most often has about 27 instructions, so a limit of 20 still leaves it alone. With a limit of 30 `parser` won 1%, for 7% more code.
- **A small function with several calls does not take in a large one that only it calls,** since it would not be small any more. `count_words` needed 18% more instructions and nothing got better.
- **Another way to find what nobody uses,** from the last step to the first. It needed more instructions than the one that is there.

### One mechanism or two?

**Inlining on SSA does step 2 as well:** the gains of `strings`, `tail_calls` and most of `records` come from functions of the program. **`opt/inline.tw` has to stay all the same.** Without it, for our machine code only, and with a limit of 10 outside of loops:

| | Instructions when it runs, each against the compiler before this work | | To make the code |
| --- | --- | --- | --- |
| | With both | Without `opt/inline.tw` | Without, against with both |
| `records` | -12.6% | **+12.7%** | |
| `awfy` | -11.8% | **-3.1%** | -3.5% |
| The compiler checks its source | -5.7% | -3.6% | -4.5% |
| All others | | less than 1% apart | less than 1% |

- **Records** that are only made to be taken apart go away on ANF, if the function is in place there. SSA comes too late.
- **Flat vectors** are chosen on ANF as well. A helper that gets such a vector has to be in place before, or it stays a persistent one. That is what `awfy` loses.
- Only the helpers with records and those with vectors were not enough for `records`: +4.7%.

So each has its own work: ANF puts in place what changes how values are kept, and SSA all else. The limits of `opt/inline.tw` can stay as they are.

### What is checked, and what notices a mistake

| What has to stay right | Test | Mistakes |
| --- | --- | --- |
| The same results, and traps in the same order, also for arguments that nobody reads | The suite `native_inline`, with the evaluator of SSA: programs, random functions and single cases, also with all limits open and with everything that is left out done again. `machine_code_check.py` and `machine_code_programs.py` run it. | `tools/inlining_mistakes.py` |
| Stack traces, several deep, in tasks, and behind a call at the end of a function | `tools/native/traces/in_place.tw`, compared with Wasm | `machine_code_traces.py --mistakes` |
| Tasks can be stopped | `machine_code_tasks.py`, and that each `Check` is still there in `native_inline` | `machine_code_tasks.py --mistakes` |
| The depth of the stack | `native_inline`: a call of a function that calls itself takes at most 32 bytes more | The mistake without limits |
| What fails in a function in place is behind its caller, and names the function | `native_inline` | `tools/inlining_mistakes.py` |
| A loop that came in with a function asks at its end, also if the question is a function in place, and the question there has its place in the source | `native_inline`, and a case in `tools/native/traces/callers.tw` | `tools/inlining_mistakes.py`, `machine_code_traces.py --mistakes` |
| The same code for every number of tasks | `parts_output` | `tools/parts_mistakes.py` |

Until the stack runs out, three of four functions that call themselves get as deep as before, and one, with dicts, gets 20% less deep.

**Not checked:** x86-64, which has no code generator yet.

### What is next

- **`parser` wins 5% where clang wins 12%.** What is missing is reading an element of a vector: 13% of its time is in `get`, and as much in the search through the tree behind it. [What the language knows](known-facts.md#get-of-a-vector-in-parser) has a count of it: most of that search should not be there.
- **Calls of closures that are known** could become calls of their functions on SSA. Then a function in place could take in the one that it gets, as in `map`.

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
