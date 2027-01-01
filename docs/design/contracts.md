# Contracts

Twinkle uses **contracts** to name required method shapes for generic constraints
and selected syntax hooks.

A type **satisfies** a contract through Twinkle's existing inherent method
resolution. Twinkle does not use separate impl blocks, instance search, or a
second method-dispatch system for contracts.

This document supersedes the earlier syntax-hook-only direction by expanding
the same core idea into lightweight constrained polymorphism.

---

## Why This Exists

Twinkle wants pleasant, low-ceremony generic programming without taking on the
full complexity of a trait or interface system.

In particular, Twinkle wants to support code like:

```tw
fn to_string<T: Stringify>(xs: Vector<T>) String {
  body := xs.map(fn(x) { x.to_string() }).join(", ")
  "[${body}]"
}
```

without introducing:

* separate `impl` declarations,
* global instance search,
* coherence/orphan rules,
* dynamic dispatch,
* associated types,
* default methods,
* or multiple competing implementations for the same type.

Twinkle already has a practical mechanism for type-owned behavior: inherent
methods resolved from the static receiver type. Contracts formalize and extend
that mechanism.

---

## Definition

A **contract** is a named set of required inherent method signatures.

A type **satisfies** a contract when those method signatures resolve on the
static type through normal inherent method lookup and match the contract's
required shapes.

Contracts are therefore:

* **named** — reusable in generic bounds and diagnostics,
* **static** — checked during type checking,
* **inherent** — satisfied through existing type/module methods,
* **monomorphized** — no dynamic dispatch is required.

---

## Design Constraints

Contracts are intentionally smaller than traits, interfaces, or typeclasses.

### Twinkle contracts do have

* Named method requirements
* Generic bounds such as `T: Stringify`
* Static checking of required behavior
* Conformance derived from inherent methods
* Compiler-recognized use in selected syntax hooks

### Twinkle contracts do not have

* Separate `impl Contract for Type` blocks
* Global instance lookup
* Import-dependent instance resolution
* Coherence or orphan rules
* Dynamic dispatch through contract values
* Associated types or associated constants
* Default method bodies
* Contract inheritance or supercontracts in MVP
* Multiple implementations of the same contract for one type
* Retroactive conformance for foreign or builtin types outside their defining modules

These restrictions are deliberate. The goal is to enable constrained generic
programming while preserving Twinkle's simple method model.

---

## Satisfaction Model

Contracts are satisfied through the same mechanism Twinkle already uses for
ordinary method calls.

Given a required method such as:

```tw
to_string(self) -> String
```

checking whether a type satisfies `Stringify` means:

1. Determine the static receiver type.
2. Resolve the inherent method through the existing method registry.
3. Instantiate any generics involved.
4. Verify receiver shape, parameter types, and return type.

No separate implementation table is searched.

### Determined conformance

This is the core principle behind Twinkle contracts: **conformance is
*determined*, not searched.**

A contract names a *set* of required inherent methods. Conformance is determined
by the **receiver type**:

* each requirement is found by **name**, resolving to exactly one function per
  type (no overloading, no candidate set, no instance database), and
* any contract type parameters are **functionally determined by the receiver** —
  recovered from whichever requirements mention them and checked for mutual
  consistency under ordinary unification.

Where trait/typeclass systems *search* an instance space (with coherence and
orphan rules to keep that search sane), Twinkle has no space to search: the
receiver determines everything. "Determined" is used here in its standard
functional-dependency sense — *the receiver determines the parameter* — and it is
purely static, with no runtime evidence or dictionary passing.

### Named types

A user-defined type satisfies a contract when its defining module provides the
required inherent methods.

Example:

```tw
type Point = .{ x: Int, y: Int }

fn to_string(p: Point) String {
  "Point(${p.x}, ${p.y})"
}
```

Here `Point` satisfies `Stringify` because `to_string(Point) -> String` is an
inherent method on `Point`.

### Builtin types

Builtin types may satisfy contracts through compiler-registered inherent
methods.

Examples:

* `Int` satisfies `Stringify` via `Int.to_string`
* `Float` satisfies `Stringify` via `Float.to_string`
* `Bool` satisfies `Stringify` via `Bool.to_string`
* `Byte` satisfies `Stringify` via `Byte.to_string`
* `String` satisfies `Stringify` via `String.to_string`

### Conditional satisfaction for builtin generic types

Some builtin generic type constructors may have compiler- or prelude-defined
conditional satisfaction rules.

This allows common container types to participate in generic APIs without
introducing general-purpose blanket impls. The current builtin rules are listed
in [../contracts.md](../contracts.md).

---

## Generic Bounds

A generic type parameter may require one or more contracts.

Example:

```tw
fn debug<T: Stringify>(x: T) String {
  x.to_string()
}
```

Within the function body, the checker may assume that `T` supports the methods
required by `Stringify`.

At each call site, the instantiated type must satisfy the required contracts.
If not, type checking fails at the use site.

Example:

```tw
type User = .{ name: String }

fn to_string(u: User) String { u.name }

ok := debug(User.{ name: "Ada" })
// legal: User satisfies Stringify
```

