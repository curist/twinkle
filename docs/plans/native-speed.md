# Speed: what is still open

**Status:** a list to pick from, not work in progress. Only step 3 of [short-lived-records.md](short-lived-records.md) is still being built. Once that
is decided, the other work on the C backend comes first, see [the order](../design/native-backend.md#when-it-is-complete).

What was built and measured, also what was dropped and why, is in
[Optimizations that were measured](../design/native-backend.md#optimizations-that-were-measured). Look there before starting with one of these.

How to work on one:

1. Count first how often it could help, in the compiler, `lint`, `fmt` and the benchmarks. Stop here if that is little.
2. Build it on a branch of its own, with random programs and deliberate mistakes that the tests must notice.
3. Measure it alone on a quiet machine. It stays only if the gain is clear and the compiler does not get slower.
4. Move the result to the design document and delete the line here.

"Both" means that the Wasm backend could gain too. Sizes are relative to each other.

## Slower than it should be

Known cases whose cause is not, or not fully, known. Numbers are from 2026-12-30.

- [ ] Adding pieces to a string: 11% slower on V8 since records are kept in variables. **Before the next release**
- [ ] Comparing short strings: up to 19% slower on V8, since the same change. **Before the next release**
- [ ] `int_write_in_order`: 2.3 times the time of V8, although the loop has half the instructions
- [ ] `int_nearly_sorted`: 1.75 times
- [ ] `helper_with_return`: 1.7 times. Both sides got much faster, V8 more so
- [ ] `record_through_recursion`: 1.4 times
- [ ] `int_look_up_missing` and `queens`: 1.2 times
- [ ] A dict in a record that another branch may need whole is copied once more than needed, since small helpers are put in place

## Fewer objects

| | Idea | What it could bring | Size | Both |
| --- | --- | --- | --- | --- |
| [ ] | Return the fields of a record instead of the record: **being built** | 5 to 12% of all objects in the compiler's own work, half or more in some benchmarks | L | Yes |
| [ ] | Second versions that take fields, for functions that do not call themselves, as in `dot(sub(a, b), c)` | With the row above up to 16% of the objects of a self-build. Only an upper bound | M | Yes |
| [ ] | Records side by side in vectors | Very large for `nbody` and `bounce` | XL | |
| [ ] | `map` and `filter` in a row without the vector in between | Not counted | M | Yes |
| [ ] | Recursion whose result goes straight into a new object, such as `.Cons(x, f(rest))`, as a loop. OCaml does it where asked (`lambda/tmc.mli`), Koka by itself | No deep stack for functions that build a list or tree. Needs objects that are filled in later | M | Yes |
| [ ] | Closures with typed captures | Medium for closures over numbers | M | Yes |
| [ ] | Small objects on the stack | Not known. Needs to know what called functions keep | L | |

## Smaller objects

| | Idea | What it could bring | Size | Both |
| --- | --- | --- | --- | --- |
| [ ] | References of 32 bits | Up to half the memory. Excludes the next row | M | |
| [ ] | `Int` of 63 bits without a box | Medium in general code | M | |
| [ ] | Short strings in one object | Medium | M | Perhaps |
| [ ] | Tag of an enum in the header, smaller fields | Memory | S | Partly |

## Collector

| | Idea | What it could bring | Size |
| --- | --- | --- | --- |
| [ ] | Sticky marks: most collections look only at new objects | Large with a large heap. A self-build spends 0.8 of 3.5 s in collections | M |
| [ ] | Marking on several threads | Medium with a large heap | M |
| [ ] | Marking in small steps | Short pauses. Needs sticky marks | L |
| [ ] | Exact roots with a shadow stack | Allows moving objects | M |

## Updates in place

| | Idea | What it could bring | Size | Both |
| --- | --- | --- | --- | --- |
| [ ] | A bit for sharing in every header | Records could be updated in place | M | |
| [ ] | Moving values out of containers and records for updates | Perhaps large for `towers`, `bounce` and `nbody` | L | Perhaps |

Exact reference counts are not on the list: [measurement A](../design/native-backend.md#settling-it-early) speaks against them.

## Checks, constants and bytes

| | Idea | What it could bring | Size | Both |
| --- | --- | --- | --- | --- |
| [ ] | Leave out a bounds check that a comparison before has done, as in `for i in 0..xs.len()` | At most a tenth, as all checks together cost that | M | Yes |
| [ ] | Constants as static data | Start-up, less marking | S | |
| [ ] | Vectors and dicts of constants made at compile time | Start-up of programs with large tables. Dicts need an index made at start | M | Partly |
| [ ] | Vector instructions for UTF-8 checks, and `memcpy` for copying bytes | Text with long strings | S | |
| [ ] | Wide multiplication or AES for the hash of dicts. Must keep the guarantees of [dict-hash.md](../design/dict-hash.md) | Dicts with `String` keys | S | |
| [ ] | Loops over leaves of vectors that clang can turn into vector instructions | Sums and the like over numbers | L | |
| [ ] | Measure choices made for V8 again | Not known | S | |
| [ ] | Profile-guided optimization of `twk` | Medium, for the compiler only | S | |

## Compile time

- [ ] Reuse results for modules that did not change. Only about a third of a build is reading and checking the source, so this is the large step
  towards builds as fast as OCaml's
- [ ] C output in parts, so that clang only compiles what changed
