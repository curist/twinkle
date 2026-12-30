# Notes on compiling module by module

What others found out about checking and compiling modules by themselves, and what it means for Twinkle. These are
notes from reading. What we do about it, and whether we do it at all, belongs in [the design](per-module-compilation.md).

## The idea

Each module is checked and compiled by itself. For others it leaves a description. There are two kinds, because they change for
different reasons:

- **For checking:** types, signatures and contracts.
- **For code:** the bodies of generic functions, and of small ones that are worth putting in place of a call.

If only the body of a generic function changes, nobody has to be checked again, but whoever uses it needs new code.

**The boundaries need no walk of their own.** Each body is checked against the finished descriptions of what it uses. If all of them pass, all
boundaries fit. In Twinkle a description is only finished once its module is checked: a result type can be left out, a value of a module can have no written
type, and what a function needs of its type parameters is found in its body. So modules go in the order of their imports, and modules that import each other are one unit.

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
  summaries would have to say enough to follow such chains. They could, see the design. Our chains have up to nine steps.
- It was made for programs that take minutes. Ours take seconds, so reading results back has to cost very little. An earlier attempt with several workers failed
  because of that. With another format it does cost little now, see the measurements in the design.

### The cost of selective recompilation and environment processing

Rolf Adams, Walter Tichy and Annette Weinert, 1994, [DOI](https://doi.org/10.1145/174634.174637). Read: the abstract and the results in numbers, from a scan.

They follow one industrial project for three years. Many compilations were not needed. Comparing what the compiler puts out saves about 25 %, looking at which declarations are used
50 %, and the finest method up to 80 %. Less than 20 % of the declarations that a unit reads are used.

**For Twinkle:** the same waste exists, a new public function has half of all modules checked again. But all of checking takes a second, and a finer method hardly
helped in our own measurement.

### Hierarchical modularity and intermodule optimization

Matthias Blume, dissertation, 1997, [PDF](https://grosskurth.ca/bib/1997/blume.pdf). Read: the parts on stopping early and on moving small functions across modules. It covers the
papers [Hierarchical modularity](https://doi.org/10.1145/325478.325518) and [Lambda-splitting](https://doi.org/10.1145/258948.258960), which we did not read.

- The compiler for Standard ML compares a small hash of the description. If it is the same, importers are left alone.
- Each module is split into a part that is compiled and a small one that importers copy. The decision is made without seeing the importers, so it follows simple rules of size.
- A warning: if a body moves to another module, its calls to neighbours now cross a boundary and can cost more than before.

**For Twinkle:** the second point is the price of deciding per module. We decide with the whole program in view.

### The guide to the Rust compiler

[Incremental compilation](https://rustc-dev-guide.rust-lang.org/queries/incremental-compilation-in-detail.html) and
[copies of generic functions](https://rustc-dev-guide.rust-lang.org/backend/monomorph.html). Read: both pages.

- A result is reused if all direct inputs are unchanged. An input that has to be made again and comes out the same counts as unchanged.
- **Numbers given out in order are useless in the next run**, so everything on disk uses the path of a definition. We have the same problem.
- Hashing is the main reason why such a build can be slower than a plain one. Not everything is worth storing.
- For each module of the source there are two units of code, one for ordinary functions and one for copies, as these change more often.
- A crate can use copies of a crate below it, but not of one beside it ([change](https://github.com/rust-lang/rust/pull/48611), description only).

### Manifest types, modules, and separate compilation

Xavier Leroy, 1994, [PDF](https://xavierleroy.org/publi/manifest-types-popl.pdf). Read: the introduction only.

A description has to say which types are hidden and which are known. He warns of leaving checks to the linker, as errors then come too late. **For Twinkle:** both are the case, with `pub opaque type` and
checking in the order of imports.

### Whole-program compilation in MLton

Stephen Weeks, 2006. Read: his slides, not the [paper](https://doi.org/10.1145/1159876.1159877).

The whole program is seen at once, generic functions are copied, and there is no reuse. It compiles 100,000 lines in minutes with 1 GB of memory, on machines of that time. **For Twinkle:** the
copies are not what makes it slow. We make the same choice and take seconds.

## Not read

- [Smartest recompilation](https://doi.org/10.1145/158511.158702), 1993. The abstract: a module is compiled again only if its own source changes. Leroy criticizes that errors between modules then show only
  when linking.
- [Interprocedural optimization: eliminating unnecessary recompilation](https://doi.org/10.1145/12276.13317), 1986.
- [Generics for the .NET Common Language Runtime](https://doi.org/10.1145/378795.378797), 2001.
- [A sound and optimal incremental build system](https://doi.org/10.1145/2814270.2814316), 2015. Read: the abstract. It finds dependencies while it runs, and allows cycles, which it
  repeats until nothing changes.
