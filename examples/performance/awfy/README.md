# AWFY-style cross-language benchmark suite

An [are-we-fast-yet](https://github.com/smarr/are-we-fast-yet)-style suite that
runs the same benchmarks in **Twinkle**, **Node/JS (V8)**, **Go**, **Lua 5.4
hosted by Redbean**, and **LuaJIT**, then prints a normalized timing table.

## Purpose: compiler perf gap-finding

The point is **not** an absolute cross-language ranking. It is to surface where
Twinkle's Wasm-GC codegen and runtime are slow relative to fast reference
implementations, so the gaps guide compiler optimization work. Node is the
closest apples-to-apples answer to "why is my Wasm slower than V8" (Twinkle's
output runs under a JS host); Go stands in for "what a decent native compiler
achieves". Redbean's Lua 5.4 interpreter adds a compact dynamic-language
baseline, while LuaJIT shows what tracing compilation can extract from the same
Lua sources. Neither changes the suite's gap-finding purpose.

**Persistent-structure peers.** Node and Go use native *mutable* arrays, so on
the array-write-heavy benchmarks they answer a different question than "how good
is Twinkle's persistent `Vector`". For that, **Clojure** (persistent vectors — a
32-way trie) and **Racket** (treelists — an immutable RRB tree) run the
write-heavy subset (Sieve, Bounce, NBody) using the *same broad representation
family* as Twinkle's `Vector<T>`: indexed persistent collections with functional
update. They are the fair yardstick for those benchmarks, and Twinkle's vectors
are well ahead of it (see the results snapshot below).

## Running

```bash
make bench BENCH=awfy                 # or: examples/performance/awfy/run.sh
```

`run.sh` runs each language, checks that every benchmark's checksum agrees
across all languages that implement it, and **fails the run if any disagree**
before printing the table. To run a single language directly:

```bash
target/twk run examples/performance/awfy/twinkle/main.tw
node examples/performance/awfy/node/main.mjs
(cd examples/performance/awfy/go && go run -gcflags=all=-d=fmahash=1111111111111111 .)
redbean.com -i examples/performance/awfy/lua/main.lua
AWFY_LANG=luajit luajit examples/performance/awfy/lua/main.lua
clojure -M examples/performance/awfy/clojure/main.clj      # Sieve, Bounce, NBody only
racket examples/performance/awfy/racket/main.rkt           # Sieve, Bounce, NBody only
```

Redbean, LuaJIT, Clojure, and Racket are **optional**. `run.sh` finds
`redbean.com` or `redbean` on `PATH`; set `REDBEAN=/path/to/redbean.com` to
select an explicit download. It finds `luajit` on `PATH`, with
`LUAJIT=/path/to/luajit` as an override. It skips optional runtimes that are
unavailable. Both Lua runtimes cover the full base suite from the same source
files. Clojure and Racket cover only the write-heavy subset (Sieve, Bounce,
NBody) in both persistent and unlocked (`*_mut`) forms, so the checksum diff
compares each benchmark across just the languages that emit a row for it.

