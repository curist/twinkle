# Traces of native programs

**Status:** built, on macOS and Linux. The table of numbers is from the finished version.

**Goal:** an error in a native program prints what it prints on Wasm: message, place, snippet, and the calls that led there. It works in a finished file, without
a debugger, `dSYM` or `addr2line`, on macOS and Linux, arm64 and x86-64. A program that does not fail pays next to nothing.

How it works now is in [the design](../../design/native-backend.md#traces). This is how it was chosen.

## The problem

When a program fails, the stack has addresses in machine code. Between them and a line of Twinkle are the C that we write, clang, which puts
functions into each other, and an object format for each system. Four questions follow:

1. How do we walk the stack?
2. How do we get from an address to a line of C, and through functions that clang put in place?
3. How do we get from there to Twinkle, without changing the C of a function when code above it moves?
4. Who writes the text?

## From an address to a line

| Way | Exact with inlining | Cost while running | Size | Code for each system | |
| --- | --- | --- | --- | --- | --- |
| **The assembly that clang writes, read by `twk` while building** | Yes: each `.loc` names all functions on the way | None | A few bytes for each call | None: a text with two spellings | **Chosen** |
| Debug data (DWARF) turned into a table while building | Yes | None | The same | Readers for ELF and Mach-O, with relocations, and for DWARF 5 | Much more code for the same table |
| DWARF read when the program fails, as libbacktrace does | Yes | None | Several times the code | On macOS it stays in the `.o` files, so a finished file has none | Not possible with one file |
| Labels from inline assembly at each call | No: clang copies and moves them, and nothing says into which function a copy went | It keeps clang from moving code | Small | None | Wrong with inlining |
| A position passed to each trap | Only the innermost place, not the callers | None, cold | Code at each trap | None | Half of the job |
| The position stored before each call, or a stack of our own | Yes | A store for each call, estimated at more than 1% | Code at each call | None | Not free |
| Tables for C++ exceptions as call-site tables | No positions, only regions | None | Large | Unwinder of each system | Does not fit |

With `-S` clang writes assembly in place of an object file. With `-gline-tables-only` it has the line of every instruction, and in a comment the way there:

```text
.loc  4 7 3     ; twinkle/pick:7:3 @[ twinkle/outer:12:16 @[ twinkle/main:3:1 ] ]
bl    _rt_arr__get
```

`twk` puts a label behind each call of Twinkle's code, writes a table with these labels at the end, and removes everything for debuggers. The
assembler does the calculation with addresses. There is nothing to link differently, static functions are no problem, and a program in parts gets a table for each part.

The weak point is that this comment is **not a promise of clang**. Clang 21 is the first that writes it, and it is there in 22, in zig 0.17 and
in Apple's clang 21. An older one is refused by `twk`, and the build ends. There is no second way. `--strip-debug` works with any clang.

Go and Zig were looked at. Go's compiler writes tables from addresses to lines and inlined calls by itself, much like this one, which is possible because the
compiler is its own. Zig reads DWARF when a program fails, and on macOS goes to the `.o` files for it, so a copy on another machine shows no lines.

## Walking the stack

**Frame pointers.** A frame has the address of the one before and the address to return to, on both processors and all systems. It is one loop. The builds have them already:
arm64 has them by default, and zig keeps them on x86-64 as well. The option is now explicit.

Tables for unwinding would free one register on x86-64. In return they need an unwinder for each system, and a program that ran out of stack in the middle
of making a frame is hard for them too. On x86-64 (emulated, so this is not exact) frame pointers take about 1% more instructions, which programs have always paid.

A task starts with a frame pointer of 0, where the walk ends. When the stack runs out, the handler of the signal has the registers. The function there may be about to make its
frame. The table says from which instruction on it has one, so nothing is guessed.

## Staying exact

Clang changes calls in two ways that a trace shows:

- **Two calls that end the same way become one**, for example two traps with the same message. `nomerge` forbids it.
- **A call at the end becomes a jump**, and the frame is gone. The specification says exactly which calls give up their frame (`return f(x)`), and those have `musttail`. For the
  others `disable_tail_calls` keeps the frame. A `return f(x)` that cannot be `musttail`, because the parameters differ, may keep a frame that Wasm has not. Its call has no
  position, so the trace leaves it out.

## Positions of Twinkle

The C of each function starts with `#line 1 "twinkle/NAME"`. So lines count from the start of the function, and its text has nothing that depends on the rest of the
program. The object file does not either. Only one block of data, apart from all functions, says which line of which function comes from where.

**This fits C files with stable names and contents**: a comment added at the top of a source file changes that block and nothing else. The block is
a file of its own, `positions.c`. The table of each file stays beside its code. The list of tables needs one line for each file.

It uses the same encoding as the section `twinkle.debug` of a Wasm module, which became smaller on the way.

What is stored, and what is not:

| | |
| --- | --- |
| Names | In their order, each without the start that it shares with the one before. A search goes through all of them anyway, once for a trace |
| Keys of the names | Only in the tables of calls, which must not depend on other files. The renderer calculates them from the names |
| Lines without a call | Left out. No return address leads there. A line has a call if a name is followed by arguments, which may be a macro without one, but never misses any |
| Offsets in the source | Left out. Line and column are enough, and the snippet is looked up by its line, also in a file that changed |
| The end of a position | Its number of characters on the first line, which is what gets underlined |
| Functions | The name of the function that a place is in, with its file, and only if our inliner put the code into another one |
| Distance and line | In one number, if the line is the same or one of the next six |
| Distances between calls | In units of four bytes on arm64 |

Compressing the data (zlib) would save more. But it needs memory when a program fails because it has none.

## The text

**The renderer in Twinkle is compiled to C and becomes a part of each program with traces**, as the collector is. So both backends run the same code from the frames on.

| | |
| --- | --- |
| It fails | The message comes without a trace |
| There is no memory | It gets fresh addresses of its own, and never touches the heap of the program |
| The stack is full | It runs on another one |
| Its names and types | It has its own, apart from those of the program |

A second version in C would be smaller, and the two would drift apart.

## Numbers

Instructions and bytes, which do not depend on what else a machine does. macOS on arm64, zig 0.17.1, `-O2`.

| | Without (`--strip-debug`) | With traces | |
| --- | --- | --- | --- |
| Benchmarks (`awfy.tw`), instructions | 9.905 G | 9.921 G | +0.2% |
| The compiler checking itself, instructions | 8.58 G | 8.60 G | +0.2% |
| `println("hello")`, file | 75 KB | 179 KB | The renderer is about 80 KB of code, and its names take 17 KB |
| The compiler, file | 8.7 MB | 10.2 MB | 0.5 MB is code with the renderer, 0.5 MB positions, 0.5 MB tables of calls |

- Before this, the compiler was 9.7 MB without any traces. 1 MB of that were tables for unwinding, which nobody reads and which are gone now.
- The code that is added besides the renderer is in cold places: each trap has a call of its own.
- A first build of a small program (`tools/native/programs/collections.tw`, instructions of all processes, the `twk` with Deno, Apple's clang). The first build with traces in a store also
  compiles the program that shows errors, once for each C compiler and system, which takes 9.8 G:

  | | Without | With traces, before | With traces | With traces, first in its store |
  | --- | --- | --- | --- | --- |
  | `-O2` | 32.6 G | 55.6 G | 37.5 G | 53.8 G |
  | `-O0` | 23.0 G | 48.1 G | 29.4 G | |
  | `--check` | 52.0 G | 118.6 G | 77.1 G | |

- What is left of it is the way through assembly: clang has to write it, `twk` to read it, and clang to read it again. For each operand the assembler for arm64 compares a name with those of all
  kinds of registers, which makes it slow: 2.9 G at `-O2`, and 16 G with sanitizers, whose text is much longer. The code for traces itself (`nomerge`, frames) takes clang 0.3% more.
- After a typical commit the share of this work that is done again is the same as without traces: 12% for half of the commits in [the plan for C files](../per-module-compilation.md).
- The new encoding also made the compiler as Wasm smaller, from 7.1 MB to 5.4.
- Storing the position before each call was not measured. It is at least one store for each call, and the other way costs none.

## What stays different

Nothing in what is printed for the errors that `tools/native/trace_check.py` compares: traps, `error`, failed externs, a full stack, and tasks, at `-O0` and `-O2`. Two things
can differ in principle:

- **How deep a stack is when it is full.** The sizes differ, so of several functions that call each other another one can be the innermost.
- **Errors that Wasm does not have**, such as a heap that is full. They have a trace too.

And there are limits:

- Only frames of Twinkle are shown. C libraries and the runtime are left out, as V8's frames are on Wasm. The walk needs their frame pointers. A C library that was
  compiled without them can end it early, and then the callers behind it are missing. This matters for callbacks from C, which do not exist yet. The generated function
  for a C call could note its own frame before the call, and a callback could go on from there.
- At most the 1000 innermost frames are noted, and about 30 lines shown, on both backends. V8 alone would give 10. So a full stack does not show where it started.
- An error before the program starts, such as a wrong `TW_HEAP_MB`, has no trace.
- With the address sanitizer (`--check`) a full stack is reported by the sanitizer.
- The file contains the path of the project's folder, since the source is read from there. `--strip-debug` leaves it out.
- `cc` has to be clang 21 or later. With an older one there is only `--strip-debug`.

## A line for each call that our inliner removed

Not built. Today `f` calling `g` calling `h`, with `g` put into `f`, shows `h` and then `g`, with the place in `g`. The line of `f` is missing. Clang's own inlining does not have this problem, since
its assembly names every function on the way.

**How it could work.** The inliner copies a body and walks all of it anyway. For each call that it removes, it would make a number for "code of this file, called from there", and
write it into the copied positions in place of the number of the file. So a position in the compiler stays as large as it is, and nothing else has to know. Calls inside of copied code
refer to the number that they were copied under, which gives the whole way. Only `debug_lines.tw` resolves the numbers. An origin in the stored data gets the origin and the position of
its call, and the renderer writes one line for each step. Code of the library would then need no rule of its own: its lines are left out like those of its frames.

**What it costs**, as an estimate from the compiler: our inliner puts named functions into others in about 3,200 places. Each needs an origin of its own, about 8 to 12 bytes with the changes from
and to it. That is 25 to 40 KB for the Wasm section and the same for the native file, less than half a percent of either. The work while compiling is one table entry for each removed call.
Functions that only the inliner of closures and the simplifier move are not in that number.

**What needs care:** passes that compare positions, a cache that stores optimized code, which would need the table too, and the limit of 1000 calls, which counts frames and not lines.

## What building it showed

- **Outlining** makes functions of instructions that are the same in several places, and calls inside of them seem to come from nowhere. Apple's clang did it in a build below `-O2`. It is switched off
  with `-mno-outline` for the C of a program.
- **`.subsections_via_symbols`** stands behind the debug sections on macOS. Whoever cuts these out must keep it.
- **A deadlock** has a trace on Wasm by chance: that of the last one that had to wait, or none if a task ended last. It is the same natively now.
