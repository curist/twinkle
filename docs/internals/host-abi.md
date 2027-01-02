# Host ABI Reference

Twinkle compiles to WebAssembly GC modules that import every host capability from
a single namespace, **`"twinkle_runtime"`**. Any host (browser, Node.js,
Wasmtime) must provide the imports a given module actually references to run it.
A module only imports what it uses, so most programs reference a small subset.

The `twinkle_runtime` namespace holds two kinds of functions, but they share one
import module:

- **Core builtins** — console I/O, float formatting, and numeric parsing — are
  emitted directly by the compiler (from `rt.core`, `rt.str`, and the intrinsics
  module). They are not user-declarable. The stage0 (Rust) compiler also emits a
  host-side linear-memory buffer shim (`buf_*`) here; the boot compiler
  implements those in Wasm instead.
- **OS / process / filesystem / stdin capabilities** are declared in stdlib
  source with `extern twinkle_runtime { … }` (see `@std.fs`, `@std.io`,
  `@std.proc`, `@std.time`, `@std.timestamp`) and auto-bridged by the JS runtime.

A separate `"task"` namespace carries the cooperative-concurrency intrinsics
(`task_create`, `suspend_await`, `channel_*`, …) and appears only when a program
uses `Task`/`Channel`; it is provided by the JSPI scheduler in the JS runtime.
This is an internal runtime namespace, not a user extern namespace. Browser hosts
without JSPI may still provide fail-on-use task stubs so modules that import but
do not execute task operations can link and run synchronous paths.

A task or channel is an `anyref` in this namespace. The host makes it in `task_create`, `channel_new` or
`channel_bounded`, the program keeps it in the only field of its `Task` or `Channel` object, and gives it back in every
other call. In JavaScript it is an ordinary object with the state. The engine has one collector for both sides,
so results, and channels with the values in them, are freed when the program cannot reach them any more. Three things stay:

- **A task that waits**, with its stack, also if nobody can wake it.
- **A failure that nobody asked for**, since it is reported when the program ends, and JavaScript does not
  say when a task is gone without a `FinalizationRegistry`, which the runtime does not use. So a server whose tasks fail for ever grows slowly,
  by the error object of each. Tasks that are awaited, or that handle their errors, leave nothing. Native programs
  keep only the first of these failures.
- The last task that ran, until the next one does.

Until December 2026 the same functions took and gave a number (`i32`). The runtime does not run tasks of modules that were compiled
that way: `task_create`, `channel_new` and `channel_bounded` throw an error that says to compile the program again. Other code in such a module works, for example an
older compiler that builds a newer one.

Generated `build --lib` callback shims use the internal `"twinkle.lib"`
namespace (`cb_*` imports). Like `"twinkle_runtime"` and `"task"`, these imports
must be installed by the host runtime before any generic user-extern resolution.

The reference host implementation lives in `tools/js_runtime/runtime.mjs`
(`makeHostImports`). The Rust compiler only builds Wasm; it does not run it, so
there is no Rust reference host.

> Historical note: OS functions were once compiler-internal `__host_*`
> intrinsics, and core builtins imported under a separate `"host"` module. Both
> are gone — every host import is now an ordinary `twinkle_runtime` symbol.

---

## Declaring runtime imports (`extern twinkle_runtime`)

stdlib modules declare runtime capabilities directly:

```tw
extern twinkle_runtime {
  fn read_file(path: String) Vector<Byte>!String
  fn write_file(path: String, text: String) Void
  fn exit(code: Int) Never
}
```

Extern functions must declare a return type (there is no body to infer one from);
use `Void` for fire-and-forget calls.

