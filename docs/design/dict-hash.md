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
`crypto.getRandomValues`. A function in the start section of the module draws the secrets, so they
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

## The function

It is wyhash v3 with secret constants for all four of its public ones. Secret numbers for only some
of them would not do. Take a string of 32 bytes. The hash multiplies `w0 ^ s0` by `w1 ^ s1`, for the
first two words, and calls the result `m`. Then it multiplies `w2 ^ s0` by `w3 ^ m`. If somebody
can compute `m`, they choose `w3 = m`. The product is zero, `w2` does not count any more, and all
strings with other values of `w2` have the same hash. The long loop has two more constants in the
same role.

There is no proof for this function, only the experience with it. With secret constants we know of
no way to choose keys that meet.

## Tests

`boot/tests/suites/dict_secrets_suite.tw` replaces the function that draws the secrets, in a
program that is already linked. It uses this to run programs with several secrets, and to count the
steps of dicts for keys that were chosen for known secrets. Neither the compiler nor a runtime has an
option for it. `tools/js_runtime/dict_secrets.test.mjs` does the same from the side of the host.

The stage0 compiler, which only builds the boot compiler, keeps a hash with public constants.
