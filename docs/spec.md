# 🌟 **Twinkle Language Specification**

## 1. Overview

Twinkle is a statically typed language for value-oriented programs that compile to **WebAssembly GC** or to **native programs**. It favors a concise, low-ceremony surface over breadth, and deliberately leaves out several big-ticket features — no traits or typeclasses, no higher-kinded types, and no exceptions.

Source files end with `.tw`. A source file is a module, and its top-level statements execute directly — there is no `main` function (see §8).

Identifiers follow a strict, **parser-enforced** case rule: types and enum variants start with an uppercase letter; functions, variables, fields, and module names start lowercase (extern namespaces may use either case). Case is not style — it determines how a name parses (see §16).

### Comments and documentation comments

Line comments start with `//` and continue to the end of the line.

Documentation comments are line comments with a documentation marker:

```tw
//! Module documentation for the containing file/module.

/// Documentation for the next declaration.
pub fn answer() Int { 42 }
```

A contiguous leading `//!` block at the start of a file documents the module. A
contiguous `///` block immediately before a function or type declaration
documents that declaration. Plain `//` comments are never documentation comments.

### Lines and statements

Nothing stands between two statements. A statement ends where it cannot go on: at a line break, at
the `}` of its block, at the end of the file, or on the same line where the next statement starts.
The items of a module follow the same rule. `;` is not part of the language.

```tw
a := 1
b := 2 c := 3                      // two statements; `twk fmt` gives each its own line
f := fn(x: Int) { println(x) x + 1 }
```

**At a line break** a statement goes on in two cases. One is that the line is not finished: it ends
with an operator, or a bracket is still open. The other is that the next line starts with something
that only goes on with an expression:

* an infix operator, and also `=` and `:=`, and the `|` between patterns;
* `.lowercase`, a field or a method;
* `else`.

```tw
total := 1 +
  2
sizes := ["a", "bc"]
  .map(fn(s) { s.len() })
  .filter(fn(n) { n > 1 })
large := total > 2
  and sizes.len() > 0
```

**A new statement** starts with everything else. Some of these would go on with the expression if
they stood on its line:

* `(` and `[`: a call, an index and the payload of a variant start on the line of what they belong
  to. This also holds inside of brackets, where `(f`, a line break and `(3))` is an error.
* `.Upper`, a variant, and `.{`, a record.

```tw
fn double(s: String) Result<Int, String> {
  n := try Int.from_string(s).ok_or("not a number")
  .Ok(n * 2)                       // not a part of the line above
}

none: Int? = .None
(x, y) := (1, 2)                   // not the payload of `.None`
```

On one line these do belong to what stands before them, so `a (b)` is a call and `a -b` a
subtraction. Start a new line there.

**A line that starts with `-`** goes on with the line above, since `-` is also an infix operator. Put
the value in parentheses if it is meant to stand alone. `twk lint` reports a difference that nobody
uses (`unused-value`).

```tw
fn negated(a: Int) Int {
  println("negated")
  (-a)                             // `-a` would be subtracted from the line above
}
```

**`return`** takes a value only from its own line; a line break after it ends the statement, as
after `break`. Only a multiline string (§11) may start on the line after `return`.

---

## 2. Value Model

### Immutability and value semantics

**All ordinary values in Twinkle are immutable.** Primitives, strings, vectors,
dicts, sets, records, and functions cannot be mutated in place; there is no
observable in-place mutation of values in the language model. Updates are
expressed through **rebinding**: constructing a new value and binding a name to
it (see §7.4–7.6).

Twinkle has **value semantics**, not reference semantics. Rebinding affects only
the local name, never any other alias:

```tw
type Pt = .{ y: Int }

p := Pt.{ y: 0 }
q := p

p.y = 1      // p = Pt.{ y: 1 }
q            // still Pt.{ y: 0 }
```

Shared mutable state is explicit and only available through two opt-in,
mutate-in-place reference types: `Cell<T>` (a typed GC-managed cell; see §13.6)
and `@std.buffer`'s `Buffer` (a sandboxed linear-memory region, manually
allocated and freed; see [docs/design/buffer.md](design/buffer.md)).

### Primitives (unboxed)

* `Int` → wasm `i64`
* `Float` → wasm `f64`
* `Bool` → wasm `i32`, 0/1
* `Byte` → wasm `i32`, range `0..255`
* `Void` → the result of what is there for its effect: a function without a result type, or a
  block with no final expression. Its only value is `{}`, which is a value like others: it can be
  bound and be a part of others, it is equal to itself, and its text is `{}`.
  A function that is declared to return `Void` may end in a value, which is dropped (§7.10).

### Numbers

Digits alone are an `Int`, as `42`, and so are hexadecimal digits after `0x`. A literal with a point or an
exponent is a `Float`: `1.5`, `1e18`, `2.5e-3`, `1E+6`. The exponent says with which power of ten the number
before it is multiplied. There has to be a digit on both sides of a point.

```tw fragment
avogadro := 6.02214076e23
large: Int = 1e18              // error: expected Int, found Float
large: Int = 1000000000000000000
```

The value is the `Float` nearest to what is written, as `Float.from_string` gives it too. For a number very
close to 0, such as `1e-999`, that is 0. A number for which there is no `Float`, such as `1e999`, is an
error, and so is an `Int` that does not fit.

An exponent is only digits, maybe with `+` or `-` before them. `1e`, `1.e5`, `1e5.2` and `1e5x` are errors.

A `_` between two digits makes a long number easier to read and does not change it. It can stand in any part of a
number:

```tw
million := 1_000_000
mask := 0xffff_0000
size := 1.602_176e-1_9
```

Only between two digits: `1_`, `1__0`, `1_.5`, `1_e5` and `0x_ff` are errors. `Int.from_string` and `Float.from_string` do not
take a `_`.

### References (GC)

* `String` — immutable, always-valid UTF-8 text.
* `Vector<T>` — immutable persistent vector; elements unboxed or ref depending on `T`.
* `record` — immutable closed struct shape.
* `Dict<K,V>` — immutable persistent hash map (HAMT-style structural sharing).
* `Set<K>` — immutable persistent set (backed by `Dict<K, Void>`).
* `function` — closure with captured environment.
* `Cell<T>` — mutable cell reference for explicit shared state (§13.6).
* `Buffer` (from `@std.buffer`) — sandboxed linear-memory region; mutate-in-place, manually allocated and freed.

---

## 3. Types & Generics

Parametric polymorphism (rank-1, no higher-kinded types):

```tw fragment
fn map<A, B>(xs: Vector<A>, f: fn(A) B) Vector<B> { ... }
```

Type alias — does **not** create a new distinct nominal type:

```tw
type ID = Int
```

The name of an alias also constructs and matches values like the name of its target: with
`type Q = Point`, `Q.{ x: 1, y: 2 }` is a `Point`.

Generic parameters may require one of Twinkle's compiler-recognized **contracts**
as a bound (e.g. `<T: Stringify>`, `<C: IndexRead<E>, E>`) for syntax-level
behavior. All other reusable behavior is passed explicitly as ordinary values,
usually records of functions. Both mechanisms are described in §10.

---

## 4. Records

Named record type (nominal, closed shape):

```tw
type Point = .{ x: Int, y: Int }
```

Record literal (two forms):

```tw fragment
// Anonymous — requires a record type from context (§14)
p: Point = .{ x: 10, y: 20 }

// Named constructor — always produces Point
p := Point.{ x: 10, y: 20 }

// Field punning shorthand
p2 := Point.{ x, y }      // == Point.{ x: x, y: y }
p3: Point = .{ x, y: 99 } // mixed shorthand + explicit value
```

Field access: `p.x`.

### Default values of fields

A field can have a default value. A literal can leave it out, and then has this value:

```tw
type Options = .{
  port: Int,
  host: String = "127.0.0.1",
  tries: Int = 3,
}

local: Options = .{ port: 8080 }
open := Options.{ port: 8080, host: "0.0.0.0" }
```

Afterwards nobody can tell whether the value was written. A missing field without a default is an error.

- **A default is any expression.** It is computed each time a literal leaves the field out, so
  `seen: Cell<Int> = Cell.new(0)` gives each record a cell of its own. First the written values are computed, in
  the order of the literal, and then the missing ones, in the order of the declaration.
- **It means what it means in the module of the type**, wherever the record is made, and can use private names
  of that module. It does not see the other fields. `return` and `try` cannot leave it.
- **In a generic record** it has to fit every type argument: `items: Vector<T> = []` does, `value: T = 0` does
  not. It does not tell the type argument.
- **It cannot need itself.** `type A = .{ next: A? = .Some(.{}) }` is an error at the declaration, also through other
  types. A way through a function is fine.
- The record of a variant can have defaults as well: `Listen(.{ port: Int, tries: Int = 3 })`.

A default is for options, where leaving the field out means "no wish". In other records it takes away a help:
without one, the compiler shows every literal that a new field makes wrong.

### Records with one field

A record with exactly one field costs nothing when the program runs: it is compiled to its field, in
variables, calls, vectors, enums and closures alike. So a type of its own keeps apart what must not
be mixed up, and is as fast as the plain value:

```tw
type Address = .{ at: Int }
type Size = .{ bytes: Int }

fn after(a: Address, s: Size) Address {
  .{ at: a.at + s.bytes }
}
```

The one exception is a record that contains itself, and would never end without an object in between:
`type Tree = .{ children: Vector<Tree> }`. If the way back to it goes through an enum or a record with more
fields, that is the object, and this rule holds: with `type Expr = .{ kind: Kind }` and
`type Kind = { Number(Int), Negative(Expr) }`, an `Expr` is compiled to a `Kind`.

---

## 5. Enums & Pattern Matching

```tw
type Shape = {
  Circle(Float),
  Rect(Float, Float),
  UnitSquare,
}

s := Shape.Circle(3.0)

case s {
  .Circle(r) => r * r * 3.14159,
  .Rect(w, h) => w * h,
  .UnitSquare => 1.0,
}
```

Where the context gives the type, `.Circle(3.0)` is short for `Shape.Circle(3.0)` (§14).

Variant names are `PascalCase`. A `case` on an enum must be exhaustive, also
in its nested patterns (§12), unless it uses a `_ => ...` catch-all. One arm can take several variants, as in
`.Circle(_) | .UnitSquare => ...`, see "Several patterns in one arm" (§12).

An enum needs a variant. `type Shape = { }` is an error: it could never have a value, and most often the type is
not finished. The type that has no values is `Never` (§6). A record without fields, `.{ }`, is allowed, and has one
value.

### Leaving out a `Void` payload

A variant with exactly one payload can be written without it, and `.Ok` then means `.Ok({})`. `{}` is
the only value of `Void`, so writing it says nothing. This holds for every enum:

```tw
type Step<T> = { Done(T), Next }

fn save(path: String) Void!String {
  if path == "" {
    return .Err("no path")
  }

  .Ok
}

steps: Vector<Step<Void>> = [.Next, .Done]

case save("notes") {
  .Ok => println("saved"),
  .Err(e) => println(e),
}
```

* A payload of any other type has to be there. `.Ok` for a `Result<Int, String>` is an error:
  "`.Ok` needs a value of type `Int`". A payload whose type is a type parameter has to be there too.
* In a pattern, `.Ok` takes all values of the variant and binds nothing, like `.Ok(_)`.
* `.Ok()` means the same as `.Ok`, as `.None()` means `.None`.
* A variant with several payloads needs all of them, also the ones of type `Void`.
* The name of the type changes nothing: `Result.Ok` means `.Ok`. It is a value, not a function (§7.8).
* `.Ok` *is* `.Ok({})`, so it can also decide a type that is open. After `x := Option.Some`, the type of
  `x` is `Void?`. If the value was only forgotten there, the error comes later, where the `Void` does not
  fit, for example at `x = Option.Some(1)`.

`twk fmt` writes `.Ok({})` as `.Ok`, and `Result.Ok({})` as `Result.Ok`. It keeps the braces if there is
a comment in them, or if something follows that would be read differently, as in `.Ok({}).is_ok()`. A
compiler from before this rule cannot read `.Ok` for `.Ok({})`.

### Integer tags (field-less enums)

A **field-less** enum (every variant nullary) may carry explicit integer tags,
turning a group of named integers — wire kinds, section IDs, error codes — into a
real nominal type instead of loose `Int` constants:

```tw
type CompletionKind = { Text = 1, Method = 2, Function = 3, Field = 5, Constant = 21 }
```

- **Values:** the first variant defaults to `0`; each subsequent variant is one
  past the previous resolved value unless an explicit `= N` overrides it (which is
  what produces holes). `N` is an integer literal, optionally negative. Every
  resolved tag must be distinct.
- **`k.tag : Int`** — the integer for a variant value (the wire boundary).
- **`T.from_tag(n: Int) : T?`** — recover a variant from its integer, `.None` for
  any unmapped value.

```tw fragment
CompletionKind.Method.tag        // 2
CompletionKind.from_tag(5)       // .Some(.Field)
CompletionKind.from_tag(4)       // .None  (a hole)
```

Keep the enum type in your model and call `.tag` only at the serialization edge;
`from_tag` recovers the type on decode. The tag is a separate value mapping from
the enum's dispatch discriminant, so pattern matching is unaffected. `= N`,
`.tag`, and `from_tag` are rejected on enums with any payload-carrying variant.