The compiler maps each extern parameter/result to its Wasm boundary type and,
where a parameter or result is a `Vector<Byte>` or `Vector<String>`, inserts the
conversions between the vector and an array around the call
(`rt_arr__to_array_byte` / `rt_arr__owned_from_array_byte`, and
`rt_arr__to_array` / `rt_arr__from_array`). So the host never sees how a vector is
stored. `Vector<Byte>!String` (the `read_file` shape) crosses as a `$Variant`
with the array of bytes as `payload[0]`, and is rebuilt into the typed `Result`
after the call. `String!String` (the `read_file_string` shape) likewise crosses as
a `$Variant`, with a `String` as `payload[0]`. Diverging fns may be declared
`Never` (emits no result).

The JS runtime provides all of `twinkle_runtime.*` from `makeHostImports`. The
generic extern bridge can also marshal `bytes`/`strvec`/`readfile` kinds for
*externally-provided* imports, but `makeHostImports` pre-populates these entries,
so it deliberately bypasses that path (see `bridgeExternImports`).

---

## Type Conventions

All string arguments and return values use the runtime string type
(`ref null $rt_types__String`), a struct of an array that starts with the bytes
of the string in UTF-8, and the number of these bytes:

```wat
(type $rt_types__ArrayByte (array (mut i8)))
(type $rt_types__String (struct
  (field $bytes (ref $rt_types__ArrayByte))
  (field $len i32)))
```

The array may be longer than the string and may hold other strings, so a host
must take the length from the struct, and must not write to the array. A string
that a host makes has an array of just its bytes. The JS runtime never sees the
fields: its bridge module (`boot/compiler/codegen/bridge.tw`) converts strings.
The types are compared by their structure, so a program and the bridge must come
from compilers that agree on it.

A `Vector<Byte>` crosses as `ref null $rt_types__ArrayByte`, the type of array that
strings have too, with one element for each byte of the vector and no more.
The two sides treat it differently:

- **From the program to the host** it can be the array of the vector itself. The host
  reads it before the call returns, or before it suspends, and must not write to it
  or keep it. The JS runtime copies it, so a `Uint8Array` that a host function gets
  is its own.
- **From the host to the program** it becomes the array of a vector. The program
  writes to it in place, so the host makes a new one for each value. The JS runtime
  copies out of the `Uint8Array` that a host function returns.

Other arrays, of strings among them, are `ref null $rt_types__Array`
(`(array (mut anyref))`).

### Version of the form of values

A module that exchanges values with its host has the import
`twinkle_runtime.abi_2: () → ()`. It is never called. The number counts up when
values start to cross in another form, so that a program and a runtime which would
misread each other do not start:

- A runtime that has no function of this name says that the program needs a newer
  one.
- The JS runtime refuses a module that imports from `twinkle_runtime`, has
  externs or exports vectors, but does not have the import: an older version of
  the compiler made it, and it has to be built again.

A library that exports a function or value with a record with one field also has the import
`twinkle_runtime.one_field_records: () → ()`, which is never called either. Such a record is its field
in the program, so the runtime has to make and read it (`{"kind":"field",…}` in the section
`twinkle.exports`). All other modules stay as they are, so the number did not change.

A new host function does not change the number, since a module that needs it names
it anyway. A library without vectors, strings, externs or checked arithmetic stays without imports. Checked arithmetic traps through `error` with a message, so it imports `error` and names the form too.
To change the form, change `host_ABI` in `boot/compiler/codegen/codegen.tw`,
`HOST_ABI` in `runtime.mjs`, and the import in `src/runtime/core.rs`.

---

## Core builtins

Emitted by the compiler (not declared in source).

### Console I/O

| Import | Signature | Description |
|---|---|---|
| `twinkle_runtime.print` | `(ref null $String) → ()` | Write string to stdout (no newline) |
| `twinkle_runtime.println` | `(ref null $String) → ()` | Write string to stdout with newline |
| `twinkle_runtime.eprint` | `(ref null $String) → ()` | Write string to stderr (no newline) |
| `twinkle_runtime.eprintln` | `(ref null $String) → ()` | Write string to stderr with newline |
| `twinkle_runtime.error` | `(ref null $String) → ()` | Trap with error message (must not return) |

