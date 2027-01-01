# Twinkle Contracts Reference

This is the reference for compiler-recognized contracts available in Twinkle today.
For design rationale and non-goals, see [design/contracts.md](design/contracts.md).

A contract is a named method requirement used by generic bounds and selected
syntax hooks. Types satisfy contracts through inherent methods, builtin rules, or
compiler-supported derivation where noted.

## Bounds

Generic parameters can require contracts:

```tw
fn show<T: Stringify>(x: T) String {
  x.to_string()
}

fn equal<T: Eq>(a: T, b: T) Bool {
  a == b
}

fn min<T: Ord>(a: T, b: T) T {
  if a < b { a } else { b }
}
```

A method that provides a contract does not need `pub`: the compiler calls it for the types of
other modules too. Only a call by name, as in `x.to_string()`, needs a public one there.

Multiple bounds use `+`:

```tw
fn assert_equal<T: Eq + Stringify>(actual: T, expected: T) Result<Void, String> {
  if actual == expected { .Ok } else { .Err(actual.to_string()) }
}
```

## `Stringify`

Required method:

```tw fragment
to_string(self) -> String
```

Used by:

- string interpolation: `"value=${expr}"`
- generic `.to_string()` calls on `T: Stringify`
- generic print/error sinks: `print`, `println`, `eprint`, `eprintln`, and `error`
- APIs that require canonical string rendering

Builtin satisfaction:

- `Int`
- `Float`
- `Bool`
- `Byte`
- `String`
- `Void`, as `{}`

Other satisfaction:

- A record or an enum satisfies `Stringify` by itself if all its parts do (see below).
- User-defined types can define an inherent `to_string`, which is then their text.
- Generic user-defined types may satisfy it when their `to_string` method's own
  bounds are satisfied.
- `Vector<T>` satisfies `Stringify` through its prelude `to_string<T: Stringify>`
  witness.
- `Option<T>` satisfies `Stringify` through its prelude `to_string<T: Stringify>`
  witness: `Some(v)` renders as `Some(<v>)`, `None` as `None`.
- `Result<T, E>` satisfies `Stringify` through its prelude
  `to_string<T: Stringify, E: Stringify>` witness: `Ok(v)` → `Ok(<v>)`,
  `Err(e)` → `Err(<e>)`. So `.Ok` of a `Result<Void, E>`, which means `.Ok({})`, is `Ok({})`.
- `Dict<K, V>` satisfies `Stringify` through its prelude
  `to_string<K: Stringify, V: Stringify>` witness: `{"a": 1, "b": 2}`, in the order of
  iteration. `Set<K>` does the same as `{"a", "b"}`. `==` ignores that order, so equal
  dicts or sets can have different strings.
- A `to_string` whose bounds lead back to the same type satisfies `Stringify`: it calls itself.

### Strings inside of other values

A string by itself is shown as it is. A string that is a part of another value is shown as in source code, in quotes
and with escapes, as by `.quoted()`. Without them, `["a, b"]` and `["a", "b"]` would look the same.

```tw
println("a b")                     // a b
println(["a b", "c"])              // ["a b", "c"]
note: String? = .Some("None")
println(note)                      // Some("None")
println(("x", 1))                  // ("x", 1)
```

- It is the same for the elements of a `Vector`, `Set` or tuple, the keys and values of a `Dict`, what is in an `Option` or
  `Result`, and the fields and payloads of a text made by the compiler.
- A type with its own `to_string` has that text there too, without quotes around it.
- In a `to_string` written by hand, `"${b.value}"` shows the value by itself, so a string there has no quotes, also if its type is a
  type parameter. `String.from_part(b.value)` shows it as the library does.

### Text made by the compiler

```tw
type Role = { Admin, Guest(String) }
type User = .{ name: String, age: Int, role: Role }

println(User.{ name: "Ada", age: 36, role: .Guest("day pass") })
// User { name: "Ada", age: 36, role: Guest("day pass") }
```

