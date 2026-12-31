# Options and results travel as their parts

A function that returns an `Option` or a `Result` is nearly always called by code that looks at
the value at once: with `case`, `try`, `unwrap_or` or `is_some`. An object made for the way from
one to the other is garbage a moment later. When the compiler built itself, 97% of the 61 million
objects for `.Some` were of this kind. The same holds for the `UnfoldStep` that the step function of
an iterator returns.

So a value of these types is held as its **parts** in variables, and it is passed to functions
and returned from them in that form. A function with an `Int?` parameter that returns a
`Result<Float, String>` is this in Wasm:

```
(param i32) (param i64) (param (ref null $Option))
(result i32) (result f64) (result (ref null $String)) (result (ref null $Result))
```

| Part | Holds |
| --- | --- |
| tag | the variant |
| payloads | one for each variant that has a payload, with the default value of its type if the value is of another variant |
| object | the object of the same value, or null if there is none |

## Where there is an object

An object is what other values can hold. It is made where an option or result is stored in a
record, vector, dict, cell, another enum or a closure, and where its type is erased: in calls of
functions without a typed form, in tasks and channels, and for the host. Before a new object is
made, the last part tells whether there is one. So an option that is read from a record and put
into another one is not made again, however many functions it goes through. `.None` never needs a
new object: there is one for each type.

`Option<ExternType>` is one reference that can be null, and stays that.

So there may be no object, one, or several for the same value, depending on where it has been. No
program may see that. `==` on other values begins with the question whether both sides are the same
reference, but on options, results and `UnfoldStep` it always compares what they hold
(`is_always_compared` in `compiler/equality.tw`). The difference would show for a NaN and for types
whose own `eq` says that a value is not equal to itself.

## The type alone decides

Whether a value is in parts depends on its type and on nothing else: values of `Option`, `Result`
and `UnfoldStep` are (`travels_in_parts` in `codegen/wasm_layout.tw`). No function decides for
itself, and what a function does with its value does not matter. So these always agree on the form, without looking at each other:

- a function and its callers
- functions that end in a call of one another, where both must have the same results
- a function value and those who call it, because its Wasm type follows from its Twinkle type

A small edit cannot change the form of a value. Exports of `twk build --lib` have no options
or results in their types.

## The fields of a new record

A function that always returns a new record returns its fields, if there are few and some caller
does nothing else but read them. `opt/record_results.tw` chooses these functions. For records the
type cannot decide: most are stored or handed on, and a record that exists would be taken apart for
nothing.

It still does decide in the backend. The chosen function has a copy that returns a type of its
own, the fields of the record (`fields_type_id` in `mono_type.tw`). A value of this type is in parts
like an option, these are the parts of all fields, and there is no object part, since there is no
object. So everything above holds for it: functions that end in calls of one another have the same
results, and the slot verifier rejects such a value where an object has to be.

- Only the result of a call has this type, for as long as it takes to read the fields. In the
  caller they are a record that is not made, see `opt/records_in_variables.tw`, so it is made only
  where it is needed, and once.
- The function that returns the record is still there for function values, exports and callers that
  need the record. It calls the other one, and it is removed if nobody calls it.
- A record keeps being one object. One that existed before is never returned by its fields, because
  a second object of it would be unlike the first if it holds a NaN.
- A vector or dict in a field has no second name in the function that made it, so the caller can
  update it in place.

## Checks

- The slot verifier rejects a variable of such a type that is held whole, one of another type that
  is held in parts, and a captured value in parts.
- The stack check of the finished module counts operands and results of every call, and compares
  the results of a tail call with those of the function that it leaves.
- `boot/tests/fixtures/split` sends every kind of payload on every way, `values_in_parts_suite`
  checks that no objects are made between functions, and the `options` programs of
  `tools/program_fuzz` do the same at random.

## Locals are shared

Every part is a Wasm local. The code that V8 makes first keeps all locals of a function on the
stack, so parts alone made a recursion overflow at little more than half the depth.
`codegen/share_locals.tw` therefore gives the same local to variables that are not needed at the
same time. The result allows more depth than objects did, except where a function has many
parameters in parts.

Levels of recursion before an overflow, against the same program with objects. The third
column is the compiler as it is:

| | Parts, a local each | Parts, shared locals |
| --- | --- | --- |
| returns an `Option` | 0.67x | 1.26x |
| returns a `Result` | 0.58x | 1.09x |
| one parameter in parts | 0.90x | 1.14x |
| four parameters in parts | 0.55x | 0.65x |
| expression parser | 0.60x | 1.61x |
| search in a tree | 0.63x | 1.25x |

Parameters cannot be shared, because the caller has to put all of them on the stack.

## Results

Time against the compiler that made objects, medians of interleaved runs:

| | Time |
| --- | --- |
| expression parser, results of type `(value, pos)?` | 0.26x |
| reading numbers through `s.get(i)` | 0.41x |
| chain of `try` on `Result` | 0.47x |
| `Vector.get`, `Int` / reference elements | 0.54x / 0.72x |
| iterator loop, plain / `map` / chain | 0.79x / 0.89x / 0.77x |
| dict lookup, `Int` / `String` keys | 0.84x / 0.91x |
| the compiler building itself | 0.97x |
| AWFY programs and programs of library calls | no clear change |

The gain is large where little else happens in a function. It costs time where an option or result
is only handed on or stored:

| | Time |
| --- | --- |
| existing option from a record into a vector / a record | 1.03x / 1.07x |
| existing option handed down through calls | 1.07x to 1.15x |
| result stored in a vector or record | about 1.05x to 1.14x, with wide ranges |

## Why other types stay whole

**Records and tuples.** A record with one field is that field, always (`compiler/one_field.tw`). The
others are objects. Most of them are stored soon after they are made. If all small ones travel as
their fields, the compiler gains nothing, and programs lose where a record is only handed on, see
[Not built: small records travel as their fields](../plans/runtime-uniqueness.md#not-built-small-records-travel-as-their-fields).
They have as many parts as they have fields, too. Only new ones are returned by their fields, see
above, and only functions that read the fields of a parameter take them (`opt/record_parameters.tw`).

**Other enums.** Those without payloads are shared objects already. The ones with payloads are
mostly trees such as syntax and types, which are stored. They would need a part for each payload
of each variant. Measured by hand, neither the compiler nor the benchmark programs gained.

## What was tried and not kept

- **The tag and the payload only.** An option from a record that goes into another record is made
  again at each step. That took 1.3x of the time with objects, now 1.07x.
- **One reference in place of the tag and the object**, null for `.None` and a small number where
  there is no object. It saves a part, but each match is a check of a reference. Reading fields and
  numbers got slower, and storing did not get faster.
- **Parameters whole, results in parts.** Small functions such as `unwrap_or` then need an object,
  unless they are inlined. Reading a vector with `get` lost all its gain.