Source: `src/runtime/core.rs` (stage0), `boot/compiler/codegen/runtime/core.tw` (boot)

### String conversion

| Import | Signature | Description |
|---|---|---|
| `twinkle_runtime.f64_to_string` | `(f64) → (ref $String)` | Format a float as a decimal string |

Needed because float-to-string formatting is complex to implement in pure Wasm.
Integer and boolean conversions are handled entirely in the runtime module (`rt_str`).

### Numeric parsing

| Import | Signature | Description |
|---|---|---|
| `twinkle_runtime.parse_float` | `(ref null $String) → (f64, i32)` | Parse float from string; returns `(value, ok)` where `ok=1` on success |

The public APIs are `Int.from_string` and `Float.from_string`. Integer parsing is
implemented in pure Wasm (no host import needed); float parsing delegates here
because decimals, exponents, and special values are impractical in inline Wasm.

### Random numbers

| Import | Signature | Description |
|---|---|---|
| `twinkle_runtime.random_i64` | `() → (i64)` | 64 random bits, new ones for each call, from a source that is fit for secrets |

Only programs that have dicts import it. They call it from the start section of the module,
so before `__twinkle_start` and while the module is being instantiated, and keep the numbers as
the secrets of the hash of dict keys: whoever chooses the keys of a dict must not be able to
choose many with the same hash. See [../design/dict-hash.md](../design/dict-hash.md).

The JS runtime takes the numbers from `randomI64()` of the host adapter if it has that. The
adapter for Node does, with `randomFillSync` of `node:crypto`, because Node takes longer to set up
`globalThis.crypto`. Otherwise they come from `crypto.getRandomValues`, as in browsers. If
the engine does not have that either, there is no `random_i64`, and a program with dicts does not
load.

Source: `boot/compiler/codegen/runtime/dict_hash.tw`. The stage0 compiler, which only builds the
boot compiler, has a hash without secrets and does not import the function.

### Linear-memory buffer shim (stage0 only)

The stage0 (Rust) compiler emits `buf_alloc` / `buf_free` / `buf_load_*` /
`buf_store_*`, among them those for the bytes of a whole vector, as host imports, used only when the guest exports no memory of its
own. The boot compiler implements these as ordinary Wasm functions, so
boot-compiled programs never import them.

---

## OS / process / filesystem / stdin

Declared via `extern twinkle_runtime` in the stdlib.

### File I/O

| Import | Signature | Description |
|---|---|---|
| `twinkle_runtime.read_file` | `(ref null $String) → (ref null $Variant)` | Read file as bytes; returns `Result<Vector<Byte>, String>` |
| `twinkle_runtime.read_file_string` | `(ref null $String) → (ref null $Variant)` | Read file straight to a host-validated `String`; returns `Result<String, String>` (Err payload `"invalid-utf8"` for invalid UTF-8, else the I/O message). Backs `fs.read_text` |
| `twinkle_runtime.write_file` | `(ref null $String, ref null $String) → (ref null $String)` | Write string to file (path, content); returns `""`, or what failed |
| `twinkle_runtime.write_bytes` | `(ref null $String, ref null $ArrayByte) → (ref null $String)` | Write byte array to file (path, bytes); returns the same |
| `twinkle_runtime.mkdirp` | `(ref null $String) → (ref null $String)` | Create directory and parents; returns the same |
| `twinkle_runtime.read_dir` | `(ref null $String) → (ref $Array)` | `""` or what failed, then each entry as its kind (`f`, `d` or `o`) and its name |
| `twinkle_runtime.exists` | `(ref null $String) → (i32)` | Check if path exists (1=yes, 0=no) |
| `twinkle_runtime.rename` | `(ref null $String, ref null $String) → (ref null $String)` | Give a file or folder another path, in one step; returns `""`, or what failed |
| `twinkle_runtime.remove` | `(ref null $String) → (ref null $String)` | Remove a file, a link or an empty folder; returns the same |
| `twinkle_runtime.remove_all` | `(ref null $String) → (ref $Array)` | Remove a file or link, or a folder with all that is in it; returns `""` or what failed, then the entry that it is about |
| `twinkle_runtime.make_temp_dir` | `(ref null $String) → (ref null $Variant)` | Make a new folder in the given one; `Ok` with its path, or `Err` with what failed |
| `twinkle_runtime.make_temp_file` | `(ref null $String) → (ref null $Variant)` | The same for an empty file |
| `twinkle_runtime.touch` | `(ref null $String) → (ref null $String)` | Set the time of the last change to now; returns the same |
| `twinkle_runtime.file_info` | `(ref null $String) → (ref $Array)` | `""` or what failed, then kind, size in bytes, and time of the last change in seconds, as text |