- A record is its name and its fields, in the order of the declaration. An enum value is its variant with its
  payloads, as `Admin` or `Rect(2, 3)`. The record in a variant like `Moved(.{ x: Int })` has no name of its own:
  `Moved({ x: 1 })`.
- A string among the parts is in quotes (see above). Every other part has the text that its type has anywhere else.
- It works for generic types whose type arguments satisfy `Stringify`, and for recursive ones.
- All parts need a text. Functions, and values with an identity such as a `Cell`, have none. The error names the field:
  ``the field `on_click` of `Button` has type `fn() Void`, which has no text``.
- There is none for an opaque type, also not in its own module. It would show what the module hides.
  Give the type a `to_string` there.
- The compiler makes the function only for types whose text the program uses.

A type's own `to_string(self) -> String` replaces all this, also where a value of the type is a part of another one:

```tw
type Point = .{ x: Int, y: Int }
type Line = .{ from: Point, to: Point }

fn to_string(p: Point) String {
  "(${p.x}, ${p.y})"
}

println(Line.{ from: .{ x: 0, y: 0 }, to: .{ x: 1, y: 2 } })
// Line { from: (0, 0), to: (1, 2) }
```

- If the bounds of an own `to_string` do not hold for some type arguments, the type does not satisfy `Stringify` with them.
- A method called `to_string` with other parameters or another result has no effect on `Stringify`. `twk lint` reports it.
- The call `x.to_string()` needs a function with that name. For a type without one, write `"${x}"`.

## `Eq`

Required method:

```tw fragment
eq(self, other: Self) -> Bool
```

Used by:

- `==`
- `!=`
- generic APIs that require equality

Builtin satisfaction:

- `Int`
- `Float`
- `Bool`
- `Byte`
- `String`
- `Void`

Conditional satisfaction:

- `Option<T>` satisfies `Eq` when `T: Eq`.
- `Result<T, E>` satisfies `Eq` when `T: Eq` and `E: Eq`.
- `Vector<T>` satisfies `Eq` when `T: Eq`.
- `Dict<K, V>` satisfies `Eq` when `K: Eq` and `V: Eq`.

Auto-derivation:

- Records auto-derive `Eq` when all fields satisfy `Eq`.
- Enums auto-derive `Eq` when all payloads satisfy `Eq`.
- Recursive shapes are supported by coinductive proof.

Explicit satisfaction:

- A user-defined inherent `eq(self, other: Self) -> Bool` witnesses `Eq` and replaces the
  derived rule for that type. It applies wherever a value of the type is compared: with
  `==`, on a type parameter, and as a part of a record, enum, tuple, `Vector`, `Option`,
  `Result` or `Dict` value. (The keys of a `Dict` are looked up as usual.)
- If the bounds of such an `eq` do not hold for some type arguments, the type does not
  satisfy `Eq` with them.
- A method called `eq` with other parameters or another result has no effect on `Eq`. `twk lint` reports it.
- Inside such an `eq`, comparing a larger value that contains the type calls the `eq`
  again. This is right for a part, as in `a.next == b.next` with `next: Self?`, but
  `[a] == [b]` never ends and overflows the stack.

Values with an identity:

- Two values of type `Cell<T>`, `Channel<T>`, `Task<T>` or `Iterator<T>` are equal only if
  they are the same one. `T` and what they hold do not matter: `Cell.new(1) == Cell.new(1)`
  is false. This also holds where they are parts of larger values.

The same reference on both sides:

- An enum, tuple, `Vector` or `Dict` value, or a record with two fields or more, compared with
  the same reference is equal, and its parts are not compared. This also holds if a part has its
  own `eq`, which is then not called. So `v == v` takes no time for a large `v`, and parts that
  two values share are not walked.
- An `Option`, `Result` or `UnfoldStep` is always compared by what it holds, also with itself.
  If that is a tuple or a vector, for example, the rule above applies to it.
- A record with one field has no reference of its own, since it is compiled to its field
  ([spec.md](spec.md) §4). It is compared by that, also with itself.
