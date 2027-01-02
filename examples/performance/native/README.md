# Benchmarks for the C backend

Programs that compare native code, made through C, with the same program as Wasm on V8. They answer the
question of [the first stage](../../../docs/plans/archive/native-c-first-stage.md): can calls, casts and allocation be
as fast as on V8?

[AWFY](../awfy/README.md) compares Twinkle with other languages. Here both sides run the same Twinkle program, and
the programs look at what AWFY says little about: old versions that are kept, small records, dicts, and calls that
give up the frame.

## Running

```bash
examples/performance/native/run.py                                # V8 and native, all programs
examples/performance/native/run.py records calls                  # only some programs
examples/performance/native/run.py --side v8 --side again=v8      # V8 against itself: what is noise?
examples/performance/native/run.py --allocations                  # how much each program allocates
target/twk run examples/performance/native/records.tw             # one program, by hand
```

Names of programs come before `--side`. The script builds each program once for each side and then runs the sides in turns, `--runs` times each, in the
other order every second time. It needs Python 3, Node, `target/twk` and macOS, as it takes the memory from
`/usr/bin/time -l`. Nothing else should run meanwhile. The load of the machine is printed before and after.

### Sides

| Side | What it is |
|---|---|
| `v8` | The program as Wasm, on the runtime of `twk run` and the V8 of Node, but without the compiler in the same process |
| `twk` | `twk run`. Memory and start-up include the compiler |
| `native` | The program as C, compiled with clang at `-O2` by `src/runtime/c/build.sh`, with the collector |
| `never_free` | `native` without the collector. It uses 5 GB before it starts, so that the time does not include what the system needs for fresh memory. The difference to `native` is what collections cost, and what is lost or won because objects lie elsewhere |
| `no_checks` | `native` without the checks that Wasm makes: the most that removing repeated ones could gain |
| `malloc` | `native` with `malloc` in place of our allocation, to see whether clang removes records that live for a short time |

The commands for these are in one place, the table `SIDES` at the top of `run.py`. Other sides are given as a name, a
command to build and one to run. The first side is the one that the others are compared with:

```bash
examples/performance/native/run.py --side v8 --side native --side no_checks \
  --side unoptimized "TWK={twk} {root}/src/runtime/c/build.sh {src} -o {out} -O0" "{out}"
```

`{src}` is the program, `{out}` the file that the build has to write (or the same name with `.wasm`), `{twk}` the
compiler (`--twk`) and `{root}` the repository.

## Reading the tables

```
records      v8  +-  native  +-  native/v8  lowest..highest
```

- **Time** is for one operation: an update, a call, a byte of the text, see below. A program runs every case for some
  rounds to warm up and then for the rounds that count, and prints the median of these. The table has the median
  over the runs of the program. `--time mean` takes the mean of the rounds instead. **V8 and our own collector collect in
  few of the rounds, so that cost is often seen in the mean only.** Compare both.
- **`+-`** is half the distance between the fastest and the slowest run.
- **`native/v8`** is the median of the ratios of runs that followed each other. Below 1, native is faster.
  A difference means something if `lowest..highest` does not include 1, and if it is larger than what the
  same table shows for V8 against itself.
- **Peak memory** is what the system counts for the process ("peak memory footprint"). For V8 this includes Node.
- **Start-up** is the time of `empty.tw` from start to exit.

`PROBLEMS` at the end lists checksums that differ, programs that do not build or run, and cases whose later rounds
took another time than the earlier ones, so that they may not have been warm. The exit code is 1 then. The other
programs are still measured.

## Programs

