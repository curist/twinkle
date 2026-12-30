# Compiling module by module

Status: a proposal with measurements. Nothing of it is built. The steps are in [the plan](../plans/per-module-compilation.md),
what others found out is in [the notes](separate-compilation-notes.md).

## Summary

- Checking works module by module today. It reuses results only within one process, for the editor.
- Code generation works on the whole program. Most of it treats one function at a time, and needs few facts about others.
- After a typical commit to the compiler, about 1 % of the final code is different. The modules with that code hold a quarter of
  the program. **The unit for generated code should be the function, not the module.**
- Reading results back is no longer the obstacle. All modules in their first intermediate form take 4.8 MB and are read in about
  0.05 s. The attempt in June needed 128 MB and 3.3 s.
- Nothing can be reused while names depend on numbers that are given out in order. **Stable names come first**, whatever comes next.

**Recommendation:** the whole program as today, with reuse per function (alternative C). The largest gain is in native builds, where
clang takes most of the time, and it needs only stable names and stable C files. The rest follows in steps, and each has to earn its place.

## Measurements

The program is the compiler itself, on V8 if nothing else is said. Other work was running, so times are the lowest of five runs, and
differences below a tenth mean little. A whole build took 3.9 s, `twk check` 0.86 s.

### Where the time goes, and what needs the whole program

| Stage | Seconds | Works on | Needs from others |
| --- | --- | --- | --- |
| Read, parse, resolve, check, lower | 1.03 | a module, or a group in a cycle | descriptions of imports |
| Link modules, copy generic functions | 0.20 | the program | which copies are asked for, bodies of generic functions |
| Lower and optimize | 0.77 | a function | bodies of small functions, second versions, results in parts |
| Regions, closures, slots, ownership | 0.67 | a function | signatures, which parameters are only read, types that are updated somewhere |
| Verify, choose layouts | 0.27 | a function; layouts the program | types |
| Emit, share locals, link, write binary | 0.95 | a function; numbering the program | numbers of functions, types and strings |

From reading the code: only counting through numbers, following calls from the entry, the search for copies, some facts about types and
parameters, and putting the file together need the whole program. That is a small part of the time. The rest is whole-program only
because of how it is written.

| Optimization across modules | What it needs | Would a summary do? |
| --- | --- | --- |
| Small functions in place of calls | The body after its first optimization | No, it takes the body. A summary can say which are small enough |
| Copies of generic functions | The body, and the type arguments of each call | The search for copies can use a summary. Making one takes the body |
| Records passed as their fields | Decided in the function itself. Callers need to know that the version exists | Yes, one bit and the fields |
| Fields as results | **Whether some caller only reads the result** | Yes, but the information flows from callers to the function |
| Dropping unused code | Who refers to whom | Yes |
| Layouts | Definitions of types, and which vectors and dicts are updated anywhere | Yes |
| Ownership at run time | Which parameters a function only reads, through all calls | Yes |
| Module values in variables | Which functions mention the value | Yes |

### What is alive

Measured in the native build, which can count its objects:

| At the end of | Alive | After letting go of what nobody needs |
| --- | --- | --- |
| Checking and lowering | 298 MB | 298 MB |
| Optimizing | 446 MB | 386 MB |
| Preparing the backend | 261 MB | 168 MB |
| Sharing locals | 407 MB | 222 MB |
| Linking | 385 MB | 200 MB |

- While optimizing, all results of checking are still reachable: the names that each module sees (about 95 MB, since every module has its own
  tables of all it imports), the types of expressions, and the first form of all functions.
- While generating code, the program is still there in three older forms. Only `twk ir` looks at them.
- While linking, the prepared functions are there, although two small lists are all that is still used.
- By type of object: arrays, nodes and entries of dicts, bytes of strings, signatures, boxed numbers and positions, then the intermediate forms.

A trial that lets go of these gave the same output. **The highest use fell by 7 %, natively from 2.12 to 1.98 GB, on V8 from about 1.47 to
1.36 GB.** Time did not change. That is less than the table suggests: the native heap grows by its own rule, and the highest point is before code generation.

