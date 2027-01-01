# Plan: reuse what did not change

The reasons, measurements and alternatives are in [the design](../design/per-module-compilation.md). Status: **steps 1 and 2 are done.** The others wait for a decision.

Each step is useful by itself and can be the last one. "Typical" means the median over the commits that the design uses, replayed one after another. Compare instructions, not
seconds, and alternate the two compilers.

**For every step:** the output is the same with a full, an empty and a deleted store, and the programs of the AWFY set are not slower.

## 0. Let go of old stages

A build keeps the results of checking and three older forms of the program until it ends. Drop them when the next stage has what it needs. `twk ir`
asks for the forms it shows.

- **Gate:** less memory at the highest point, natively and on V8. The trial gave 7 %.
- **Stop if** it makes the code harder to follow. It is a small gain.

## 1. Stable names (done)

Types, functions, copies, functions without a name, and strings are named by where they are declared or what they contain. See the table in the design. Numbers remain inside,
but none gets into a name or decides an order.

The names are described in `boot/compiler/symbol_names.tw`. The linker refuses two things with the same name.
`make symbol-names-mistakes` checks that the tests notice mistakes in them.

Tests: a compilation that starts from an earlier one with other sources. After a comment, a new function in the middle or a new type, all other functions in the
WAT are the same text.

- **Gate:** a changed comment leaves the WAT as it is, apart from positions. A new function changes only itself and its callers. A build takes at most 2 % more instructions.
- **Stop if** names cannot be made unique without the whole program. Then nothing below works.
- **Result:** the gate holds, also when every module of the compiler gets a new type and function that nobody uses: the output is then the same file. A build takes 2 to 3 %
  fewer instructions. The names of functions, which are kept for stack traces, make the compiler 3 % larger. Without them the size is the same.

## 2. C files that stay the same (done)

On the branch for native builds. How it works is in [the design of the native backend](../design/native-backend.md#files-that-stay-the-same).

Clang's work after each commit that the design used, counted in instructions, with the compiled files of the commit before:

| | Share of a whole build |
| --- | --- |
| Half of the commits | at most 14 % |
| Three quarters | at most 29 % |
| A change in one function | 2 % |
| A small change that adds or removes constants | 2–4 % |
| The largest feature, with a hundred new types | 74 % |

**A first build** costs clang about a tenth more than before. All files need the headers, and each type is declared in many of them.
**Speed:** the compiler built by itself needs 3 % fewer instructions than before, and the benchmark programs as many.

What the measurements changed in the plan:

- **Files are not modules.** Copies of generic functions belong to no module, and modules differ a lot in size. The hash of a name decides where a file ends.
- **Clang needs small functions beside their callers.** Without that, a loop that writes to a vector was about a fifth slower. Larger files do not repair it, since it
  then depends on luck where a file ends.
- **Ids of types were the hardest part.** One new type moved hundreds of others at first: the closures are one large family, and what it pushed away lay in a row behind it.
- **One comparison for all types** (`eq`) was about 6 % of clang's work, and changed with every new type. In C it is now a `switch` in the file for the whole program.

**What is left** after a typical commit: the file `program` changes with every new constant or type. New types touch the files of all copies of generic functions for them.

- **Gate:** clang does at most 15 % again after a typical commit. A first build takes at most a tenth longer. Native programs are as fast as before.

**The author now decides whether to go on.**

## 3. Code in pieces

Emit each function as bytes, with a list of places that refer to others by name. A last step gives numbers and fills them in. This replaces renaming all instructions in the linker
and writing the binary. Text output comes from the same pieces.

- **Gate:** a build without reuse is not slower. A trial suggests that it is faster, since two passes over all instructions go away.
- **Stop if** it is slower. Then step 4 does not pay either.

## 4. Reuse code

Keep the pieces of step 3 under the key from the design. Collect the facts about callees and types first, for the whole program. Add the mode that compares each stored result with a new one, and the tests with edits.

- Open: one file for the store or one per module, where it is, and when old results are deleted.
- **Measure first:** the time for all keys, before anything is stored. Work out from them how much would be reused.
- **Gate:** a build after a typical commit takes at least a third fewer instructions. A first build takes at most 3 % more.
- **Stop if** keys take more than a tenth of what they save.

## 5. Reuse checked modules

Store descriptions and the first form of each module, with hashes of the direct inputs. The code for keys and for stopping early exists. Contract bounds and the needs of signatures, which the
trial left out, have to be in the format. Reused modules get no table of names.

- **Gate:** `twk check` takes at most half as long after a typical commit. With nothing stored it takes at most 5 % more.
- **Stop if** the format needs to know much about the checker. It would break with each change there.

## 6. Decide about the optimizer

It is then the largest part that is done for the whole program each time. Either it reuses by function, with the bodies that it put in place in the key, or it becomes faster for everybody, or it
stays. Decide with a profile from then, not now.

## Not planned

- Finished code for each module, or a deciding step on summaries. See the alternatives.
- Knowing which types a module really touches. It hardly reduces what is checked again.