---

## 6. Optionality and Errors

Twinkle has no `null` and no exceptions. Absence is modeled with `Option<T>` and
recoverable failure with `Result<T, E>`; both integrate with the `try` operator.

### Option

```tw fragment
type Option<T> = { None, Some(T) }
```

Sugar: `T?` == `Option<T>`. The compiler optimizes reference-type options into
nullable refs.

```tw fragment
case x {
  .None => ...,
  .Some(v) => ...,
}
```

Option → Result bridge:

```tw fragment
opt.ok_or("missing")         // Some(v) → Ok(v), None → Err("missing")
opt.ok_or_else(fn() { ... }) // lazy — closure called only on None
```

### Result

```tw fragment
type Result<T, E> = { Ok(T), Err(E) }
```

Type shorthand — the error type is always required:

```
T!E   ==  Result<T, E>       // full form
!E    ==  Result<Void, E>    // fallible operation with no return value
T?!E  ==  Result<Option<T>, E>   // composes with T?
```

`T!` and bare `!` are **not** valid.

```tw fragment
fn validate(n: Int) !ParseError { ... }               // Result<Void, ParseError>
fn parse(s: String) Int!ParseError { ... }            // Result<Int, ParseError>
fn find(xs: Vector<Int>, k: Int) Int?!String { ... }  // Result<Option<Int>, String>
```

### `try`

```tw fragment
try expr
```

* **On `Result<T,E>`:** returns early with `Err(e)` on error, extracts `Ok(v)` on
  success. For `Result<Void,E>` the `Ok` branch carries no value; present a `Void`
  success as `.Ok` (§5).
* **On `Option<T>`:** returns early with `None` on absence, extracts `Some(v)` on
  success. Only valid in functions returning `Option<U>`. To use `try` on an
  `Option` inside a `Result`-returning function, bridge first:
  `x := try opt.ok_or("missing")`.
* **Not valid on any other type** (compile-time error).
* **Outside of functions**, in the statements of a module or in a test block, nobody receives the error, so it is shown.
  Each `try` there can have another type of error, as long as it provides `Stringify` (§10.1).

**In the statements of a module**, also inside of `if`, `for`, `case` and blocks there, an error ends the program:

```tw
fn limit() Int!String { .Ok(10) }

n := try limit()
println("at most ${n}")
```

The `defer`s that were reached run. Then `error: ` with the text goes to standard error, with the place of the `try`,
and the exit code is 1. This ends all tasks, as `proc.exit` does. Whatever a `defer` does meanwhile, also a trap or
`proc.exit(0)`, the program ends with the error of the `try`. In an imported module the `try` ends the program that
imports it, so the statements of the modules after it do not run.

`try` on an `Option` is a compile error there: say what is wrong with `try opt.ok_or("no limit")`. A test block allows it and fails at `.None`
(§8.3). A failed test is read by somebody who has the source, where the line shows what was missing. A program is run by
somebody who only sees the message.

A function or closure that is called there has its own result.

### Traps (unrecoverable)

Unrecoverable errors trap and cannot be caught: out-of-bounds access, `Int` division
by zero (`/` and `%`), a result of `+`, `-`, `*`, `/` or unary `-` that does not fit an `Int`
(§14), a recursion that uses up the stack (`stack overflow`), and explicit `error("msg")`.

On `twk run`, and in a native program, an unrecoverable trap prints a source-mapped trace: a severity
headline with the trap message, the `file:line:col` of the failing expression,
a source snippet with a caret, and a backtrace of readable frame names — colored
like compile diagnostics (and honoring `NO_COLOR`). Out-of-bounds reports
`index N out of bounds for length L`. Of a very deep stack only the innermost calls are
shown. `twk build --strip-debug` omits the debug
sections, so a stripped artifact reports only the trap message with no
source-mapped trace.

`error(...)` and `@std.proc`'s `exit(...)` have return type `Never` — the type of
expressions that never complete normally. `Never` has no values, so it is mostly used
as a return type; a `Never`-typed expression contributes no type to a surrounding
multi-branch expression (see §12, "Diverging branches").

---

## 7. Functions, Bindings, and Rebinding

### 7.1 Function Declaration

```tw
fn f(x: Int, y: Int) Int { x + y }
```

Function parameters must be explicitly annotated. The return type is written
after the parameter list (no `->`); it may be omitted when inference suffices, in
which case the body's value determines it. If it is written as `Void`, the body may end in
a value of any type, which is dropped (§7.10).

For **function expressions** (`fn (...) { ... }`) used as callbacks, parameter and
return types may be omitted when a contextual function type is available (from a
parameter type or an annotated binding). Explicit callback annotations, if
present, must agree with that contextual type. Where the contextual type has the result
`Void`, the value of the body is dropped (§7.10).

**Names of arguments.** A call can name its arguments, with the names of the parameters:

```tw
fn area(width: Int, height: Int, is_open: Bool) Int {
  if is_open { width * height } else { 0 }
}

a := area(2, 3, is_open: true)
b := area(height: 3, width: 2, is_open: false)

height := 5
c := area(2, is_open: true, height:)   // `height:` is short for `height: height`
```

- After the first argument with a name, all have one. They can be in any order.
- Each parameter gets exactly one argument. A parameter has no default value: a function with options takes a record
  (§4, default values of fields).
- The arguments are computed in the order in which they are written. Types are checked in the order of the
  parameters, so the order in the text does not change what can be inferred.
- Names belong to a declared function: one of this or another module, a method, or one of the host or of C. The receiver of
  a method stands before the dot and has no name there: `s.pad_start(width: 8, fill: "0")`.
- A function value has none, since its type does not tell them (§7.8). Neither has a method of a contract that is called on a type
  parameter, nor a variant.

Functions cannot mutate caller-visible values via assignment; all assignment-like
updates create new values and rebind local names. Side effects are explicit
(`print`, `println`, `error`, `Cell.set`, `Cell.update`). Functions form
**lexical scope boundaries**: names defined outside a function cannot be rebound
inside it.

### 7.2 Extern Declarations

Extern declarations describe host-provided functions and opaque host types.
Extern functions compile to Wasm imports:

```tw
extern console fn log(msg: String)
extern crypto fn random() Float
pub extern canvas {
  type Context
  fn get_context(id: String) Context
  fn clear(ctx: Context)
  fn width() Int
}
```

The module name is a bare identifier that doubles as the Wasm import module name
and the call-site namespace (`console.log(...)`, `canvas.clear(...)`). The
function name becomes the Wasm import field name. `pub` controls Twinkle module
visibility only; every extern function declaration emits/reuses a Wasm import.

Extern types are opaque nominal handles backed by non-null Wasm `(ref extern)`.
They live in the declaring Twinkle module's **type** namespace, not the extern
function namespace: inside the module above the type is `Context`, not
`canvas.Context`. When public, other modules import it like any other type. Extern
types have no fields or variants, cannot be pattern matched, and provide no
equality, ordering, or hashing by default — use explicit host functions for those.

Extern parameters must be annotated. An omitted return type means `Void`. Boundary
types are the scalars `Int`, `Float`, `Bool`, and `Void`/`()`; `String`; extern
types and `Option<ExternType>`; and a fixed set of byte/string vector shapes for
host I/O — `Vector<Byte>`, `Vector<String>`, and `Result<Vector<Byte>, String>`.
The host bridge marshals these vector shapes by copying (each argument is decoded
into a host-owned copy; each result is host-constructed fresh), so the host never
retains a Twinkle GC reference across the call. All other compound values
(records, enums, general `Vector<T>`/`Dict`, callbacks, and other `Option`/`Result`
shapes) are not valid extern boundary types.

A non-nullable extern type is non-null: if a host function declared as returning
one returns `null`/`undefined`, the runtime traps at the import boundary. To
accept a possibly-absent handle, declare the boundary as `Option<ExternType>`
(spelled `ExternType?`), which lowers to a nullable `externref` — `null`/`undefined`
becomes `.None`.

#### Functions of C

A program that is compiled natively, through C, can call functions of C libraries. [Using a C library](calling-c.md) shows how. They are declared in a
block that names the header:

```tw
extern "c" sqlite3 from "sqlite3.h" {
  type Db from "sqlite3"
  fn open(path: String, out db: Db?) Int from "sqlite3_open"
  fn close(db: Db) Int from "sqlite3_close"
  fn busy_timeout(db: Db, ms: CInt) Int from "sqlite3_busy_timeout"
}

(code, db) := sqlite3.open("notes.db")
```

`from "..."` gives the name in C of a function or a type. Without it, both names are the same. Calls,
visibility and imports work as for the other extern blocks. There is no form without the block.

**Types.** These and no others can be in a declaration:

| Type | In C | Where |
| --- | --- | --- |
| `Int`, `Float`, `Bool` | `int64_t`, `double`, `bool` | Everywhere. As a result, `Int` is any whole number, `Float` any floating-point number, and `Bool` any number, true if it is not 0 |
| `CInt8`, `CUInt8`, `CShort`, `CUShort`, `CInt`, `CUInt`, `CLong`, `CULong`, `CLongLong`, `CULongLong`, `CUInt64`, `CSize` | The type of that name | Parameters. Twinkle passes an `Int` |
| `CFloat` | `float` | Parameters. Twinkle passes a `Float` |
| `String`, `String?` | `const char *`, with a zero at the end | Everywhere. Always a copy: the one that C gets lives until the call returns |
| A type of a block `extern "c"`, and its option | A pointer to the C type | Everywhere. The program can only hand it around |
| `Address` of `@std.cffi`, and its option | `void *`, which fits any pointer | Everywhere. Its methods copy the bytes that are there |
| `Buffer` of `@std.buffer` | The address of its memory | Parameters without `out` |
| `Void`, `Never` | | Results |

The names with `C` exist only in these declarations.

**`out`** before the name of a parameter marks a pointer that C writes a result to. The parameter is no argument
of the call, but one more result. If there are several, the call gives a tuple: the result of the function, if it has one, and
then those with `out` in their order. A tuple has at most four parts.

`from` and `out` are ordinary names everywhere else. Also in such a block, a function or a parameter can be
called `out` or `from`.

**Errors.** The program stops at the call, as with `error(..)`, if

- a number does not fit into the declared type, or an unsigned result does not fit into `Int`,
- a `String` for C has a zero byte inside,
- C gives null where the type has no `?`,
- text from C is not valid UTF-8.

**Checks.** The C compiler compares each declaration that the program uses with the header, and an error names the line in the Twinkle file. It
refuses a wrong name, a wrong number of parameters, a wrong pointer, and each number whose size or sign would change. It cannot know
whether a pointer can be null, who frees memory, or whether C keeps a pointer after the call.

**Permission.** A project says in the section `[c]` of its `twinkle.toml` that it uses C, and what is linked:

```toml
[c]
libraries = ["sqlite3"]
files = ["native/helper.c"]
```

Both keys are optional. `files` are C files of the project. Headers and files are found from the root of the project.

The native CLI selects the C backend for such a program. You can request it explicitly with
`twk build app.tw --clang` or `--native`. A Wasm build gives an
error at the declaration if the program can reach such a function, and so do `twk run` and `twk test` of the version
that runs on Node. `twk check` accepts it, and needs no C compiler.

### 7.3 Bindings

```tw fragment
x := expr      // inferred, monomorphic
x: T = expr    // annotated
```

An initial binding introduces a **new binding** in the current lexical scope; if a
same-named binding exists in an outer scope, it is **shadowed**. Bindings refer to
immutable values.

Lexical scopes are introduced by: function bodies, brace blocks, pattern-bound
names in `case` arms, loop variables in `for`, and top-level module scope.

The left-hand side may also be a tuple pattern, destructuring the right-hand
side into several names in one step:

```tw fragment
(q, r) := divmod(17, 5)             // inferred
(q, r): (Int, Int) = divmod(17, 5)  // annotated
```

See §13.7 ("Binding-position destructuring") for the full binder syntax
(`for`/`collect` element binders, nesting, wildcards) and the irrefutability
rule.

### 7.4 Rebinding

```tw fragment
x = expr
```

Rebinding is *syntactic convenience* for expressing a new value that replaces the
old one. Rules:

1. Legal only if `x` refers to an existing binding in an enclosing lexical scope
   **within the same function**.
2. It introduces a **fresh binding identity** for `x` — the name now refers to a
   new immutable value. It does not mutate a stored cell; it changes what future
   references to the name resolve to, for the remainder of the current lexical
   region. It does not add a scope layer.
3. If multiple bindings of `x` exist due to shadowing, the **innermost** is the target.
4. Using `x = expr` with no such binding is a compile-time error.
5. Rebinding cannot cross function boundaries.

```tw
fn bump(n: Int) Int {
  n = n + 1   // rebinds parameter 'n'
  n
}
```

### 7.5 Rebinding and Control Flow

Control-flow constructs (`if`, `for`, `case`, blocks) do **not** introduce new
rebinding scopes, except for the names they explicitly define (loop variables,
pattern-bound names). Inside a `for` loop, rebinding targets the same lexical
binding as outside it:

```tw fragment
acc := 0
for x in xs {
  acc = acc + x      // rebinds the acc defined above
}
acc                   // sees the final value
```