Redbean documents `-i` as interpreter mode: it disables the web server and runs
the first positional argument as a Lua script. The runtime currently identifies
this bundled interpreter as Lua 5.4. See [Redbean's interpreter-mode
documentation](https://redbean.dev/#repl). A small compatibility module selects
Lua 5.4 native bit operations or LuaJIT's `bit` module; benchmark bodies and
workload constants remain shared.

To check only the Redbean integration smoke path:

```bash
examples/performance/awfy/test_lua.sh
```

There is no suite-wide per-benchmark filter flag yet. The Lua entry point accepts
`AWFY_BENCH=<name>` for focused checks; for other languages, comment out the
unwanted entries in their `main` files.

## What each row means

`run.sh` emits one row per (language, benchmark):

```
lang   bench   iters   ms   checksum   us_per_op
```

- `iters` — number of timed iterations of `run(size)`.
- `ms` — wall time for those iterations.
- `checksum` — the integer `run(size)` returns; doubles as the anti-DCE sink and
  the correctness check. Identical across languages by construction.
- `us_per_op` — `ms * 1000 / iters`.

## Representative results (µs/op)

A single-session snapshot (2026-12-29, arm64 macOS, quiet machine; median
`us_per_op` of five runs of the suite, lower is better). Absolute numbers differ
between machines — read the **ratios and tiers**, not the digits. This is a
gap-finder, not a leaderboard.

| bench | twinkle | node | go | luajit | racket | what it tells us |
|---|---|---|---|---|---|---|
| list | **4.7** | 5.8 | 9.6 | 32 | — | GC-struct allocation is competitive |
| storage | **16 364** | 20 534 | 21 899 | 80 978 | — | nested vectors and GC throughput |
| bubble | 1 896 | 1 934 | **1 243** | 5 413 | — | array writes in place, also through a helper |
| mandelbrot | 17 213 | **16 932** | 23 243 | 18 278 | — | pure-float loop |
| sieve | 20 | 18 | **6** | 14 | 624 (`_mut` 21) | mostly warm-up, see below |
| permute | 10 614 | 7 913 | 3 610 | **3 265** | — | a record made in each call |
| queens | 3 593 | 1 931 | **654** | 1 891 | — | recursion with guard vectors |
| nbody | 1 656 | 812 | **649** | 1 453 | 18 008 | float fields of records in a vector |
| json | 1 094 | 535 | **518** | 4 100 | — | recursive-descent parse (string/`Byte`) |
| bounce | 11 760 | 3 550 | **2 862** | 6 278 | 60 079 | records in a vector that change in each step |
| towers | 37 913 | 7 029 | **3 079** | 14 813 | — | stacks in a record; the largest gap |
| bounce_mut | 3 672 | — | — | — | 15 863 | `@std.buffer` is near the Node/Go tier |
| nbody_mut | 958 | — | — | — | 13 779 | the same |
| permute_mut | 4 515 | — | — | — | — | the same |

Reproduce with `make bench BENCH=awfy`. Clojure was not installed for this snapshot.

`sieve` runs for less than a millisecond in the suite, so most of its time is
code that V8 has not optimized yet, and it varies from run to run. With many
more iterations it settles at about 13 µs.

## The honest-baseline caveat

Node and Go use **native, mutable** stdlib arrays. Twinkle values are immutable;
array/record updates go through GC structures (`Vector.set_at` / the
`arr[i] = v` rebinding sugar). A vector that has a single owner is updated in
place, which a check at run time decides, see
[`docs/plans/runtime-uniqueness.md`](../../../docs/plans/runtime-uniqueness.md).
Vectors of `Int`, `Float`, `Bool` and `Byte` are flat arrays.

So there is little left of the cost of persistence where a loop writes numbers to
a vector: **Bubble** is level with Node, and **Sieve** is close to it.
Racket's persistent lists are 5 to 30 times slower than Twinkle's vectors on the
same programs.

What remains behind Node and Go are programs that make a new record for each small
change: **Towers**, **Bounce** and **Permute**, and to a lesser degree **NBody**.
Records are never updated in place; a trial of that is described in the same plan.

## The unlocked / native tier (`*_mut`)

Each persistent-write language has an escape hatch into native mutable storage.
The `*_mut` benchmarks exercise it (same checksums enforced), so the table can
show what manual mutable storage still buys *on top of* the now-fast persistent
path:

| language | escape hatch used |
|---|---|
| Twinkle | `@std.buffer` — manually-managed linear memory with u8/i64/f64 views + `free()` |
| Clojure | Java primitive arrays (`boolean-array` / `long-array` / `double-array`) |
| Racket | mutable `vector` and unboxed `flvector` |

What the numbers show:

- **Sieve does not need an escape hatch.** The `@std.buffer` version was *slower*
  than the plain `Vector<Bool>`, so `sieve_mut` was removed from the Twinkle
  suite. Clojure and Racket keep theirs as the native-array comparison.
- **Bounce, Permute and NBody gain from Buffer**, by about 3.2×, 2.4× and 1.7×.
  They need not make a record for each change, which is probably most of the gain.
  These rows are a performance oracle, not a recommended source style.
- **Clojure's idiomatic array ports do *not* beat its persistent vectors**
  (`bounce_mut` is actually slower). Reaching the native league needs aggressive
  primitive-type discipline (`*unchecked-math*`, `^long`/`^double`, no boxing
  across closures) that ordinary array code doesn't get for free — a reminder that
  "drop to arrays" is not automatically fast.

Takeaway for Twinkle: `@std.buffer` is not needed for loops that write numbers to
a vector. It earns its place where it avoids records in the hottest loops, and
where GC arrays cannot go: FFI, `SharedArrayBuffer` / cross-Worker transport. How
it relates to `Vector<Byte>` is tracked in
[`docs/plans/vector-byte-buffer-interop.md`](../../../docs/plans/vector-byte-buffer-interop.md).

## Floating point determinism

The cross-language checksum diff requires bit-identical float results. Two
things make that hold:

- **Go FMA is disabled** in `run.sh` via
  `-gcflags=all=-d=fmahash=1111111111111111`. Without it, Go fuses `a*b+c` into a
  single fused-multiply-add on arm64, which rounds differently than the separate
  multiply/add that V8 and Wasm perform, and Mandelbrot/NBody diverge by a ULP.
  Disabling it puts the full-suite languages on identical strict IEEE-754
  arithmetic — a *fairer* baseline, since none of them fuse.
- **NBody's energy** is scaled to an integer checksum by `round(energy * 1e8)`.
  The scale factor is small enough that a hypothetical last-bit energy difference
  could not flip the rounded integer, and large enough to be a meaningful check.

## Benchmarks and canonical config

Each benchmark exposes `run(size) -> Int` (returns the checksum) plus
`warmup`/`iters`/`size`/`expected` constants. The **same** `(warmup, iters,
size)` triple is used in every full-suite language. For the recursion/simulation
benchmarks, `size` is a repeat count, so it does not affect the checksum — only
the amount of timed work.

| bench | size | warmup | iters | expected | exercises |
|---|---|---|---|---|---|
| bubble | 2000 | 2 | 10 | 2657177200 | bubble sort factored as `fn bubble(arr: Vector<Int>) Vector<Int>`, so the array arrives as a **parameter**. Deterministic fill `(i*i*48271+i*12345+67)%size` + position-weighted checksum `Σ i·arr[i]`, both JS-safe |
| bubble_direct | 2000 | 2 | 10 | 2657177200 | the identical sort inlined over a local `Vector<Int>`. Twinkle-only; it should take as long as `bubble`, as the helper must not cost anything |
| mandelbrot | 500 | 10 | 20 | 191 | pure `Float` loops, no heap |
| sieve | 5000 | 10 | 40 | 669 | boolean array, index writes via `.set_at` (persistent `Vector<Bool>`) |
| sieve_direct | 5000 | 10 | 40 | 669 | same as `sieve` but with `flags[k] = false` rebinding sugar — the sugar should cost the same (Twinkle-only) |
| queens | 1000 | 10 | 40 | 1000 | recursion + boolean guard arrays |
| permute | 300 | 10 | 20 | 8660 | recursion + int array swaps |
| permute_mut | 300 | 10 | 20 | 8660 | unlocked tier: recursive Buffer swaps with a separately threaded scalar count (Twinkle only) |
| towers | 200 | 10 | 20 | 8191 | recursion + stack pegs |
| list | 1000 | 10 | 40 | 499500 | enum cons-list build + traverse |
| bounce | 400 | 10 | 20 | 47174 | `Int` sim + persistent ball vector + LCG |
| storage | 120 | 10 | 20 | 27881 | GC-throughput nested-vector tree + LCG |
| nbody | 20000 | 5 | 20 | -16908926 | 5-body `Float` sim over `Vector<Body>` |
| json | 1000 | 20 | 100 | 25280 | hand-written recursive-descent parser (string/`Byte`) |
| sieve_mut | 5000 | 10 | 40 | 669 | unlocked tier: native mutable storage — **Clojure/Racket only** (Twinkle's `@std.buffer` version was dropped: plain `sieve` is faster) |
| bounce_mut | 400 | 10 | 20 | 47174 | unlocked tier: native mutable storage (Twinkle `@std.buffer`) |
| nbody_mut | 20000 | 5 | 20 | -16908926 | unlocked tier: native mutable storage (Twinkle `@std.buffer`) |

The `*_mut` variants exist only where a persistent or aggregate-threaded baseline
has a useful unlocked comparison — Node/Go/LuaJIT already use mutable arrays or
tables, so their base rows are the native-tier reference. Twinkle emits
`permute_mut`, `bounce_mut`, and `nbody_mut` (where Buffer wins), but not
`sieve_mut` (where the plain vector is faster); Clojure and Racket retain
their write-heavy unlocked rows.

Determinism note: Bounce and Storage share AWFY's exact linear-congruential
PRNG (`seed = (seed*1309 + 13849) & 65535`, initial seed 74755), defined once in
`twinkle/bounce.tw` and reused by `twinkle/storage.tw`.

## Adding a benchmark

1. Add `<name>.{tw,mjs,go,lua}` exposing `run`, `warmup`, `iters`, `size`,
   `expected` (the Go file also declares a `Bench{...}` value).
2. Register it in the four full-suite `main` files.
3. Run one language to obtain the checksum, paste it into every `expected`
   (and the table above).
4. `make bench BENCH=awfy` — it fails if the languages disagree.

## Attribution

The benchmark designs (Mandelbrot, NBody, Bounce, Sieve, Queens, Towers,
Permute, Storage, List, Json) are adapted from the
[are-we-fast-yet](https://github.com/smarr/are-we-fast-yet) suite (MIT licensed,
© Stefan Marr et al.). The implementations here are fresh ports written for this
comparison, not copies of the upstream sources; the NBody initial conditions are
the classic 5-body constants from the Computer Language Benchmarks Game. This
code is covered by the repository's top-level MIT `LICENSE`.