### Copies of generic functions

- 74 generic functions lead to 1,155 copies, with the parts generated for `==`. They are 9 % of the program at that point.
- Four of five are wanted by one module only. A few basic ones on strings and vectors are wanted by up to twenty.
- If each module made its own, the copies would take 1.46 times the work, and **the program 1.04 times**. So duplicates are no big problem here.
- 350 copies are asked for only by other copies, in chains of up to nine steps. 116 such requests lead into another module.

### What a change really affects

33 commits of the last two days, built one after another with the same compiler. A commit is larger than what one changes between two builds, so
these are upper bounds.

| | Typical (median) | Upper quarter from | Largest |
| --- | --- | --- | --- |
| Modules with changed source | 5 | 8 | 21 |
| Modules that are checked again, of about 300 | 15 | 162 | 199 |
| Share of the final code that differs, by function | 1.3 % | 7 % | 24 % |
| Share in modules with such a function | 25 % | 60 % | 84 % |

Functions were compared by their text with stable names in place of numbers. A function also counts if a type that it mentions changed.

Single edits in `resolver.tw`, which most modules use:

| Edit | Checked again | Code that differs |
| --- | --- | --- |
| A comment within the file | 1 module | none |
| The body of a function | 1 | that function |
| A new private function and a call | 1 | these two functions |
| A new public function that nobody uses | 171 of 312 | as above, not measured |
| The comment of a public function | 73 | none expected |
| A field of a type that many use | 171 | 5.6 % differs, 20 % mentions the type |

Checking again is wide because a description contains the full definition of every type that can be reached from it, so a changed syntax
tree goes through all of them. Asking instead which types a module really touches helps in few cases (13 instead of 15 modules in the middle, and
the wide ones stay wide), so it is not worth the bookkeeping. All of checking takes one second.

### Reading results back

A prototype on linear memory (`@std.buffer`), with numbers in one to ten bytes, and strings in a table. What it read was written again and
compared: the same bytes.

| | Size | Write | Read | Making it again |
| --- | --- | --- | --- | --- |
| First intermediate form of all modules | 4.8 MB | 0.03 s | 0.05 s | 1.03 s |
| The same after copying generic functions | 5.0 MB | 0.03 s | 0.05–0.08 s | 1.2 s |
| Descriptions, as today | 2.3 MB | 0.04 s | 0.02 s | |
| Descriptions with only what a module declares itself | 0.2 MB | 0.01 s | 0.001 s | |
| Hash of 5 MB | | | 0.002 s | |
| Putting stored code together, with 860,000 places to fill in | 5.7 MB | | 0.005 s | 0.5 s (link and write binary) |

- The last row uses made-up data with twice as many places as the compiler has. It does not order types or collect strings.
- The prototype leaves out contract bounds and what `signature_needs` finds.
- One read in ten took 0.4 s, most likely a collection.
- **The numbers from June do not hold any more.** JSON in a persistent vector was the problem, not the idea.

## Alternatives

| | Gain after an edit | Cost |
| --- | --- | --- |
| A. Reuse checked modules only | `twk check` from 0.86 to about 0.3 s, builds from 3.9 to about 3.1 s | A format for descriptions and the first form |
| B. Each module gets its own finished code | Typically 25 %, often 60 % of the code is made again | Slower programs, or a second round for facts from callers |
| B2. The same with one deciding step (ThinLTO) | As B. Lowest memory, parallel | Optimizer has to be rewritten into "decide" and "do" |
| **C. Whole program, reuse per function** | Typically 1–2 %, often below 7 % is made again | The first stages still see everything. Keys have to be complete |
| D. A process that keeps everything in memory | As A or C, without a format | A process, about 0.5 GB alive. Nothing for a single command |
| E. Do nothing | | A small program builds in 0.15 s. **Only the compiler itself is large enough to notice** |