Inner initial bindings shadow, and rebinding then targets the innermost:

```tw fragment
acc := 0
if x > 0 {
  acc := 10          // new inner binding
  acc = acc + 1      // rebinds inner acc (11)
}
// outer acc is still 0
```

Pattern-bound names follow the same rules:

```tw
x := 1
opt: Int? = .Some(5)
case opt {
  .Some(x) => {      // new binding shadows outer x
    x = x + 1        // rebinds pattern-bound x
    println(x)       // 6
  },
  .None => {},
}
// outer x is unchanged (1)
```

The operands of an expression (a callee and its arguments, a method receiver, the sides
of an operator, the elements of a literal or an interpolation, an indexed value and its
index) are evaluated from left to right. Each keeps the value it had when it was
evaluated, even if a block in a later operand rebinds the variable it came from:

```tw
n := 1
sum := n + {
  n = 5
  n
}
// sum is 6, n is 5
```

### 7.6 Update Syntax (Desugaring)

Update-like syntax is ergonomic sugar; every update is **rebinding to a newly
constructed value**. The grammar allows identifiers, field accesses, and indexed
expressions on the left of `=`.

```tw fragment
r.field = expr    // r = RecordUpdate(r, field, expr)
arr[i]  = value   // arr = Vector.set_unsafe(arr, i, value)   (traps OOB)
m[k]    = v       // m = Dict.set(m, k, v)
```

`RecordUpdate` and `set_unsafe` name operations of the compiler here; a program cannot call them.

The old value is the first operand, so it is read before the new one is computed: if
`value` itself rebinds `arr`, that rebinding is overwritten.

Nested field chains desugar recursively from the inside out; the root must be a
local identifier (`foo().x = 1` is not allowed):

```tw fragment
a.b.c = x
// a = RecordUpdate(a, b, RecordUpdate(a.b, c, x))
```

The desugared form mentions parts of the target more than once, but each index and key
in the target is evaluated once, from left to right, before the new value:

```tw fragment
rows[f()][g()] = x
// i := f(); row := rows[i]; j := g()
// rows = Vector.set_unsafe(rows, i, Vector.set_unsafe(row, j, x))
```

Variables in the target, `rows` included, keep the value they had when they were
reached, so if an index itself rebinds the target, that rebinding is overwritten.

A slice is a new value and not a part of the target: `xs[1..3][0] = x` is an error.

If the type of `c` is a user-defined type or a generic parameter, `c[i] = x` means
`c = c.set_at(i, x)`, under the same rules. A user-defined type needs a
`set_at(self, Int, E) Self`, and a parameter the bound `IndexWrite<E>` (§10). A target that goes
through an element also reads that element, and the shorthand below reads the assigned part, so
these need `IndexRead<E>` as well:

```tw
fn put<C: IndexWrite<E>, E>(c: C, i: Int, x: E) C {
  c[i] = x                       // only IndexWrite
  c
}

fn bump<C: IndexRead<D> + IndexWrite<D>, D: IndexRead<Int> + IndexWrite<Int>>(c: C) C {
  c[0][1] = .inc()               // reads c[0] and c[0][1], each once
  c
}
```

#### Rebinding receiver shorthand

When the right-hand side of a rebinding begins with `.lowercase(`, the assignment
target is used as the implicit receiver:

```tw fragment
xs = .append(item)              // xs = xs.append(item)
state.items = .append(entry)    // state.items = state.items.append(entry)
items = .filter(f).map(g)       // items = items.filter(f).map(g)  (chain is part of RHS)
```

Here too an index in the target is evaluated once: `rows[f()] = .append(x)` calls `f` once.

The shorthand is valid **only** at the head of a rebinding RHS — not in `:=`
bindings or other expression positions. Disambiguation by leading token:
`.lowercase(` → receiver shorthand; `.Uppercase` → variant literal; `.{` →
anonymous record literal.

### 7.7 Closure Capture

A function expression may reference names from its surrounding lexical scopes.
Capture is **by value at definition time**: each free variable resolves to the
innermost visible binding, and the closure captures that binding's *value* at the
point of definition. This value is final — later rebinding of the same name
introduces a new shadowing binding and does not affect closures created earlier.

```tw
x := 1
f := fn() Int { x }   // captures the value 1
x = 2                 // new shadowing binding
f()                   // 1

fn outer() fn() Int {
  x := 10             // inner binding
  fn() Int { x }      // captures inner x = 10
}
```

Consequences:

* **Loop variables are fresh per iteration**, so a closure created in a loop
  captures that iteration's value — avoiding the classic loop-capture trap:

  ```tw
  fns := collect i in range(3) { fn() Int { i } }
  fns[0]()  // 0
  fns[1]()  // 1
  fns[2]()  // 2
  ```

* **A closure in a variable keeps the old value.** The linter points at one that can run after
  the variable got a new value (rule `stale-capture`), as most languages would have the new one there.

* **A closure cannot rebind a captured variable** — `x = ...` targets local
  bindings in the current function, so assigning to an outer variable is a
  compile-time error. For shared mutable state, capture a `Cell<T>`: the closure
  captures the cell reference, so cell effects remain shared.

  ```tw
  x := 1
  fn bad() { x = x + 1 }   // error: cannot rebind `x`
  ```

  An update of a part (§7.6), as `x[0] = 1`, `x.f = 1` or `x = .append(1)`, rebinds the
  variable too and is the same error. `x := x + 1` binds a new variable of the function.

* **A top-level variable is not captured by a function**, since it is not a local of any
  function. A named function reads it when it runs (§8.1), and so does a closure that is
  created inside a named function. The same closure created by a top-level statement
  captures the value:

  ```tw
  y := 1
  at_top := fn() Int { y }                    // captures 1
  fn make() fn() Int { fn() Int { y } }
  inside := make()                            // reads y when it is called
  y = 2
  at_top()   // 1
  inside()   // 2
  ```

### 7.8 Functions as Values

A function named without arguments is a value of its function type. It may stand wherever
an expression of that type may, and means the same as a function expression that calls it:
`c.set(inc)` and `c.set(fn(n) { inc(n) })` are interchangeable.

| Function | As a value |
|---|---|
| Declared, imported, or extern | `inc`, `geometry.area`, `console.log` |
| Method of a built-in type, with the receiver as first parameter | `String.len`, `Cell.update` |
| Method of one receiver, evaluated once at that point | `"abc".concat`, `counter.set` |
| `from_tag` of a field-less enum | `Color.from_tag` |

```tw
lengths := ["a", "bcd"].map(String.len)      // [1, 3]
options := [1, 2].map(fn(x) { Option.Some(x) })
```

* A function value has one concrete type. The type arguments of a generic function come
  from the type expected at that point, as in `f: fn(Int) Int = id`, or from the uses:
  after `f := id`, the call `f(1)` makes `f` a `fn(Int) Int`, and `f("a")` is then an error.
  If no use tells the type, `f := id` is an error.
* The bounds of a generic function must hold for those type arguments, as in a call.
* A variant is always a value and never a function, with the name of its type too. `Option.Some` means
  `Option.Some({})` (§5), so `[1, 2].map(Option.Some)` is an error. Write the function, as above.
* A function with a result does not fit where one without is expected: `fn(Int) Int` is not
  a `fn(Int) Void`. Write a closure around it, whose value is dropped (§7.10).

### 7.9 Calls That Give Up the Frame

A call normally keeps the function that makes it on the stack until the result is there, so
a very deep recursion overflows the stack. Two kinds of calls do not:

* **`return f(x)`** gives up the frame of the function it is in. `f` may be a name, a method
  or a function value, and it makes no difference whether there is a result.
* **A call of the function itself** gives up the frame also without `return`, if it is the
  last expression of the function.

Both hold inside the branches of `if`, `case` and `cond` too: in `return if c { f(x) } else
{ g(x) }` as well as in `if c { return f(x) }`. So functions that call each other this way
can go on for any number of steps:

```tw
fn is_even(n: Int) Bool {
  if n == 0 { return true }
  return is_odd(n - 1)
}

fn is_odd(n: Int) Bool {
  if n == 0 { return false }
  return is_even(n - 1)
}

is_even(100000000)   // true

fn count_down(n: Int) {
  if n > 0 { count_down(n - 1) }
}
```

The frame stays if something is left to do after the call, or if the call leaves Twinkle:

* A `defer` is still to run (§12).
* The call is the operand of `try`, as in `return try f(x)`.
* `f` is an extern function or built into the runtime.
* `f` never returns (`Never`), and it is a function value or the function around the call
  has another result type.
* `f` gives a value that is dropped, as `f(x)` at the end of a function that returns `Void`
  (§7.10). This never concerns a call of the function itself, which gives no value then.

A call of *another* function as the last expression, without `return`, keeps the frame on
purpose: the function then shows up in the trace of an error (§6). A function that gave up
its frame is missing there, and the trace goes on with its caller.

### 7.10 Value Discarding

A value that nothing asks for is dropped. A statement does this with a value of any type:

```tw
count := Cell.new(0)
count.update(fn(n) { n + 1 })   // gives 1, which nobody uses
```

The last expression of a block is normally not a statement but the value of the block. Where
the value is declared to be `Void`, it is treated like a statement all the same: it is
evaluated, and its value is dropped, whatever its type. **This is an exception.** Everywhere
else, a value has to have the type that its place expects. The exception is called *value
discarding*, as in Scala; Kotlin calls it coercion to `Unit`.

```tw
log := Cell.new([""])

fn note(s: String) Void {
  log.update(fn(l) { l.append(s) })   // gives the new vector, which is dropped
}

fn each(xs: Vector<Int>, f: fn(Int) Void) Void {
  for x in xs { f(x) }
}

each([1, 2], fn(x) { x * 2 })         // the closure is a `fn(Int) Void`
```

**The places.** A value of any type is dropped

* as a statement, also at top level, and as the expression of a `defer`;
* at the end of the body of a function whose result is declared as `Void`;
* at the end of the body of a closure that declares the result `Void`, or that stands where a
  function type with the result `Void` is written: the type of a parameter, a field, a payload,
  an annotated binding or a declared result;
* at the end of the body of a `for`;
* in the branches of an `if` and the arms of a `case` or `cond` that stand in one of these
  places, with or without an `else` or a last arm that takes everything.

A block in one of these places passes this on to its last expression. The branches and arms need
not have the same type there:

```tw
log := Cell.new([""])

fn put(s: String, times: Int) Void {
  case times {
    0 => {},
    1 => log.update(fn(l) { l.append(s) }),   // a Vector<String>
    _ => s.len(),                             // an Int
  }
}
```

**What it does not cover.** Only the end of a body is dropped. It is not a conversion, and `Void`
does not accept other types:

* `x: Void = 5`, `return 5` in a function that returns `Void`, and `5` as an argument, a field or
  a payload of type `Void` are errors. So is `.Ok(5)` for a `Result<Void, E>`: write `.Ok`.
* A function without a declared result returns what its body gives, and so does a closure of which
  nothing says the type.
* A function value keeps its type: a `fn(Int) Int` is not a `fn(Int) Void`. Write
  `fn(n) { f(n) }` around it.
* The `Void` has to be **written** in the type that the place declares. A type parameter that
  turns out to be `Void` does not count, so that it never matters in which order types are found
  out:

```tw
fn run<T>(f: fn() T) T { f() }

n: Int = run(fn() { 5 })      // the closure gives an `Int`
run(fn() Void { 5 })          // its value is dropped: the closure says so
```

  Accordingly `x: Task<Void> = Task.spawn(fn() { 5 })` is an error, and the type of
  `Task.spawn(fn() { 5 })` is always `Task<Int>`.

The dropped expression itself is checked as usual. As its place expects no type, it has to have one
of its own: `.None`, `.Ok`, `.{ x: 1 }` and `[]` are errors there. Write `{}` to do nothing.

**Why.** Statements ignore values anyway, so that a call like `count.update(...)` needs
no ceremony. Without the exception, the same line would have to change when it is the last one
of a function or an arm, though the result type already says that no value is wanted. The price is
that a forgotten value is not an error there. `twk lint` reports the ones that matter: a dropped
`Option` (`unused-must-use`), and a value that was computed without any effect
(`unused-value`), in all of these places. If it is dropped on purpose, write `_ := f()`.

**A `Result` cannot be dropped like that.** The error in it would be lost, and nobody would notice. So it is a
compile error wherever the value of an expression is dropped: a statement, also at the top level, the end of a `Void` body or
of a test block, and an arm, branch or loop body whose value nobody takes. `try` hands the error on, `case` handles
it, and `_ := f()` drops it on purpose.

```tw
use @std.fs
use @std.fs.{FsError}

fn save(text: String) Void!FsError {
  _ := fs.remove("old.txt")           // it may be missing
  try fs.write_text("new.txt", text)  // without `try`: an error
  .Ok
}
```

What counts is the type where the value is dropped. In `fn call<T>(f: fn() T) Void { f() }` that is `T`, so it is no
error there, also if somebody calls it with a function that gives a `Result`.

**The value of a `defer`** can be a `Result`, since a `defer` cannot hand an error on to
anybody: `defer fs.remove_all(dir)` is fine, and `unused-must-use` does not report an `Option` there. In a deferred block, `if`, `case` or
`cond` that goes for its last value. The other statements in it follow the rules above.

