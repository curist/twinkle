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

## Append with other versions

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
versions share has no owner. An append without an owner fills only a slot that is behind the last
element of every version, and no such slot becomes free again. No operation reads at or behind its
own `tail_len`.

**Why the old header gets the new array.** Without that, many appends to the same full vector would
each make an array with room that nobody uses. With it the first makes the room, and the second finds
the slot taken and makes an exact copy, as before. The old header still has the same elements, so
that change cannot be seen.

**Growth.** The first element gets an array of one slot, since many vectors never have a second. The
next has 4 slots, and then the size doubles up to 32.

## Growing and shrinking with one owner

A vector that nothing else leads to can own its tail and parts of its tree, see
[runtime-uniqueness.md](../plans/runtime-uniqueness.md). The header has a mark for the tail and one
for the root, and each node a bit for each child. The compiler takes the marks away where the vector gets
a second name, or goes where the compiler does not follow it, such as into a container or a closure. As long as the marks are there, `append`
and `drop_last` work in place, so a vector can be used as a stack without copies:

| Operation on an owned tail | What it does |
| --- | --- |
| `append`, a slot is left | stores the element and raises both lengths in the header |
| `append` at the end of the array, below 32 slots | moves to a longer array, in the same header |
| `append` to 32 elements | hangs the full tail into the tree, in the nodes that are owned, and starts a new one |
| `drop_last` | sets the slot to null and lowers both lengths. The array and its room stay |
| `drop_last` of the only element in the tail | takes the last leaf out of the tree and makes it the tail |

**The free slots of an owned array are null.** So nothing keeps the removed element alive. It also
means that a vector can lose its owner at any time: an append that then looks for a free slot finds
exactly those behind the last element.

**Without an owner** `drop_last` copies the elements that stay into an array of exactly their number,
and that new array is owned by the result. The next steps work in place, until the vector is shared
again. The old array is not touched. It still has the removed element, which the old
version needs. Lowering the length without a copy would keep the removed element alive in the new
version, and the next append would find its slot taken and copy anyway.

**Between the tail and the tree** each node has its own answer. An owned node is changed, any other on
the way to the last leaf is copied, and the copy is owned by its parent. The copies do not own
their other children, since the old version has these as well. A leaf that comes out of the tree is
used as it is if every link to it is owned, and is copied if not.

This is only for even trees, where the digits of an index tell the way. The others go the way without an
owner here, about once in 32 steps, and only the new tail is owned. `slice` from anywhere but the start makes
uneven trees, and `concat` with more than 32 elements mostly does. Whatever only adds elements at the end keeps an
even tree even: `append` with or without an owner, `collect`, `map`, `filter`, `make` and `concat` with a short
vector. Joining would split a full node into two halves, and each read would have to search their tables of sizes.
The comment at the start of `runtime/arr.tw` has the rules.

**Which vectors take part.** Asking for the owner costs a little, so the compiler does it only for types
of vectors that the program also writes to or shortens. A vector that only ever grows appends as
described above.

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
| `drop_last` without an owner, and `slice` that cuts the end | an exact copy |
| `concat` with a short second part, loops that append, `collect`, literals, `Vector.make`, conversions | an array of exactly the length |
| a tail that becomes a leaf | without room, since a leaf has as many elements as slots. The source gets the exact array too, so it is copied only once |

`slice(0, n - 1)` and what is made of it, such as `take`, do not work in place. `pop` ends in `drop_last`,
but its result goes into a tuple, so the shorter vector has no owner afterwards and the next `pop` copies the tail again.

The append of a vector without an owner gives no owner to the result, since the source may have the same array.

## Memory

- A vector with one owner keeps its room when it gets shorter, up to 32 slots, also when it is empty.
- A tail that has grown has up to 15 unused slots of 8 bytes. 200,000 vectors of 17 elements that were
  built through a helper take 73 MB instead of 49.
- An old version keeps the elements of longer versions alive that are in the same array, up to 31.
  They are let go when the old version is. A program that keeps a short old version and drops a
  longer one with large elements can notice this.