### B: each module by itself, as in OCaml

This is the picture that this work started from. For **checking** it is right, and it is what we have. For **code** it fits OCaml better than us: OCaml has one
form for all values, so a generic function is compiled once. We make copies, put bodies in place of calls, and pass records in parts.

What would be lost: results in parts, where a caller decides (473 functions return fields today). A function could decide alone
and offer both versions. Facts such as "this type of vector is never updated" would have to assume the worst.

And its unit is too large. Large modules are changed most often, and one changed function makes all of the module's code again.

### B2: with a step that decides

The shape of ThinLTO: each module alone to an intermediate form and a summary, one short step that reads only summaries, then each module alone again.

| Could step two decide this? | |
| --- | --- |
| Copies of generic functions | Yes. The summary of a generic function lists what it asks for in terms of its own parameters, such as `g<Vector<T>>` within `f<T>`. Step two follows the chains without bodies. It also has to know which contract methods and `==` a type leads to |
| Who makes a copy | Yes, for example the module that defines the function. Then no copy is made twice |
| Layouts | Yes, from the definitions and the facts about updates |
| Records as parameters, fields as results | Yes, with one bit per call: "only reads the result" |
| Numbering | Not needed there, with stable names |
| Small functions in place of calls | Only by size before optimization. Today a function counts if it is small *after* it. 222 modules want small functions of others, 1,410 pairs in all |

**What we would lose:** today, records, results and small functions are decided in rounds, and each sees what the last one made of the program. A summary is
written once, before all of it.

**What we would gain** over C is parallel work and less memory, not less work after an edit: finding copies takes 0.05 s *with* bodies. It was made for
programs that take minutes. If we ever want several processes, this is the shape, and the steps for C prepare it: stable
names, stored code, complete keys.

### D: in memory

The code for it exists: a compilation can start from what an earlier one knows. **It does not work today if a source changed in between.**
When a module gets a new type that others cannot see, the module of the program is not checked again, and the types of the whole program were taken from
its environment. That does not know the new type, so the linker stops with "unmapped nominal TypeId". Three small files show it. Worse, after a change of
the fields of such a type it would know the old ones. Nobody meets it, since the editor only checks. The types have to come from all modules.

D saves the format, which turned out to be cheap, and needs a process that runs. So it is not a way of its own. A `watch` command could use C with the store in
memory.

### What each means for

| | Command line | `twk check` | Editor | Native build |
| --- | --- | --- | --- | --- |
| A | a fifth less | about a third of the time | faster first start | nothing, clang does all again |
| B, B2 | good for small modules | as A | as A | a quarter of clang's work, often more than half |
| C | best | as A, with its last step | as A | typically 4–8 % of clang's work, see below |
| D | nothing | nothing | has it | nothing |

**Native.** Clang takes about 10 of 14 s. How much it has to do again depends on how the C is cut into files:

| Files per module | Files | Again, typical | Upper quarter from |
| --- | --- | --- | --- |
| Whole modules | 290 | 29 % | 66 % |
| Large modules cut into parts | 324 | 8 % | 47 % |
| Cut more finely | 540 | 4 % | 26 % |

The declarations that all files share take 0.18 s for each file. With hundreds of files that would double the time of a first build, so a file must have only the
declarations that it uses. That also keeps a changed type away from files that do not mention it.

## Proposed design

```
 per module            whole program, as today           per function            whole program
 ┌────────────────┐    ┌───────────────────────────┐    ┌─────────────────┐    ┌─────────────┐
 │ check, lower   │ →  │ link, copies, optimize,   │ →  │ generate code   │ →  │ put together│
 │ key: source +  │    │ facts about functions     │    │ key: body+facts │    │ give numbers│
 │ descriptions   │    │                           │    │                 │    │             │
 └────────────────┘    └───────────────────────────┘    └─────────────────┘    └─────────────┘
```

