# The hash of dict keys

A dict finds an entry by a hash of its key. Many keys with the same hash make it slow: each
operation goes through all of them, so adding `n` such keys costs about `n * n / 2` steps. By
chance this does not happen. But keys often come from outside, as the names in a JSON document or
the ids in a request, and whoever knows the hash can choose them. For a hash that everybody can
compute, keys that meet are found in well under a second.

So the hash depends on **secrets**: numbers that are drawn at random when a program starts. Without
them nobody can say which keys meet.

## Where the secrets come from

Nobody who writes, builds or runs a program does anything for this. A program that has dicts
imports `twinkle_runtime.random_i64`, which every runtime of Twinkle provides, backed by
`crypto.getRandomValues` or, in Node, by `node:crypto`. A function in the start section of the module draws the secrets, so they
are there before any code of the program runs, and no host can forget it. They are kept in
globals that are not exported.

There is no replacement. A program with dicts does not load on a host that does not provide the
function, since a program that quietly ran with known secrets would be open to anybody.

A program without dicts has none of this: not the import, not the start section and not the
functions of dicts. Equality could reach these for any two values, so the compiler leaves the
comparison of dicts out of `==` for a program that has none.

## What they change

Nothing that a program can see. A dict keeps its entries in the order in which they were added,
and equality does not look at hashes. The compiler, full of dicts itself, makes the same bytes at
every run. A program can only measure time, as it could before.

The secrets are not in debug information or in messages. Functions of the runtime that take a hash
for tests do not say whether it is the real one of a key.

If somebody learns the secrets of a running program after all, they can choose keys that meet, and
make its dicts slow, as with a hash that is known. Results stay right, and other programs, or the
same one after a restart, are not affected. For numbers and short strings little more than the
hashes of a few keys is needed to work the secrets out, so hashes must stay as hidden as the secrets.

## Numbers and short strings

An `Int` or `Byte` has an upper half `a` and a lower half `b` of 32 bits. With three secrets of 64
bits, `k0`, `k1` and `k2`, and everything modulo 2^64:

```
t = upper 32 bits of (k0 + a) * (k1 + b) + k2
```

A string of at most 16 bytes fills two such words. They are read in groups of four bytes that
overlap if need be, so two strings of the same length with the same words are the same string. With
six more secrets:

```
t = upper 32 bits of (k0 + a0) * (k1 + b0) + (k2 + a1) * (k3 + b1) + length * k4 + k5
```

This is known as pair-multiply-shift; Thorup describes it in "High Speed Hashing for Integers and
Strings". The table looks at the lowest bits of its tag and the tree at five bits in turn, starting
with the lowest, so `t` then goes through a few steps that mix its bits (`from_upper_half` in
`dict_hash.tw`). They give different results for different `t`. The hash is the result twice: the table
takes the upper half, the tree the lower one.

### Any two keys are independent

Take two different keys, `x` and `y`. Over all secrets, each pair of values of `t` is equally likely:
for the two keys the hash is as good as two random numbers of 32 bits. Whoever chooses `x` and `y`
without knowing the secrets has one chance in 2^32 that their hashes are equal.

The reason, for the first formula:

- What is inside for `x`, minus what is inside for `y`, is
  `k0 * (b - b') + k1 * (a - a') + a * b - a' * b'`. The product `k0 * k1` is gone.
- One of the two differences in brackets is not zero, since the keys are different. It is smaller
  than 2^32, so it is an odd number times 2^j with `j` at most 31.
- An odd number times a random number of 64 bits is again a random number. So the difference is
  random in all bits from bit `j` on, and that includes the upper 32.
- `k2` is random and does not take part in the difference. So the value for `y` is random, and the
  value for `x` is that plus something else random. The upper halves of both are independent.

For strings the difference has more terms of the same kind, and the length is one of them. The steps
at the end only give the values of `t` other names. `dict_secrets.tw` checks both formulas for
all secrets and all pairs of keys, with halves of two bits and of one.

It follows that on average, over the secrets, a set of keys has no more pairs of keys with one place
in the table, or one path in the tree, than with random places, whatever the keys are.

### What this does not say

- It is about pairs. A table that looks for the next free slot is slow if many keys come to lie
  next to each other, and to rule that out in theory takes a hash in which any five keys are
  independent (Pagh, Pagh and Ružić, "Linear Probing with Constant Independence"). Ours is not. In
  experiments with families of keys such as rows, multiples, grids and names it was like random
  places.
- The secrets have to be unknown to whoever chooses the keys. Somebody who can send keys and measure
  times very often may learn something about them. This is not a cryptographic hash, and it must not
  be used for anything but dicts.
- There are only 2^32 different hashes. In a dict of 100,000 keys one pair or so has the same one.
  Such keys are told apart by comparing them, also in the tree.

## Longer strings

For more than 16 bytes the hash is wyhash v3 with secret constants for all four of its public ones.
Secret numbers for only some of them would not do. Take a string of 32 bytes. The hash multiplies
`w0 ^ s0` by `w1 ^ s1`, for the first two words, and calls the result `m`. Then it multiplies
`w2 ^ s0` by `w3 ^ m`. If somebody can compute `m`, they choose `w3 = m`. The product is zero, `w2` does
not count any more, and all strings with other values of `w2` have the same hash. The long loop has two
more constants in the same role.

There is no proof for this function, only the experience with it. With secret constants we know of
no way to choose keys that meet.

## Tests

`boot/tests/programs/dict_secrets.tw` replaces the function that draws the secrets, in a
program that is already linked. It uses this to run programs with several secrets, and to count the
steps of dicts for keys that were chosen for known secrets. With secrets that make the halves of a key
interchangeable it gets keys with one hash. Neither the compiler nor a runtime has an
option for it. For known secrets it also calculates the hash of short strings again. `tools/js_runtime/dict_secrets.test.mjs` does the same from the side of the host.

The stage0 compiler, which only builds the boot compiler, keeps a hash with public constants.