| Program | Cases | One operation | What they are for |
|---|---|---|---|
| `vector_updates` | Set, append and drop the last, with one owner and with a version kept after every 100, 10 and 1. Numbers and strings | One update | Checking the owner and writing in place, against copying parts of a tree. Mostly allocation and copying where versions are kept |
| | `set_shared_once` | One update | One owner, but the vector it starts from is used again. It becomes a tree, and stays one |
| `dict_updates_int`, `dict_updates_string` | Set existing keys, insert, remove, in the same steps | One update | The same for dicts. With `String` keys also hashing and comparing |
| `records` | `rotate_vec2`, `vec3_math` | One step | Records that live for one line. Best case for a compiler that keeps them in registers |
| | `rays_and_spheres` | One ray | Records in records and in an `Option`, from several calls |
| | `helper_with_return`, `helper_with_case` | One call | Small helpers with branches that take a record and give one back |
| | `nested_particles` | One particle | A field deep inside a record changes, for records in a vector |
| | `bounds_recursion`, `record_through_recursion` | One leaf | Records as results and arguments of recursion, where they cannot be removed as easily |
| `number_loops` | `Int` and `Float`: read and write in order and at random places | One element | Bounds checks and loads in tight loops |
| | `…_shared` | One element | The same writes to a vector that is used again later |
| | `int_build_and_filter`, `float_matrix_multiply` | One element, one multiplication | New vectors; vectors in a vector |
| `sorting` | The order of the type, a comparator, records by two fields, numbers that are nearly in order | One element | Calls of a comparator, and casts of elements that are references |
| `dicts` | Build, look up what is there and what is missing, go through all, count words | One key | Hashing and probing without updates of shared data |
| `parser` | Split into tokens, parse into a tree, evaluate it, all of them | One byte of the text | An ordinary program: enums, `case`, `try`, strings, a vector that grows, a dict of variables |
| `tail_calls` | `same_parameters`, `different_parameters` | One call | Cycles of functions by name. Equal parameters fit a jump, others have to be padded |
| | `scanner_states` | One byte | A state machine whose functions have parameters of different types |
| | `interpreter`, `function_in_record` | One instruction, one call | The next function is a value. The parameters are equal |
| | `continuations` | One node | The next function is a value with other parameters than its caller, and a new closure for each |
| `calls` | `fib`, `tak` | One call | The bare cost of a call |
| | `option_result` | One number | Results in several parts |
| | `closures`, `map_filter_fold`, `iterators` | One call, one element | Function values, passed to the library or kept in a vector |
| `strings` | Append, interpolate, write hex digits, look through bytes, find, split and join, compare | One piece, line, byte or comparison | Strings that grow in place, and bytes |
| `string_search` | `equal_…`, `order_…`, `sort_names`, `count_in_dict` | One comparison, one element, one key | Comparing strings of 8 and 1000 bytes, alone and in sorting and dicts |
| | `find_…`, `count_word`, `replace_word` | One byte of the text | Looking for text: a line at the end, one byte, and `find_worst`, where nearly every place looks like the start of it |
| | `prefixes`, `find_in_short`, `split_fields`, `split_lines` | One call, one part | Short texts, where the call itself counts |
| `awfy` | The programs of [AWFY](../awfy/README.md) | One solution, or one step | The mark to be reached, see [the plan](../../../docs/plans/archive/native-c-first-stage.md#how-to-decide) |

`awfy` runs the same functions as the suite, but with the rounds of this harness and other sizes. Left out are the
variants with `@std.buffer` (`*_mut`), which the first C backend does not have, and those that only write the same program in another way.

Cases of one program can influence each other. V8 optimizes a function for what it has seen, so a case that uses the same
function with vectors in another form can make an earlier one slower. Compare numbers of the same version of a program only.

## Rules for the programs

- **Host functions**: `println`, `error`, `now` and `f64_to_string`. No files, arguments, tasks or `Buffer`, and random numbers come from
  a generator in `harness.tw`. A program with a `Dict` also imports `random_i64`, because the runtime chooses the secrets of its
  hash function at the start. To see the imports:
  `target/twk build x.tw -o x.wat && grep '(import' x.wat`.
- **Little memory**: a side that never frees keeps everything it ever allocated. All rounds of a program together should
  allocate less than 4 GB. `--allocations` prints this for V8, as optimized and with its simple compiler only. The second number tells what
  a compiler needs that removes no objects. Take it with a grain of salt: headers have other sizes natively.
- **Nothing to compute beforehand**: sizes and seeds go through `harness.hidden`, whose result depends on the clock as far as
  a compiler can know. It is called again for each round. Where the same work is done several times in a round, the number of
  the repetition goes into it, so that it cannot be done once for all.
- **A checksum** that depends on all of the work. It has to be the same in every round, and on every side.
- **Ordinary Twinkle**, not code that is written for a known optimization.

## Adding a case

Add a `Benchmark` to the list at the end of a program, or a new program to `PROGRAMS` in `run.py`. Choose the size so that a round takes about a
millisecond, then look at `--allocations`, and at `late/early` in the output of the program. It should be close to 1.
