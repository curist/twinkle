# Plan: reuse what did not change

The reasons, measurements and alternatives are in [the design](../design/per-module-compilation.md). Status: **step 1 is done, step 2 is next.** The others wait for a decision after step 2.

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

## 2. C files that stay the same

On the branch for native builds. One file per module, large modules in parts. The cut follows the functions, so an edit moves nothing into another part. A file has only the declarations that it uses. Compiled files are kept under
the hash of their text, the flags and the version of clang.

- **Measure first:** the time of a first build for several sizes. Many small files cost more.
- **Gate:** clang does at most 15 % again after a typical commit. A first build takes at most a tenth longer. Native programs are as fast as before, since clang sees less at once.
- **Stop if** programs get slower and larger files do not repair it.

This is the largest gain, and it needs no format. **After this step the author decides whether to go on.**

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
