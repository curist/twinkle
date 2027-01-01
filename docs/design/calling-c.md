# Calling C

**Status:** steps 1 and 2 of the [order](#order) are built, see [the plan](../plans/archive/calling-c.md). [Using a C library](../calling-c.md) is the guide for users. The rules for programs are in [the spec](../spec.md#functions-of-c). The reasons behind the wider design are in
[A native backend through C](native-backend.md#calling-c).

## What it looks like

```text
extern "c" sqlite3 from "sqlite3.h" {
  type Db from "sqlite3"
  fn open(path: String, out db: Db?) Int from "sqlite3_open"
  fn close(db: Db) Int from "sqlite3_close"
  fn message(db: Db) String from "sqlite3_errmsg"
  fn busy_timeout(db: Db, ms: CInt) Int from "sqlite3_busy_timeout"
}

(code, db) := sqlite3.open("notes.db")
```

`twinkle.toml` says what to link. Without this section a project cannot use C, so it is always visible:

```toml
[c]
libraries = ["sqlite3"]
files = ["native/helper.c"]
```

## Rules

- **`from` gives the C name,** after an ordinary signature. Without it both names are the same. The C name is a string, so `SDL_Init` or `struct point` need no exception from
  the rule for uppercase and lowercase names. `from` and `out` stay free as names: they are only special before a string and before the name of a parameter.
- **`type Db from "sqlite3"`** is a pointer to that C type, which Twinkle only hands around. Like every extern type it is opaque, so the word `opaque` is not used here. `Db?` may be null. A null where `Db` is declared is an error at the call.
- **`out`** marks a pointer that C writes a result to. It is no argument in Twinkle, but one more part of the result, behind that of the function.
- **Numbers are `Int` and `Float`.** For results nothing else is needed: the generated code knows the C type and widens it. For parameters the size has to
  be named when it is not 64 bits: `CInt`, `CUInt`, `CSize`, `CFloat` and a few more. They only exist in these declarations, and callers pass an `Int`. A value that does not fit stops the program with an error.
- **`String` into C** is copied with a zero at the end, and lives until the call returns. A zero inside is an error.
- **`String` from C** is copied. If C expects somebody to free it, it is declared as a pointer type, copied with a function of the library, and freed with `defer`.
- **Methods work:** `db.close()`, as for extern functions today. A library around C best has a type of its own, `pub opaque type Database = .{ db: Db }`, so that its users never
  hold the pointer.
- **C has one home.** It appears in two places only: in a block `extern "c"`, and in the module `@std.cffi`, which has what a program needs around the declarations. No other module of the library knows
  about C. `Address` in there is a pointer to anything, and its methods copy the bytes behind it.
- **C never gets the address of an object.** Larger data goes through `Buffer`.
- **Everything else** (macros with odd arguments, structs by value) goes through a small C file of the project, until a later step.
- **C must not call back into Twinkle for now, nor call a function of the runtime** (`tw_...`), such as one that makes an object. In a program with tasks a call runs on the stack of the thread, and
  the collector does not search that one. C may call functions of its own as callbacks. **An ordinary build does not notice the mistake:** the program can crash, or lose an object. Only a build with `-DTW_CHECK_STOPS`, which is for tests of the
  runtime, notices when a call begins inside of another one.

## Clang checks the declarations

The generated C includes the real header. Tried with SQLite: clang refuses a misspelled function, too few arguments, the wrong pointer type, a pointer
declared as `Int`, and a 64-bit number for an `int` or a `size_t`. We turn these into errors at the declaration in the Twinkle file. What it cannot know: who frees memory,
whether a pointer can be null, and whether C keeps a pointer after the call.

It also does not know the types that a function like `printf` wants behind its named parameters.

## How it works

- **An adapter** in front of each function turns options, buffers and tuples into plain values, since their layout is the business of the compiler. After it, everything is numbers,
  strings, and pointers.
- **One generated C function** for each declaration does the rest (`codegen/c/c_calls.tw`). It checks all arguments, copies the strings, calls, copies strings that come back, frees the
  copies, and then checks what came back. In this order nothing is lost when an error ends a task. A single line has the call, and around it the thread says that it is outside.
- **A pointer** of C is in a small object of its own, because the collector could take a bare address for one of its objects.
- **Errors of clang** come out at the right line because of `#line` in the generated C. The sizes of numbers are compared by passing variables of the declared
  type, where clang refuses each implicit conversion that could lose something.
- **The trace of an error** starts at the call in the Twinkle file. The generated function has no place in the program, so it is left out like every function of a library.
- **Text** can be `const char *` or `const unsigned char *`, which libraries use without a difference in meaning. A function that writes to its parameter takes no `String`.

### What the SQLite example missed

Agreed with the author, to be built after the C backend is in `main`:

- **Constants of a header.** Now a program copies the number, and nobody compares it. The form is open, see [Constants](#constants-a-first-draft).

### Constants: a first draft

**Not settled.** The author leans to this for now, and wants to think about it more before it is built.

**Codes are an enum.** The `*` stands for the name of the variant as C writes it, so `Row` is `SQLITE_ROW`. A variant can name its constant itself.

```
type Code from "SQLITE_*" = { Ok, Busy, Row, Done, CantOpen from "SQLITE_CANTOPEN", Other(Int) }

fn step(s: Statement) Code from "sqlite3_step"
```

- Clang gives the numbers, in the step that compares the declarations. A name that the header does not have is an error, and so are two variants with one number.
- `Other(Int)` is required, since C can return any number, and a newer library has more of them. An enum of Rust has undefined behavior there.
- It works for results and for parameters.

**Flags and single values are constants with a type,** such as `create: Int from "SQLITE_OPEN_CREATE"` or `version: String from "SQLITE_VERSION"`. Flags are combined with `|`. Only fixed values, no
macros with arguments. `#define`, `enum` and `const` look the same.

**Open:**

- Flags as a list of variants, `[.ReadWrite, .Create]`, as in Swift. It reads better, but a `Vector` would mean one number here and an array of C elsewhere, and a number that C returns cannot always be split into names.
- The version in a header is that of the machine where the declarations were checked, not of the library that is loaded.

**Others:** ctypes for OCaml lists variants with their constants, takes a function for unexpected numbers, and asks a small C program for the values. c2hs for Haskell makes a type from `#define`s, and can
strip a prefix and convert names. Swift strips prefixes too. MoonBit passes an enum without payloads as a number, which is written by hand.

### Without generated C

The native code generator has no C for clang to look at, but declarations are to be compared with the header there too. LuaJIT does not do this: the author copies the
declarations into the program, and a mistake can crash it.

**Decided, not built:** `twk` writes a small C file with only the declarations, and clang compares it with the header, as today. The same step can ask for the layout of structs and
the values of constants, which the generator needs anyway. The answers go into **one file of the project**, next to `twinkle.toml`, with a part for each system. It is
text in a fixed order, so a change is easy to read in a diff, and it is committed. A library for Twinkle brings its own, so whoever uses it needs neither clang nor to know about the file. So a program runs without a C compiler as long as its declarations are the
ones in that file, and otherwise there is an error that says how to check them. To read headers ourselves would need a preprocessor and most of the declarations of C, with the
extensions that system headers use.

## Calls that take long

No keyword. Each call of C in a program with tasks says that its thread is outside, so it does not hold up a collection, and other threads go on with the other tasks. A program without tasks does not do this.

**Built:** a call takes about 70 more instructions in a program with tasks than in one without. It runs on the stack of the thread, not on that of the task, and there is no lock. The generated C puts arguments and results in one struct for it.

- **While one is in C for long, another thread runs the other tasks.** So there can be more threads than processors, but never more tasks that run at once. After the call the task waits for its next turn. Nothing has to be marked, and a short call costs no more for it.
- **A call may wait for any other task,** also for one that shares its range of addresses. [Long calls](long-calls.md) says how.
- **C has a whole stack for itself,** however deep the task is. If that is not enough, the task fails with `stack overflow`.

## Errors

`errno` is kept per call and read with a function of the standard library directly after it. A form that gives a `Result` can come later, if wrappers repeat the same lines.

## Order

1. Numbers, pointers, strings, `from`, linking, errors from clang at the right place. **Built.**
2. `out`, `Buffer`, C files of the project. **Built.**
3. Long calls, together with several threads. **Built.** More in [Long calls](long-calls.md).
4. Callbacks, structs, and bindings made from headers. **They are built in the [native code generator](../plans/machine-code.md), not in the C backend,** which only gets
   fixes once it is in `main`. **A rule for callbacks:** the frames of C are on the stack of the thread, and the library may
   have kept their addresses. So a task that waits inside of a callback can be copied aside like any other, but its thread is kept until the callback has returned, and runs no other task meanwhile.

## Other languages

From memory. OCaml, MoonBit and ReScript write `= "c_name"` after the signature, which reads like a body here. Haskell puts the C name first, Rust and Nim use an attribute, and Go
and Zig do not rename. Nim is closest to us: it compiles to C as well, and names the header.

## Decisions

| # | Question | Proposal | Otherwise |
| --- | --- | --- | --- |
| 1 | How is it declared? | **Settled:** a block `extern "c" name from "header.h"`, and `from "c_name"` for each function or type | `as`, where a line starts with the C name, or `=` |
| 2 | Are C's number types visible? | Only for parameters, only in declarations | Also as types of values: more to learn and to convert |
| 3 | Results through pointers | `out`, and a tuple comes back | `Buffer` by hand: nothing new, but tedious, and wrong offsets stay unnoticed |
| 4 | Long calls | No keyword, the runtime takes care | A mark on the declaration, which people forget |
| 5 | Permission | The section `[c]` in `twinkle.toml` | Always allowed |