**The key of generated code is made from what goes into it, after all decisions.** The optimizer may look at the whole program. Whatever it
decides is visible in the body of the function or in the facts beside it. So there is no list of "which change affects whom" to keep complete, and no
optimization has to be given up or split.

There is **one path.** Code is always made as pieces with names, and always put together from pieces. A first build is one whose store is empty.

The limit of this design is the middle: about one second is spent on the whole program each time. So a typical rebuild would take about 1.5 s instead
of 3.9. That is an estimate from the parts, not a measurement. Whether optimizing should be reused as well is decided when the rest is measured.

### Stable names

| | Today | Then |
| --- | --- | --- |
| Type | a number in the order of modules | module and name |
| Function | a number in the order of modules | module, name, and which of that name |
| Copy | number, with numbers of types in its name | name of the function and names of the type arguments |
| Function without a name | a number | the function around it, and its place there |
| String | its place in a list | its content |
| C file | whatever fits up to a size | hashes of the names of functions |

Numbers stay within the compiler. They are given out when the file is put together, or are never written anywhere.

### What is in a description

Two parts with a key each, because they change for different reasons.

| For checking | For code |
| --- | --- |
| Types with their definitions, and whether they are opaque | Bodies of generic functions, in the first intermediate form |
| Signatures: type parameters with bounds, names of parameters, comments | All other bodies in the same form |
| **What a body needs from its type parameters**: a key of a dict, a method of a contract | Layouts follow from the types, they are not stored |
| Types of module values and results without a written type | Decisions of the optimizer: not stored, they are made in each build |
| Whether loading the module does something | |

- If only a body changes, the second part changes. Nobody is checked again, and functions whose optimized body comes out different get new code.
- If only a comment of a public function changes, the first part changes. Its importers are checked again, their second part comes out the same, and all code is reused.
- We do not need the bodies of small functions as a kind of their own. The optimizer sees all bodies, because reading them is cheap.

### Are the boundaries checked in a walk of their own?

No. They follow from checking each body against finished descriptions. Three things need care:

- **A description is finished only after its module is checked.** A result type can be left out, and what a body needs of its type parameters is found in the
  body. So modules go in the order of their imports.
- **Modules that import each other are one unit**: one key over all their sources, all described at once. Results without a written type are
  settled for the group. Such modules cannot have statements at the top level, so their values raise no question of order.
- **A few rules are about the program**: two modules may not add the same method to a type of a third, and some errors count only if the program uses the
  function. These are read from the descriptions at the end, as today. No body is needed for them.

### Who makes a copy?

One step for the whole program, as today. It takes 0.05 s, follows chains through any number of modules, and never makes the same copy twice. What costs time is what
comes after it, and there a copy is a function like any other: named by function and type arguments, with a key from its body.

| | Who makes the copy | Duplicates |
| --- | --- | --- |
| C++ | each file that asks. Checked fully only then | the linker keeps one |
| Rust | the crate that asks; it can use one that a crate below it already has | between crates that do not know each other |
| OCaml | nobody, all values have one form | none, but numbers in generic code cost more |
| MLton | one step for the whole program | none, and no separate compilation |
| **Twinkle, proposed** | one step for the whole program | none. The code of each copy is reused |

### An example

```tw
// list.tw
pub fn twice<T>(x: T) Vector<T> {
  [x, x]
}

// main.tw
use list

fn size() Int {
  list.twice(1).len()
}

println(size())
println(list.twice("a").len())
```

**First build.** `list.tw` is checked. Its description says `twice<T>(T) Vector<T>`, and has the body. `main.tw` is checked against that. The step for the whole program finds
two copies, `list::twice<Int>` and `list::twice<String>`. All functions are optimized. Each gets a key and its code, which refers to others by name. At the end
they get numbers.

| Change | Checked | New code | Taken from the store |
| --- | --- | --- | --- |
| Comment in the body of `twice` | `list` | none | all |
| `[x, x]` becomes `[x, x, x]` | `list`; its signature is the same, so it ends there | both copies, and `size` if the body of `twice` was put in place of the call | the rest |
| The body of `size` | `main` | `size` | both copies |
| `main` also calls `twice(1.5)` | `main` | the new copy, and the statements of `main` | both old copies |
| `twice` gets a second parameter | `list`, then `main`, with an error there | | |

