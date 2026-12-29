# `Vector<Byte>`, `String` and `Buffer`

How bytes are stored in the three types, what it costs to go from one to another, and
what is left for `@std.buffer` to do. The design of `Buffer` itself is in
[`archive/buffer-linear-memory.md`](archive/buffer-linear-memory.md).

## How bytes are stored

| Type | Bytes are in | Changes |
|---|---|---|
| `Vector<Byte>` | A packed GC array of `i8` with room behind the end; a tree of such arrays for some vectors made of parts | A value. Updates are made in place while nobody else has the array |
| `String` | A packed GC array of `i8`, which longer strings can share | A value |
| `Buffer` | Linear memory | A handle: everybody who has it sees a write |

Reading a byte vector from first to last takes as long as reading a buffer, also when
the vector was passed to a function. So a codec no longer needs a `Buffer` to be fast.

## What a conversion costs

| From → to | How |
|---|---|
| `Vector<Byte>` → `String` (`String.from_utf8`) | The bytes are validated, eight at a time while they are ASCII. The string then has the array of the vector |
| `String` → `Vector<Byte>` (`utf8_bytes`) | One `array.copy` |
| `Vector<Byte>` or `String` ↔ `Buffer` | A loop that takes eight bytes per round |
| `Vector<Byte>` or `String` ↔ host | The same loop, and a copy by the host. The host reads and writes memory, not GC arrays |

**Between memory and an array.** Wasm GC has no instruction that copies between an array
and linear memory: `array.copy` goes from array to array. Such a copy stays a loop over the
bytes. But the loop need not go byte by byte. Memory takes and gives eight bytes with one
`i64.store` or `i64.load`, and only the side of the array is done one by one, with
shifts in between. SIMD was no better, since the bytes still have to get into the vector
register one at a time. All these copies are made by the two functions in
`boot/compiler/codegen/runtime/byte_copy.tw`, for the buffers and for the bridge to JS.

**A string that has the array of a vector.** This is safe because of two rules:

- A string continues its array in `concat` only where it finds room behind its end. Here the
  array ends with the string, so there is none. A vector that has room is cut to its length
  first, which is a copy. What an update left behind the end of a vector could look
  like room to a string.
- `from_utf8` counts as an escape of its argument, so the vector gives up its ownership for
  good, in every copy of its header. The next update of the vector makes a new array. It must
  therefore not be among the `readers` in `runtime_ownership.tw`, although it only reads.

**A vector from a string copies.** To share the array there, the vector would have to be
one that owns nothing, and that nobody can make an owner again. That is a third state
next to owned and not owned, which every update in place would have to ask for. A vector could
also keep a much longer string alive. Against that, `array.copy` is a small part of
whatever is then done with the bytes.

## What `Buffer` is for

- **Addresses.** GC arrays do not have any. Host functions that fill or read memory, and
  memory that workers share, need a `Buffer`. `fs.read_buffer` and `fs.write_buffer` read and
  write files without a copy into an array.
- **Wide access.** Words of 32 and 64 bits and floats are read and written at any byte offset
  with one instruction.
- **One place that many write to**, without passing a value along.

## Possible additions

Nothing here is decided.

- `buffer.from_string(text)`. Today it takes `buffer.from_bytes(text.utf8_bytes())`, which
  copies twice. The second copy is the cheap one, so this is about convenience first.
- Storing a vector or a string into a buffer that exists, at an offset. A program that puts
  parts together in memory allocates a buffer for each part today, or stores byte by byte.
- `Vector<Int>`, `Vector<Float>` and `Vector<Bool>` cross to JS only in library exports, one
  element per call. They could cross in one piece like bytes do. A new way needs functions of
  its own in the bridge, so it can be added without a change to how bytes cross.