- A type's own `eq` is always called when two values of that type are compared, also when
  both sides are the same reference: if it returns false for `a` and `a`, `a == a` is false.
- The difference shows only if some part is not equal to itself: a NaN, or a value whose own
  `eq` says so. `nan == nan` is false. With `v := [nan]`, `v == v` and `[v] == [v]` are true,
  but `[nan] == [nan]` is false, because these are two vectors. With `o: Float? = .Some(nan)`,
  `o == o` is false, but `[o]` is one vector: with `w := [o]`, `w == w` is true. With
  `type Weight = .{ kg: Float }` and `x := Weight.{ kg: nan }`, `x == x` is false. To find a NaN,
  use `Float.is_nan`.
- The order in which parts are compared is not specified, and comparing stops at the first
  difference. An own `eq` should have no side effects, since it may not be called.
- Do not rely on two values being the same reference where the language does not say so.

`x.eq(y)` is available on a type parameter with an `Eq` bound, as a call and as the
function value `x.eq`, and means `x == y`. On a concrete type, `eq` is a method only if the
type defines one.

## `Ord`

Required method:

```tw fragment
compare(self, other: Self) -> Order
```

Used by:

- `<`
- `<=`
- `>`
- `>=`
- `Vector.sort()`
- generic APIs that require canonical ordering

Builtin satisfaction:

- `Int`
- `Float`
- `Byte`
- `String`

`Bool` and `Void` have no order.

Conditional satisfaction:

- `Vector<T>` satisfies `Ord` through its prelude `compare<T: Ord>` witness.

Explicit satisfaction:

- User-defined types satisfy `Ord` by defining an inherent
  `compare(self, other: Self) -> Order`.
- A `compare` whose bounds lead back to the same type satisfies `Ord`: it calls itself.
- `Ord` is not auto-derived.
- `Ord` does not imply `Eq`.

## `Concat`

Required method:

```tw fragment
concat(self, other: Self) -> Self
```

Used by:

- `+` between two values that are not numbers: `a + b` is `a.concat(b)`

Builtin satisfaction:

- `String`
- `Vector<T>`, for every `T`

Explicit satisfaction:

- User-defined types satisfy `Concat` by defining an inherent
  `concat(self, other: Self) -> Self`. Its own bounds have to hold, as for `compare`.
- A method called `concat` with other parameters or another result has no effect on `+`.
- `Concat` is not auto-derived.

Numbers do not satisfy it. They have a `+` of their own, which also takes an `Int` and a `Byte`
together, so a function with the bound `T: Concat` does not take numbers. To add those up, pass the
function: `xs.fold(0, fn(a, b) { a + b })`.

Both operands have the same type, and no value is converted. `a + b` costs the same as
`a.concat(b)`: with strings and vectors, a loop that adds to the end of the same variable does not
copy what is already there each time.

```tw
type Route = .{ stops: Vector<String> }

fn concat(a: Route, b: Route) Route { .{ stops: a.stops + b.stops } }

fn twice<T: Concat>(x: T) T { x + x }

there := Route.{ stops: ["home", "park"] }
back := Route.{ stops: ["home"] }
println((there + back).stops)      // ["home", "park", "home"]
println(twice("ab"))               // abab
```

## Syntax hooks

| Syntax | Contract |
|--------|----------|
| string interpolation | `Stringify` |
| `==`, `!=` | `Eq` |
| `<`, `<=`, `>`, `>=` | `Ord` |
| `+`, except between numbers | `Concat` |
| `c[i]` (positional, `Int`-indexed) | `IndexRead<E>` |
| `c[a..b]` (range slice) | `Sliceable` |
| `c[i] = v` (positional write) | `IndexWrite<E>` |
| `for x in c`, `collect x in c` | `IndexRead<E>` or `IntoIterator<E>` |

For generic operands, the relevant contract must be present as a bound. For
concrete operands, the type must satisfy the contract through the rules above, except that
`c[i] = v` needs only `set_at`. The syntax means the same for both:

