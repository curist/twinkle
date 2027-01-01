# Standard Library

Standard library modules are imported with the `@` sigil:

```tw
use @std.fs
use @std.path
```

They are authored in Twinkle, compiled via the same Wasm GC backend pipeline as
user code, and embedded in `twc.wasm` at compiler build time. There is no
separate installation step — the stdlib is versioned with the compiler.

---

## What Belongs Here

**Small primitives that compose come first.** A module is a good fit if

* it is plain data and plain functions, with what it needs in its arguments;
* it is the same on every backend, with the part that touches the host as small as possible;
* it is useful alone, and knows of other modules only through their public types;
* somebody could replace it with their own without touching the rest.

A module that meets this can ship without much worry. There is one tier, `@std`, and no
separate place for experiments: Twinkle has no compatibility promise yet, so a module may
change or go. Of a module that a program imports, only what it uses is compiled in, but the variables at the top of the module and what
gives them their values always are. So a module of the library has few of them, and only cheap ones.

Things that take over the structure of a program, such as frameworks and containers, do not
belong here. Neither do bindings to one product, such as a database driver.

---

## Values First

**What works on a value of ours is a method of it.** Its type is the first parameter, and the function is in the module of that type, so calls read from left to
right:

```tw fragment
// Good
req.headers.get("Host")
router.new().get("/users/:id", show_user).handler()
json.field("name", json.string()).list().decode(value)

// Bad: the reader has to start in the middle, and `header` has to be imported for it
header.first(req.headers, "Host")
json.decode(value, json.list(json.field("name", json.string())))
```

* **A function without a receiver makes a value**: `json.parse(text)`, `status.from_int(404)`, `net.connect(host, port, timeout)`. What works on a `String`, a `Vector` or a
  number is one too, as in `@std.path` and `@std.crypto`, because only the module of a type can give it methods.
* **A list or a dict that has functions of its own becomes a type of its own.** `Headers` is opaque and not a `Vector`, which could not have `get(name)`.
* **There is one way.** A function that a chain already says is left out: `json.parse(text).and_then(user.decode)` needs no `parse_and_decode`. A short form stays only if it does
  more than save a few letters: `res.with_header(...)` goes on with the response, which `res.headers.set(...)` does not.
* **A module has one function of a name.** If two types want the same name, each gets a module of its own, as below `@std.http`, and a module above them passes the types on.
* **Errors have a `to_string`**, so that `"${e}"` is a message.

---

## Design Decisions

* **Embedded at build time.** Stdlib `.tw` sources are compiled to `ModuleIR`
  and linked into `twc.wasm`. The host only provides file I/O for user source
  files and build outputs.

* **Pure Twinkle where possible.** Modules that do not require host interaction
  (e.g. `@std.path`) are written entirely in Twinkle with no host imports.

* **Thin host wrappers where necessary.** Modules that touch the outside world
  (e.g. `@std.fs`) are thin wrappers over the host import interface. Host
  imports are not exposed directly to user code.

* **Logical paths.** All paths use `/` as separator. The host maps them to OS
  paths or virtual FS roots.

* **Deterministic, but for what has to ask.** Only a function whose task it is reads the clock, a file or a connection, such as
  `timestamp.now()`. All others compute, so they can be tested with any value.

---

## MVP Modules

### `@std.fs` — File system

Thin wrapper over host file I/O imports. All operations return `Result`.

#### Types

```tw
pub type FsErrorKind = { NotFound, PermissionDenied, InvalidUtf8, Other(String) }
pub type FsError = .{ kind: FsErrorKind, path: String, new_path: String? }
pub type EntryKind = { File, Dir, Other }
pub type DirEntry = .{ name: String, kind: EntryKind }
```

#### API

```tw
pub fn read_bytes(path: String) -> Result<Vector<Byte>, FsError>
pub fn read_text(path: String) -> Result<String, FsError>
pub fn write_text(path: String, content: String) -> Result<Void, FsError>
pub fn write_bytes(path: String, bytes: Vector<Byte>) -> Result<Void, FsError>
pub fn mkdirp(path: String) -> Result<Void, FsError>
pub fn list_dir(path: String) -> Result<Vector<DirEntry>, FsError>
pub fn exists(path: String) -> Bool
```

---

### `@std.path` — Path manipulation

Pure Twinkle — no host imports. All functions treat paths as strings with `/`
as separator.

#### API

```tw
pub fn join(base: String, part: String) -> String
pub fn join_all(parts: Vector<String>) -> String
pub fn dirname(path: String) -> String
pub fn basename(path: String) -> String
pub fn stem(path: String) -> String
pub fn extension(path: String) -> String
pub fn normalize(path: String) -> String
pub fn is_absolute(path: String) -> Bool
```

---

### `@std.proc` — Process environment

Thin wrapper over host process imports.

#### API

```tw
pub fn args() -> Vector<String>
pub fn env(name: String) -> Option<String>
pub fn cwd() -> String
pub fn exit(code: Int) -> Never
```

---

### `@std.time`, `@std.timestamp`, `@std.date`, `@std.time_of_day` — Time and dates

A stopwatch, a moment, a day of the calendar, and what a clock on the wall shows: one module for each. Only `time` and `timestamp.now()` ask the host. The
design is in [dates.md](dates.md).

---

## Prelude Additions

Two prelude functions for writing to stderr (available without `use`):

```tw
eprint(s: String) -> Void
eprintln(s: String) -> Void
```

These mirror `print`/`println` but target stderr.

---

## Future Modules

| Module       | Purpose |
|--------------|---------|
| `@std.http.client` | The client for native programs, with TLS, see [web.md](web.md). It is there for Wasm |
| `@std.time_zone` | The day and the time somewhere on earth, see [dates.md](dates.md). Moments, days and times of day are there |
| `@std.math`  | `sqrt`, `floor`, `ceil`, `pow`, `abs`, trig |
| `@std.test`  | Test runner primitives (`assert`, `assert_eq`, `describe`) |
