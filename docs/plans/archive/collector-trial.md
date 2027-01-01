# Trial: a collector written in Twinkle

Done: yes, it can. The result is in [the design](../../design/native-backend.md#written-in-twinkle).

Stage 1b of [the native backend](../../design/native-backend.md#written-in-twinkle). It answers one question before the collector is
written: **can Twinkle code do this work, about as fast as C, without ever making an object?**

## What is built

1. **Raw memory.** Load and store of 8, 32 and 64 bits, copy and clear, at an address that is an `Int`. Only the library can call these
   functions, like those behind `@std.buffer`, which stays as it is.
   - Native: a real address of 64 bits, as one machine instruction.
   - Wasm: an offset in linear memory. In tests every address carries a large extra number such as 2^40, which each access checks and
     removes. Code that loses the upper half of an address fails at once.
   - A way to get a block of memory: from the system natively, from linear memory on Wasm.
2. **The check against allocation.** For the functions that belong to the collector, the compiler follows all calls in the `LinkedModule` and
   rejects every instruction that makes an object, and every call through a function value. The error names the function, the
   instruction and the way there. It runs on both targets, after all optimizations.
3. **Marking**, in ordinary Twinkle: from roots through a heap of objects with the 8-byte header of stage 1, with a table that says
   where a type has references, a mark stack in raw memory, and all state in raw memory.
4. **Sweeping by lines**, as far as it is needed to see that finding free lines is as simple as it sounds. No allocation from them yet.

Not in the trial: the stack of the program, the real heap of running programs, barriers, tasks.

## How it is tested

- On Wasm, against random heaps: cycles, long chains, wide arrays, shared objects, unreachable parts, numbers with the low bit set, null. A simple model
  in Twinkle with dicts and sets says what is alive.
- The same tests natively, at `-O0` and `-O2`.
- Natively on a heap of more than 4 GB, with references across the 4 GB border in both directions.
- Deliberate mistakes are caught: an address cut to 32 bits, a record or a closure made in the collector, a missed reference.

## What is measured

The marking loop in Twinkle against the same algorithm written by hand in C, compiled with the same options: small objects in random order, small
objects in order, long chains, large arrays. Time for each object and for each reference.

For orientation, if it can be built on macOS within reasonable effort: marking with [Whippet](https://github.com/wingo/whippet) on a similar heap. It
is not added to the repository.

## How to decide

- Within about 10% of C: the collector is written in Twinkle.
- Slower: find the cause. A missing operation, such as counting bits, or a check that can go, is no reason to stop.
- Clearly slower for a reason that cannot be removed, or code that nobody wants to read: Whippet or C.
