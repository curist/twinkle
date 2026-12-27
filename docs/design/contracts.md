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

---

## Contract Catalog

The current builtin contract reference lives in [../contracts.md](../contracts.md).

The language should add new contracts only when they correspond to canonical,
widely useful behavior. Planned contracts — specified in
[../plans/access-contracts.md](../plans/archive/access-contracts.md) — give Twinkle a
single general access pattern over `Vector`/`String`/`View`/`Stack`:

* `IndexRead<E>` — `len` + indexed read
* `IntoIterator<E>` — backs `for x in`
* `IndexWrite<E>` — indexed set / append
* `Sliceable` — Self-returning sub-window (Self-only; fits the current model)

The `<E>`-carrying ones require the parameterized-contract extension below.

---

## Parameterized Contracts (planned)

The three current contracts (`Stringify`, `Eq`, `Ord`) are **Self-only**: their
required methods mention only `Self`, `Int`, `Bool`, etc. That is why they need no
notion of an associated element type.

General access (`IndexRead`, `IntoIterator`, `IndexWrite`) needs to name the
**element type a container yields**, which is determined by the container but is
not `Self`. Rather than adding associated types (a non-goal), Twinkle plans the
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

### Current syntax-backed contracts

Some language surface forms are typechecked through contracts, such as string
interpolation and comparison operators. The current mapping is listed in
[../contracts.md](../contracts.md).

### Future syntax-backed contracts

If Twinkle later generalizes more surface syntax, contracts provide a natural
vocabulary:

* `for x in value` could require `IntoIterator<E>`
* slicing syntax could require `Sliceable`

(both specified in [../plans/access-contracts.md](../plans/archive/access-contracts.md))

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

User-defined contract declarations are a plausible extension of this model, but
are not required by the core design.

If Twinkle later adds them, they should remain subject to the same limits as
builtin contracts:

* satisfied through inherent methods,
* static only,
* no separate impl blocks,
* no dynamic dispatch,
* no retroactive conformance.

Possible future syntax:

```tw
contract Parseable {
  fn parse(self, input: String) Result<Self, String>
}
```

### Important limitation

Because satisfaction is tied to inherent methods, a user can make **their own
types** satisfy an existing contract, but cannot retroactively make a foreign or
builtin type satisfy that contract outside the type's defining module.

This is a deliberate tradeoff. It preserves canonical, local, predictable
conformance and avoids coherence problems.

### Open questions

User-defined contracts are deferred until real programs need them. These
questions should be answered before they are built:

* **Builtin types cannot join.** Under the limitation above, a user-declared
  `ToJson` could be satisfied by the user's own records, but not by `Int`,
  `String` or `Vector<T>`, so most containers of plain data would be excluded
  too. One option is to let the module that declares a contract also supply it
  for builtin types. That relaxes "no retroactive conformance", so it needs rules
  that keep conformance unique and independent of imports.
* **Requirements without a receiver.** The `Parseable` sketch takes a `self`, so
  a value is needed before one can be parsed. The useful form is a function
  selected by the type alone, such as `T.parse(input)`. Contracts are currently
  described only in terms of methods on a receiver.
* **Accidental conformance.** A type satisfies a contract by having methods with
  the right names and shapes, whether or not its author meant it to. This is
  tolerable for a few well-known builtin contracts, but riskier once any module
  can declare one. The design should either accept this explicitly or say how a
  type states its intent without an `impl` block.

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