---

## 8. Modules & Imports

> **Design rationale:** See [docs/design/module.md](design/module.md).

### 8.1 Top-Level Items

A Twinkle source file is a module. The following items are allowed at the top
level, in any order:

* **Type declarations** (`type`) — nominal record or enum types.
* **Function declarations** (`fn`) — named functions.
* **Value bindings** (`:=` or `: T =`) — module-level names bound to values.
* **Expression statements** — side-effecting expressions, of any type; the value is dropped
  (§7.10).
* **Test blocks** (`test "name" { … }`) — checks that no program contains (§8.3).

```tw
pi: Float = 3.14159
max_retries := 5

println("module loaded")
```

Module-level value bindings are **module globals**: in scope for all functions
regardless of source order, optionally `pub` for export, evaluated once at
initialization. `pub` bindings cannot be rebound (each exported name is bound
once, so neither `=`, a second `:=` nor an update of a part, as `y[0] = 1`, may follow);
private bindings may be rebound at module scope following §7.4–7.5. Only the module that
binds a value can rebind it: `y = 1` and `y[0] = 1` are errors for an imported `y`, and
`config.y[0] = 1` for a `y` of the module `config`. To share a value that changes, export a
`Cell<T>`.

A named function reads a module global when it runs, so it sees the value the
variable has at the time of the call:

```tw
y := 1
fn get() Int { y }
get()   // 1
y = 2
get()   // 2
```

If top-level code binds the same name at several types, functions are checked against
the last one. Reading the variable from a function while it holds a value of another
type is a runtime error.

A function can run before the statement that binds a top-level variable that it reads. The program
stops at that read with a runtime error, whatever the type of the variable is: there is no value yet.

**Initialization order:** type and function declarations are available everywhere
(no forward-declaration restriction). Value bindings and top-level expression
statements execute top-to-bottom in source order, interleaved. Top-level
expression statements introduce no name. Their value is dropped (§7.10).

**Type checking:** the top-level statements are checked first, in source order, like those of
a function body. A statement can use only the values bound before it. Where it needs a type,
as in `a[0].len()`, the statements before it must tell that type. The bodies of functions are
checked after all statements, wherever the functions are declared, and decide what is still
open then:

```tw
last := Cell.new([])
fn put(n: Int) Void { last.set([n + step]) }        // last is a Cell<Vector<Int>>
fn show() Void { println(last.get()[0].to_string()) }
step := 2
put(3)
show()
```

If only the body of a function tells the type that a statement needs, the value needs an
annotation. It makes no difference what else is annotated:

```tw
names: Cell<Vector<String>> = Cell.new([])   // an error without the type
fn add(name: String) Void { names.update(fn(all) { all.append(name) }) }
add("ada")
println("${names.get()[0].len()}")
```

The same holds if the value is only used through a function without a result annotation, as
`fn first() { names.get()[0] }`: the statement needs the result type of `first`.

An operator needs the types of its operands too, so `a[0] + a[0]` is an error if no statement
before it tells the type of `a`. In a closure or a function it is checked once the type is
known, wherever that is told. So is `a[0] + 1`, also in a statement: it gives an `Int`, for an
`Int` and for a `Byte`. If nothing else tells the type of `a[0]`, it is then an `Int`. The
bitwise operators give an `Int` for every operand, so the same holds for `a[0] & a[1]` and
`~a[0]`.

A method call needs the type of its receiver at once, also in a closure or a function. So after
`x + 1`, `x.to_string()` takes `x` for an `Int` if its type is not known by then, and a
statement further down cannot make it a `Byte`.

**Entry point:** the program *is* its top-level initialization sequence; there is
no special `main`. When compiling to WebAssembly, this sequence becomes a function
that the module exports as `__twinkle_start`. The host calls it once after
instantiation, as `twk run` and the JavaScript runtime do. It is not the Wasm start
function, so instantiation alone runs nothing. To let a host call code by name, make
it `pub` in the library entry of the project and build with `twk build --lib`:

```tw
pub fn run() { println("running") }
run()   // also runs at startup
```

Nothing calls these statements, so `return` is a compile error in them. `try` ends the program if it meets an error (§6).

A module with no top-level expression statements is a library module; its value
and function exports are available to importers.

### 8.2 Imports

```tw fragment
use foo.bar           // import foo/bar.tw, bound as "bar"
use foo.bar as baz    // aliased
use utils             // utils.tw at project root
use .helper           // relative: sibling module in same directory
use .sub.mod          // relative: nested path from same directory
use @std.fs           // stdlib module, bound as "fs"
use @std.path as path // stdlib module with alias
```

**Filesystem mapping.** An absolute dot path `a.b.c` maps to `<root>/a/b/c.tw`;
the module identifier is the last segment (`c`), or the alias. A relative import
(leading dot) resolves from the importing file's parent directory.

**Project root.** Walk up from the entry file's directory until `twinkle.toml` is
found; otherwise the entry file's directory is the root (single-file scripts).

**Stdlib.** Stdlib modules are prefixed with `@`. The prelude (primitive types,
`println`, `Vector`, `Dict`, `Set`, `String`, `Range`, etc.) is always implicitly
in scope — no `use` needed. Richer stdlib modules require an explicit `use @...`.

The functions of the prelude are methods of its types: `xs.len()`, or `Vector.len` as a value. `len(xs)`
is an error. These functions are called by their name alone: `print`, `println`, `eprint`, `eprintln`
and `error`, which take any value that has a text, and `range`, `range_from` and `range_step`, which
make a `Range` from numbers.

**Aliasing** is required when two imports share the same last-segment name;
importing two same-identifier modules without `as` is a compile-time error:

```tw fragment
use math.vector as mvec
use graphics.vector as gvec
```

**Visibility.** `pub` exports a name; exported names are accessed qualified
(`math.add`, `math.Point`). Values and types occupy **separate namespaces**, so a
module may export both a type and a value of the same name without conflict
(`option.Option<T>`, `option.Some`). Functions, top-level bindings and imported values
share the value namespace.

Without `pub`, only the module itself can use a name, also as a method: if `point.tw`
declares `fn norm(p: Point) Int`, then `p.norm()` is an error in every other module. The
fields of a record can be used wherever a value of its type is available, and the variants of
an enum too, unless the type is opaque. A method that
provides a contract (§10.1) backs its operator or syntax in all modules without `pub`, so
`"${p}"` works with a private `to_string`, while `p.to_string()` needs a public one.

**Opaque types.** `pub opaque type` exports a type and hides what is in it: the fields of a
record, or the variants of an enum. Only the module that declares the type can use them.

```tw
// counter.tw
pub opaque type Counter = .{ count: Int }

pub fn new() Counter { .{ count: 0 } }
pub fn next(c: Counter) Counter { .{ count: c.count + 1 } }
pub fn value(c: Counter) Int { c.count }
```

```tw fragment
// main.tw
use counter

c := counter.new().next()
println("${c.value()}")   // ok
println("${c.count}")     // error: `Counter` is opaque
```

In every other module:

* It is an error to read or write a field, to make a value with a record literal or a variant, to
  name a variant in a pattern, and to use `.tag` or `from_tag`.
* The type can be named, and its values can be bound, passed on and stored. The public functions
  and methods of its module work. A `case` on such an enum needs a `_` arm or a name.
* `==` works by the usual rules (§10.1), and so do the other contracts, such as interpolation,
  `for` and `c[i]`. They reveal no field.
* A library that is built with `--lib` does not export functions and values with an opaque type,
  since the host would get the fields.

All fields or variants are hidden, or none. There is no exception for a module in the same folder.
A `pub` alias of an opaque type is another name for it, and does not open it.

`opaque` needs `pub`, since a type without `pub` is private anyway. A type alias and an extern type
cannot be opaque. `opaque` is a word of the language only in front of `type`. Everywhere else it is
a name like any other.

**Re-exports** have no special syntax — use explicit `pub` rebinding:

```tw fragment
use math.vector
pub translate := vector.translate
```

**Circular imports** are allowed when the cycle is through type and function
signatures/bodies only. A cycle that requires top-level value initialization order
is a compile-time error.

**Destructuring** brings specific names directly into scope — PascalCase as types,
snake_case as values, no `type` keyword needed. It does **not** import the parent
module name:

```tw fragment
use math.vector.{translate, scale, Vec2}
use math.vector.{Vec2 as V2}

v := Vec2.{ x: 1, y: 2 }
v.translate(3, 4)          // ok — inherent methods resolve via the type
vector.scale(v, 2)         // error — "vector" is not in scope
```

Each name must be exported by the module itself, with `pub`. Otherwise the `use` is an
error, whether the name is used or not, and also if the prelude has a function of that name.
A function of an extern block keeps the namespace of its block (§7.2): after `use e`, the
function `abs` of `pub extern Math` in `e` is called `Math.abs`. It cannot be destructured.

To use the type's inherent methods *and* the module as a qualified namespace,
import both:

```tw fragment
use math.vector
use math.vector.{Vec2}
```

Wildcard imports (`use foo.*`) will never be supported.

**Clashing names:**

* A function or top-level binding of the module hides an imported function or value of the
  same name. It is still available through its module: `use e` and `e.x`.
* An imported function or value hides a prelude function of the same name, such as `error`.
* Declaring a type with the name of an imported type is a compile-time error.
* So is giving one name to two imported things, of two modules or of one, as in
  `use e.{x, y as x}`. Importing the same thing twice is allowed, and so is importing one
  type from two modules, as with a re-export. Otherwise rename one: `use e.{x as e_x}`.
* An imported value cannot have the name of an imported module: with `use config` and
  `use a.{config}`, `config.size` could mean both. Name one of them with `as`. An imported
  function may have the name of a module, as in `use date` and `use date.{date}`.
* A parameter, a local or a top-level binding with the name of an imported module hides the
  module where the binding is in scope (§7.3): in `fn f(point: point.Point) Int { point.x }`,
  `point.x` is the field. The types of the module can still be named, as in `point.Point`.
* Destructuring binds no module name, so `use p.foo.{x}` and `use q.foo.{y}` do not clash.

### 8.3 Test Blocks

```tw
use @std.testing.assert

fn digits(n: Int) Int { "${n}".len() }

test "zero has one digit" {
  try assert.equal(digits(0), 1)
}
```

A test block stands at the top level of a module, and uses whatever the module can, also what is not
`pub`. `twk test` runs it. It is a declaration: it introduces no name, and nothing in a program can refer to it.

