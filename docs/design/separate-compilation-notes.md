# Notes on compiling module by module

What others found out about checking and compiling modules by themselves, and what it means for Twinkle. These are
notes from reading. What we do about it, and whether we do it at all, belongs in the design.

## The idea

Each module is checked and compiled by itself. For others it leaves a description. There are two kinds, because they change for
different reasons:

- **For checking:** types, signatures and contracts.
- **For code:** the bodies of generic functions, and of small ones that are worth putting in place of a call.

If only the body of a generic function changes, nobody has to be checked again, but whoever uses it needs new code.

**The boundaries need no walk of their own.** First the descriptions of all modules are collected, which needs no bodies, since functions state
their types. Then each body is checked against the descriptions of what it uses. If all of them pass, all boundaries fit. Two things
need care: a value of a module without a written type, whose module has to go first, and modules that import each other, which are one unit.

**Copies of generic functions are the hard part.** To check `twice(1)` the signature of `twice` is enough. To compile it, somebody needs the body, and
has to make the copy for `Int`. If the module that asks does it, several may make the same one. If one step does it for all, that step sees the
whole program.

## What we read

### Program fragments, linking, and modularization

Luca Cardelli, 1997, [PDF](http://lucacardelli.name/Papers/Linking.A4.pdf). Read: the introduction, the terms and the conclusion, not the proofs.

- Modules that were checked against each other's descriptions can be linked safely. This is proven for a very small language without generic
  functions.
- Modules that depend on each other in a cycle are ruled out. Twinkle allows them, so the result says nothing about them.
- The list of what goes wrong in practice is the most useful part:

| What goes wrong | Twinkle |
| --- | --- |
| A generic module can only be checked when somebody uses it, as with templates in C++ | Not a problem. A generic function is checked once, by itself |
| The layout of an object changes although no signature did | **Can happen.** The compiler chooses layouts, so they have to be a part of the description, or be chosen for the whole program at the end |
| A program that is linked again differs from one that is compiled again | **Must not happen.** The output has to be the same, whether something was reused or not. Layouts, numbering and calls that were replaced by a body are where this can break |
| An old result is linked with a new one | **Can happen** if a dependency is not recorded |

### Build systems à la carte

Andrey Mokhov, Neil Mitchell and Simon Peyton Jones, 2018, [PDF](https://www.microsoft.com/en-us/research/uploads/prod/2018/03/build-systems.pdf).
Read: the sections on the properties of build systems and on what they remember.

- **Early cutoff** is the property that we need most: if a module is checked again and its description is the same as before, the rebuild ends there.
- It depends on what is remembered. For each result that has to be a hash of everything it used directly. A system that only looks at the source files
  at the very start of the chain cannot stop early.
- The compiler itself, its version and its options are inputs too.
- Tasks have to be deterministic, and cycles need an answer of their own.

### ThinLTO: scalable and incremental LTO

Teresa Johnson, Mehdi Amini and Xinliang David Li, 2017, [DOI](https://doi.org/10.1109/CGO.2017.7863733). Read: nearly all of it.

A way between "each module alone" and "the whole program at once":

1. Each module is compiled to an intermediate form, with a small summary.
2. One short step reads only the summaries and decides for the whole program: which functions a module gets from others, and what can be
   dropped.
3. Each module is optimized and gets its code, with the functions it needs from others. The order does not matter.

- Programs are nearly as fast as with the whole program at once, and a build takes about as long as one without this.
- The result of step 3 is stored under a hash of the module and of the decisions that concern it. The authors say that the final program is the same
  with and without reuse.
- Summaries are small, below a hundredth of the intermediate files for clang.

**For Twinkle**, step 2 could decide who makes which copy of a generic function, and choose layouts for the whole program. Two things are open:

- A copy can need more copies: `f<Int>` calls `g<Vector<Int>>` in a third module. In C++ all copies exist before step 2, so the paper has no answer. The
  summaries would have to say enough to follow such chains.
- It was made for programs that take minutes. Ours take seconds, so reading results back has to cost very little. An earlier attempt with several workers failed
  because of that.

## Not read yet

- [The cost of selective recompilation and environment processing](https://doi.org/10.1145/174634.174637), 1994, and
  [Smartest recompilation](https://doi.org/10.1145/158511.158702), 1993: how much is compiled again without need.
- [Interprocedural optimization: eliminating unnecessary recompilation](https://doi.org/10.1145/12276.13317), 1986.
- [Whole-program compilation in MLton](https://doi.org/10.1145/1159876.1159877), 2006: the opposite way.
- [Manifest types, modules, and separate compilation](https://xavierleroy.org/publi/manifest-types-popl.pdf), 1994.
- The guide to the Rust compiler on [incremental compilation](https://rustc-dev-guide.rust-lang.org/queries/incremental-compilation.html) and
  [copies of generic functions](https://rustc-dev-guide.rust-lang.org/backend/monomorph.html).