What failed is `not-found` or `permission-denied`, or the reason in words for everything else, such as `not a directory`. It does not
name the path or the call, since `@std.fs` puts the path of the program into the error.

**`make_temp_dir` and `make_temp_file`** get the folder from the program, which looks at `TMPDIR` itself. So all hosts agree on it, also where
the language of the host has another idea of the place. The path that they give is absolute. The new name must not be there yet, and
finding that out and making it is one step of the system (`mkdtemp`, `mkstemp`, or an exclusive open): a host that first looks and then makes is wrong. The rights are 0700
and 0600.

**`remove_all`** goes on after an error, and gives the first one. The entry is a path from the given one on, such as `a/b`,
or `""` if the error is about the given path itself. What disappears meanwhile is no error. It must
not follow links, needs no stack for deep folders, and keeps no folder open for each level. Which paths are too dangerous is
decided in `@std.fs` before the call. The native version (`tools/native/twinkle_host_temporary.h`) starts each step from an
open folder, so that somebody who exchanges folders for links meanwhile cannot lead it elsewhere. Node has no such
calls, so `tools/js_runtime/node_host.mjs` goes by paths.

In JavaScript these are `makeTempDir`, `makeTempFile` and `removeAll` of the host adapter. An adapter without them, as in browsers, gives an
error that says so.

### Buffer (linear-memory) file I/O

Used by `@std.fs`'s `read_buffer`/`write_buffer` to move bytes directly through
linear memory. `ptr`/`len` index the guest's exported memory (or a host-side
shim when the guest exports none).

| Import | Signature | Description |
|---|---|---|
| `twinkle_runtime.read_buffer_open` | `(ref null $String) → (i64)` | Read a file and keep its content; returns its length, or `-1` if it is missing, `-2` if it may not be read, `-3` otherwise |
| `twinkle_runtime.read_buffer_take` | `(i64) → ()` | Put the kept content at `ptr`, where the program made room for it, and forget it |
| `twinkle_runtime.write_buffer_raw` | `(ref null $String, i64, i64) → (ref null $String)` | Write `[ptr, ptr+len)` to file; returns `""`, or what failed |

The program calls `read_buffer_open` and `read_buffer_take` right after one another. A
single call would have to allocate in the memory of the program, so the host would
have to call back into it.

### Process