**`test`** is a word of the language only at the start of a top-level item and in front of a string on
the same line. Everywhere else it is a name like any other. `test("x")` is a call, and on two lines
`test` and `"x"` are two statements, by the rule for [lines and statements](#lines-and-statements).

**The name** is a string on one line, not empty and without `${…}`. It has to differ from the names
of the other tests in the file. The block follows it, also on a new line.

**The body** is like that of a function declared `Void`: the last value is dropped, unless it is a `Result`, which
is an error there too (§7.10), `return` takes no value, and `defer` runs at the end. The test passes when its body ends. It fails if a `try` in it meets `.Err` or
`.None`, which ends the body there. Nobody receives that error, it is only shown. So each `try` can
have another type of error, as long as it provides `Stringify` (§10.1). A function in the block, also one without
a name, has its own result, and `try` follows the usual rules there (§6).

```tw
test "reads a size" {
  n := try Int.from_string("12")       // fails on `.None`
  text: Result<String, Bool> = .Ok("12")
  if try text != "12" {                // fails on `.Err`, with the text of a Bool
    return
  }
  println("${n}")
}
```

**No statements of its own.** A module with tests cannot have a top-level statement that gives no
new name to a value: an expression statement, a loop, `defer`, `return`, a rebinding, or a binding to `_`. Each test
starts the program anew, and would run such a statement too. Bindings such as `limit := 10` are allowed,
whatever computes the value.

**Tests stand alone.** Each one sees the values of modules as if it had started the program itself, at the same moment as all others. So it
sees nothing that another one changed in memory, and must not count on what another one did outside, such as in a file. The order in which tests run is not fixed, and they can run at the same time.

**Programs have no tests.** `twk build`, `twk run` and all else that makes a program leave test blocks out, and with
them all that only tests use: imports with what they bring in, and private functions, types and values. "Use" also counts through
others: a private function that only another one calls, which only a test calls, is left out too, and so is an
import that only these two need. Nothing of it is checked for the program or runs in it. `twk check`, the linter and the editor
look at tests and what they need as at the other code.

* What is `pub` always stays, since another module can use it.
* A method that syntax calls, such as `to_string` for `"${x}"` or `eq` for `==`, belongs to its type and stays if that does. If its
  type is from another module, it always stays.
* Types are not looked at for this, so `x.f` counts as a use of every function `f` in the module.
* A private declaration that nothing uses, no test either, is in the program and is checked like any other, as in a file without tests.

An import with a statement that the program relies on has to be used outside of tests too (`twk lint` reports it as
`import-only-for-tests`).

```tw
use @std.testing.assert
use @std.json

pub fn double(n: Int) Int { n * 2 }

// Only for the test, and so is the import of `json`.
fn doubled(text: String) Bool { json.parse(text) == .Ok(.Int(double(2))) }

test "double" {
  try assert.is_true(doubled("4"))
}
```

---

## 9. Inherent Methods (Module-Based)

Twinkle's dot syntax resolves exactly two things: **record fields** and
**inherent/module methods**. A module associates functions with a type by making
them first-argument style:

```tw
// point.tw
pub type Point = .{ x: Int, y: Int }

pub fn translate(p: Point, dx: Int, dy: Int) Point {
  .{ x: p.x + dx, y: p.y + dy }
}
```

Then `p.translate(1, 2)` desugars to a call to `translate` in the module where
`Point` is declared. **Resolution is based on the receiver's type origin, not on
imported module names** — the defining module need not be in scope, and a type
obtained via destructured import (or received transitively) resolves methods the
same way. So a module that gets a value of a type can use the methods and contracts of
that type, whether the value comes from an annotated result, an inferred one, a field or a
top-level value, and in whatever order modules are imported. The name of the type still
needs an import.

**Dot resolution rules:**

* Check record fields first, then the defining module's inherent methods.
* A field-vs-inherent name collision makes the dot illegal.
* A module that re-exports a type under its own name (`pub type Point = point.Point`) can add
  methods to it. Two modules of a program cannot give a type a method of the same name. That is
  a compile-time error in both, unless one of them imports the other, directly or through others:
  then only the module that imports is wrong. The order of the imports does not matter. Modules that
  import each other are all wrong.
* From another module, only a `pub` function can be called as a method (§8.2).
* No trait/typeclass involvement; contract hooks (§10) are separate compiler rules.

### Built-in inherent methods

Some built-in types define compiler-known inherent methods. Functions of these types that
have no receiver are called through the type, as in `Set.new()`, or through an alias of it.
With `type Ids = Set<Int>`, `Ids.new()` is a `Set<Int>`.

**Length** — exposed only via `.len()`:
`Vector<T>.len()`, `String.len()` (UTF-8 byte length), `Dict<K,V>.len()`,
`Set<K>.len()`.

**String conversion** — via `.to_string()`:
`Int`, `Float`, `Bool`, `Byte`, and `String` (identity).

**Numeric conversion helpers:**

* `Int.to_float() Float`
* `Float.to_int() Int`
* `Byte.to_int() Int`
* `Byte.from_int(n: Int) Option<Byte>`

**Integer arithmetic helpers:**

* `Int.inc() Int` — equivalent to adding one
* `Int.dec() Int` — equivalent to subtracting one
* `Int.abs() Int` — absolute value (traps for the smallest `Int`, whose does not fit)

**Integer predicates:**

* `Int.is_even() Bool`, `Int.is_odd() Bool`
* `Int.is_zero() Bool`, `Int.is_positive() Bool` (`n > 0`), `Int.is_negative() Bool` (`n < 0`)

**Integer number theory:**

* `Int.sign() Int` — -1, 0, or 1
* `Int.gcd(m: Int) Int`, `Int.lcm(m: Int) Int`
* `Int.pow(exp: Int) Int` — exponentiation by squaring; traps on negative `exp`
* `Int.wrapping_add(m: Int) Int`, `Int.wrapping_sub(m: Int) Int`, `Int.wrapping_mul(m: Int) Int` — the lowest 64 bits of the
  result, for hashes, random numbers and checksums
* `Int.checked_add(m: Int) Int?`, `Int.checked_sub(m: Int) Int?`, `Int.checked_mul(m: Int) Int?` — `.None` if the result
  does not fit an `Int`
* `Int.isqrt() Int` — floored integer square root (for an exact float root, use `n.to_float().sqrt()`)

**Float math:** trigonometric (`sin`/`cos`/`tan`, `asin`/`acos`/`atan`, `atan2`),
hyperbolic (`sinh`/`cosh`/`tanh`, `asinh`/`acosh`/`atanh`), exponential/logarithmic
(`exp`/`expm1`, `log`/`log1p`/`log2`/`log10`), and `cbrt`/`hypot`/`pow`/`sign`/`fround`
are inherent methods on `Float` bridging to the host `Math` object. The native
`f64` operations `abs`/`sqrt`/`floor`/`ceil`/`trunc`/`round`/`min`/`max` are also
`Float` methods.

**String helpers:**

* `String.repeat(n: Int) String` — `n` copies (`n <= 0` yields `""`)
* `String.pad_start(width: Int, fill: String) String`, `String.pad_end(width: Int, fill: String) String` — pad to `width` characters with a single-character `fill`
* `String.to_ascii_upper() String`, `String.to_ascii_lower() String` — remap ASCII letters only; non-ASCII bytes unchanged

**Parsing** — type-qualified constructors returning `Option<T>`:

* `Int.from_string(s: String) Option<Int>` — decimal integer (optional `+`/`-`); `None` if it does not fit in `Int`
* `Float.from_string(s: String) Option<Float>`

```tw
case Int.from_string("42") {
  .Some(n) => println("${n}"),
  .None => println("not a number"),
}
```

**String ordering** — the relational operators do byte-level lexicographic (UTF-8)
comparison: `"abc" < "abcd"` is `true`.

**Character utilities:**

* `s[i]` is the byte at the offset `i`, and `s[i].to_int()` its number
* `String.from_byte(b: Byte) Option<String>` — an ASCII byte as a string; `None` for other bytes
* `String.from_code_point(n: Int) Option<String>` — any Unicode code point as a string

---

## 10. Contracts and Capabilities

Twinkle expresses reusable behavior two ways:

* **Contracts** — a small, closed set of compiler-recognized named requirements
  that back syntax hooks and selected generic APIs. Users cannot declare new
  contracts (no general trait system).
* **Capability records** — ordinary record values containing functions, passed
  explicitly like any other argument. This is the general design pattern.

### 10.1 Built-in Contracts

A generic parameter may require a contract as a bound; the compiler then proves
the argument type satisfies it. Types satisfy contracts through inherent methods,
builtin witness rules, or compiler-supported derivation where noted in
[docs/contracts.md](contracts.md) (design rationale:
[docs/design/contracts.md](design/contracts.md)).

**Value contracts** gate operators and stringification:

| Contract | Method | Backs |
|---|---|---|
| `Stringify` | `to_string(self) String` | string interpolation, generic stringification, print/error sinks |
| `Eq` | `eq(self, Self) Bool` | `==`, `!=` |
| `Ord` | `compare(self, Self) Order` | `<`, `<=`, `>`, `>=`, canonical sorting APIs |
| `Concat` | `concat(self, Self) Self` | `+` between values that are not numbers |

**Access contracts** gate collection syntax; each has a functional dependency
`Self -> Elem`, so the element type is recovered from the satisfier:

| Contract | Methods | Backs |
|---|---|---|
| `IndexRead<E>` | `len(self) Int`, `at(self, Int) E` | `c[i]` read, `for x in c` |
| `IndexWrite<E>` | `set_at(self, Int, E) Self`, `append(self, E) Self` | `c[i] = v` |
| `IntoIterator<E>` | `iter(self) Iterator<E>` | `for x in c` (by iteration) |
| `Sliceable` | `slice(self, Int, Int) Self` | `c[a..b]` |

```tw
fn describe<T: Stringify>(x: T) String { "value=${x}" }

fn first<C: IndexRead<E>, E>(c: C) E? {
  if c.len() == 0 { .None } else { .Some(c.at(0)) }
}
```

Builtin types satisfy the relevant access contracts: `Vector`, `String`, and
`View<C>` are `Sliceable` and satisfy `IndexRead`; `Vector` satisfies `IndexWrite`;
`Set`, `Channel` and `View<C>` satisfy `IntoIterator`. `Vector`, `String`, `Dict`, `Range` and
`Iterator` iterate via `for` (§12) without a contract. A user-defined type with the methods
gets the syntax too: `c[i]`, `c[i] = v`, `c[a..b]` and `for x in c` work on its values as they
do on a type parameter with the bound. Of `IndexWrite`, `c[i] = v` then needs only `set_at`.
`Dict` is indexed by key, so it satisfies
neither `IndexRead` nor `IndexWrite`.

A type's own `eq` decides `==` wherever a value of the type occurs, also inside records,
enums and collections. A `Cell`, `Channel`, `Task` or `Iterator` is equal only to itself.
All other parts are compared structurally. [docs/contracts.md](contracts.md) has the
details, including how NaN behaves. In the same way, a type's own `to_string` decides its text, and
that of a record or enum without one shows the parts (§11).

### 10.2 Capability Records

A capability is a nominal record type capturing operations on some data type `T`.
The compiler never invents, searches for, or implicitly passes a capability — the
caller supplies it explicitly:

```tw
type Encoder<T> = .{ encode: fn(T) String }

fn write_all<T>(xs: Vector<T>, enc: Encoder<T>) {
  for x in xs { println(enc.encode(x)) }
}

type User = .{ name: String, age: Int }
fn encode_user(u: User) String { "${u.name}(${u.age})" }

user_encoder: Encoder<User> = .{ encode: encode_user }
write_all([.{ name: "Ada", age: 36 }], user_encoder)
```

Use a capability record when equality, ordering, rendering, or matching should be
**caller-selected** rather than canonical language behavior. Instead of a general
"Iterable" trait, provide small concrete helpers, or let user types participate by
returning a supported built-in (`Vector<T>`, `Range`) from an explicit conversion
function.

### 10.3 No Implicit Conversions

Twinkle performs **no** implicit conversions to satisfy capability records, and
ordinary calls never apply silent argument coercions. A missing capability
argument is rejected:

```tw fragment
fn debug_value<T>(x: T, enc: Encoder<T>) { ... }
debug_value(user)              // ❌ missing Encoder<User>
debug_value(user, user_encoder) // ✅
```

There is no automatic wrapping of `T` into `Encoder<T>`, no rewriting of
`Vector<T>` into `Vector<Encoder<T>>`, and no chained/inferred conversions. Any
adapter logic is explicit in user code. Built-in numeric operators do define
explicit typing/promotion rules (e.g. `Byte` arithmetic yields `Int`; see §14),
but those are operator semantics, not general implicit conversions. Neither is value
discarding (§7.10): it drops a value at the end of a body and converts none.

---

## 11. String Literals and Interpolation

### Escapes

Cooked string literals support:

* `\n` newline (`U+000A`), `\t` tab (`U+0009`), `\r` carriage return (`U+000D`)
* `\b` backspace (`U+0008`), `\f` form feed (`U+000C`), `\v` vertical tab (`U+000B`), `\a` bell (`U+0007`)
* `\0` NUL (`U+0000`), `\e` escape character (`U+001B`, i.e. `\x1b`)
* `\"` double quote, `\'` single quote, `\\` backslash
* `\$` literal `$` (suppresses interpolation)
* `\xNN` exactly two hex digits, ASCII-only (`00..7F`)
* `\u{...}` Unicode scalar, 1–6 hex digits

`\xNN` values from `80` to `FF` are rejected. `\u{...}` must decode to a valid
Unicode scalar value: surrogate range (`D800..DFFF`) and values above `10FFFF`
are rejected. `"\x1b[31mred\x1b[0m"` and `"\u{1F44D}"` (👍) are valid.

Malformed escapes are errors rather than literal text: unknown escapes,
incomplete `\x`/`\u` sequences, bad hex digits, malformed Unicode escapes,
surrogates, and out-of-range code points are all rejected with a diagnostic.

A cooked string cannot span a line, also not with a `\` at the end of the line.

### Raw string literals

A raw string `r"…"` performs **no escape processing** — `\` is an ordinary
character, so a regex is `r"\d+"` rather than `"\\d+"`. The `r` is a raw prefix
only when immediately followed by `"`; elsewhere it is an ordinary identifier.
Because `\` is literal there is no `\"` escape, so a raw string cannot contain `"`
and cannot span a line. Interpolation still fires inside a raw string; only escape
processing is off: `r"id=${user.id}"`.

### Multiline string literals

A multiline string is one or more consecutive `\\`-prefixed lines (Zig-style).
Each line's content is everything after its `\\`; lines join with `\n`:

```tw
query :=
  \\SELECT *
  \\FROM users
```

* **No trailing newline** — add a final empty `\\` line to get one.
* **Marker indentation is excluded**; whitespace *after* `\\` is content.
* **The block ends** at the first line whose first non-whitespace characters are
  not `\\` (including a bare blank line). There is no closing delimiter.
* **No escape processing** — `\` is literal.
* **CRLF is normalized** to `\n`.

### Character literals

A character literal `'c'` denotes the **integer code point** of a single
character:

```tw
'A'         // 65
'\n'        // 10
'\u{1F600}' // 128512
```

It is an *integer-literal form*: it defaults to `Int`, narrows to `Byte` where a
`Byte` is expected and the value is in `0..255`, and may be used as a `case`
pattern. Supported escapes mirror string escapes:
`\n \t \r \b \f \v \a \\ \' \" \0 \e \xNN \u{...}`.
`\xNN` is ASCII-only here too, and malformed escapes are rejected just as in
cooked strings.

```tw fragment
op: Byte = '+'
if code >= '0' and code <= '9' { ... }
case b { '\n' => ..., _ => ... }
```

### Interpolation

Interpolation `"hello ${x}"` is driven by the `Stringify` contract (§10.1): for
each `${expr}`, the compiler proves the expression type satisfies `Stringify` and
emits the corresponding `to_string` witness call. Builtin witnesses exist for
`String` (identity), `Int`, `Float`, `Bool`, `Byte`, and `Vector<T>` when
`T: Stringify`. A record or an enum has a text made by the compiler if all its parts have
one, and a type that defines an inherent `fn to_string(x: MyType) String` has that text
instead, wherever a value of it occurs. If there is no text, interpolation is a
compile-time error.

```tw
type User = .{ name: String, age: Int }
fn to_string(u: User) String { "${u.name} (${u.age})" }
user: User = .{ name: "Ada", age: 30 }
"user=${user}"                    // uses User.to_string()

type Shape = { Dot, Circle(Float) }
type Sign = .{ label: String, shape: Shape }
sign := Sign.{ label: "stop", shape: .Circle(1.5) }
"${sign}"                         // Sign { label: "stop", shape: Circle(1.5) }
```

A string by itself is shown as it is. One that is a part of another value, as an element, a key,
a field or a payload, is in quotes, with escapes as in source code: `["a", "b"]`, `Some("hi")`.
Functions, values with an identity such as a `Cell`, and opaque types without
a `to_string` have no text, and neither has a type with such a part.
[docs/contracts.md](contracts.md#text-made-by-the-compiler) has the details.

The print/error sink family (`print`, `println`, `eprint`, `eprintln`, and
`error`) uses the same `Stringify` proof as interpolation. At runtime these
functions still pass strings to the host; the generic wrapper renders the value
first.

Explicit `to_string` calls work inside and outside interpolation. Unary-minus
literals must be parenthesized before a method call, since `-1.to_string()` parses
as `-(1.to_string())`:

```tw
println("${(-1).to_string()}")    // ✅
```

Conceptually, `"n=${n}"` lowers to `"n=".concat(n.to_string())`.

---

## 12. Control Flow

### `if`

```tw fragment
if x > 0 { a } else { b }     // expression
```

The branches have the same type, unless the value is not used: as a statement, or at the end of a
function that returns `Void`, they may have any types (§7.10).

An `if` without `else` has nothing to give when its condition is false. So where its value is used, its
branch has to be `Void` too, or not complete. Anything else would be a value in one case and none in the
other, and is an error:

```tw fragment
x := if c { 1 }                      // error: add an `else`
println("${if c { 1 }}")             // error
fn f(c: Bool) { if c { 1 } }         // error: this is the result of `f`
fn g(c: Bool) Void { if c { 1 } }    // fine: the value is dropped
if c { 1 }                           // fine
y := if c { println("a") }           // fine: `Void` in both cases
```

A `cond` without a last arm `_ => ...` follows the same rule.

### `case`

The arms must take every value, or it is a compile-time error that names an example of what is
missing. This also holds for a `case` whose value is not used. Patterns nest, and what counts is all
arms together:

```tw
type Shape = { Circle(Float), Unit }

fn describe(s: Shape?, big: Bool) String {
  case (s, big) {
    (.Some(.Circle(_)), true) => "a big circle",
    (.Some(.Circle(_)), false) => "a circle",
    (.Some(.Unit), _) => "a unit",
    (.None, _) => "nothing",
  }
}
```

Without the arm for `(.None, _)`, or with only `.Some(.Circle(_))` for `.Some`, this is an error.
Enums, `Bool` and tuples can be complete without a `_` arm. `Int`, `String` and `Byte` have too many
values for that, so they need `_` or a name, also inside of other patterns. A `Float` can be bound but
not compared with a literal. A variant with a payload of type `Never` needs no arm. If the patterns
combine in too many ways to check, the compiler says so and asks for a `_` arm.

A number in a pattern can be negative, also inside of other patterns:

```tw
fn direction(step: Int?) String {
  case step {
    .Some(-1) => "back",
    .Some(1) => "on",
    .Some(_) => "a jump",
    .None => "nowhere",
  }
}
```

`-` stands only before a number there. The smallest `Int`, `-9223372036854775808`, is a pattern like the others,
and `-0x10` is the same pattern as `-16`.

**Several patterns in one arm** have `|` between them. The arm is taken if one of them fits:

```tw
type Shape = { Circle(Float), Ball(Float), Rect(Float, Float), Dot }

fn describe(shape: Shape) String {
  case shape {
    .Circle(r) | .Ball(r) => "radius ${r}",
    .Rect(_, _) | .Dot => "no radius",
  }
}

fn days(month: Int) Int {
  case month {
    4 | 6 | 9 | 11 => 30,
    2 => 28,
    _ => 31,
  }
}
```

* All of them bind the same names, each with the same type. A name can come from another place in each, as in
  `.Rect(_, x) | .Circle(x)`. If only some of them could bind a name, write `_` there, or an arm of its own.
* This works in every place inside of a pattern: `.Some(.Red | .Blue)`, `(.Red | .Blue, n)`, `.Ok(1 | 2)`. `|` binds less than
  everything else in a pattern, and there are no parentheses only for grouping.
* For completeness each alternative counts as an arm. One that can match nothing, because of the patterns before it, is an
  error like such an arm. So `.Dot | _` is allowed, and `_ | .Dot` is not.
* They are tried from left to right, and the first one that fits binds the names. Matching runs no code, so this can only be seen where two
  alternatives fit the same value and take a name from different places: for `(1, 2)`, the pattern `(x, 2) | (1, x)` gives `x`
  the value 1.
* `|` is an infix operator at a line break too, so the next line can start with it. It does not stand before the first
  pattern. `twk fmt` fills the lines:

```tw fragment
case token {
  .Plus | .Minus | .Star | .Slash | .Percent | .Ampersand | .Caret | .ShiftLeft | .ShiftRight
    | .Less | .Greater => .Operator,
  _ => .Other,
}
```

* Only the arms of a `case` have alternatives. A variable, a loop and the parameters of a closure take every value with one pattern.

Arm bodies are normally expressions; terminal control flow may be written without an
extra block:

```tw fragment
case opt {
  .Some(v) => v,
  .None => return 0,
}
```

Use a block for multi-statement or non-terminal arms.

As with `if`, the arms have the same type, unless the value is not used (§7.10).

### `cond`

Multi-way conditional; the first arm whose boolean condition is `true` wins, with
`_` as default. Without a `_` arm there is no value when nothing matches, as with an `if`
without `else`. So where the value is used, a `_` arm is required, unless all arms are `Void`.
`return`/`break`/`continue` are allowed as terminal arm bodies; use a block for multi-statement
bodies. `cond` nests. The arms have the same type, unless the value is not used (§7.10).

```tw fragment
result := cond {
  x < 0 => "negative",
  x == 0 => "zero",
  _ => "big",
}
```

### Loops

All `for` loops are statements returning `Void`:

```tw fragment
for condition { body }
for x in coll { body }
for x, i in coll { body }
for (x, y) in coll { body }       // destructure a tuple element
for (x, y), i in coll { body }    // destructured element + index
```

The `(x, y)` binder destructures a tuple-valued element in place; it is
syntactically distinct from the two-identifier `x, i` form (element +
index) — see §13.7 ("Binding-position destructuring") for the binder syntax
and the irrefutability rule.

<a id="iterable-collections"></a>**Iterable collections.** `for x in coll` (and
`collect`, below) support these types, with type-directed lowering:

* `Vector<T>` — indexed loop over the length.
* `String` — indexed loop over UTF-8 bytes (`str[i]` yields `Byte`).
* `Range` — integer loop over the bounds.
* `Dict<K,V>` — iteration over key–value pairs.
* `Iterator<T>` — the values that repeated `Iterator.next` calls give (see [docs/design/iterator.md](design/iterator.md)).
* Any type that satisfies an **access contract** (§10.1), and any type parameter with such
  a bound. With `IndexRead<E>` the loop calls `len()` once and then `at(i)` for each index,
  otherwise it goes through the `iter()` of `IntoIterator<E>`. Library types are iterated
  this way too: `Set<K>` in insertion order, `Channel<T>` until the channel is closed (§15),
  `View<C>` and the views of `@std.buffer`.

Any other value in `for x in coll` is a compile-time error.

`coll` is evaluated once, before the first iteration: if the body rebinds a variable that
`coll` names, the loop goes on over the old value.

**Indexed form.** `i: Int` starts at 0 and increments each iteration. For `Dict<K,V>`, the
second name is the value of the key instead.

**User extensions.** To make a custom type iterable, give it `len` and `at`, or an `iter` that
returns an `Iterator<T>` via `Iterator.unfold` (see [docs/design/iterator.md](design/iterator.md)).
For more than one way to iterate, write functions that return an `Iterator<T>`.

### `collect` comprehension

```tw fragment
xs := collect x in range(10) { x * x }
ys := collect x, i in range(10) { x + i }
zs := collect n < 10 { n }              // conditional (while) form
ws := collect (x, y) in pairs { x + y }        // destructure a tuple element
vs := collect (x, y), i in pairs { x + y + i } // destructured element + index
```

* Produces `Vector<T>`; the element type is the body expression's type, and all
  iterations must unify.
* Works with the same [iterable collections](#iterable-collections) as `for`, plus
  a conditional `collect condition { body }` form (`condition: Bool`, evaluated
  like a `while`).
* The two-binder form `collect x, i in coll` is supported for `Vector<T>`,
  `String`, `Range`, `Dict<K,V>`, `Set<K>`, and `Iterator<T>`. For `Dict<K,V>`,
  the binders are key `K` and value `V`; for `String`, `x: Byte`.
* The `(x, y)` element binder destructures a tuple-valued element, with the
  same syntax and irrefutability rule as `for` (see §13.7, "Binding-position
  destructuring").
* `continue` skips emission; `break` ends early and returns the partial vector.
* A body of type `Void` is an error (collect expects a value to push).

### Diverging branches

Some paths do not complete normally: `return expr`, `break`, `continue`, `error("message")`, and
infinite loops. The value of a `return` starts on the same line (see [lines and
statements](#lines-and-statements)). `return`/`break`/`continue` are statements, accepted
directly as `case`/`cond` arm bodies (branch positions); elsewhere use a block when a statement
is needed in expression position. When type-checking a multi-branch expression, branches that do
not complete normally do not contribute to its type:

```tw fragment
x := case opt {
  .Some(v) => v,
  .None => return {},   // never completes; type comes from .Some
}
```

The same holds outside branches. An expression that never completes may stand wherever
an expression may, and fits any type:

```tw fragment
total := add(first(), { return 0 }, last())   // first() runs, add and last() do not
```

* Operands evaluated before it still run, in order, and so do pending defers (except
  after a trap). Nothing that would be evaluated after it runs.
* If every branch of an `if` with an `else`, a `cond` with a `_` arm, or a `case` never
  completes, neither does the whole expression.
* Where `Never` is expected, only an expression that never completes fits. So
  `fn f() Never { 5 }` is a type error, as is a body that can run to its end.
* `for true { ... }` is an infinite loop if no `break` in its body belongs to it. Other
  conditions are not evaluated. If evaluating the condition of a `for` or `collect`
  itself never completes, neither does the loop.
* A function value whose calls never return can be used where a function with the same
  parameters and any result type is expected. The reverse is a type error. Inside another
  type the two stay different: `Vector<fn() Never>` is not `Vector<fn() Int>`.
* A variable that is bound to such a function without a type annotation, and bound again
  later, can hold functions that do return. All its bindings and uses then share one
  result type. The same goes for a record field, an element or any other place whose type
  is inferred. If `Never` is written, as in `g: fn(Int) Never = stop`, it is kept.
* Outside an annotation, the result type of such a function is open inside another type:
  in `hs := [fn() { error("no") }]` the uses of `hs` decide it. It makes no difference
  whether `hs` is at top level or in a function, or whether the uses come first. If
  nothing in the module decides it, it is `Void`, so another module sees a
  `Vector<fn() Void>`. Annotate the value to export it with another type.
* `Never` can be a type argument, written or inferred. No value of it can exist, so a
  `Vector<Never>` is always empty and a `Result<Int, Never>` is always `.Ok`. `Never`
  satisfies `Stringify`, `Eq` and `Ord`.
* A condition that is known at compile time, such as `if true { ... }`, is checked like
  any other and never changes what a program means.
* The condition of a `for` or `collect` is not part of its body: a `break` or `continue`
  in the condition belongs to the loop around it.

```tw fragment
handler := fn(n: Int) { error("no handler") }
if ready { handler = fn(n: Int) { n + 1 } }   // handler: fn(Int) Int
```

### `defer`

`defer expr` schedules an expression to run when the **enclosing block** exits. It
is a statement and produces no value; the deferred result is dropped (§7.10). `twk lint` accepts
that also for a `Result` or `Option`.

```tw fragment
fn write_file(path: String, data: String) !IoError {
  f := try open(path)
  defer { close(f) }      // runs however write_file exits (except trap)
  write(f, data)
}
```

* **Scope:** tied to the nearest enclosing `{ ... }`, not the function. A `defer`
  in a loop body runs at the end of each iteration (and on `break`). At module
  scope, the top-level initialization sequence acts as an implicit enclosing
  block, so its defers run when that sequence completes, before the next module starts.
* **Ordering:** multiple defers in a block run LIFO.
* **Capture:** variables are captured by value at declaration time (like closures). So a
  deferred expression cannot rebind a variable that is bound outside of it (§7.7).
* **No way out:** the other defers still have to run, so nothing in a deferred expression can leave it. `try`, `return`, and a
  `break` or `continue` for a loop around it are compile errors there. A loop in it is left as usual, and a
  function or closure in it has its own result. To handle an error, use `case` or call a function.
* **Triggers:** normal completion, `return` (unwinds all enclosing blocks),
  `break`, `continue`, and a `try` that meets an error, also one that ends the program (§6).
* **Does not trigger on traps** (`error()`, OOB, division by zero) — no cleanup is
  possible — and not when `proc.exit` ends the program, in whatever function or task.

> **Implementation note:** `defer` desugars at the CFG level via edge insertion —
> zero runtime overhead. See [docs/design/defer.md](design/defer.md).

---

## 13. Built-in Collections and Types

This section covers the *language-level* semantics of the built-in types — their
model, the syntax and desugarings they participate in, and their type
constraints. The full method surface (signatures, complexities, the derived
combinators like `map`/`filter`/`fold`) lives in [docs/API.md](API.md).

### 13.1 Vector

Vectors are **immutable** persistent sequences with structural sharing —
Clojure's `PersistentVector` lineage: a 32-way bit-partitioned trie with a tail
buffer, giving O(log₃₂ n) indexing and O(1) amortized append.

* `vec[i]` — 0-based indexing, traps on out-of-bounds.
* `vec[a..b]` — range-slice sugar for `vec.slice(a, b)`, the half-open `[a, b)`
  subvector. The index must be a literal range; it is backed by the `Sliceable`
  contract (§10.1), so the same `c[a..b]` form works on `String` and `View<C>`.
* `vec[i] = value` — unsafe index write (traps OOB); desugars to
  `vec = Vector.set_unsafe(vec, i, value)`.

Vector literals require the element type to be determinable from context, and all
elements must share a type:

```tw
[1, 2, 3]              // Vector<Int>
xs: Vector<Int> = []   // empty vector requires an annotation
```

### 13.2 String

Strings are **immutable** and always valid UTF-8. `str.len()` is the UTF-8 byte
length, and `str[i]` returns a `Byte` at byte offset `i` (0-based, traps OOB).
`str[a..b]` slices a byte range via the `Sliceable` contract. Prefer string
interpolation (§11) for assembly. Byte offsets that split a UTF-8 scalar trap.

### 13.3 Range

`range(n)` (`0..n`), `range_from(a, b)` (`[a, b)`), and `range_step(a, b, step)`
produce `Range` values, consumed by `for` and `collect` (§12).

### 13.4 Dict

Dicts are **immutable** persistent hash maps with structural sharing — a HAMT
(hash array mapped trie), the structure behind Clojure's `PersistentHashMap`,
giving O(log₃₂ n) get/set/has.

* **Key constraint:** `K` must be `Int`, `String`, or `Byte` — a compiler-known
  closed set. `Bool` keys are excluded (a two-entry dict should be a record).
  Another type is a compile error, also where only the use of a generic function
  tells the type.
* `m[k]` reads a key, returning `V?`; `m[k] = v` desugars to `m = Dict.set(m, k, v)`.
* **Order:** iteration (via `for`, `collect`, `Dict.keys`) is first-insertion
  order — updating an existing key keeps its position, removing a key preserves
  the relative order of the rest, and remove-then-reinsert appends at the end.

### 13.5 Set

Sets are **immutable** persistent collections of unique elements, backed by
`Dict<K, Void>` — so the same key constraint applies (`K` is `Int`, `String`, or
`Byte`) and elements iterate in **first-insertion order**. `==`/`!=` compare by
membership, so insertion order does not affect equality. `Set<K>` participates in
`for` and `collect` (§12).

### 13.6 Cell (explicit mutable state)

`Cell<T>` is an opaque, mutate-in-place container for explicit shared state (one
of the two mutable reference types, alongside `@std.buffer`'s `Buffer`; see §2).
If multiple names refer to the same cell, an update through one is visible through
all of them. `==` compares cells by identity, not by content. A `Cell` does **not**
change update-sugar semantics — `x.y = v`, `arr[i] = v`, and `m[k] = v` still
rebuild-and-rebind. The operations (`Cell.new`/`get`/`set`/`update`) are in
[docs/API.md](API.md).

A cell can be shared between tasks (§15). `get` and `set` read and write the whole
value. `update(f)` replaces the value by `f(value)` in one step, and returns the value
that it stored. If another task changed the cell meanwhile, `f` is called again with
the new value. **So `f` can run more than once**, and should only calculate: output,
waiting, or a change to another cell or a buffer would happen again each time. **Keep it
short:** if others change the cell all the time, a function that takes long can be too late
again and again. For long work let one task own the data and send it requests. A `get`
followed by a `set` is two steps, and a change between them is lost. There is no step
over two cells. What has to change together goes into one record in one cell.

The function that `update` calls must not change the same cell, with `set` or with
another `update`. That is a runtime error, also if the change is in a function that
it calls, or in the update of another cell. Otherwise one of the two changes would
be lost. The function may read the cell, which still has the old value. `twk lint`
reports a change that stands in the function itself.

```tw
total := Cell.new(1)
total.update(fn(n) {
  total.set(5)      // runtime error: the function changes the cell that it is called for
  n + 1
})
```

### 13.7 Tuples

Tuples are **immutable** positional groupings for lightweight multi-return — the
sanctioned exception to the otherwise-nominal "name your data" model (§4). Use
them for genuinely positional, short-lived groups; values whose fields have
meaningful names (coordinates, colors, parser state) want a record.

* **Literal:** `(a, b)`, `(a, b, c)`, `(a, b, c, d)`. A top-level comma makes a
  tuple; a single parenthesized expression `(a)` stays grouping, and `()` is not
  a value (use `{}` / `Void`).
* **Type:** `(A, B)` … `(A, B, C, D)`. The `?`/`!E` postfixes wrap the whole
  tuple: `(A, B)?` is `Option<(A, B)>` and `(A, B)!E` is `Result<(A, B), E>`.
* **Access:** `t._0` … `t._3`, positional and 0-indexed (matching vectors and
  strings).
* **Arity is 2–4.** There are no 1-tuples and no unit tuple; past four elements,
  use a record.
* **Destructuring:** `case` arms can match tuple patterns — `(x, y)`,
  `(x, y, z)`, `(w, x, y, z)` — with the same arity of 2–4 and full nesting
  (a tuple pattern's sub-patterns can themselves be tuple, enum, literal, or
  binding patterns, and several of them with `|` between them). No `_` arm is needed if the arms take all values (§12). `(a, b) :=` bindings, `for`/`collect` element binders
  and the parameters of closures also destructure tuples, restricted to irrefutable patterns — see
  "Binding-position destructuring" below. `(a, b) = expr` gives existing variables new
  values — see "Tuple rebinding".

Tuples desugar to compiler-known nominal records `Tuple2`/`Tuple3`/`Tuple4`
(fields `_0.._3`); the names are reserved and never written directly. Being
records, they get conditional structural `==`/`!=` for free when their elements
satisfy `Eq`, plus `compare` (`Ord`, lexicographic by position) and `to_string`
(`Stringify`, rendering `(a, b)`) when their elements satisfy those contracts.

```tw
divmod := fn(a: Int, b: Int) (Int, Int) { (a / b, a % b) }
qr := divmod(17, 5)
qr._0   // 3
qr._1   // 2
```

Tuple patterns in `case` arms bind their elements directly, without `._N`
access:

```tw
describe := fn(p: (Int, Int)) String {
  case p {
    (0, 0) => "origin",
    (x, 0) => "on the x-axis at ${x}",
    (x, y) => "(${x}, ${y})",
  }
}
```

#### Binding-position destructuring

Beyond `case`, tuple patterns can also appear as the binder in a `let`
declaration, as the element binder of `for`/`collect`, and as a parameter of a closure:

```tw fragment
(q, r) := divmod(17, 5)                 // inferred
(q, r): (Int, Int) = divmod(17, 5)      // annotated (must match divmod's return type)

pairs := [(1, 2), (3, 4)]               // Vector<(Int, Int)>
for (x, y) in pairs { println(x + y) }
for (x, y), i in pairs { println(i) }             // element + index

collect (x, y) in pairs { x + y }
collect (x, y), i in pairs { x + y + i }

pairs.map(fn((x, y)) { x + y })
pairs.fold(0, fn(sum, (x, y): (Int, Int)) { sum + x * y })
```

Patterns nest and allow `_` wildcards, the same as inside a tuple:

```tw fragment
((a, b), c) := ((1, 2), 3)   // a = 1, b = 2, c = 3
(_, total) := stats          // binds only the second element
(_, _) := call_for_effect()  // evaluates the RHS, binds nothing
```

A closure with such a parameter means the same as one that takes the tuple apart in its first line:
`fn((x, y)) { x + y }` is `fn(p) { (x, y) := p  x + y }`. It still has one parameter, so its type is
`fn((Int, Int)) Int`, and a function with two parameters does not fit in its place. Functions with a name do not
have such parameters.

Two rules apply to every binding-position tuple pattern:

* **Single evaluation.** The right-hand side (or, for `for`/`collect`, the
  iterated element) is evaluated exactly once and then projected — a
  side-effecting or expensive expression runs a single time regardless of
  arity or nesting.
* **Irrefutable only.** A binder may use only identifiers, `_`, and nested
  tuples. A refutable sub-pattern — a variant (`.Some(x)`), qualified variant,
  or literal — and alternatives (`a | b`) anywhere in the binder are a **compile-time error**; use `case`
  instead.

These forms don't (yet) support `pub` (a module-level tuple-pattern `let` is
always non-`pub`; `pub (a, b) := expr` is a parse error — export the individual names with separate `pub` bindings instead).

#### Tuple rebinding

`(a, b) = expr` rebinds several existing variables at once:

```tw fragment
(a, b) = (b, a)              // swap
(rest, digit) = divmod(rest, 10)
((a, _), b) = ((3, 0), 4)
```

* The right-hand side is evaluated once, and completely, before any variable
  changes.
* The left side has names, `_` and nested tuples. A field or an element
  (`(p.x, b) = ..`) is an error, and so is a name that appears twice.
* Every name is an existing variable, and the rules for `name = expr` hold for
  each: its type stays the same, and a variable from outside of the function,
  an imported name and a `pub` name cannot be rebound. `(a, b) :=` is the form
  for new variables; one tuple cannot mix the two.
* Like any rebinding, it is an expression of type `Void`.

---

## 14. Type System and Checking

### Type system

Rank-1 polymorphic (Damas–Milner): unification-based, principal types, no
higher-ranked quantification, and no general trait/typeclass constraints. The
built-in contracts (§10.1) provide the only named bounds, for syntax-level
behavior.

### Bidirectional checking

Most expressions **synthesize** a type bottom-up (classic HM); certain expressions
are **checked** against an expected type from context:

* **Short forms** — variant literals (`.Dot`, `.Circle(1.0)`) and anonymous record
  literals (`.{ ... }`) do not name their type, so the context has to give it (below).
* **Annotated bindings** (`x: T = e`) — `e` is checked against `T`.
* **Function arguments** — checked against the declared parameter type.
* **Closures** — where a function type is expected, a closure must have the same number
  of parameters.
* **Integer/character literals in `Byte` context** — a literal is accepted as
  `Byte` only when a `Byte` is expected and the value is in `0..255`. A `Byte` is
  also expected where another part of the same expression is one (below).

### Short forms

The type of a short form is the one that its place expects: an annotation, a parameter
or field type, a declared result type. Where nothing is expected, the parts of an
expression that must have the same type give it to each other. One part that names the
type is enough, in any position and at any depth:

```tw fragment
xs := [.Rect(2.0, 3.0), Shape.Circle(1.0)]          // Vector<Shape>
ps := [Point.{ x: 1, y: 2 }, .{ x: 3, y: 4 }]       // Vector<Point>
s := if big { .Circle(9.0) } else { Shape.Dot }     // Shape
ys := [[.Dot], [Shape.Dot]]                         // Vector<Vector<Shape>>
os := [.None, .Some(.Dot), Option.Some(Shape.Dot)]  // Vector<Shape?>
.Dot == s
```

Such parts are the elements of a vector literal, the branches of `if`, `case` and
`cond`, both operands of a comparison, arguments whose parameters share a type
parameter, and the results of a function without a result annotation. A part that never
completes (§12) gives no type.

The body of a function with type parameters has to tell the type of a short form in its
result; a use does not:

```tw fragment
fn some<A>(x: A) { if big { Option.Some(x) } else { .None } }  // gives A?
fn none<A>(x: A) { .None }                                     // error: name the type
```

An integer or character literal follows the same rule. It is a `Byte` if one of the other
parts is, wherever that part stands, and an `Int` otherwise:

```tw fragment
b := "a"[0]
xs := [1, b, 2]                       // Vector<Byte>
c := if big { 0 } else { b }          // Byte
os := [.Some(1), Option.Some(b)]      // Vector<Byte?>
ys := [300, b]                        // error: 300 is not in 0..255
zs := [n, b]                          // error for an `n: Int`, which is no literal
```

The operands of a comparison are the exception: an `Int` can be compared with a `Byte`, so
in `300 == b` the literal stays an `Int`.

The whole expression has to give the type; a later statement does not. `xs := [.Dot]` is
an error: name the type of an element, or annotate the binding. In the same way, `xs := []`
followed by `xs = .append(1)` makes a `Vector<Int>`, and a `Byte` cannot be added to it.
The results of a function without a written result type are the exception, since they must
all have the same type. Once `xs := []` is given as a result by `return xs`, the `1` in
`xs = .append(1)` waits for the other results, and a later `return [b]` makes it a `Byte`.

A closure parameter without a type can have the type of a literal around the closure. The
literal stays undecided in the body, so `bytes.fold(0, fn(acc, x) { x })` gives a `Byte`. A
method call on the parameter and a `case` on it need its type at once, and so does an integer
pattern for a part of it, as in `(0, y)`. If nothing before them made the literal a `Byte`, it
is an `Int`:

```tw fragment
fn both<T>(x: T, f: fn(T) T, y: T) Vector<T> { [f(x), y] }
both(1, fn(a) { a }, b)               // Vector<Byte>
both(1, fn(a) { a.abs() }, b)         // error: `a` is an `Int`
both((0, 1), fn(a) { case a { (0, y) => (y, y), _ => a } }, (b, b))  // error: the 0 is an `Int`
```

The base of an index, a field access or a method call is an expression of its own, so
`[.Dot][0] == s` is an error too. In a closure or a function, a short form that is compared
with a value of unknown type waits for that type like the operator (§8.1).

### Generalization

1. **`fn` declarations are generalized** — signature type variables are
   universally quantified (`fn id<A>(x: A) A { x }`).
   Without a result annotation the result type comes from the body alone, never from a
   use. A part that the body leaves open becomes a further type parameter, so each use
   chooses it: `fn new_stack() { [] }` is `fn new_stack<T>() Vector<T>`. The order of
   declarations does not matter, also among functions that call each other. A result
   that comes only from such calls is `Never` (§12). The functions can also be in
   modules that import each other. A type that would have to contain itself is an error.
   Functions that call each other need annotations if their type gets very large.
   An open part that belongs to a top-level value, as in `top := []` with
   `fn all() { top }`, stays one type for all uses. The body cannot print or compare an
   open part, because its type is not known there.
   Type parameters can be declared in any order, also if the bound of one names another:
   `fn f<D: IndexRead<Int>, C: IndexRead<D>>(c: C)` is the same as with `C` first.
   Each use has to tell all type parameters, and nobody can write them at the call. So a use of
   `fn make<T>() Int { xs: Vector<T> = [] xs.len() }` is an error: only its body has `T`.
2. **`:=` bindings are monomorphic** — after `f := id`, `f` has one type for all uses, and
   the uses can tell it. It is an error only if none does; annotate (`f: fn(Int) Int = id`)
   or use `fn`.
3. **Annotated bindings** (`x: T = e`) use the annotation directly, no
   generalization.

Capabilities are ordinary values and participate in normal inference with no
special rules. String interpolation is checked by proving the interpolated
expression satisfies `Stringify`.

A generic function or type must not lead back to itself with an ever larger type argument. With
`fn f<T>(x: T) { f([x]) }` there would be no end of types to compile it for. A type like that is an
error where it is declared, a function if the program uses it.

### Numeric operators and promotion

Arithmetic (`+`, `-`, `*`, `/`, `%`):

* `Int × Int -> Int`
* `Byte × Byte -> Int`, `Int × Byte -> Int`, `Byte × Int -> Int`
* `Float × Float -> Float`
* unary `-`: `Int -> Int`, `Byte -> Int`, `Float -> Float`

For two values of another type, `a + b` means `a.concat(b)`. It puts strings and vectors together, and
works on every type that satisfies the contract `Concat` (§10), also on a type parameter with that bound.
Both operands have the same type, and no value is converted: `"a" + 1` is an error, and `"a${1}"` is the
way to write it. `a` is evaluated before `b`. The other operators of this list are only for numbers.

An `Int` has 64 bits. A result of `+`, `-`, `*` or unary `-` that does not fit **traps**, and the
message has both operands: ``9223372036854775807 + 1 does not fit an `Int` ``. Negating the smallest
`Int` is `0` minus it. This is so in every build, for constants, and if nobody uses the result.
Nothing that the program does before it is left out. A program that wants only the lowest 64 bits says
so, with `wrapping_add`, `wrapping_sub` and `wrapping_mul`, and one that wants to know whether
a result fits asks with `checked_add`, `checked_sub` and `checked_mul`.

`Int` division truncates toward zero, and `%` gives the remainder of that
division, which has the sign of the left operand: `-7 / 2 == -3` and `-7 % 2 == -1`. Both
trap if the right operand is `0`. The smallest `Int` divided by `-1` does not fit an `Int`,
so `/` traps, and `%` gives `0`. The same rules hold for constants.

`Float` arithmetic follows IEEE 754 and never traps. `%` gives the exact remainder of the
truncated division, like `fmod` in C. It has the sign of the left operand, also if it is
zero: `-6.0 % 3.0` is `-0.0`. A finite `x % y` with an infinite `y` is `x`. The result is
NaN if the left operand is infinite, the right one is zero, or either is NaN.

Bitwise (`&`, `|`, `^`, `<<`, `>>`, unary `~`) accept `Int` and `Byte`; `Byte`
operands are widened to their non-negative `Int` value (`0..255`) first, and the
result is always `Int`. Example: for `Byte` `b == 255`, `~b == ~255 == -256`.
They work on the 64 bits and never trap: what `<<` moves out of them is lost.
Shifts use 64-bit masked counts — the effective count is the low 6 bits of the
right operand (`right & 63`), including when negative; `>>` is arithmetic
(sign-preserving).

There is **no** implicit narrowing from `Int` to `Byte` (use `Byte.from_int`); the
only exception is contextual typing of integer/character literals in a `Byte`
position (`0..255`), as described above. There is no implicit mixing between
`Byte`/`Int` and `Float`.
Comparison operators require both operands to have the same type, or to be an `Int` and a
`Byte`, and yield `Bool`.

Operator precedence (tight to loose):

1. unary (`-`, `!`, `~`, `try`)
2. multiplicative (`*`, `/`, `%`)
3. additive (`+`, `-`)
4. shift (`<<`, `>>`)
5. comparison (`<`, `<=`, `>`, `>=`)
6. equality (`==`, `!=`)
7. bitwise and (`&`)
8. bitwise xor (`^`)
9. bitwise or (`|`)
10. logical and (`and`)
11. logical or (`or`)
12. assignment (`=`)

Because equality binds tighter than the bitwise operators, `x & mask == 0` parses
as `x & (mask == 0)`; write bit tests with explicit parentheses: `(x & mask) == 0`.

---

## 15. Concurrency

Twinkle provides concurrency through two compiler-recognized prelude types,
`Task<T>` and `Channel<T>`. Tasks may run at the same time on several cores, or
take turns on one. **A program must not rely on either.** Native programs use
several cores, Wasm programs use one. Full signatures are in [docs/API.md](API.md).

What holds everywhere:

* Values cannot change, so every task can use any value without a lock and never
  sees one half-made.
* What a task did before it sent a value, stored it in a cell or ended is visible
  to the task that received the value, read it from the cell or awaited the result.
* Values that one task sends into a channel are received in the order in which they
  were sent. Between tasks there is no order, except the one they make by waiting
  for each other.
* One call of `println` prints its text and the line break in one piece. Lines of
  different tasks may come in any order.
* An `await`, a send or a receive that does not have to wait may go on without
  giving others a turn.

What does not hold:

* Another task may run between any two operations, also where nothing waits.
  `if c.get() == 0 { c.set(1) }` can happen in two tasks at once. Use
  `c.update(..)` (§13.6), or let one task own the data and send it requests.
* A loop that waits for another task by looking at a cell may never end: where tasks
  take turns, the others never get one. Wait with a channel or `await`. If it has to
  be a loop, call `Task.yield()` in it.
* `Task.yield()` does not mean that all others have run when it returns, or that any
  of them has come to a certain place.
* Which tasks run first, and how long, is not defined, and can differ each time.
* A call into the system or of a C function that waits by itself, as opening or reading
  a named pipe does, can hold up the others: on Wasm all of them, and in native programs
  when as many tasks are in such calls as there are processors. If the call can only end
  after another task has done something, the program can wait for ever, and this is not
  reported as a deadlock. Time, standard input, connections and `proc.run` do not
  count: there only the task waits.

An error at the top level, or `proc.exit` there, ends the program at once, also in
the middle of what other tasks do.

### Tasks

`Task<T>` is a handle to a computation:

* `Task.spawn(f: fn() T) Task<T>` — start `f` as a task and return a handle.
* `Task.await(t: Task<T>) T` — suspend the current task until `t` completes, then
  return its result; a task failure propagates as a trap.
* `Task.try_await(t: Task<T>) Result<T, String>` — suspend until `t` completes,
  returning `.Ok(value)` on success or `.Err(message)` if the task failed. This
  catches every failure raised within the spawned task, including `error(...)`,
  out-of-bounds panics, and native WebAssembly traps. The error contains the
  plain trap message rather than a rendered source-mapped trace. This recovery
  boundary is specific to spawned tasks; traps remain uncatchable within the
  task's own control flow.
* `Task.parallelism() Int` — how many tasks can really run at once: the number of
  threads that a native program has for its tasks, and 1 on Wasm, whatever the host
  is. It is at least 1, and stays the same while a program runs. To ask starts
  nothing. What a program calculates must not depend on it, only how it divides the
  work.
* `Task.yield() Void` — give other tasks a turn, if any of them can go on. Input,
  connections and time are looked after as well.

`proc.exit(code)` is not a failure of a task. It ends the whole program with this exit code,
whichever task calls it, and whether others wait for that task with `await`, with `try_await` or not
at all. What was printed before the call is written. Other tasks do not get to finish, and no
`defer` runs. If tasks on several threads call it at the same time, the first call counts. A task that
only wants to end itself returns.

### Channels

`Channel<T>` is a typed channel for passing values between tasks:

* `Channel.new() Channel<T>` — unbuffered rendezvous channel (a send and a receive
  hand off directly).
* `Channel.bounded(capacity: Int) Channel<T>` — buffered channel with a fixed
  positive capacity.
* `ch.send(value) Result<Void, SendError>` — send, suspending under
  backpressure; returns `.Err(.Closed)` if the channel closes before delivery.
  `SendError` is the nullary enum `{ Closed }`. The caller retains the immutable
  input value, and an error guarantees it was not delivered.
* `ch.recv() T?` — receive the next value, or `.None` once the channel is closed
  and drained.
* `ch.close() Void` — close the channel (closing an already-closed channel is a
  no-op).

A channel is iterable: `for value in ch { ... }` receives values until the channel
is closed and drained (§12).

---

## 16. Naming Conventions

Twinkle enforces naming conventions **at the parser level** — they are hard syntax
rules, not style lint. The parser uses the **first character** of an identifier to
decide what it can mean, so the wrong case changes how code parses (or makes it a
parse error).

**The rule:** an identifier that starts with an **uppercase** letter is a type or
an enum variant; **everything else starts lowercase**. Extern namespaces are the
exception — they may use either case (e.g. `Math` or `console`).

| Thing | Convention | Example |
|---|---|---|
| Types | `PascalCase` | `Point`, `Option`, `HttpRequest` |
| Enum variants | `PascalCase` | `None`, `Ok`, `SomeName` |
| Extern namespaces | `PascalCase` or `snake_case` | `Math`, `console` |
| Functions | `snake_case` | `parse_int`, `to_string` |
| Variables & module globals | `snake_case` | `result`, `max_retries` |
| Record fields | `snake_case` | `x`, `created_at` |
| Module identifiers | `snake_case` | `math`, `http_client` |

There is **no** `SCREAMING_SNAKE_CASE` for constants: a module global is an ordinary
value binding, so `max_retries := 5` is legal but `MAX_RETRIES := 5` is a parse
error, which proposes `max_retries`. (A host object bound with
`extern Math { ... }` may be `PascalCase`, but the Twinkle *values* it exports are
still bound to lowercase names, e.g. `pub pi := 3.14159`.)

The rule holds where a name is made: in a declaration, for a type parameter, a parameter, the
variables of a loop, and for the name after `as` in an import. The name of anything but a type or a
variant can also start with an underscore.

### Parser disambiguation

The uppercase/lowercase split lets the parser resolve constructor-vs-field
ambiguity by first character.

**Prefix position** (start of an expression):

* `.Foo` → variant literal (`Foo` must be uppercase, else a parse error).
* `Foo` → start of a qualified constructor path; further uppercase `.Bar` segments
  are consumed greedily until a lowercase segment or a non-identifier token
  (`Result.Ok(1)`, `http.Header.ContentType`).

**Postfix position** (`expr.name`):

* `.foo` → field access or method call (lowercase); stays postfix even across a
  newline, so multiline method chains work.
* `.Foo` on the **same line**, not followed by another `.` → parse error (a variant
  name never terminates a postfix chain).
* `.Foo.` on the same line, as an intermediate qualifier → allowed
  (`pt.Point.{ x: 1 }`).
* `.{ ... }` on the same line → a record of the type named before it. After anything that
  is not a name, it starts a new statement.

What these mean at the start of a line is part of the rule for [lines and
statements](#lines-and-statements).
