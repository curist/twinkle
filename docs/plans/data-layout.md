# Where values lie in memory

**Idea, nothing is decided or built.** In languages such as Zig, programmers choose by hand how data lies in memory, so that a loop
loads only what it reads. In Twinkle nobody can see where a value lies: a record has no identity, and a copy is the same value. So
the compiler may choose, and no program has to change for it.

## What it costs today

Two million records with four `Int`, one loop that reads one field, native, on an M-series Mac that did other work too:

| | Time |
| --- | --- |
| Records, in the order in which they were made | 11.8 ms |
| The same records, sorted by a random key | 31 ms |
| The same numbers in a `Vector<Int>` | 0.9 ms |

C through clang and our own machine code take the same time, so this is not about instructions. A `Vector<Int>` has the numbers in it, and a
vector of records only their addresses.

## First: how much is there to win?

Measure how long real programs wait for memory: the compiler's `check` and `build`, the language server, the programs in
`examples/performance`. If it is little, the rest can wait. The compiler mostly hands records around, so it may win little from
the third idea and more from the second.

## Ideas, from small to large

1. **Neighbours.** When the collector moves objects, it puts one next to the object that refers to it. Today it moves only to fill gaps
   ([moving-objects.md](../design/moving-objects.md)).
2. **Smaller objects.** References of 32 bits, as all objects are in one range of addresses. Several `Bool` and small enums in one word.
3. **Vectors of records without addresses.** A vector consists of blocks of 32 elements. A block has all 32 values of the first field,
   then those of the second. Reading one field of all goes over memory in order, and reading one whole record stays in one block. Appending and
   sharing of old versions work with whole blocks, as now. Wasm GC can do the same with arrays of numbers.
4. **Vectors of enums:** the variants in one array, what is in them in others.

## Rules

- **One plain rule by type**, such as "records with up to N fields". Never a guess from how a program uses a vector: then a small
  change somewhere could make it much slower, and nobody would see why.
- No annotation and no second kind of vector for users.
- What it costs is measured as well: whoever takes a whole record out has to make an object again, unless its fields stay in
  variables. Sorting, `map`, and passing records around must not get slower.

What stays with the programmer: not to store what can be computed, and to go over data in order.