| Import | Signature | Description |
|---|---|---|
| `twinkle_runtime.args` | `() → (ref $Array)` | Command-line arguments as array of strings |
| `twinkle_runtime.env` | `(ref null $String) → (ref $Array)` | Get environment variable; returns 1-element array or empty |
| `twinkle_runtime.cwd` | `() → (ref $String)` | Current working directory |
| `twinkle_runtime.exit` | `(i64) → ()` | End the whole program with this exit code (declared `Never`; must not return). See [the end of a program](#the-end-of-a-program) |
| `twinkle_runtime.now` | `() → (f64)` | Milliseconds since about the start of the program, from a clock that nobody sets |
| `twinkle_runtime.unix_ms` | `() → (i64)` | Milliseconds since the start of 1970 in UTC, from the clock of the machine. Rounded down, also before 1970 |
| `twinkle_runtime.run_wasm` | `(ref null $ArrayByte, ref null $Array, ref null $String) → (i64)` | Run a child Wasm module (bytes, argv, source_root); returns its exit code |
| `twinkle_runtime.runs_wasm` | `() → (i32)` | True (1) if `run_wasm` works. In a native program it does not |
| `twinkle_runtime.run_process` | `(ref null $Array, ref null $String, ref null $Array) → (ref $Array)` | Start a program and wait for its end. Gets its words, the folder, and names and values of further variables, one after the other. Returns `""` or why it does not start, then the exit code, and its output and errors as text |
| `twinkle_runtime.become_program` | `(ref null $String, ref null $Array) → (ref $String)` | Only in native programs: the program at this path takes the place of the running one, with these arguments. Only returns if that does not work, with the reason as `run_process` has it. The native `twk run` ends with it |
| `twinkle_runtime.start_image` | `(ref null $ArrayByte, ref null $Array) → (ref $String)` | Only in native programs: the running one starts once more in the same process and becomes the program in this [image](../design/running-from-memory.md#the-image), with these arguments. Only returns if that does not work, with the reason. A program that uses it has the loader for images in it |
| `twinkle_runtime.run_image` | `(ref null $ArrayByte, ref null $Array) → (ref $Array)` | Only in native programs: the same in another process, with an empty input, and waits for its end. Returns what `run_process` returns. The compiler's own tests use it |
| `twinkle_runtime.runs_images` | `() → (i32)` | True (1) if `start_image` and `run_image` work on this system |

The third arg of `run_wasm`, `source_root`, is the absolute directory that the child's
project-relative `twinkle.debug` paths are safe-joined against when the
renderer reads a source snippet (empty string disables snippet reads).

### `try` outside of functions

| Import | Signature | Description |
|---|---|---|
| `twinkle_runtime.try_failed` | `(ref null $String) → ()` | A `try` in the statements of a module or in a test block met an error with this text. The host remembers it with the place of the call, and returns |
| `twinkle_runtime.end_after_try` | `() → ()` | Ends the program with that error, and returns if there is none. Called when the `defer`s have run |

From `try_failed` on, the program only goes on for its `defer`s. However it ends then, the host shows this error and gives exit code 1. A program without
such a `try` does not import them.

### Tests

| Import | Signature | Description |
|---|---|---|
| `twinkle_runtime.test_program` | `(ref null $ArrayByte, ref null $Array, ref null $String) → (i64)` | For `twk test`: make a program ready to run (bytes, argv, source_root). Returns its number |
| `twinkle_runtime.run_test` | `(i64, i64) → (ref $Array)` | Run the program with this number for the test with that number, or -1 for the whole program. A single test fails at [its limits](../design/test-blocks.md#how-it-works). If somebody interrupts it, returns only the exit code for `twk`. Otherwise returns the exit code, the report of a failure, the numbers of `tests_ran` or `""`, what a single test printed, the `times` of `tests_ran` or `""`, and the microseconds that the run took and in which its process worked, as two numbers in one text. The second one is missing if the process ended too early, and the text is `""` for a test that was stopped at a limit |
| `twinkle_runtime.chosen_test` | `() → (i64)` | In a program made of test blocks: the number of the test to run |
| `twinkle_runtime.tests_ran` | `(i64, i64, i64, ref null $String) → (i32)` | How many tests of the suites passed, failed and were left out, and `times`, which tests took long, as the text of `boot/stdlib/testing/long_tests.tw`. True (1) if the host tells the user, so that the program does not |

`twk test` compiles all chosen test blocks of a project into one program. Its entry makes the values of the modules, asks for
`chosen_test` and calls that test. The numbers follow the order of the source, which is written once, as `in_order` in
`boot/compiler/test_blocks.tw`.

Each run is a new instance of the module. All runs are in another process than `twk`, one after the other: it is `twk` itself, started with
`TWK_TEST_PROCESS`, and `tools/js_runtime/test_process.mjs` has both sides of it. In V8 a full heap ends the whole
process, and a loop without an end lets nothing else happen in it. If the process ends too early, the run in it has failed and the next one
starts a new process. Programs that run as tests have no input and no terminal.

| Only in native programs | Signature | Description |
|---|---|---|
| `twinkle_runtime.start_tests` | `(ref null $String, ref null $Array) → (ref $String)` | For `twk test`: start the native program at this path, which has test blocks or is a test program, with these arguments. Returns `""`, or why it does not start |
| `twinkle_runtime.start_tests_from_memory` | `(ref null $ArrayByte, ref null $Array) → (ref $String)` | The same for a program in an [image](../design/running-from-memory.md#the-image), which a new start of the running one takes over in another process |
| `twinkle_runtime.next_result` | `() → (ref $Array)` | Wait for the next test that ends: its number, and what `run_test` returns. Only the number and the report if somebody interrupted it. After the last one, `""` and the exit code of the program |

A native `twk` has no `test_program` and `run_test`. Its test program splits into a process for each test, see [the design](../design/test-blocks.md#native-tests).

### Stdin / stdout (byte streams)

| Import | Signature | Description |
|---|---|---|
| `twinkle_runtime.stdin_read_chunk` | `(i64) → (ref $ArrayByte)` | Read up to `max_bytes`; empty array at EOF |
| `twinkle_runtime.stdin_read_timeout` | `(i64, i64) → (ref $ArrayByte)` | Read up to `max_bytes`, waiting at most `timeout_ms` |
| `twinkle_runtime.stdin_eof` | `() → (i32)` | True (1) after stdin reaches EOF |
| `twinkle_runtime.stdout_write_bytes` | `(ref null $ArrayByte) → ()` | Write raw bytes to stdout |
| `twinkle_runtime.stderr_write_bytes` | `(ref null $ArrayByte) → ()` | Write raw bytes to stderr |
| `twinkle_runtime.is_terminal` | `(i64) → (i32)` | True (1) when standard fd `0`, `1`, or `2` is attached to a terminal |

**Async (JSPI):** `sleep`, `stdin_read_chunk`, `stdin_read_timeout`, the
functions of connections below that wait, `run_process` and `run_wasm` are Promise-suspending under the JSPI runtime. The JS runtime installs
their suspending implementations on `twinkle_runtime` after the extern imports are
bridged (see the `hasJspi` block in `runtime.mjs`). Under a synchronous runtime,
`sleep` and `run_process` trap, since they require the async runtime. `run_process` does so
in a library too.

| Import | Signature | Description |
|---|---|---|
| `twinkle_runtime.sleep` | `(i64) → ()` | Suspend for at least `ms` milliseconds (JSPI only) |

### Connections (`@std.net`)

| Import | Signature | Description |
|---|---|---|
| `twinkle_runtime.net_listen` | `(ref null $String, i64) → (ref null $Variant)` | Host and port. `Ok` with the number of a listener as text, or `Err` with the word for a failure |
| `twinkle_runtime.net_port` | `(i64) → (i64)` | The port of a listener |
| `twinkle_runtime.net_accept` | `(i64) → (i64)` | The number of the next connection, or 0 once the listener is stopped |
| `twinkle_runtime.net_stop` | `(i64) → ()` | Close a listener |
| `twinkle_runtime.net_connect` | `(ref null $String, i64, i64) → (ref null $Variant)` | Host, port and milliseconds, a result as of `net_listen` |
| `twinkle_runtime.net_read` | `(i64, i64, i64) → (ref null $Variant)` | Connection, most bytes, milliseconds. `Ok` with bytes, none of them at the end |
| `twinkle_runtime.net_write` | `(i64, ref null $ArrayByte, i64) → (ref null $String)` | Connection, bytes, milliseconds. The empty text, or the word for a failure |
| `twinkle_runtime.net_close` | `(i64) → ()` | Close a connection |

A listener or connection is a number that is never given out twice, so one that is closed never means another one. A
word is `closed`, `timeout`, the name of an error as the system has it, such as `ECONNREFUSED`, or a text if there
is no name. Only `boot/stdlib/net.tw` knows what they mean.

`net_listen`, `net_accept`, `net_connect`, `net_read` and `net_write` wait. Calls that wait for the same thing get their turn in order. On Wasm the
host adapter has an optional `openNet()`, which returns all that one program has open
(`tools/js_runtime/node_net.mjs`, on `node:net`). The runtime asks for it when a program first wants a connection, and closes what is left when the program ends.
An adapter without it, as in browsers, and an engine without JSPI give an `Err` with the reason. Natively this is
`tools/native/twinkle_net.c`, which only programs with `@std.net` contain.

Bytes go through the staging memory of the bridge. For each byte that is one `memcpy` in JavaScript and about ten Wasm
instructions, in each direction (`boot/compiler/codegen/runtime/byte_copy.tw`): a body of 1 MB costs about ten million of them.

### Calls to other servers (`@std.http.client`)

| Import | Signature | Description |
|---|---|---|
| `twinkle_runtime.http_open` | `(ref null $String, ref null $String, ref null $Array, ref null $ArrayByte, i64) → (ref $Array)` | Method, URL, names and values of the headers in turn, body, milliseconds. The words of the result are below |
| `twinkle_runtime.http_read` | `(i64, i64) → (ref null $Variant)` | Answer and milliseconds. `Ok` with bytes, none of them at the end, or `Err` with `timeout` or a text |
| `twinkle_runtime.http_close` | `(i64) → ()` | End the call |

`http_open` returns when the head of the answer is there: `answer`, the number of the answer, the status, and then names and values of the headers in turn. Without an answer
it is `wrong` with a text if nothing was sent, `timeout`, or `failed` with a text. Only `boot/stdlib/http/client.tw` knows what these mean.

The first two wait. They are the same for every host, on `fetch` (`tools/js_runtime/http_client.mjs`), so a host adapter has nothing to do for them. An engine without JSPI
gives `failed`. What is left open ends with the program. There is no version in C: a native program that uses these does not compile, unless `TWINKLE_C_MISSING_HOSTS_TRAP`
is set.

### One extern with several declarations

Modules of a program may declare the same host function with different types. Each declaration that the
program uses is an import of its own, under the same name, and `twinkle.externs` lists them in the order
of the imports. The JS runtime binds each one with a conversion for its own types. An engine reads the
import object once for each import, in order, so the name gives another value each time
(`importObject` in `runtime.mjs`).

### Externs of a library

Under JSPI a user extern is a `WebAssembly.Suspending` import, so that the program can wait for a
Promise. Such an import traps on a stack that was not started with `WebAssembly.promising`, whatever
the host function returns. In a library only `__twinkle_start` and the tasks that it starts have such a
stack. An export is called directly, because it returns its result and not a Promise.

So for a library the JS runtime puts a small Wasm function in place of each extern that is not marked
`sync`, and of `sleep` and the operations of `task` that may suspend. It calls either the Suspending
import or a plain JS function, depending on a flag that is set while an export, or a closure that an
export returned, runs (`makeLibraryCalls` in `runtime.mjs`). It cannot be a JS function, because a stack
with JS frames on it cannot be suspended. Its type must be the one that the program declares, so the
module with these functions takes over the type section of the program. The compiler knows nothing
about this.

The plain function throws an error with the name of the extern if the host returns a Promise. The plain
operations on tasks and channels throw one if they have no answer at once. The scheduler goes on after
the library is loaded: the end of an export lets the tasks run that it started or woke.

### The end of a program

A program ends once: with `twinkle_runtime.exit`, or when its result is known. In the JS runtime this is
its `ProgramEnd`. The process that runs the program may go on, so from then on

- the scheduler gives no turn to any task, whatever they waited for;
- what they wait for is given up, because it would keep the process from ending: timers, input, connections, calls to other servers
  and Wasm programs started with `run_wasm`. A program started with `run_process` goes on, but nobody waits for it;
- the exports of a library throw the `HostExit` again.

`exit` reaches the end before it throws, so no JS code between it and the scheduler can turn it into something
else. A host operation that waits calls `end.onEnd(giveUp)`, and the function that this returns when it does not wait any
more. Host adapters get the `ProgramEnd` as `runtime.end` in `readStdinAsync`, and as the last argument of `runProcess`.

A promise from an extern of the user cannot be given up. When it is fulfilled later, nothing happens.

A test that is right reaches its end. So in a test block each `exit` is a failure, and in a test program one with a code that the
system takes for success: that is, if its lowest byte is 0. There, `exit` throws an `EndOfTest` in place of the `HostExit`. The end is the same, but the host shows
it as [a trap](#runtime-trap-traces) with the place of the call, and the exit code is 1. The program cannot
see how it was started, and the programs that it starts with `run_wasm` are ordinary ones. `run_test` is an import of its own and no
further argument of `run_wasm`, because a host that does not know it then refuses to start `twk`, and does not
ignore it.

If a task of a loaded library calls `exit`, no caller is there to get the error. It becomes an unhandled
rejection, like a failure of a task that nobody asks for.

### Runtime trap traces

When a module launched via `run_wasm` or `run_test` traps, the host captures the trap message
and the V8 `.stack` string and renders a source-mapped trace via the renderer
library's `render_runtime_trace(bytes, stack, message, source_root)` export — a
dedicated library instance loaded beside `boot.wasm`, so rendering never
re-enters the suspended child. The trace is printed once to stderr and the run
exits nonzero; `run_test` returns it instead, for the report. When no renderer is available (embeddable/web), the trap
re-throws unchanged. `twk build --strip-debug` drops the `name`/`twinkle.debug`
sections, so a stripped module renders only the trap headline.

---

## Notes for Host Implementors

- **Conditional imports:** Not all programs import all functions. The host only
  needs to provide functions the specific module actually imports. Console I/O and
  `f64_to_string` are present in nearly every program; `twinkle_runtime.*` OS
  imports appear only when the corresponding stdlib APIs are used.

- **Internal namespaces are not user externs.** `twinkle_runtime.*`, `task.*`,
  and `twinkle.lib.cb_*` are runtime-owned. Install them before attempting
  generic extern auto-bridging or LinkError-based fallback resolution. This is
  especially important in browser hosts: some engines can instantiate Wasm-GC
  modules but reject `WebAssembly.Module.imports`, `exports`, or
  `customSections`, so fallback resolution may otherwise misreport an internal
  import such as `task.task_create` as a missing user-provided extern.

- **`twinkle_runtime.random_i64` must be unpredictable.** In JavaScript it is
  `() => crypto.getRandomValues(new BigInt64Array(1))[0]`. Do not use `Math.random`, a clock or
  a fixed number: programs would run, but anybody who sends them keys for a dict could make them
  slow. It must return at once, not a Promise. It is called during instantiation, before the
  host has the instance.

- **`twinkle_runtime.error` must not return.** It should trap/abort the Wasm
  instance. The same applies to `twinkle_runtime.exit`.

- **`twinkle_runtime.env` returns an array**, not a nullable string, to avoid
  needing Option encoding at the host boundary. Empty array = not set.

- **`twinkle_runtime.read_file` should not trap for ordinary I/O failures.**
  Return `Result.Err(String)` instead. `Result.Ok` carries `Vector<Byte>`; hosts
  should avoid implicit UTF-8 decoding at this boundary.

- **`twinkle_runtime.parse_float` uses multi-value return:** `(f64, i32)` where
  `i32` is 1 on success, 0 on failure. On failure the `f64` value is unspecified.
