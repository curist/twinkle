# Using a C library

A native program can call the functions of any C library. You declare those that you need, and name the library in `twinkle.toml`. There is nothing to generate, and
the C compiler compares your declarations with the real header.

This page shows how. The exact rules are in [the specification](spec.md#functions-of-c), what the library has for it in [`@std.cffi`](API.md#stdcffi), and the reasons for them in [the design](design/calling-c.md).

## A first program

The library is the one for mathematics, which every system has. The project is a folder with two files.

`twinkle.toml`:

```toml
[project]
name = "triangle"
entries = ["main.tw"]

[c]
libraries = ["m"]
```

`main.tw`:

```tw
extern "c" math from "math.h" {
  fn hypot(a: Float, b: Float) Float
  fn split(x: Float, out exponent: CInt) Float from "frexp"
}

println(math.hypot(3.0, 4.0))

(fraction, exponent) := math.split(20.0)
println("20 is ${fraction} * 2 ^ ${exponent}")
```

Build it and run it. You need zig or clang.

```bash
twk build main.tw --native -o triangle
./triangle
```

It prints:

```text
5
20 is 0.625 * 2 ^ 5
```

- **`extern "c" math from "math.h"`** names the header. `math` is the name in Twinkle for everything in the block.
- **`from "frexp"`** gives the name in C, if you want another one in Twinkle.
- **`out`** is for a pointer through which C gives a result. It is no argument of the call, but one more result.
- **`[c]`** has to be there, also when it is empty. So everybody can see that a project uses C.

If a declaration does not fit the header, the build fails and shows the line in your Twinkle file. Only functions that the program uses are compared.

## Types

| In the header | Parameter | Result |
| --- | --- | --- |
| `int64_t` | `Int` | `Int` |
| `int`, `unsigned`, `size_t`, `uint8_t`, … | `CInt`, `CUInt`, `CSize`, `CUInt8`, … | `Int` |
| `double` | `Float` | `Float` |
| `float` | `CFloat` | `Float` |
| `bool`, or an `int` that means yes or no | `Bool` for `bool`, `CInt` for `int` | `Bool` |
| `const char *` with a zero at the end | `String` | `String` |
| `const char *` that may be null | `String?` | `String?` |
| `thing *` | `Thing`, with `type Thing from "thing"` | `Thing` |
| `thing *` that may be null | `Thing?` | `Thing?` |
| `void *` or `char *` to memory that C reads or fills | `Buffer` | |
| Any pointer, as an address of bytes to copy or free | `Address` of `@std.cffi` | `Address`, `Address?` |
| `int *`, `thing **` and others that C writes to | `out n: CInt`, `out t: Thing?` | |

You always pass and get an `Int`. The names with `C` only say how large the number is in C, and exist only in declarations. A number that does not fit
stops the program with an error.

A function whose first parameter is a pointer type is a method of it: `fn close(thing: Thing)` is called as `thing.close()`.

If a pointer can be null, write the `?`. The compiler cannot see that in a header. Without it, a null stops the program at the call.

**Constants** of a header, such as `#define SQLITE_ROW 100`, cannot be declared. Write them down in Twinkle, next to the declarations:

```tw
sqlite_row := 100
```

A macro that looks like a function can be declared like one.

## Text and bytes

`String` is always a copy. The copy that C gets lives until the call returns. The one that you get is yours, whatever C does with its own later.

This is for text that ends with a zero, as most functions want it. A `String` with a zero byte inside stops the program at the call. So does text from C that is
not UTF-8. If either can come from outside, use bytes and a length.

**Bytes that C has** come to you as an address. Declare it as `Address` of `@std.cffi`, which fits every pointer, and copy them:

```tw
use @std.cffi.{Address}

extern "c" c from "thing.h" {
  type Thing from "thing"
  fn data(thing: Thing) Address? from "thing_data"
  fn size(thing: Thing) Int from "thing_size"
}

fn bytes_of(thing: Thing) Vector<Byte> {
  case thing.data() {
    .Some(address) => address.bytes(thing.size()),
    .None => [],
  }
}
```

- **`address.bytes(count)`** copies so many bytes. Nothing can check that C has so many: with a wrong number the program can crash, or read something else.
- **`address.bytes_until_zero()`** copies up to the first zero, for text that may not be UTF-8.
- **`String.from_utf8(bytes)`** makes a text of them, or `.None` if they are none.

**Bytes that C gets** are in a `Buffer` of `@std.buffer`, memory at a fixed address. C can read it and fill it. `buffer.from_bytes(text.utf8_bytes())` and `b.len()` are what a function with a length
wants. Free it with `b.free()`.

## Who frees memory

Twinkle frees its own values. It knows nothing about memory of C, and never frees a pointer that C gave. The documentation of the library says what to do:

- **The library keeps it.** A `String` as result is right: it is copied at once. With a pointer, copy what you need before the library changes it.
- **You have to free it.** Declare it as `Address` or a pointer type of your own and not as a `String`, or it is lost. Use `defer` for the function that frees it.
- **The library wants to keep yours.** Then a `String` or a `Buffer` that you free is wrong: C would read it after its end. Look for a way to make the library copy it, or free
  the `Buffer` only when the library is done with it.

`defer` does not run after an error that stops the task, such as an index out of bounds. If the program goes on without this task, the memory stays in use. So do things that can go wrong before you
open something or after you closed it.

## A small C file of your own

Some things cannot be declared: `errno`, callbacks that stay in C, structs that are not behind a pointer, constants that are addresses. Write a small C file that gives them a simple form, and name it under `files`.

This example asks the system for the real path of a file. The text has to be freed, and the reason for an error is in `errno`.

`twinkle.toml`:

```toml
[project]
name = "real_path"
entries = ["main.tw"]

[c]
files = ["native/files.c"]
```

`native/files.h`:

```c
#pragma once

// Null if there is no such file, and then `error` says why. The caller frees the text.
char *real_path(const char *path, int *error);
```

`native/files.c`:

```c
#define _DEFAULT_SOURCE
#define _DARWIN_C_SOURCE
#include "files.h"

#include <errno.h>
#include <stdlib.h>

char *real_path(const char *path, int *error) {
  char *found = realpath(path, 0);
  *error = found ? 0 : errno;
  return found;
}
```

`main.tw`:

```tw
use @std.cffi.{Address}

extern "c" c from "native/files.h" {
  fn real_path(path: String, out error: CInt) Address?
}

extern "c" libc from "stdlib.h" {
  fn free(memory: Address)
}

extern "c" errors from "string.h" {
  fn message(code: CInt) String from "strerror"
}

fn real_path(path: String) String!String {
  (found, code) := c.real_path(path)
  address := try found.ok_or_else(fn() { errors.message(code) })
  defer libc.free(address)
  String.from_utf8(address.bytes_until_zero()).ok_or("the path is not UTF-8")
}

println(real_path("/./"))
println(real_path("/no/such/file"))
```

It prints:

```text
Ok("/")
Err("No such file or directory")
```

**C must not call back into Twinkle,** nor call a function of the runtime (their names begin with `tw_`). Nothing tells you if it does: the build succeeds, and the program
can crash or lose a value. If a library wants a callback, write it in C, in your own file. There it can collect what comes, for a second function to hand over when the call has ended.

Read `errno` in C, in the same function as the call. In Twinkle it would be too late: other things run in between, maybe in another thread.

## A module around a library

Declarations are close to C, and easy to use wrongly. Put them into a module that gives the rest of the program something better:

- **A type of your own around the pointer.** `pub opaque type Database = .{ connection: Connection, … }` hides it, so nobody else can free it or use it after its end.
- **One function that closes,** which its users call with `defer`. Remember in a `Cell` that it is closed, and give a clear error for any use after that. C would crash, or worse.
- **`Result` for what can go wrong outside.** Turn the codes and messages of the library into an error type with a `to_string`. Take the message before the next call, which may change it.
- **`error(...)` for mistakes of the program,** such as a wrong number of arguments.

Check as much as you can before you call C. A mistake in C code does not give a Twinkle error with a trace. It can end the program, or change memory without a word.

## Calls that take long, and tasks

A call needs nothing special if it takes long. The other tasks go on meanwhile, in other threads. A call may even wait for something that another task does.

Tasks run at the same time and move between threads. So ask two questions about a library:

- **May several threads use it?** If not, or if they may not use the same handle, let tasks take turns. A channel with one value does that: who has received the value may call, and sends it back
  afterwards. Send it back on every way out.
- **Does something belong to a thread,** such as the last error? Then two calls that belong together have to be one function in a C file.

## Building

```bash
twk build main.tw --native -o program
```

- **`libraries = ["sqlite3"]`** is what `-lsqlite3` is for a C compiler.
- **`files = ["native/files.c"]`** are compiled with the program. Their paths, and those of your headers, start at the folder with `twinkle.toml`.
- **Folders** in which the headers and libraries of your machine are do not belong in the project. Give them to the build: `--c-options "-I/opt/thing/include -L/opt/thing/lib"`.
  An option cannot have a space in it. A native `twk test` and `twk run` have no such option, though both need a C compiler for a program that calls C. There the variables `CPATH` and `LIBRARY_PATH` name the folders.
- **On Linux, set `CC=clang` for libraries of the system.** With zig, the program gets a C library of its own, so that it runs on every
  distribution, and then those of the system do not fit. A library that is part of your project as C files works with both.

If the build fails, the first line of the error says what happened: a library or header that is not there, an option that the C compiler does not know, no room on the disk. Then comes what the C
compiler or the linker wrote, and the lines with `help` say what you can do.

`twk check` and the editor need no C compiler and no library.

**Wasm cannot call C.** A build without `--native` gives an error at the declaration, if the program uses it. So do `twk run` and `twk test` of the `twk` from npm. A module that has
declarations nobody calls does no harm.

**What does not work yet:** callbacks into Twinkle, structs by value, constants, functions with more than four results, and declarations made from a header.

## A larger example: SQLite

[examples/sqlite](../examples/sqlite) is a module for the database SQLite, and a program that keeps notes with it. SQLite is on every Mac. On Debian the package is `libsqlite3-dev`.

```bash
cd examples/sqlite
twk build main.tw --native -o notes
./notes add "buy bread" home shop
./notes list
```

To use it in your project, copy `sqlite.tw` and the folder `native`, and add this:

```toml
[c]
libraries = ["sqlite3"]
files = ["native/bind.c"]
```

This is all that a program sees of it:

```tw fragment
use sqlite
use sqlite.{Database, SqlError}

fn add(db: Database, title: String) Int!SqlError {
  done := try db.run("insert into notes (title) values (?)", [.Text(title)])
  .Ok(done.last_id)
}

fn titles(db: Database) Vector<String>!SqlError {
  db.query("select title from notes", [], fn(row) { row.text("title") })
}
```

What is worth a look, for a module of your own:

- **`open`** gets the handle with `out`, and closes it also when SQLite says that something went wrong.
- **`bind`** passes texts with their length. **`value`** copies what SQLite owns, before the next call.
- **`native/bind.c`** has the few calls that need the address of a function.
- **`in_turn`** lets one task at a time use the connection, and gives an error only after the next one may go on.
- **`sqlite_tests.tw`** asks SQLite after `close` whether any of its memory is still in use. Most libraries that allocate have a way to ask that, and it finds what was not freed.

[The design of the module](design/sqlite.md) says why transactions and tasks work as they do.
