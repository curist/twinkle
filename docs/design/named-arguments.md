# Names of arguments, and default values of fields

**Status:** built: both parts in the compiler, the formatter, the linter, the editor, the grammars and stage0. Our own code does not use them yet: the seed does not know them. What is
left are a new seed, [better names in the library](#names-in-the-library), and the lint `unnamed-bool`, which exists and is off.

**Decided** by the author:

- A call can name its arguments, in the manner of Gleam: names are optional at the call, those with a name come after those without and can
  be in any order, `name:` is short for `name: name`, and it costs nothing when the program runs.
- The name of the parameter is the name at the call. There is no second name.
- Default values belong to the fields of records. Parameters have none.
- A default can be any expression. It is computed each time a record is made without the field, in the module of the type.

**Everything else here is proposed.** The [questions](#questions-for-the-author) at the end say what is open. Until the author
says otherwise, the proposals are the plan.

Why parameters have no defaults: one rule is enough, and a function that wants optional arguments takes a record. And a function value stays
simple, since its type says how many arguments a call has, without a second and shorter way to call it.

```tw fragment
references_to(snap, target, include_declaration: true)
net.connect("example.com", 80, timeout_ms: 5000)

pub type Options = .{ port: Int, host: String = "127.0.0.1", max_body: Int = 1048576, max_connections: Int = 1000 }

try http.serve(app, .{ port: 8080 })
```

---

# Part 1: names of arguments

## What is missing today

These functions are ours:

| Today | With names |
| --- | --- |
| `stage_runner.new(path, hash, 0, 0, false)` | `stage_runner.new(path, hash, deps_hash: 0, context_hash: 0, is_internal: false)` |
| `format_binary_child(op, rhs, true, tm, false)` | `format_binary_child(op, rhs, is_right: true, tm:, indent_continuation: false)` |
| `ctx.select_build_targets(.None, false)` | `ctx.select_build_targets(target: .None, all: false)` |
| `references_to(snap, target, true)` | `references_to(snap, target, include_declaration: true)` |
| `fs.rename(unfinished, path)` | `fs.rename(from: unfinished, to: path)` |
| `net.connect(host, 443, 5000)` | `net.connect(host, 443, timeout_ms: 5000)` |

Two kinds of calls gain: a bare `true` or `false`, and two arguments of one type that nobody notices when they are swapped. About 200 of our
functions have a `Bool` next to other parameters, and about 180 calls give one as a literal. About every ninth function has
two parameters of the same type. For these the compiler cannot help today.

The language server already shows the names of parameters beside the arguments. That helps in an editor, and not in a diff, in the documentation or
in a terminal.

## What others do

| | The name at the call | At the call | In the type of a function | Defaults |
| --- | --- | --- | --- | --- |
| Gleam | Declared apart: `add addend: Int`. Without that there is none | Optional, any order, after those without | No | None, and "optional arguments" are on its list of what will not come |
| Swift | The name of the parameter, unless another one or `_` is declared | Required, in the order of the declaration | No | Yes |
| Kotlin | The name of the parameter | Optional, any order | Not used in calls of values | Yes, any expression, may use earlier parameters |
| C# | The name of the parameter | Optional, any order | Delegates have names | Only constants |
| Python | The name of the parameter | Optional, or required after `*`, or refused before `/` | There are no types to ask | Yes, calculated once |
| OCaml | Declared with `~` | Optional in a complete call, any order | **Yes** | Yes, through `option` |
| Zig | None | A struct stands in for it | | Fields of a struct |

What they regret or warn of:

- **Python** let every parameter be named, and every name became a promise. PEP 570 added `/` later, so that a name can be changed again without
  breaking a caller.
- **Python** calculates a default once. A list as a default is then shared by all calls, which its tutorial warns of.
- **OCaml** has labels in the type of a function. Its manual has a chapter on what inference can no longer find, and a rule on when a parameter that
  was left out counts as left out.
- **Kotlin** has to say that an overriding method takes its defaults from the base method. **C#** has to say how defaults decide between overloads.
  Twinkle has neither, so these questions do not come up.
- **Gleam** keeps names out of the types, and nobody seems to miss them there. Its two names have a price in writing: the official tour
  declares `quantity quantity: Float`, since a name that should be the same has to be written twice.

## Which name

Three candidates, on real functions of ours:

**A. The name of the parameter is the name at the call**, as in Kotlin and C#.

```tw
pub fn replace(s: String, old: String, new: String) String {
  s
}
```

```tw fragment
s.replace(old: "\t", new: "  ")
```

**B. Gleam's way: a second name is declared, and only that one counts.**

```tw fragment
pub fn replace(s: String, each old: String, with new: String) String { .. }
s.replace(each: "\t", with: "  ")

pub fn references_to(snap: SemanticSnapshot, target: occ.Occurrence, include_declaration include_declaration: Bool) ..
references_to(snap, target, include_declaration: true)
```

**C. Swift's way: the name of the parameter, unless another one is declared.**

```tw fragment
pub fn replace(s: String, each old: String, with new: String) String { .. }
s.replace(each: "\t", with: "  ")

pub fn references_to(snap: SemanticSnapshot, target: occ.Occurrence, include_declaration: Bool) ..
references_to(snap, target, include_declaration: true)
```

| | A | B | C |
| --- | --- | --- | --- |
| New syntax in a declaration | None | Yes | Yes |
| Our functions can be called with names | At once, all | After each declaration is edited | At once, all |
| A parameter gets another name | Callers that use the name break | Nobody breaks | Breaks, unless the old one is kept as the outer name |
| Reads like a sentence (`each:`, `with:`) | Only as well as the name inside | Yes | Yes |
| What a reader has to know | Nothing | Which parameters have a name | Which name is which |

**Decided: A.** It adds no syntax to the declaration, and says the same thing once. What B buys is the freedom to change a parameter without
anybody noticing. We do not need it much: the compiler names every call that broke, and a rename in the editor changes them too, as for a
function or a field. Fields of records have been part of an interface all along, and nobody declares two names for those.

What A costs is that the names of the library become part of it. About one in ten of its public functions has a parameter with a name of one letter, mostly because there is
nothing to say (`a.min(b)`). A few should get better names first: `new_s` in `String.replace`, `k` and `v` in `Dict.set`, `a` and `b` in
`View.slice`, which are `start` and `end` for `Vector`.

C can come later and breaks nothing. If a name for the caller reads badly inside, `old := each` in the first line does it until then.

## The rules

1. An argument can have the name of its parameter: `f(1, width: 2)`.
2. After the first argument with a name, all have one. They can be in any order.
3. `width:` without a value is `width: width`, for a variable. `twk fmt` writes the short form, as it does for `.{ x }` in records.
4. Every parameter gets exactly one argument, as today.
5. Arguments are **calculated in the order in which they are written**, and **checked in the order of the parameters**.

Rule 5 in an example. `f(b: second(), a: first())` calls `second` before `first`. Record literals do this today, and so does C# with arguments.
But if the types of the parameters depend on each other, the order in the text changes nothing: both of these know that `x` is an `Int`, since
`init` comes before `f` in the declaration.

```tw fragment
xs.fold(init: 0, f: fn(sum, x) { sum + x })
xs.fold(f: fn(sum, x) { sum + x }, init: 0)
```

**A call with names is a call like any other.** `try f(a: x)`, `return f(a: x)`, `f(a: x).g()` and generic functions need no rule of their own. `try` in an argument works as today: what was written before it
is calculated, the rest is not.

## Where names are known

A name belongs to a *declaration*, not to a type. So it can be used where the call says which declaration is meant:

| Call | Names |
| --- | --- |
| Function of this or another module, `f(..)`, `m.f(..)` | Yes |
| Method with a receiver, `s.replace(..)` | Yes, for all but the receiver, which stands before the dot |
| `String.replace(s, ..)` | Yes, for all. `String.replace(s: text, old: ..)` is allowed |
| `x = .pad_start(width: 8, fill: "0")` | Yes, as for the method that it stands for |
| Functions of the host and of C | Yes, from the declaration in the `extern` block. A parameter with `out` is no argument and has none |
| Function values: a variable, a parameter, a field, a closure | **No** |
| Method through a bound, as `x.compare(y)` with `T: Ord` | **No** |
| Variants, `.Rect(2.0, 3.0)` | **No** |

**Function values.** `fn(Int, Bool) Int` has no names, and gets none. If it had, two functions that do the same would not fit in the same place, or
names would have to be thrown away somewhere, and OCaml shows where that leads. So after `f := references_to`, the call `f(snap, target, true)` has no names. This
also holds for what a module passes on with `pub translate := vector.translate`, which is a value.

**Bounds.** A type satisfies a contract by the types of its methods. The names of their parameters do not count, and every type may have others.

**Variants.** They have several values without names, and a pattern takes them by position too. A variant whose values need names holds
a record, which works today:

```tw
type Shape = { Rect(.{ width: Float, height: Float }), Dot }

s: Shape = .Rect(.{ width: 2.0, height: 3.0 })
area := case s {
  .Rect(r) => r.width * r.height,
  .Dot => 0.0,
}
```

## Syntax

`name:` at the start of an argument is free: a colon there is an error today, with a message that says "an argument has no name". It cannot be mixed up with

- **a record literal**, which has `.{` in front,
- **a tuple**, whose parts have no names, so `(a: 1, b: 2)` stays an error unless it follows a function,
- **a parameter with its type**, which only stands in a declaration or after `fn`,
- **an annotated variable** `x: T = e`, which is a statement, and no statement stands directly in the brackets of a call.

The rule for lines stays as it is. Inside of brackets, a value may be on the line after its `name:`.

Tried in a copy of the tree-sitter grammar: names in calls and defaults in records need no new conflict, and the parser gets a few states more. The
grammar of a call is shared with that of a variant, so `.Rect(w: 1.0)` parses there, and the compiler refuses it with a message.

Two words have a meaning in `extern "c"`: `out` and `from`. As names of arguments they are ordinary.

## Messages and tools

| Mistake | Message |
| --- | --- |
| `f(widht: 2)` | `f` has no parameter `widht`. Did you mean `width`? |
| `f(1, width: 2, 3)` | an argument without a name cannot follow one with a name |
| `f(1, width: 2)` where `width` is the first | `width` gets two values, and where the first one is |
| `f(height: 3)` | `f` also needs `width: Int`, and the others that are missing. Today it says only how many arguments it expected |
| `g(width: 2)` for a variable `g` | the type of `g` has no names of parameters, only a declared function has |
| `s.find(s: text)` | the receiver `s` stands before the dot |
| `f(width = 2)` | an argument gets its name with `:` |

- **Hover and signature help** have the names already. Signature help has to mark the parameter that is named, not the one that is next by position.
- **Completion** offers `name:` for the parameters that are still open.
- **The hints beside arguments** leave out an argument that has its name.
- **Rename** of a parameter was a change inside of one file. Now, if others can call the function, it looks at all of them, and refuses if one has an error that could hide such a call. `width:` alone is a parameter and a variable at once, so renaming either one
  writes out both, as for `.{ name }` today.
- **Lint:** a rule `unnamed-bool` reports a bare `true` or `false` for a parameter of type `Bool`, if the function has other parameters, and
  `twk lint --fix` adds the name. What counts is the type in the declaration, so `assert.equal(x, true)` and `seen.set(k, true)` are left alone. For two arguments of the same type there
  is no rule: most of them are clear (`a.min(b)`), and only the author knows which are not.

## What it costs

- The checker finds the parameter for each name and puts the arguments in order. Later steps see an ordinary call. If the order changed, lowering first
  calculates the arguments into variables in the order of the text, which it does for most calls anyway. The program does not get slower.
- `Call` in the syntax tree gets a list of arguments instead of a list of expressions: `type Argument = .{ name: ArgumentName?, value: Expr, span: Span }`. All places that take a call apart notice this when they are compiled. That is the largest part of the work, and the reason to do it with a type: nobody can forget a name silently.
- Names of parameters are in the fingerprint of an interface already, for the editor. So a module is checked again if a name that it uses changes, without further work.
- stage0 reads names and puts arguments in order, without good messages. So the library can use them once the seed does.

---

# Part 2: default values of fields

## The rule

A field of a record can have a default value. A record literal can leave out such a field.

```tw fragment
pub type Options = .{
  port: Int,
  host: String = "127.0.0.1",
  max_body: Int = 1048576,
  max_connections: Int = 1000,
}

local: Options = .{ port: 8080 }
open := Options.{ port: 8080, host: "0.0.0.0" }
```

`=` after a type is what an annotated variable has too: `host: String = "127.0.0.1"`. Everything follows from one sentence: **a default is the value that the compiler writes into a literal where the field is missing.** Afterwards
nobody can see whether it was written by hand. Reading, updating, comparing and printing a record know nothing of defaults.

**Roc has the same rule** since its new compiler, also only for records with a name: `retries : U8 ?? 3`. Zig has it for structs, and Rust is trying it out.

## The details

**Which expressions.** Any one that could be the body of a function without parameters in the module of the type. It can call functions, also private ones, and use
variables of the module. It cannot use other fields of the record, and `try`, `return` and `break` have nowhere to go. If a default depends on another field, a function that makes the record is clearer.

**When.** At each construction that leaves the field out. Fields that are written are calculated first, in the order of the text, and then the missing ones in the order of the
declaration. So `seen: Cell<Int> = Cell.new(0)` gives every record a cell of its own, which is the mistake of Python avoided. Since it runs in the module of the type, all names mean what they mean there.

Two smaller choices would be possible. Only constants, as in C#, would exclude `Cell.new(0)`, `Dict.new()` and our own `color: Bool = env_color_enabled()`. Everything except effects, as in Roc, would need
to know what an effect is, and Twinkle does not say so in types.

**Short forms.** `.{ port: 1 }` works where the type is known, and `Options.{ port: 1 }` everywhere, as today. `.{}` is a record with all of its defaults, if every
field has one. It is never left out: `f()` does not mean `f(.{})`. And `{}` stays the only value of `Void`.

**A field that is missing** and has no default is the error of today: "missing field `port` in record literal for `Options`". There is one for each
such field, and none for a field with a default.

**Generic records.** A default has to fit for every type argument, like the body of a generic function:

```tw fragment
type Page<T> = .{ items: Vector<T> = [], next: Int? = .None }   // fine
type Wrong<T> = .{ value: T = 0 }                               // error: 0 is an Int, and T can be anything

first: Page<String> = .{}
```

The default does not tell the type argument. `Page.{}` alone is an error if nothing else says what `T` is, as `Vector` with `[]` today.

**Defaults that need each other.** `type A = .{ next: A? = .Some(.{}) }` would never end. If a default, or the defaults of the records that it makes, lead back to the same type, that is an
error at the declaration, whether anything uses the default or not. Ways through functions are ordinary recursion: they can end.

**Variants with a record inside** need no rule: `Listen(.{ port: Int, host: String = "127.0.0.1" })` is made with `.Listen(.{ port: 80 })`. The braces stay: only a `Void` value can be left out (spec §5).

**Opaque types.** Nobody outside of the module can make one with a literal, so nobody outside can leave something out. Whether single fields can be hidden does not come up, since
all are or none. In its own module an opaque type can have defaults. Hover does not show them outside.

**Patterns.** Twinkle has none for records, so a new field breaks none. A `case` takes the record as a whole and reads its fields.

**An alias** is another name for the type, with the same defaults.

**C and hosts.** Structs of C do not exist in Twinkle yet. If they come, a struct that comes *from* C has all its fields, and the defaults only count for literals in
Twinkle. The same holds for records that JavaScript hands to a library: it gives all fields.

## When not to use one

Today a new field is an error at every place that makes the record. This is a good thing for data, and the way the compiler is changed safely. A default turns it off: every place silently gets the default. The scan
of our code found many fields that have the same value in most literals, such as `locals: []` in functions of Wasm. They should **not** get defaults, since a forgotten list of locals is a mistake.

So a default is for **options**, where leaving something out means "I have no wish". Zig's documentation warns of the same from another side: if two fields have to fit together, a
default for each lets somebody set only one. A named value for all is right then.

Since rebinding a field is so short, a function that returns a record with defaults also works today, and `lint.no_fixes()` is used like that:

```tw
type Fixes = .{ unused_imports: Bool, lost_update: Bool }

fn no_fixes() Fixes {
  .{ unused_imports: false, lost_update: false }
}

fixes := no_fixes()
fixes.lost_update = true
```

What defaults add is that the type says it itself, that a field without one cannot be forgotten, and that it is one expression.

## On our own options

| Type | Today | With defaults |
| --- | --- | --- |
| `http.Options` | `http.on_port(8080)`, and who wants another limit writes all four fields or changes a variable | `.{ port: 8080 }`. `on_port` goes |
| `regexp.CompileOptions` | `default_options()` with three times `false`. Our test has a helper `opts(true, false, false)` for it | `regexp.must_with("abc", .{ ignore_case: true })`. `default_options` and the helper go |
| `testing.RunOptions` | `default_options()` reads the environment | `color: Bool = env_color_enabled()` and so on. The function goes, and `s.run_with(.{ report: .Verbose })` is possible |
| `Options` of the C backend | `options := default_options()`, then `options.traced_from = ..`, then the call | `emit_c(linked, .{ traced_from: .Some("/root") })` |
| `FixFlags` of the linter | `no_fixes()` lists all thirteen fields as `false`. Tests get it and set one | `= false` in the type, and `.{ lost_update: true }` |
| `ClientCapabilities` of the language server | `none()` lists all seven fields as `false` | `= false` in the type, and `.{}` |
| `Limits` of a connection | The server lists times and sizes of its own beside the two from the options | Those are defaults in the type, next to what they mean |

Six functions go that only list defaults, and the helper of the test. A few dozen calls get shorter, and none gets longer. Pairs such as `compile` and
`compile_with` **stay**: without options, `compile(p)` is better than `compile(p, .{})`. The builder of the HTTP client (`http.get(url).with_timeout(1000)`) stays
too, since adding headers is more than setting fields.

So this is a small gain in the amount of code. The larger one is that the defaults stand next to the fields and their comments, where hover and the documentation show them.

## Should names fill in the record?

`http.serve(app, .{ port: 8080 })` has `.{ }` around what is meant. One could allow `http.serve(app, port: 8080)` if the last parameter is a record: names that are no parameters go to its fields.

**Proposed: no.** It is three characters, and too much magic for them:

- The reader of `f(a, size: 1)` no longer knows whether `size` is a parameter or a field, and the answer can change. If `f` gets a parameter `size`, the
  same call means something else.
- Parameters have no defaults, but this would look as if they had. `http.serve(app)` would be the next wish, and then the decision above is undone.
- A record that exists already is given as `options`, and one field cannot be added to it. People would try.
- Every message about a wrong name has two lists to look in, and so do completion and rename.
- It is a rule for the last parameter with one kind of type, and not one that follows from something general.

With names, the call can say what the record is for, `http.serve(app, options: .{ port: 8080 })`, and mostly that is not needed.

## Syntax and tools

- **Parser and tree-sitter:** `=` and an expression after the type of a field. Tried in the copy of the grammar, no conflict. Today the compiler says "expected ','" there.
- **Hover** shows the default as it is written: `retries: Int = 3`, and `..` for one of several lines. **Completion** in a literal offers the fields that are still open, those without a default first.
- **The formatter** keeps a field that is written although it has its default. To write it can be on purpose.
- **Lint:** none of its own. Rules that propose to change a record instead of making a new one (`record-copy-helper`) are silent where the literal leaves a field to its default, since the changed record would keep the old value there.

## How it is built

Each default becomes a hidden function without parameters in the module of the type. It has those type parameters of the record that the type of the field mentions, since a literal tells no others. Its name, `default Options.host`, cannot be written in a source, and is what a
trace shows. Which fields a literal leaves out follows from its type, and lowering puts calls of the hidden functions there. Everything else
follows from that: names mean what they mean in the module of the type, a module that makes the record needs only to know *that* there is a default, an error has a place in the trace, and a generic default is compiled like a generic function. The inliner
replaces a call that gives a constant, so `.{ port: 1 }` costs what the complete literal costs.

The fingerprint of an interface has, for each field, whether it has a default. Which one it is concerns no other module. stage0 does the same with hidden functions.

---

# Part 3: why there is no row polymorphism

Defaults raise the question whether a record could be known only in part: "anything with a field `name`". That is row polymorphism, and it stays out. ([Open question 2](../open-questions.md) asks
about code for several records in general. This is the answer for records as they are.)

- **Records are nominal.** Two types with the same fields are different types, and that is what they are for: an `Address` is not a `Size`.
- **Methods are found through the name of the type.** `p.translate(1, 2)` looks in the module of `Point`. A value that is only "something with `x`" has no module, and so no methods, no `==` and no text of its own.
- **Fields have fixed places.** `p.x` is one read at a known place in a Wasm struct. Code for any record with an `x` has to be compiled for each type, or look for the place when it runs.
- **Messages stay short.** "`Point` has no field `z`" becomes "the record with `x`, `y` and maybe others does not fit the record with `x` and `z`", at a place where nobody wrote a type.
- **Defaults do not need it.** They ask what a literal leaves out, and a literal always has one known type.

**Elm** could add and delete fields, `{ r | name = "x" }` for a new one and `{ r - x }`. Version 0.16 removed both. In Evan Czaplicki's words, after more than two years "pretty much no one ever used field addition or
deletion", and where people did, "it got pretty crazy pretty quickly". It also made updates of records faster. Elm **kept** functions for any record that has certain fields: its compiler still knows the type `{ a | name : String }`.

**Roc** has structural records, open ones too (`{ name : Str, .. }`, compiled apart for each set of fields), and had defaults for their fields: the function that took the record apart gave them. Its new compiler dropped
that. Richard Feldman in June 2026: "removing default-field records from structural records was intentional (there were a lot of edge cases problems in type-checking that we never figured out how to
solve, or whether they were solvable), but actually we could do that feature in nominal records". That is what its documentation describes now: defaults (`??`) only for *nominal* records, in
the declaration. A structural record can have an optional field (`label ?: Str`), but nothing fills it in: it may really be missing, and reading it gives a `Try`.

So the language that tried both came to records with a name, and those we have.

---

## Recommendation

1. Names of arguments with rule A: the name of the parameter, no new syntax in declarations. (decided)
2. Defaults for fields, with any expression, calculated at each construction in the module of the type. (decided)
3. Nothing that connects the two, and no row polymorphism.

They are independent of each other, and names are the larger gain: they help in hundreds of calls, and defaults at about seven types.

## Names in the library

Names of parameters are now part of the interface of the library. The author agrees to change them where that is better in the long run, and to learn
from other languages which short names are conventions. The conventions and the table are **proposed**.

### What others do

Read were the sources of the standard libraries of Clojure, Haskell, Rust, Gleam, Elixir and Swift, and two guides. Clojure's
[library coding standards](https://clojure.org/dev/contrib_howto) list `f`, `n`, `index`, `x` and `y`, `s`, `coll` and `pred` as names to follow. Swift's
[guidelines](https://www.swift.org/documentation/api-design-guidelines/) say "avoid abbreviations" and, next to it, "embrace precedent", as in `sin(x)`.

| For | Short | A word |
| --- | --- | --- |
| A function | `f`: Clojure, Haskell, Rust | `fun`: Gleam, Elixir |
| A question | `pred`: Clojure, Haskell, which also has `p` | `predicate`: Rust, Gleam |
| How many, in `take`, `drop`, `repeat` | `n`: Clojure, Haskell, Rust, Gleam in `take` and `drop` | `amount`: Elixir. `times`: Gleam in `repeat` |
| Two of the same kind, a number | `a`, `b`, `x`, `y`: Clojure, Haskell, Gleam | `other`: Rust |
| A text | `s`: Clojure | `string`: Gleam, Elixir |
| What stands between | `sep`: Clojure's core, Haskell, Rust | `separator`: Gleam, Elixir, Clojure for strings |
| The start of a fold | `init`: Rust, Clojure in `transduce` | `initial`: Gleam. `initialResult`: Swift |
| A place | `i`: Swift | `index`: Clojure, Rust, Gleam, Elixir |
| A key and its value | `k`, `v`: Rust, Haskell, in part Clojure | `key`, `value`: Gleam, Elixir |
| The order of two | `cmp`: Haskell | `compare`: Rust, Gleam |
| Limits | | `min`, `max`: Rust, Gleam |

So a short name is common for what a function does to every kind of value, and where there is one argument besides the collection. Places have a word nearly everywhere.

### Our conventions

1. **The same thing has the same name everywhere.** This counts more than the other rules.
2. **A short name stays if several other languages have it and there is nothing to confuse:** `f`, `pred`, `n` for how many, `a` and `b` for two of the same kind, `x` and `y` for
   numbers, `s` for a text, `sep`, `init`, and `xs` for a receiver. `err` belongs to them, since the variant is called `Err`.
3. **A word where arguments can be confused at the call,** or where it tells a unit: `old` and `new`, `start` and `end`, `min` and `max`, `key` and `value`, `max_bytes`.
4. **No short form of our own:** not `new_s`, `da`, `repl`, `cond_e`.

### What changes

| Function | Old | New | Rule |
| --- | --- | --- | --- |
| `String.get`, `String.code_point_at`, `View.at`, `at` and `set` of the views of `@std.buffer`, `Match.group`, `json.index` | `i` | `index` | 1: as in `Vector.at`, `Vector.set`, `String.at` |
| `Vector.append`, `set` of the views of `@std.buffer` | `x` | `value` | 1: as in `Vector.set`, `Cell.set`, `Queue.push_back`, `Heap.push` |
| `Vector.contains` | `elem` | `value` | 1 |
| `Set.insert`, `remove`, `contains` | `k` | `value` | 1. A set has no keys for its user |
| `Dict.get`, `has`, `set`, `remove` | `k`, `v` | `key`, `value` | 1: as in `Dict.update`. 3 |
| `Vector.filter`, `find`, `any`, `all`, `position` | `f` | `pred` | 1: as in `take_while`, `View` and `Iterator` |
| `View.slice`; `slice` of the views of `@std.buffer` | `a`, `b`; `lo`, `hi` | `start`, `end` | 1: as in `Vector.slice` |
| `Int.clamp`, `Byte.in_range` | `lo`, `hi` | `min`, `max` | 3. Both belong to it |
| `Heap.merge` | `b` | `other` | 1: as in `Dict.merge` |
| `Vector.sort_by`, `min_by`, `max_by`, `heap.new`, `heap.from_vector` | `cmp` | `compare` | Others say so, and so does our method |
| `Vector.gather` | `idx` | `indices` | 4, and there are several |
| `String.replace` | `new_s` | `new` | 4 |
| `Option.ok_or_else` | `mk_err` | `err` | 4. `unwrap_or` and `unwrap_or_else` share their name too |
| `Regexp.replace`, `replace_all` | `repl` | `replacement` | 4 |
| `json.map`, `and_then`, `field`, `optional_field`, `index`, `nullable`, `list`, `dict` | `da` | `decoder` | 4 |
| `buffer.new` | `nbytes` | `size` | 4. What `Buffer` calls it inside |
| `Buffer.get_*`, `set_*`, `to_string` | `off`, `v` | `offset`, `value` | 1, 4 |
| `Buffer.view_*` | `byte_off` | `byte_offset` | 3, 4: beside it, `count` is in elements |
| `net` `read` | `max` | `max_bytes` | 1: as in `stdin.read_chunk` |
| `proc.run_wasm` | `argv` | `args` | 1: as in `proc.args` |
| `testing` `run_with`, `run_all_with` | `opts` | `options` | 1: as in `http.serve` |
| `assert.ok`, `assert.fail` | `cond_e`, `msg` | `condition`, `message` | 4. 1: as in `json.fail` |
| `assert.vec_len`, `vec_contains` | `v`, `item` | `actual`, `value` | 1: as in the other checks, and `contains` |

**These stay on purpose:** `f` in `map`, `fold`, `update` and `min_by_key`; `n` in `take`, `drop`, `repeat`, `truncate`, `add_days` and `add_ms`, where the function tells what is counted;
`sep` in `split`, `join` and `intersperse`; `init` in `fold`; `a` and `b` in `concat`, `min`, `compare`, `zip_with`, `union` and `is_subset`; `exp` in `pow`, as in Rust; `err` in `ok_or`, as in Rust; `s` in
`Int.from_string`, `html.text` and `Regexp.find`; `opt` and `res` in `assert.is_some` and `is_ok`; `cmd` in `proc.run`; `buf` in `fs.write_buffer`, as in Rust; and all receivers.

## Steps

Each one can be merged alone.

1. (done) **Names in the compiler:** arguments in the syntax tree, parser, checker, lowering, formatter, messages, spec and grammar. Tests: all forms of calls in the table above, the order of evaluation with effects, `try` between arguments, inference
   in both orders, each message. One deliberate mistake for each: an order that is not kept, a name that is ignored.
2. (done) **Names in the tools:** tree-sitter (the author runs its tests), signature help, completion, rename over files, hints.
3. **stage0** reads names (done). Then a new seed (`make pin-seed`), and after that `boot/` can use them.
4. **Names of the library:** the [table above](#names-in-the-library), before programs use the old ones.
5. **`unnamed-bool`** in the linter (done, off), and its fix over `boot/`. After that it is on.
6. (done) **Defaults in the compiler:** declaration, hidden functions, literals, cycles, fingerprint, hover, formatter, tree-sitter, spec. Tests: effects and their order, `Cell.new` apart for each record, generic records, private functions in defaults from another module, a
   change of a default without checking other modules again.
7. **Defaults in stage0** (done), a new seed, and then our options as in the table.

## Questions for the author

In the order of importance, each with a proposed answer.

1. **Should names fill the fields of a last record?** Proposed: no, `.{ }` stays.
2. **Is a default only for options?** Proposed: as advice in the documentation, and not as a rule. The compiler cannot know it.
3. **Should `unnamed-bool` be on from the start?** Proposed: yes, once our code follows it, which its fix does.
4. **Which names of the library change?** Proposed: those in the [table](#names-in-the-library).
5. **Can the receiver be named in `String.replace(s: text, ..)`?** Proposed: yes, since it is a parameter like the others there.

## Sources

Read on January 1, 2027.

- Gleam: [labelled arguments](https://tour.gleam.run/functions/labelled-arguments/), [short form](https://tour.gleam.run/functions/label-shorthand-syntax/), [what is not planned](https://gleam.run/frequently-asked-questions/), [an early idea for defaults](https://github.com/gleam-lang/gleam/discussions/1122)
- Swift: [functions](https://docs.swift.org/swift-book/documentation/the-swift-programming-language/functions/)
- Kotlin: [functions](https://kotlinlang.org/docs/functions.html)
- C#: [named and optional arguments](https://learn.microsoft.com/en-us/dotnet/csharp/programming-guide/classes-and-structs/named-and-optional-arguments)
- Python: [tutorial](https://docs.python.org/3/tutorial/controlflow.html#more-on-defining-functions), [PEP 570](https://peps.python.org/pep-0570/)
- OCaml: [labeled arguments](https://ocaml.org/manual/5.3/lablexamples.html)
- Zig: [default field values](https://ziglang.org/documentation/master/#Default-Field-Values), with "Faulty Default Field Values"
- Rust: [default field values](https://doc.rust-lang.org/nightly/unstable-book/language-features/default-field-values.html), not stable
- Roc: [records](https://roc-lang.org/docs/main/langref/records/), [Richard Feldman on defaults in the new compiler](https://roc-lang.github.io/zulip-export/stream/231634-beginners/topic/Record.20features.20in.20the.20new.20compiler.3F.html)
- Names of parameters in the sources of Clojure ([core](https://github.com/clojure/clojure/blob/master/src/clj/clojure/core.clj), [string](https://github.com/clojure/clojure/blob/master/src/clj/clojure/string.clj), and the community's [style guide](https://github.com/bbatsov/clojure-style-guide#idiomatic-names)), Haskell ([lists](https://github.com/ghc/ghc/blob/master/libraries/ghc-internal/src/GHC/Internal/List.hs), [more lists](https://github.com/ghc/ghc/blob/master/libraries/ghc-internal/src/GHC/Internal/Data/OldList.hs), [maps](https://github.com/haskell/containers/blob/master/containers/src/Data/Map/Internal.hs)), Rust ([iterators](https://github.com/rust-lang/rust/blob/master/library/core/src/iter/traits/iterator.rs), [slices](https://github.com/rust-lang/rust/blob/master/library/alloc/src/slice.rs), [maps](https://github.com/rust-lang/rust/blob/master/library/std/src/collections/hash/map.rs)), Gleam ([stdlib](https://github.com/gleam-lang/stdlib/tree/main/src/gleam)), Elixir ([Enum](https://github.com/elixir-lang/elixir/blob/main/lib/elixir/lib/enum.ex), [String](https://github.com/elixir-lang/elixir/blob/main/lib/elixir/lib/string.ex)) and Swift ([collections](https://github.com/swiftlang/swift/tree/main/stdlib/public/core))
- Elm: [release 0.16](https://elm-lang.org/news/compilers-as-assistants), [what changed in 0.16](https://github.com/elm-lang/elm-platform/blob/master/upgrade-docs/0.16.md), [types in the compiler](https://github.com/elm/compiler/blob/master/compiler/src/AST/Source.hs) (`TExtRec`)
