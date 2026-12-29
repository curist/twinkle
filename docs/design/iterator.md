# Iterator Design

Twinkle iterates directly over some built-in types (`Vector`, `String`, `Range`,
`Dict`) with type-directed lowering, over any type with `len` and `at` by index
(`IndexRead`), and over any type with an `iter` method (`IntoIterator`, as `Set` and
`Channel`). `iter` returns the general-purpose `Iterator<T>`, which also serves streaming.

`Iterator<T>` is:

* **pure** — advancement returns a new iterator value rather than mutating in place,
* **persistent** — calling `next` does not consume or invalidate the original,
* **opaque** — constructed only through `Iterator` module functions,
* **extensible** via a single primitive constructor `Iterator.unfold`.

---

## Types

`Iterator<T>` is a compiler built-in nominal type, like `Cell<T>` or `Range`.
The compiler does not expose any constructor or fields to user code.

Two companion prelude types support the API:

```tw
// Result of stepping an iterator: a value and the remainder
type IterItem<T> = .{
  value: T,
  rest: Iterator<T>,
}

// Control signal returned by an unfold step function
type UnfoldStep<T, S> = {
  Done,
  Yield(T, S),
}
```

`IterItem<T>` is a record (value and continuation). `UnfoldStep<T, S>` is an
enum (stop or yield-and-continue) — using an enum rather than `Option` avoids
structural record types and makes the termination signal explicit.

---

## Core API

### Stepping

```tw
pub fn Iterator.next<T>(it: Iterator<T>) Option<IterItem<T>>
```

* `.None` — iterator is exhausted.
* `.Some(item)` — `item.value` is the current element; `item.rest` is the remaining iterator.

### Construction via `unfold`

```tw
pub fn Iterator.unfold<T, S>(
  seed: S,
  step: fn(S) UnfoldStep<T, S>,
) Iterator<T>
```

Internal state starts at `seed`. Each call to `next` invokes `step(state)`:
* `.Done` — stop; iterator is exhausted.
* `.Yield(value, next_state)` — yield `value`, continue with `next_state`.

`unfold` is the universal extensibility point: any state machine of the form
`fn(S) UnfoldStep<T, S>` can become an `Iterator<T>`.

---

## Persistence and Effects

### Persistence (non-consuming)

`Iterator.next` does not consume `it`. Calling it multiple times on the same
iterator returns observationally equivalent results, assuming deterministic
evaluation.

### Exhaustion stability

Once `Iterator.next(it)` returns `.None`, all subsequent calls on `it` must
also return `.None`.

### Effects

The `step` function passed to `unfold` may perform effects. If `next` is
evaluated multiple times on the same iterator, those effects occur multiple
times. The persistence guarantee covers returned values, not suppression of
side effects.

---

## `for` Loop Lowering

When `coll` has type `Iterator<T>`:

```tw
for x in coll { body }
```

gives the values that repeated calls of `Iterator.next` would give, and calls the step function as
often:

```tw
loop_it := coll
for true {
  case Iterator.next(loop_it) {
    .None => break,
    .Some(item) => {
      loop_it = item.rest
      x := item.value
      body
    },
  }
}
```

The program cannot see `item` and `item.rest` in a loop, so the compiler does not make them. The
iterator stays the same, and only its state changes:

```tw
state := __iterator_state(coll)
for true {
  case __iterator_advance(coll, state) {
    .Done => break,
    .Yield(x, next) => {
      state = next
      body
    },
  }
}
```

The type of an iterator does not tell the type of its state. Here the state has a type of its own
without a name, and it is an object: the record or vector of the program, or a box around an `Int`
or `Float`.

`coll` is evaluated once. Advancing the iterator is local rebinding, preserving
value semantics.

---

## `collect` Lowering

`collect` uses an internal mutable builder (not user-visible) and freezes to an
immutable array at the end, guaranteeing O(n) time in the number of emitted
elements.

If `continue` is used in the body, it skips emission but the iterator still
advances — matching the spec's semantics.

---

## What a step makes

An iterator is an object with its state, its step function, and a function that the compiler
generates for the type of the step function (`codegen/emit/iterators.tw`). That one takes a state
whose type is erased, calls the step function, and gives whether there is a value, the value and the
next state, all without an object. An `UnfoldStep` is one of the types that
[travel as their parts](values-in-parts.md), so step functions do not make one either.

| | Objects for each value |
| --- | --- |
| loop or `collect` over an iterator | the next state, if it is not one already |
| `map`, `filter`, `take_while` in a chain | none |
| `take`, `drop`, `drop_while` in a chain | a record with the next state and what they count |
| `Iterator.next` | the `IterItem` and the iterator in `rest` |

The function gives the value as a number or as a reference to anything, so there is one Wasm type
for iterators of `Int`, one for `Float`, one for all records, and so on. With a type for each type of
value, a record that holds an iterator of such records would be in a cycle with the type of that
function. Wasm tells types in a cycle apart from the same types outside of it.

It does not matter where the iterator of a loop comes from: a variable, a field, a call or a chain
take the same path.

The functions of the prelude step through their inner iterator by its state, with the same two
builtins as the loops. They are not available outside of the library, because a state is only good
for the iterator that it came from.

`Int` states are boxed at each step. Small ones could do without an object, as `i31` references. That
was tried and gave no clear gain: the test for a small value costs about what the object does.

---

## Resource Ownership

`Iterator<T>` does not provide automatic finalization or cleanup. If an iterator
is abandoned early (via `break`), there is no cleanup guarantee. Resource handles
must be managed by the scope that acquired them, not inside the iterator.

---

## Dict Two-Variable Loops

`for k, v in dict` keeps its dedicated type-directed lowering. It does not route
through `Iterator<Pair<K,V>>`. `Iterator<T>` is for user-defined and streaming
single-binder iteration.

---

## Examples

### Custom range iterator

```tw
fn my_range(n: Int) Iterator<Int> {
  Iterator.unfold(0, fn(i: Int) {
    if i < n { .Yield(i, i + 1) }
    else     { .Done }
  })
}

sum := 0
for i in my_range(10) {
  sum = sum + i
}
println("sum 0..9 = ${sum}")  // 45
```

### String character iterator

```tw
fn chars(s: String) Iterator<Int> {
  n := s.len()
  Iterator.unfold(0, fn(i: Int) {
    if i < n {
      .Yield(String.char_at(s, i), i + 1)
    } else {
      .Done
    }
  })
}

for cp in chars("twinkle") {
  println("codepoint=${cp}")
}
```