If a type does not satisfy the contract, the compiler should report that the
instantiated type is missing a required method or has the wrong signature.

### Why explicit bounds matter

Twinkle should not infer hidden method constraints from arbitrary generic bodies.
This is allowed:

```tw
fn show<T: Stringify>(x: T) String {
  x.to_string()
}
```

This is not:

```tw
fn show<T>(x: T) String {
  x.to_string()
}
```

The explicit bound keeps generic APIs honest and exportable.

### Contracts that go by the parts

A record or an enum without a method of its own satisfies `Eq` and `Stringify` if all its parts do. Both work the same way:
the checker proves the contract for each part, a proof that leads back to the same type holds, and a function is
made during monomorphization only for a type that is compared or shown. The type's own method replaces the made one wherever a
value of the type occurs.

They differ for opaque types. `==` tells only whether two values are the same, but a text would show outside of the module what
is in the value. So there is none, in the module itself too: whether a type satisfies a contract never depends on the place.

---

## Contract Catalog

The current builtin contract reference lives in [../contracts.md](../contracts.md).

The language should add new contracts only when they correspond to canonical,
widely useful behavior. Next to the value contracts `Stringify`, `Eq`, `Ord` and `Concat`, the access
contracts give a single general access pattern over `Vector`, `String`, `View` and
user-defined collections:

* `IndexRead<E>` — `len` + indexed read
* `IntoIterator<E>` — iteration through `iter`
* `IndexWrite<E>` — indexed set / append
* `Sliceable` — Self-returning sub-window

The ones with an `<E>` are parameterized, as described below.

---

## Parameterized Contracts

`Stringify`, `Eq`, `Ord`, `Concat` and `Sliceable` are **Self-only**: their required methods
mention only `Self`, `Int`, `Bool`, etc. That is why they need no notion of an
associated element type.

General access (`IndexRead`, `IntoIterator`, `IndexWrite`) needs to name the
**element type a container yields**, which is determined by the container but is
not `Self`. Rather than adding associated types (a non-goal), Twinkle has the
smallest sufficient extension:

* A contract may take **type parameters** — `IndexRead<E>`.
* Satisfaction **binds** them — `Vector<T>` satisfies `IndexRead<T>`; `String`
  satisfies `IndexRead<Byte>`.
* The receiver **determines** the parameter (a **functional dependency `Self →
  E`**): a type satisfies `IndexRead<E>` for *at most one* `E`, so given a concrete
  `Self` the checker recovers `E` with no search and no ambiguity.

This is just *determined conformance* (above) extended with a type parameter: the
parameter is determined by the receiver exactly as the methods are. It delivers
associated-type *behavior* (one element type per container) without associated-type
*machinery* — no projection syntax, no instance search, no dynamic dispatch, and
everything stays monomorphized. It remains consistent with every existing non-goal.

Full design and the contract definitions live in
[../plans/access-contracts.md](../plans/archive/access-contracts.md).

## Syntax Hooks

Contracts may also back selected language surface forms.

String interpolation, comparison operators, `+`, indexing, slicing and loops are
typechecked through contracts. The current mapping is listed in
[../contracts.md](../contracts.md).

Contracts therefore serve two roles:

* generic constraints in ordinary code,
* named method contracts for selected syntax features.

---

## Generic Conditional Satisfaction

Generic user-defined types may satisfy builtin contracts through constrained
inherent methods.

Example:

```tw
type Box<T> = .{ value: T }

fn to_string<T: Stringify>(b: Box<T>) String {
  "Box(${b.value.to_string()})"
}
```

This implies a rule of the form:

* `Box<T>` satisfies `Stringify` when its inherent `to_string` method matches
  the `Stringify` requirement and its own bounds can be satisfied.

This keeps generic user-defined wrappers and containers on equal footing with
builtin generic types.

## User-Defined Contracts

