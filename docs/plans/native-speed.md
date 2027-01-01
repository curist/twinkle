# Speed: what is still open

**Status:** a list to pick from, not work in progress. The other work on the C backend comes first, see
[the order](../design/native-backend.md#when-it-is-complete).

What was built and measured, also what was dropped and why, is in
[Optimizations that were measured](../design/native-backend.md#optimizations-that-were-measured). Look there before starting with one of these.

How to work on one:

1. Count first how often it could help, in the compiler, `lint`, `fmt` and the benchmarks. Stop here if that is little.
2. Build it on a branch of its own, with random programs and deliberate mistakes that the tests must notice.
3. Measure it alone on a quiet machine. It stays only if the gain is clear and the compiler does not get slower.
4. Move the result to the design document and delete the line here.

"Both" means that the Wasm backend could gain too. Sizes are relative to each other.

## What immutable values still allow

[What immutable values give us](../design/native-backend.md#what-immutable-values-give-us) is used for single values, but hardly for whole functions. The order in which to try
what is left, by what is known about the gain and by what the later rows need:

| | Idea | Why here | Size | Both |
| --- | --- | --- | --- | --- |
| [ ] | 1. Sticky marks, see [Collector](#collector) | The cost is known: 0.8 of 3.5 s of a self-build. Old objects hardly ever refer to newer ones, so few writes need a barrier | M | |
| [ ] | 2. **Find out which functions are pure**. Count first, see below | Rows 3, 4 and 6 need it | M | Yes |
| [ ] | 3. Leave out pure calls whose result is not used, and make the same call only once | The smallest use of row 2, and a test of it | S | Yes |
| [ ] | 4. Calculate pure calls with constant arguments at compile time, and store the result as [static data](#checks-constants-and-bytes) | Tables are ready when the program starts. Needs a limit on steps and size | M | Partly |
| [ ] | 5. Records side by side in vectors, see [Fewer objects](#fewer-objects) | Perhaps the largest gain, for `nbody` and `bounce`, and the most work. Does not depend on the others | XL | |
| [ ] | 6. A large `collect` on several cores, without a change to the program. `map` and `filter` are written with it, so they gain too | Needs row 2, the scheduler for several threads, and a way to tell when the work is large enough | L | |

**Pure functions.** Today the optimizer keeps every call whose result is not used (`is_pure` in `opt/use_count.tw`). Effects can only come from `Cell`, `Buffer`,
tasks and channels, and calls to the host or to C. A function has an effect if it may reach one of these. What needs care:

- An error is visible, and so is a function that never ends. Such a call may be made once instead of twice, but not left out, moved before another effect, or made when the program would not have made it.
- For a call through a value, the function is often not known. A function like `map` is as pure as the one it gets, so the answer depends on the call.
- Two results of the same call are one object afterwards. `==` can tell that where a value is not equal to itself, such as a record with a NaN.
- A function that takes long must not run at compile time without a limit.

**`collect` on several cores.** Each core takes a range of the input and makes a piece of the result, and the pieces are joined in order. The rounds must not depend on each other:

- The body is pure, and does not assign to a variable from outside, as a running sum does.
- `continue` is fine: a piece only gets shorter. `break`, `return` and `try` end the loop early, so they stay on one core at first.
- If several rounds fail, the error of the first one in order is the one to show, as on one core.
- Joining must not cost what the cores gain. Without `continue` the length is known before, and each core can write to its own part.

Count first, in the compiler, `lint`, `fmt` and the benchmarks: how many functions are pure, how many of them can neither fail nor run forever, and how many calls, weighted by how often they run,
rows 3 and 4 would change. Removing repeated reads sounded as good, and brought nothing.

## Notice when something gets slower

- [x] `tools/native/cost_check.py` counts instructions and files that clang compiles: for each case of the benchmarks, for a small program and its build, and for the
  compiler. More than the limits in `tools/native/costs.txt` fails, and a commit that raises one says why. With `-DTW_COUNTING` nothing is random, and the counts stay well within the margin
  from run to run. Only macOS on arm64 has limits so far.

## A record with one field is its field

- [x] `type Address = .{ at: Int }` keeps an address and a size apart, and costs nothing: `boot/compiler/one_field.tw` puts the field in place of
  the record in the whole program, for Wasm too. It happens once, for the type, before the passes that keep records in variables, so none of them has
  a rule for it. [spec.md](../spec.md) §4 says so, because one can rely on it. Only a record that would never end without an object stays one, such as
  `type Tree = .{ children: Vector<Tree> }`.
- [x] `tools/native/one_field_check.py` compares the objects of programs with such a record and with a plain number, and
  `boot/tests/suites/one_field_suite.tw` the Wasm, which has to be the same. Objects for 100,000 addresses in a record before: 100,018 through recursive calls, 151,898 in a vector,
  50,018 in an `Option` for every second one, 500,018 through a function value. Now they are what an `Int` needs: 17, 34, 17 and 300,017.
- [x] The compiler has such types for its ids. Building the same source takes it 2% fewer instructions.
- [ ] `boot/collector` may not make objects, and could now have a type of its own for addresses.

## Put aside without a measurement

Some ideas from papers were put aside because of an argument, not a number. With the stacks of tasks that was a mistake: "ours cannot move" was true, and
still a waiting task now takes less memory than in Go. So each of these gets a cheap experiment first, and is built or dropped by its result. After the
scheduler for several threads and the lighter tasks, in this order:

| | Idea | Why it was put aside | What speaks for it | The experiment |
| --- | --- | --- | --- | --- |
| [ ] | 1. Most collections look only at new objects (sticky marks), from [Immix](https://doi.org/10.1145/1375581.1375586), 2008. See [Collector](#collector) | "Later". Nothing against it | Collections take 0.8 of 3.5 s of a self-build, and they limit what several cores can bring | Count in a self-build: how many objects survive one, two and more collections, and how many writes into old objects would need a barrier |
| [ ] | 2. References of 32 bits, as in [V8](https://v8.dev/blog/pointer-compression), 2020. See [Smaller objects](#smaller-objects) | An addition at each read, and no `Int` of 63 bits without a box beside it | V8's heap got up to 43% smaller. The first version was 35% slower, and nearly all of that was won back. It is the most direct way to less memory in the compiler | Count which part of the heap is references. Then a benchmark in C with both kinds of reads. The heap would end at 16 GB |
| [ ] | 3. Records side by side in vectors, from [An automatic object inlining optimization](https://doi.org/10.1145/358438.349344), 2000. See [Fewer objects](#fewer-objects) | "Too much work" | Each element is an object of its own today. `nbody` and `bounce` are far behind Go | Write both programs by hand in C with such vectors, on our runtime. That is the upper limit |
| [ ] | 4. Recursion whose result goes straight into a new object, as a loop. OCaml and Koka do it. See [Fewer objects](#fewer-objects) | "Rare" | Functions that build lists and trees need no deep stack | Count such functions in `boot/` and the examples, and write one by hand in C |

Rightly put aside, because it was measured: exact reference counts (at most 4 to 7% of a self-build before their own cost), removing repeated reads (nothing), and
one check of the room for several objects (two programs faster, `bounce` 20% slower, the compiler the same). The numbers are in
[native-backend.md](../design/native-backend.md#optimizations-that-were-measured).

## Less memory

A build of the compiler to Wasm took about 2.3 GB from the system, and a check 1.0 GB, with at most 541 and 264 MB in use after a collection. Since the compiler [lets go of what no later
step reads](#less-memory-in-the-compiler), it is 1.35 and 0.6 GB, with 246 and 101 MB in use. So most of it is still not data
that the compiler needs, but objects waiting for the next collection, and gaps. OCaml compiles its own compiler with 200 MB, one file at a time.

| | Question or idea | Source | First step |
| --- | --- | --- | --- |
| [x] | **Collect while a program waits, and give the memory back** | A language server and other servers mostly wait | Done: [less memory while a program waits](../design/idle-memory.md). The language server goes from 1034 to 293 MB on macOS. Open: measure it on Linux |
| [ ] | **Less room between collections** | Measured on December 31, 2026, checking the own compiler: memory peaks at 5.6 times of what is in use, in Go at 1.7 times. Go collected 30 times and we 7 times. With `GOGC=400` Go needs a quarter fewer instructions | Measure instructions and peak with 4, 3 and 2 times of what is in use (`most_times` in `allowance.tw`). The author decides with the numbers |
| [x] | 1. **Where is the rest?** Without a limit it is mostly the allowance, a choice of time against memory. Near a limit it is free memory in blocks that are not empty: with 1400 MB, 406 MB of lines are spread over 1394 MB of blocks | [Immix](https://doi.org/10.1145/1375581.1375586), 2008, moves objects out of such blocks | Done: they move [before a program would end](../design/moving-objects.md). Open: whether to do it earlier |
| [x] | 2. **What is kept too long?** Mostly the environment of each module, and all forms of the program. See [below](#less-memory-in-the-compiler) | [Safe-for-space closure conversion](https://doi.org/10.1145/345099.345125), 2000: a closure must not keep what it does not use | Done |
| [ ] | 3. References of 32 bits, see [above](#put-aside-without-a-measurement) | [Object-relative addressing](https://doi.org/10.1007/978-3-540-73589-2_5), 2007, and V8, 2020 | Which part of the heap is references |
| [ ] | 4. Leaner dicts | [Optimizing hash-array mapped tries](https://doi.org/10.1145/2858965.2814312) (CHAMP), 2015: less memory than Scala and Clojure, and iteration 1.3 to 6.7 times as fast | Which part of the heap is dicts, and how full their nodes are |
| [ ] | 5. Equal types and names only once in memory | [Type-safe modular hash-consing](https://doi.org/10.1145/1159876.1159880), 2006. Values never change, so sharing cannot be seen | How many equal types there are at the end of the checks |
| [ ] | 6. Smaller forms of enums | [Bit-stealing made legal](https://doi.org/10.1145/3607858), 2023 | See [Smaller objects](#smaller-objects) |
| [ ] | 7. Trees as one row of bytes, without references | [Compiling tree transforms to operate on packed representations](https://doi.org/10.4230/LIPIcs.ECOOP.2017.26), 2017 | A large change. Only if the others are not enough |
| [ ] | 8. **An array of 4096 references needs 8 bytes more than a block, and takes two.** The next sizes also take one more than they fill | Counted: 1230 objects of more than a block in a self-build, 748 of them just this large. Nearly all are the two arrays of a dict (`rebuild` in `flat_dict.tw`). What is unused behind them is 40 MB in all, for the whole build, so it is no question of memory. But near a limit two blocks in a row are hard to find, which started 9 of 22 collections with 1400 MB | A smaller array does not help: the index of a dict needs a power of two, and it is as large as the entries. So the collector would have to give the rest of the last block to small objects. Look at it again after [moving-objects.md](../design/moving-objects.md), which makes blocks in a row |

Of these papers only the abstracts were read so far. In use already is the rule for the time of the next collection, from [Optimal heap limits](https://doi.org/10.1145/3563323), 2022.
Its constant is a choice between time and memory (`balance` in `boot/collector/allowance.tw`). Collecting only new objects, [first in the list above](#put-aside-without-a-measurement),
makes collections cheaper, so that they can be more frequent.

## Asked for one at a time

What the system or a lock gives is expensive to ask for and cheap to use, so it should come for many at once. Counted with `strace -c` on
Linux with small programs, on one thread. Output, objects and random bytes already come in large pieces.

| | What | Calls today | Instead |
|---|---|---|---|
| [x] | The stack of a waiting task | One for each of the first 1024, and a few for each group of 64 | Tasks share these stacks: [lighter-tasks.md](lighter-tasks.md) |
| [ ] | Waiting for connections | One `poll` for each time that all tasks wait, and it gets **all** connections that somebody waits for. With 10,000 open ones, each request pays for 10,000. Measured on a busy Mac, one server that opens connections and lets them wait: 0.09 s of processor time for 200, 16 s for 4000, so 20 times the connections cost about 175 times as much | The system keeps the list: `epoll` on Linux, `kqueue` on macOS. Two ways in place of one of POSIX, so first measure with many connections |
| [ ] | A read of a connection | Almost two `recvfrom` for each read: the first one mostly finds nothing. It saves a wait when something is there | Only try first if the last read filled its room. Measure whether it is worth it |
| [ ] | Answers of the HTTP server | Not counted yet | One `write` for the head and a small body |
| [ ] | Waking another thread, sending to a channel | Not counted yet, the scheduler has just been built | Count the locks for each message, then decide |
| [ ] | Waking very many tasks at once | 50,000 that wait on one channel, on all processors of a busy Mac: about 10 µs of processor time each, Go 4 µs | Not taken apart yet. The guess: all threads want the one lock of the scheduler for each turn, and a turn is very short here; threads are called and rest again; and beyond the first 1024 a stack is copied back. First count with `TW_COUNT_TURNS` and with one thread. If it is the lock, a thread could take several ready tasks at once |

## Slower than it should be

Known cases whose cause is not, or not fully, known. Numbers are from 2026-12-30.

- [ ] **Ownership ends at `.Ok(x)`.** What is stored in an enum counts as shared. So after `w = try w.make()`, with a record that holds dicts or vectors, the next change of one of them
  copies a path, although nobody else has it. Programs that return their state in a `Result` are common, and the model of the collector's tests (`boot/tests/collector/model.tw`) spends much
  of its time there. Find out what a payload that is taken out at once would need to stay owned, and measure on the compiler, which has the same shape in many places
- [ ] Adding pieces to a string: 5 to 8% slower on V8 than with 0.23.0 (measured on 2027-01-01, 0.7 ns for each piece), since records are kept in variables. The 11% of before were measured with more noise.
  The cause is how much V8 inlines: it allows a function to grow by a factor of its own size. The loop got smaller, as its range is no object any more, so `rt_str__concat_long` does not fit into it now.
  With `--wasm-inlining-min-budget=5000` the new loop is as fast as the old one. Tried without success: the part of `concat_long` that makes a new array as a function of its own (a fifth slower), and the
  walk through the tree of a vector as one (2% faster here, 4% slower in `interpolate_lines`, so noise). Proposal: leave it
- [x] Comparing short strings: up to 19% slower on V8, since the same change. The code that compares was the same before and after. The compilers of that day still show 7 to 10% of it, and that comes from the
  address of the machine code: the same instructions are slower if V8 puts the function at a multiple of 64 bytes and not only of 32. Of today's compiler nothing of it is left. Comparing now also takes a fifth less time
  from 8 bytes on, and a third less for long strings
- [ ] `==` on strings compares one byte in a round on V8, and `<` four. Tried on 2027-01-01 with the loop of `<` for both, and not taken over yet. Better: equal strings from 8 bytes on (5% less time at 8 bytes, 10% at
  16, 24% at 1000), and finding a key in a dict that is equal but another object (4 to 7% for keys like `customer_123` in most sizes, 14% for 200 bytes). Worse: strings of different lengths, or with an early difference, by 0.4 to 0.7 ns (9 to
  17%), although nothing was changed in the code that answers them. No difference: keys that are not there, as hashes are compared first, keys that are the same object, and the compiler itself. A first trial, with the
  new function put into the same program by hand, did not show the loss, but ran on a busy machine. Find out first where it comes from: how V8 inlines the larger function, or its address
- [ ] `int_write_in_order`: 2.3 times the time of V8, although the loop has half the instructions
- [ ] `int_nearly_sorted`: 1.75 times
- [ ] `helper_with_return`: 1.7 times. Both sides got much faster, V8 more so
- [ ] `record_through_recursion`: 1.4 times
- [ ] `int_look_up_missing` and `queens`: 1.2 times
- [ ] **Marking many new objects that lie in order and do not fit in the cache:** 1.7 times plain C, and 1.3 times before a mark was only written if it is new (`tools/native/collector_bench.py`, "small objects in order").
  Some 3 ns for each object, with one thread. The heap of the compiler does not show it, and with several threads looking first is what makes marking faster. The cause is a guess: such objects have their marks in the same word, so
  each look waits for the atomic write just before it. To try, in this order: look at the word while the reference before is still being handled, as is done for the objects themselves; keep the word that was
  seen last in a variable, with the bits that this thread has set, and only look again if it is another word. Both leave one way for one and several threads
- [ ] A dict in a record that another branch may need whole is copied once more than needed, since small helpers are put in place

## The same program on macOS and Linux

- [ ] Compare the same native programs on macOS and in a Linux container on the same Mac. Some programs are known to run faster in the container, although it is a
  virtual machine. Where one of ours does, the reason is in the system and perhaps avoidable. To look at apart from each other: only computing, fresh memory,
  many small files, starting a program. Likely reasons are the cost of the first touch of a page, large pages on Linux, which could also help
  marking, and checks of files and programs by macOS. Files in a folder shared with the Mac are slow and say nothing.
  Fresh memory matters to us already: on macOS the benchmarks took 0.85 instead of 0.98 of the time of V8 when it was touched beforehand.

## Less memory in the compiler

What was alive when the compiler built itself, in MB after a collection at the end of each step:

| After | Native at first | Native, short lives | V8 at first | V8, short lives | V8 now |
| --- | --- | --- | --- | --- | --- |
| checking and lowering | 391 | 173 | 432 | 208 | 168 |
| linking the modules | 422 | 122 | 470 | 147 | 115 |
| monomorphizing | 452 | 90 | 506 | 111 | 100 |
| ANF | 514 | 126 | 574 | 147 | 137 |
| optimizing | 551 | 118 | 616 | 137 | 131 |
| making instructions | 457 | 266 | 524 | 301 | 215 |
| linking the instructions | 465 | 245 | 654 | 253 | 187 |
| writing Wasm | 356 | 107 | 417 | 129 | 125 |

*Short lives* is with a type for each step, *now* with all that is ticked below. 

Natively, what is ticked below brought this for the source of the compiler. *In use* is the most after a collection. For a build that depends on when the collections happen, so its two runs differ by more
than what was gained.

| | Instructions before | Now | From the system before | Now | In use before | Now |
| --- | --- | --- | --- | --- | --- | --- |
| check, 1 task | 10,040 M | 9,949 M | 558 MB | 475 MB | 101 MB | 86 MB |
| check, 8 tasks | 10,294 M | 10,204 M | 620 MB | 546 MB | 111 MB | 95 MB |
| build, 1 task | 44,360 M | 42,580 M | 1,186 to 1,340 MB | 1,207 to 1,213 MB | 222 to 263 MB | 228 to 239 MB |
| build, 8 tasks | 45,830 M | 43,909 M | 1,211 to 1,258 MB | 1,152 to 1,170 MB | 243 to 246 MB | 215 to 267 MB |

Two things were the reason. The environment of a module has all functions and types that it imports, so those of all modules together were larger than everything else known of them. And each
form of the program stayed until the end. Now a module is lowered as soon as it is checked, and each step has a type for what it gives (`boot/compiler/program_steps.tw`).

**A variable keeps its value until its function ends**, on both backends. So types alone are not enough: a form has to be made in a function that ends with the step that reads it.

At the two largest points this was alive, natively, for a build of the compiler, before what is ticked below. *Check* is near the end of checking all modules, 96 MB. *Build* is after making instructions, 239 MB.

| Check | Objects | MB | Build | Objects | MB |
| --- | --- | --- | --- | --- | --- |
| Syntax trees, without the next rows | 880,000 | 28 | ANF and prepared program, their own objects | 2,125,000 | 72 |
| Text: names and sources, two objects each | 779,000 | 26 | Arrays, vectors and dicts in all of them | 1,381,000 | 86 |
| `Span` | 578,000 | 18 | Instructions, their own objects | 1,645,000 | 40 |
| Interfaces of modules | 164,000 | 7 | Numbers with an object of their own | 793,000 | 12 |
| Vectors, arrays and the rest | | 17 | Text | 302,000 | 15 |
| | | | `Span` | 141,000 | 4 |
| | | | Other | | 10 |

Agreed, in this order. The condition for all of them: the code stays easy to read and to maintain. An idea that cannot do that goes back to the author with its numbers.

| | Idea | Why |
| --- | --- | --- |
| [x] | 1. Exports registered once, not copied into each importer | A third of a check built environments, with 366,000 functions of which 4,354 are called. A check needs 44 % fewer instructions now, and a build 12 % fewer. See [the plan](archive/2026-12-31-exports-registered-once.md) |
| [x] | 2. A `Span` in one number, and not an object with three | It was 18 of the 96 MB of a check. An opaque type of one field is its field on both backends. A file can have nearly 16 MB, and there can be 32,768 of them |
| [ ] | Equal names of a file once in memory. **Not yet decided by the author** | The sources of the compiler have about 355,000 words, 55,000 if each counts once in its file. So up to about 20 of the 96 MB of a check, more than all `Span`s |
| [-] | 3. One function at a time through the last stages, down to its code | Looked at, and not worth it now: about 25 of 215 MB for a second walk over all functions. See [below](#one-function-at-a-time) |

Found while counting, and not decided:

| | Idea | Why |
| --- | --- | --- |
| [x] | The prepared program without the ANF that it was made from | It kept the bodies of all functions while instructions were made, 65 of the 239 MB, for the number of one function |
| [x] | Linking without the instructions as they were before | They were held by the caller until the program was linked. Now a step in between gives the linker only what it reads |
| [ ] | Nodes in tables with numbers of 32 bits and not references, as in Zig | Large change of the whole compiler, and it makes the code harder to read. Only if the rest is not enough |

### One function at a time

The prepared program and all its instructions exist at the same time. OCaml only ever has one function as machine instructions (`asmcomp/asmgen.ml`).
On V8, 115 MB are alive before instructions are made and 215 MB after, so the instructions are 100 MB. If each function went to its bytes at once, those would be a few MB of bytes, and what linking
needs beside them would go too. Then preparing would be the largest point, with 190 MB: it has the ANF and the prepared functions at the same time. So the gain is about 25 MB of 215, unless
each function also goes from its ANF to the prepared form alone, which is what makes the second row of this table hard. With several cores there is one function per core.

What needs all functions at once:

| Step | What it needs of the others | Could be |
| --- | --- | --- |
| Ownership (`runtime_ownership`) | Which parameters are only read, solved for the whole program | A small result for each function, found in a first walk |
| Plan of types (`wasm_plan`) | Numbers for types, strings and tables in the order of first use | What a function uses, collected in the first walk. **This is the hard part**: it is read from prepared bodies, so a function would be prepared twice, or its needs known before |
| Making instructions (`emit`) | Of a called function, how its parameters and result are held. Whether any function starts tasks or changes cells | Signatures apart from the bodies |
| Linker | Which functions are reached, from the instructions | References of each function, collected when it is made. But then instructions are also made for functions that nobody reaches |
| Bytes (`wasm`) | Indices of functions and types, which are only known after the linker | Bytes with places to fill in. The length of a number depends on the number, so the same bytes need a second pass over the places |

So it needs two walks with a small step for the whole program between them, as in [ThinLTO](../design/separate-compilation-notes.md#thinlto-scalable-and-incremental-lto). The walks divide well between tasks. The price is a
second preparation, or a list of needs that has to agree with it. **Looked at, and not worth it now** for the 25 MB alone.

## Fewer objects

| | Idea | What it could bring | Size | Both |
| --- | --- | --- | --- | --- |
| [ ] | Second versions that take fields, for functions that do not call themselves, as in `dot(sub(a, b), c)` | Most of what `rays_and_spheres` and `record_through_recursion` still make. A few percent of the objects of a self-build. Only an upper bound | M | Yes |
| [ ] | Records side by side in vectors | Very large for `nbody` and `bounce` | XL | |
| [ ] | Recursion whose result goes straight into a new object, such as `.Cons(x, f(rest))`, as a loop. OCaml does it where asked (`lambda/tmc.mli`), Koka by itself | No deep stack for functions that build a list or tree. Needs objects that are filled in later | M | Yes |
| [ ] | A function without captures that is passed as a value, such as `fn(n) { n + 1 }`, as one object made in advance, or none | Not counted. `free` of a `Buffer` makes one at each call, and so does each such `map`, `update` or `fold` that is not merged into its caller. Count first how many a self-build makes | S | Yes |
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
| [x] | Marking on several threads, see [parallel-marking.md](../design/parallel-marking.md) | Large with a large heap and several tasks | M |
| [ ] | Marking in small steps | Short pauses. Needs sticky marks | L |
| [ ] | Exact roots with a shadow stack | Not needed to [move objects](../design/moving-objects.md): only a few dozen blocks have one that a stack leads to | M |

## Language server

With the source of the compiler open and one line changed at the end of `checker.tw`. Instructions in millions, the middle of several edits.

| | Native, before | Native | V8, before | V8 |
| --- | --- | --- | --- | --- |
| First errors after opening the file | 20,825 | 20,290 | | 44,792 |
| Errors after an edit | 2,550 | 1,310 | 4,350 | 2,320 |
| Completion right after a key | 565 | 532 | 989 | 994 |
| First search for a function | 3,464 | 317 | 7,524 | 1,068 |
| First rename | 20,657 | 1,331 | 33,159 | 2,865 |
| In use after the first check | 543 MB | 165 MB | | |
| In use after a search | 567 MB | 172 MB | | |
| Memory from the system at the end | 3,197 MB | 1,393 MB | 1,627 MB | 816 MB |

"Before" is the server that kept every check of every module.

**What it keeps now.** Of a module that nobody has open there is only what others see of it: its text, syntax tree and exports, and in two packed numbers each place where it uses
something that other modules can use too. That is enough for searches and renames. An open module keeps all of its check.
What is missing is found by checking the module again, in one place (`check_again.tw`), with the interfaces that belong to its text.

**What it reads.** A file is read again only if its size or the time of its last change is different, or if it is so new that a change could leave no
trace (`disk.tw`). All entries of a project share the texts, and so does the search for files with tests.

- [x] The memory: what the server keeps for each module
- [x] A permanent check: `cost_check.py` counts instructions and the bytes in use after a collection
- [ ] Find out what a change of one line in a private function still does. No other module sees it, so only its own module needs a check
- [ ] Give the memory back that the system still counts for the program, see [Less memory](#less-memory)
- [ ] A shorter pause, once a check is quick enough

## Updates in place

| | Idea | What it could bring | Size | Both |
| --- | --- | --- | --- | --- |
| [ ] | A bit for sharing in every header | Records could be updated in place | M | |
| [ ] | Moving values out of containers and records for updates | Perhaps large for `towers`, `bounce` and `nbody` | L | Perhaps |

Exact reference counts are not on the list: [measurement A](../design/native-backend.md#settling-it-early) speaks against them.

### A function value that holds the whole state

A function value keeps each variable that it uses, and not only the field that it reads. So `xs.any(fn(x) { state.marks[x] })` makes a second owner of all of `state`. It does not matter that the function value is gone right after the call. The next write to each vector and dict in `state`
finds that it is shared, and copies. In a loop that happens in each round. The result is right, and nothing says that it was slow.

**How it was found:** in the code generator for machine code, a profile showed nearly half of the time in new memory, and none of the functions around it looked expensive. Two things then showed the places:

- `tools/native/machine_code_profile.py` lists what a function costs together with all that vectors, dicts and the runtime do for it.
- A counter in the runtime, for that measurement only, added up the bytes of new arrays by their callers. Behind the largest ones were `write_shared` and `set_shared`, which only copy if there is a second owner.

A loop in place of the function value, or a variable with only the field (`marks := state.marks` does not help if `state.marks` is what gets written), removed the copies. Together with a slice that shared all bytes of the program and some smaller ones, that was 11% to 13% of the instructions there.

**Places outside of `codegen/native` that look the same.** A search for function values that use a variable whose fields or elements are written later, or in the same loop. None of them was counted, and only some may cost anything:

| Place | What the function value holds | What is written |
| --- | --- | --- |
| `query/uses.tw`, `from_occurrences` | `uses` | `places` and `kinds`, once for each occurrence. The most likely one |
| `query/files.tw`, `read_from` | `files`, four times | the store and `by_path`, for each file |
| `query/programs.tw`, `first_of` | `first` | `first`, for each edge |
| `opt/records_in_variables.tw`, `walk_loop` | `w` | the state of the walk, for each loop |
| `opt/record_results.tw`, `return_fields` | `r` | `r.results`, for each round |
| `checker.tw`, `check_open_calls` and `check` | `ctx` | fields of `ctx`, for each open call, or once |
| `dict_keys.tw`, `use_of_param` | `place`, a small record | hardly anything |

A general remedy would be better than a rule for how to write: a function value could keep only the fields that it reads, if the variable is not written inside. Then one field is shared and not all. That is an idea and was not looked at any further.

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

## Tasks

Measured on December 30, 2026 on a busy machine with one thread, so only roughly: starting a task and waiting for it takes about 0.2 µs, sending a value to a task and getting one back about 0.09 µs. Go with one
thread takes about 0.25 and 0.2.

| | What | Why | Size |
| --- | --- | --- | --- |
| [ ] | **Get stacks from the system in groups** | 50,000 tasks that all wait at the same time take 1.1 s, nearly all of it in the system, and 0.1 s in Go. Find out first which call costs that: reserving, the guard, or the first use of a page | S |
| [ ] | **Less memory for a waiting task** | Being built on the branch `lighter-tasks`: what a waiting task uses of its stack is copied aside when another one needs the place. About 1.8 KB each instead of 33.5 KB on macOS with 50,000 tasks, Go 2.8 KB | M |
| [ ] | **On V8: do not suspend when nobody has to wait** | Waiting for a task that has ended, sending to a channel with room, or receiving from one with a value goes through a suspending import each time. That gives up the stack for a few microtasks, although the answer is there (`createTaskScheduler` in `tools/js_runtime/runtime.mjs`). An ordinary import could answer first, and only a real wait would suspend. Measure first what each case costs: so far this is only read from the code. The order in which tasks run must stay the same | S |

## Several cores

Tasks on several cores are a goal of the native backend, see [Several threads](../design/native-backend.md#several-threads). Here is what the collector and the compiler could gain from it.

Today a `Task` alone does not help: tasks take turns on one core, and the compiler hardly ever waits.
The rows are in the order in which to try them.

| | Idea | What it could bring | Size | Needs |
| --- | --- | --- | --- | --- |
| [x] | The collector marks on several threads, see [parallel-marking.md](../design/parallel-marking.md) | A part of the 0.8 of 3.5 s that a self-build spends in collections | M | Nothing else: the program is stopped meanwhile |
| [ ] | Threads with a heap each, and channels that copy | Programs with separate pieces of work and little data between them | L | State of the collector in one struct |
| [ ] | Threads that share frozen values | Work on large shared data, such as the compiler's | XL | Safe ownership, and a collector that knows all threads |
| [ ] | **The compiler and the test runner use several cores**, see below | Perhaps half the time for a first build, and more for `twk test` | L | The row above |

The two ways to have threads are described in [Several threads](../design/native-backend.md#several-threads).

### The compiler and the test runner

Only the native `twk` gains, and only after the scheduler for several threads (step 7 of [parallel-tasks.md](parallel-tasks.md)). `twk test` compiles all tests as one program and then runs it, so
it gains from both. One step at a time, each measured:

- [ ] 1. **Read and parse** files side by side. They do not depend on each other, but the names of the next ones are only known when a file is parsed. So a
  task that has parsed a file reports its imports, and one place decides what is still to be read
- [ ] 2. **Check types**: first collect the types and signatures of a module, then check the bodies of its functions side by side. Find out first what a module needs of others besides
  signatures, such as the types of its global values, and what the checker counts or collects on the way
- [ ] 3. **Optimize and write** functions side by side. The largest part: about 2.2 of 3.8 s on V8 are in steps that mostly take one function at a time. At best 1.7 times as fast with four
  cores for a whole build
- [ ] 4. **Run the test suites** each in a task. The runner can do that already on one core (`TWK_TEST_IN_TASKS`). Each suite collects what it prints, and the runner prints it in the usual order. Suites
  that share a file, a variable of the environment or a `Cell` run alone

What stays on one core at first: finding the versions of generic functions that a program needs, and linking.

- **Part of the main goal.** This and the reuse of results for each function come right after step 7, before the other ideas in this list: see "Worth the shift" in [native-backend.md](../design/native-backend.md)
- **One compiler with one path.** Nothing asks whether it runs natively or on V8. The work is divided into about as many parts as there are cores, and a function of the library says how many
  tasks can run at the same time, like `GOMAXPROCS` in Go. On V8 that is one, so there is one part. A task for each function would cost much there, since a switch goes through JavaScript.
  If a build on V8 gets measurably slower, the way out is to make `Task` cheaper there, which all programs gain from, and not a second path. Find out first what costs: starting a task, waiting for
  its result, or the switch through JavaScript
- **The output must not depend on the number of cores**: the same bytes, and the same messages in the same order. So nothing may be numbered in the order in which
  tasks finish. The names of compiled things follow that rule already. A test compares one thread with many.
- **Making objects is the likely limit.** In the experiment, 8 threads that only did that were 2.3 times as fast as one.
- Reuse of results for each function, see [Compile time](#compile-time), needs the same preparation: steps that take one function and depend on nothing hidden.

**Tried on Wasm in June 2026 and slower than one core:** several compilers in Deno workers, on the branch `parallel-compile-workers`. The output was
identical, but workers cannot share objects of Wasm GC. Unpacking the 128 MB that they sent back took 3.3 s, when a whole build took 2.8 s. A
faster format did not help. So copying between heaps is not enough for the compiler, unless much less has to be sent.

## Compile time

**Fresh builds come first**, decided by the author on December 31, 2026. They have no special cases, and what they win counts for every build. Skipping what did not
change since the last run of `twk` (a store of what each module offers) waits.

Measured on that day, on a busy machine with 10 cores, the compiler building itself with nothing stored:

| | Elapsed | Processor time |
| --- | --- | --- |
| Check | 0.36 s | 1.7 s |
| Build to Wasm | 1.4 to 1.6 s | 7.5 s |
| Build to C | 2.5 s | 10.7 s |
| Complete native build with zig, `-O2` | 41 s | 197 s |

So clang is nine tenths of a native build. In the build to Wasm no step is long alone: 340 ms for the modules, 210 for optimizing, 170 for ownership, 130 for the bytes.

**What clang does with it.** Counted on December 31, 2026, with zig 0.17.1, for 12 of the 127 files with functions. There is no large waste, only much code:

| | Share | |
| --- | --- | --- |
| Starting processes | about 18% of the whole build before the next row, an estimate from their number | Each start of zig takes 590 M instructions, 0.035 s, before it does anything: Homebrew's is linked with all of LLVM. A file needs two for its assembly, and two for its object |
| Front end and making IR | 12 to 19% of clang | `twinkle.h` alone is less than 2% of a file |
| Optimizer | 35% of clang | InstCombine is the largest pass, with 8% |
| Machine code | 45 to 50% of clang | Selecting instructions 17%, printing assembly 5%, registers 3% |

- [x] An object from assembly without a process for clang's assembler: 0.15 s of processor time less for a large file, with the same object. For the whole compiler 192 s in place of 201, once
  each on a busy machine
- [x] As many files at once as there are processors. It was always 8. `tools/native/fresh_build_time.py` measures it on a quiet machine
- [x] `cost_check.py` counts the instructions of clang for the code of the benchmark `parser`
- [ ] Larger files: half as many would save about 8% of the processor time, by the number of processes. But then a small change compiles twice as much, so this is a choice
- [ ] No assembly at all, since a table of calls could also come from an object. Printing it, reading it again and the two processes are 10 to 15%. Needs readers for the debug data of Mach-O and ELF
- **Tried, and hardly any gain:** no lines `p = p` (0.2%), no start values for locals (0.5%), no lines for the helpers in `twinkle.h` (1.6% in the compiler, nothing in `parser`), `-gline-directives-only`
  (0.6 to 1%, and one can no longer see that a clang is too old), no marks for the lives of locals (1.6%), no vectors (2%, and loops over numbers want them). Even without any test for null it is only 3.7%
- **`-O1` was `-O2`:** `zig cc` makes one out of the other. The real one (`-Xclang -O1`) saves 8 to 9% of clang, and the benchmarks `parser` and `dicts` then need 7 and 5% more instructions.
  `-O0` saves about a third, and they need five times as many. For the compiler itself neither is measured yet
- The cost grows evenly with the size of a file, also for the largest functions, and no file holds up the end: `program.c` takes 0.7 s and the largest one with functions about 2 s

- [ ] Reuse results for each function: steps 3 and later of the [per-module plan](per-module-compilation.md). A typical commit changes about 1% of the functions, but a quarter of
  the code when counted by module. After steps 1 and 2 (names that stay the same, C files that stay the same), a native build of the compiler after a typical commit takes 7.6 s, and
  4.7 s of that are `twk` itself, which does everything again. Estimated for a build to Wasm: 1.5 s instead of 3.9 s. Only programs as large as the compiler gain. The danger is a missing
  dependency: an old result is used and nothing looks wrong. So a check that compares with a full build comes first
- [ ] Hardly a folder for a build. With everything in the store, building hello again took 510 M instructions of `twk` on December 31, 2026: 211 M to compile hello to C, 174 M to go
  through texts that are the same in each build (gone, see [the store](../design/native-backend.md)), and 92 M around the folder of the build: 42 M to remove it, 32 M to copy the
  objects into it, 18 M to write the headers. Objects could be linked where they lie in the store, if nobody can remove them meanwhile. zig puts them in the order of their
  names, so names that are hashes would move code after each change. And the headers could stay in the store too, in a folder under their hash. Then there is hardly a folder to make and to remove
- [x] C output in files that stay the same, so that clang only compiles what changed: 2.9 s instead of 18 s after a typical commit