```tw
type Row = .{ cells: Vector<Int> }

fn len(r: Row) Int { r.cells.len() }
fn at(r: Row, i: Int) Int { r.cells[i] }

fn set_at(r: Row, i: Int, v: Int) Row {
  r.cells[i] = v
  r
}

row := Row.{ cells: [1, 2] }
row[0] = 5                       // row = row.set_at(0, 5)
row[1] = .inc()                  // reads row.at(1)
for x, i in row { println(x + row[i]) }
```

`c[i]` needs a `len` as well as an `at`. `c[i] = v` needs only `set_at(self, Int, E) Self`, so a
collection of fixed size works without an `append`. Such a type does not satisfy
`IndexWrite<E>`, so a function with that bound does not take it. If a method is missing or does
not fit, the error says so. As anywhere, the methods can be private in the module of the type.

`c[i]` desugars to `IndexRead.at(c, i)`, which should trap on an index out of bounds. `Vector`
and `String` keep their direct positional read, and keyed `Dict<K, V>[K] -> V?` stays a separate
special case (a future `KeyedRead<K, V>`).

`c[i] = v` desugars to `c = IndexWrite.set_at(c, i, v)`. A nested target such as `c[i][j] = v`
and the shorthand `c[i] = .f()` also read `c[i]`, so they need `IndexRead<E>` as well (`len` and
`at` on a concrete type), with the same `E`. Evaluation order and nesting follow
[spec §7.6](spec.md#76-update-syntax-desugaring). A missing bound is reported at the target.

A loop over a value that satisfies `IndexRead<E>` reads `len` once and then `at` for each index.
A value that satisfies only `IntoIterator<E>` is read through `iter`. With both, the loop goes by
index. `Vector`, `String`, `Dict`, `Range` and `Iterator` have loops of their own.

`c[a..b]` desugars to `Sliceable.slice(c, a, b)` (returns `Self`, the half-open
`[a, b)` sub-sequence). The index must be a literal range `a..b`; a stepped or
stored `Range` value in index position is not accepted.

## Access contracts

A general positional-access pattern over collections is provided by
**parameterized contracts** with a `Self → E` functional dependency.

**`IndexRead<E>`** is implemented: `len(self) Int` and `at(self, Int) E`.
`Vector<T>` satisfies it (`E = T`) and `String` satisfies it (`E = Byte`); any
type with matching `len`/`at` inherent methods conforms. It backs the `c[i]`
syntax hook above and lets generic algorithms (`find`/`position`/`region_eq`/
`starts_with`) be written once over the bound and monomorphized to direct reads.

**`IndexWrite<E>`** is implemented: `set_at(self, Int, E) Self` and
`append(self, E) Self`. `Vector<T>` satisfies it (`E = T`), and so does any type with both
inherent methods. It does not include reading; ask for `IndexRead<E> + IndexWrite<E>`
where a function does both. `Dict<K, V>` is keyed and satisfies neither. Generic code over
these two contracts compiles to the same operations as code written for `Vector`, in-place
updates included.

**`IntoIterator<E>`** is implemented: `iter(self) Iterator<E>`. `Set<T>` and `View<C>`
satisfy it, and so does any type with a matching `iter`. `Vector`, `String` and `Dict` have
no `iter` method: `for` handles them directly, and generic code can bound them by
`IndexRead<E>` (not `Dict`).

**`Sliceable`** is implemented: `slice(self, Int, Int) Self`. It is `Self`-only
(no element type), so it needs none of the parameterized-contract machinery.
`Vector<T>`, `String`, and `View<C>` satisfy it via their `slice` methods, so
`v[a..b]`, `str[a..b]`, and `view[a..b]` all produce a sub-sequence of the same
type. Design: [plans/sliceable.md](plans/archive/sliceable.md).

Design references for the access-contract family:
[plans/access-contracts.md](plans/archive/access-contracts.md) (and the
[contract-model rationale](design/contracts.md)).
