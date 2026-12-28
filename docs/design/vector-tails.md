# Room in the tail of a vector

A vector is a tree of leaves with up to 32 elements, and the last leaf, the tail, hangs beside the
tree. `append` used to copy the tail for each element. A function that takes a vector, appends to it
and returns it cannot know that nobody else needs the old version, so a list that grows through
helpers, a visitor or a record field copied 16 elements for each one it added.

Now the array of a tail can have more slots than the tail has elements, and versions of a vector
that were made by appending share it:

```
                  +---+---+---+------+
        array     | a | b | c | null |
                  +---+---+---+------+
 xs               tail_len 2
 ys = xs + c      tail_len 3
```

This is for vectors whose elements are references. `Vector<Int>`, `Float`, `Bool` and `Byte` are flat
arrays while they have one owner and grow in place, see
[runtime-uniqueness.md](../plans/runtime-uniqueness.md).

## Append

The header of a vector holds the length of its tail. An append looks at the slot after its last
element:

| What it finds | What it does |
| --- | --- |
| a slot with null | stores the element there; the new header has the same array |
| a slot with an element | another version was longer first. Copies its own elements into a new array of exactly the new length |
| the end of the array, below 32 slots | moves to a longer array, and gives the new array to the **old** header as well |
| 32 elements | puts the tail into the tree as a leaf and starts a new one |

Only the state of the vector decides. There is no analysis, and it does not matter how the program
is written.

**Why no version changes.** Only an owner writes to a slot that has an element, and an array that two
versions share has no owner. An append writes each slot at most once, and only a slot behind the last element of every version. No operation reads at or behind its own `tail_len`.

**Why the old header gets the new array.** Without that, many appends to the same full vector would
each make an array with room that nobody uses. With it the first makes the room, and the second finds
the slot taken and makes an exact copy, as before. The old header still has the same elements, so
that change cannot be seen.

**Growth.** The first element gets an array of one slot, since many vectors never have a second. The
next has 4 slots, and then the size doubles up to 32.

## Elements that are null

A null in a slot means that it is free, so an element that is null must not be stored in a shared
array. An append of such an element always makes an array of its own, of exactly the new length. The
slot is then no longer behind the last element, and nobody asks whether it is free.

No type of the language has a null reference as a value: strings, records, enums, tuples, options,
functions, vectors, dicts, cells, iterators, tasks and channels are objects, and so is `.None`. `Void`
is a small number. A host object is never null, since the check for that is at the import, and
`Option<ExternType>` gets an object around it in a container. The cases that remain are

- a dict that is a tree keeps its keys in a vector, with null in the place of a removed one. `set` puts
  it there, into an array of its own, and only at an index below the length;
- a library called from JavaScript takes a `Vector<Void>` with whatever is in the list.

## Other operations

| Operation | The tail of the result |
| --- | --- |
| `set` | a copy without the elements of longer versions, and with at most four free slots |
| `slice` that keeps the end, `concat` whose second part is a tree | the same array and `tail_len`. It is one more version |
| `drop_last`, and `slice` that cuts the end | an exact copy |
| `concat` with a short second part, loops that append, `collect`, literals, `Vector.make`, conversions | an array of exactly the length |
| a tail that becomes a leaf | without room, since a leaf has as many elements as slots. The source gets the exact array too, so it is copied only once |

`drop_last` could share the array and only lower `tail_len`. It would then keep the removed element
alive, and the next append would find its slot taken and copy anyway. So it copies, like before.

A write in place needs a vector that owns its tail. Appending gives that up, for the source and the
result.

## Memory

- A tail that has grown has up to 15 unused slots of 4 bytes. 200,000 vectors of 17 elements that were
  built through a helper take 73 MB instead of 49.
- An old version keeps the elements of longer versions alive that are in the same array, up to 31.
  They are let go when the old version is. A program that keeps a short old version and drops a
  longer one with large elements can notice this.