**Decision (2026-12-29): programs cannot declare contracts, and this stays so until a program
needs it.** What the builtin contracts give should be open to every type, though: see
[Equal treatment of user types](#equal-treatment-of-user-types).

### Why not

The reasons are not the cost of compiling or the work in the compiler. A proof is a method
lookup and a unification, whoever declared the contract, and most of the machinery is
generic already. Twinkle stays simple because it has no `impl` blocks, no instance search and
no dynamic dispatch, and contracts of programs could keep to that.

The reason is that no program was found that is better with them. The best candidate was the
JSON that the language server writes. In a sketch, plain functions with a small builder were
simpler than an `Encode` contract:

* Many values cannot encode themselves. A symbol needs the line index of its file, and a method
  `encode(self, out)` has no place for that.
* The types belong to other modules, which would have to know about LSP. Otherwise a second set
  of types is needed, and conversions into it.

This is one case, and a hard one for contracts. It says little about types that belong to the
program and need no context.

So the line is: **records of functions where the caller chooses the behavior, contracts where
syntax needs one obvious answer.**

### What would reopen this

A program whose generic code needs several operations of the types of its caller, where passing
functions gets painful.

### Open questions

These need an answer before contracts of programs are built:

* **Builtin types cannot join.** The user's own records could satisfy a `ToJson`, but not
  `Int`, `String` or `Vector<T>`. Letting the module of a contract supply it for other types
  relaxes "no retroactive conformance". Roc avoids the question for serialization: the builtin
  types have one method that takes the format as an argument, and each format is a type with
  methods of its own.
* **Generic requirements.** That approach needs a contract method with a type parameter of its
  own, as in `encode<F: Format>(self, out: F) F`. Contracts cannot express this today.
* **Equal method names.** If two bounds of a type parameter require a method of the same name,
  the first one is taken. No two builtin contracts do, but this would have to be an error.
* **Requirements without a receiver.** Parsing needs a function selected by the type alone, such
  as `T.parse(input)`. Contracts are described only in terms of methods on a receiver.
* **Accidental conformance.** A type satisfies a contract by having methods with the right names
  and shapes, whether or not its author meant it to, and private methods count. Roc accepts the
  same for its named sets of methods.

### Other languages

* **Gleam** has nothing of the kind and passes functions.
* **Roc** is the closest: a type joins by having the methods, and programs can name a set of them.
* **Swift** declares conformance explicitly, also for types and protocols of other modules. Two
  libraries can then conflict, which it now warns about.
* **OCaml** passes modules explicitly, so nothing is searched and nothing conflicts. Its operators
  do not extend to the types of a program. Records of functions are the small form of this.

## Equal treatment of user types

A type that satisfies a builtin contract gets what the contract backs, whoever defined the type.
`for x in c`, `c[i]`, `c[i] = v` and `c[a..b]` on a value of a user-defined type use its `at` and
`len`, `iter`, `set_at` and `slice`, as they do in a generic function that takes it. No type has a
rule because of its name, except for those that do not go by a contract: `Range`, `Iterator`, and
`Vector`, `String` and `Dict` with their direct reads and writes.

`c[i] = v` on such a value needs only `set_at`. `IndexWrite` also has `append`, for generic code
that grows a collection, but the syntax does not call it, and a grid of fixed size has none. A
bound still means the whole contract, since the body of the function may use all of it.

The builtin contracts stay a list in the compiler. A declaration syntax that only the prelude may
use would give programs nothing.

---

## Relationship to Records of Functions

Records of functions remain an ordinary Twinkle programming technique. They do
not need to be removed from the language.

However, they are no longer the primary answer to canonical shared behavior in
generic APIs.

Use **contracts** when:

* behavior is canonical,
* the behavior naturally belongs to the type,
* there should be one obvious meaning for a type/behavior pair,
* syntax or generic code should rely on it.

Use ordinary function arguments or records of functions when:

* behavior is chosen by the caller,
* multiple strategies are equally valid,
* behavior should be passed around as first-class data.

Examples of behavior that should likely stay explicit:

* custom formatting styles,
* custom comparators,
* serialization formats,
* alternate equality or ordering semantics.

In short:

* **contracts** are for canonical, type-owned behavior,
* **function values / records of functions** are for caller-chosen behavior.

---

## Naming and Terminology

Preferred terms for this design:

* **contract**
* **contract requirement**
* **satisfies a contract**
* **contract bound**
* **conditional satisfaction**

Avoid using terms that imply a larger feature set than intended:

* `trait`
* `interface`
* `instance`
* `impl`

Those terms carry expectations around explicit implementation declarations,
instance search, or runtime polymorphism that Twinkle contracts do not provide.

---

## Examples

### Generic vector stringification

```tw
fn to_string<T: Stringify>(xs: Vector<T>) String {
  body := xs.map(fn(x) { x.to_string() }).join(", ")
  "[${body}]"
}
```

### Generic wrapper type

```tw
type Box<T> = .{ value: T }

fn to_string<T: Stringify>(b: Box<T>) String {
  "Box(${b.value.to_string()})"
}
```

### Interpolation

```tw
type Point = .{ x: Int, y: Int }

fn to_string(p: Point) String {
  "(${p.x}, ${p.y})"
}

p := Point.{ x: 1, y: 2 }
println("point=${p}")
```

---

## Non-Goals

This design does not aim to add:

* a full trait system,
* trait objects or dynamic dispatch,
* retroactive implementations for foreign types,
* multiple competing implementations for one type,
* associated types,
* default method bodies,
* blanket impls in user code,
* or a second dispatch mechanism separate from inherent methods.

If Twinkle ever needs those features, they should be evaluated separately rather
than added accidentally under the name of contracts.

---

## Summary

Contracts give Twinkle a lightweight form of constrained polymorphism by naming
required inherent method shapes.

They extend the earlier syntax-hook-only direction in three ways:

* they support generic bounds,
* they provide a clearer foundation for syntax hooks such as interpolation,
* they replace records-of-functions as the promoted model for canonical shared behavior.

Twinkle contracts are intentionally narrow:

* no impl blocks,
* no instance search,
* no dynamic dispatch,
* generic user-defined types may satisfy builtin contracts through constrained inherent methods,
* just static constraints satisfied through inherent methods.