## The same output, always

**Rule: the output is a function of the sources, the compiler and its options.** Neither the store nor the order of work may show.

1. **All decisions about the program are made anew in each build.** Only results that follow from a key are taken from the store.
2. **The key has everything that goes in.** For code of a function:
   - its body after optimization, with names instead of numbers;
   - signatures and facts of the functions it calls, such as parameters that are only read;
   - layouts of the types it mentions, and which types are updated anywhere;
   - whether a contract method or `==` of a type is generated, and under which name;
   - the target, the options, and the compiler, as the hash of its own program.
3. **For a checked module:** its source and path, the descriptions of what it imports directly, the prelude, the compiler. Descriptions hold everything
   that can be reached, so what a module imports indirectly is covered.
4. **Numbers, the order of types and strings are given at the end**, in an order that follows from the program.
5. **Positions are stored relative to the start of the function.** Otherwise a comment above would make everything below it new, or stack traces would show old lines.
6. **Nothing is read half written:** a result is written under another name and then moved. If one cannot be read, it is made again.

**Tests**, in the normal suites:

- For each step of a fixed list of edits: build with the store of the step before, build with an empty one, compare the bytes. The edits include a
  layout that changes without a signature, a chain of copies through three modules, a cycle, a deleted file, a moved type and a comment.
- The same for programs from the random tests, with random edits and a fixed seed.
- Generate functions in another order, compare the bytes.
- A mode that reuses nothing but compares each stored result with a new one, and names the first function that differs. This finds what is missing in a key.
- `make stage2` already compares a compiler with the one it builds.

### What goes wrong elsewhere

Cardelli's days, as a checklist:

| Day | What goes wrong | Here |
| --- | --- | --- |
| 1, 2 | No descriptions, or no types in them | Does not apply, they are derived from the source |
| 3 | A module cannot be compiled from descriptions alone: flow analysis, bodies, layouts of opaque types | **Applies to code**, so code is made after the step for the whole program. Checking is fine: an opaque type is in the description with its definition |
| 4 | Generic code can only be checked when it is used | Does not apply, it is checked once. Exception: a few errors, like a type that cannot be a key, belong to the caller. They are in the signature |
| 5 | Errors show only when linking | Only the rules about the program above, and they are found by `twk check` |
| 6 | A layout changes, but no signature | **Applies.** Whether a record gets a spare field depends on the whole program. Layouts are not stored, and are in each key |
| 7 | Linked again is not the same as compiled again | **Applies most.** Bodies in place of calls, records in parts, numbering. That is rule 1 |
| 8 | Descriptions of different ages | Does not apply. All sources are read in each build |
| 9 | An old result is linked with a new one | **Applies.** A result is found by its key, not by its name or time |

His proof leaves out modules that depend on each other. For us a group is one module: checked and stored as one, so between groups there are no cycles. For code
the question does not come up, since it is made per function, and names may refer to each other in a circle.

In the terms of build systems: modules are handled **in the order of their imports**, which is known from the first lines of each file. What is stored is the result
together with **hashes of its direct inputs**, a "constructive trace". It has to be the direct ones. With hashes of the sources at the start of
the chain, a changed comment would make everything new, since work cannot stop when a result comes out the same. For code, the key of the
optimized body plays that role.

## Not covered

- **Several cores.** Code per function from a key is work that can be spread. The reason why it failed in June, the size of what is passed on, is
  smaller by a factor of 25. It needs a measurement of its own.
- **Less memory in the middle.** C keeps the whole program there. The largest part, tables of names in each module, is a matter of the checker. Reused modules
  need no such table, only their description.
- **Programs of others.** A small program builds in 0.15 s. There the prelude is the only thing worth reusing.
