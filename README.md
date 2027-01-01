# Twinkle 🌟

[![Test](https://github.com/curist/twinkle/actions/workflows/test.yml/badge.svg)](https://github.com/curist/twinkle/actions/workflows/test.yml)
[![npm](https://img.shields.io/npm/v/%40twinkle-lang%2Ftwinkle)](https://www.npmjs.com/package/@twinkle-lang/twinkle)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

Twinkle is a statically typed, value-oriented language targeting Wasm GC.

It is for writing direct, typed programs without making mutation the default:
values are immutable, errors are explicit, pattern matching is exhaustive, and
collections are persistent; everyday code still uses loops, rebinding, early
returns, and method-style calls.

Twinkle supports top-level executable code and has a self-hosted compiler written
in Twinkle itself.

**Try it:** [Twinkle Playground](https://curist.github.io/twinkle/)

## Highlights

- **Immutable values:** Rebinding and update syntax keep transformations direct without mutation.
- **Records and enums:** Nominal records, exhaustive pattern matching, and generics form the core data model.
- **Persistent collections:** `Vector` and `Dict` are ordinary values with ergonomic update and method syntax.
- **Typed control flow:** `Option`, `Result`, `try`, loops, early returns, and `case` expressions work together.
- **Module-defined APIs:** Functions can be called as methods, and contracts support interpolation, equality, ordering, indexing, and `for` loops.
- **Opaque types:** `pub opaque type` exports a type and keeps its fields or variants private to its module.

## Quick Example

```twinkle
type Todo = .{ name: String, done: Bool }

fn complete(todo: Todo) Todo {
  todo.done = true
  todo
}

fn to_string(todo: Todo) String {
  mark := if todo.done {
    "✅"
  } else {
    "⬜"
  }
  "${mark} ${todo.name}"
}

fn complete_named(todos: Vector<Todo>, name: String) Vector<Todo>!String {
  target := try todos
    .find(fn(todo) { todo.name == name })
    .ok_or("unknown task: ${name}")

  updated: Vector<Todo> = []
  for todo in todos {
    if todo.name == target.name {
      todo = .complete()
    }
    updated = .append(todo)
  }

  .Ok(updated)
}

todos: Vector<Todo> = [
  .{ name: "parse", done: false },
  .{ name: "check", done: false },
  .{ name: "build", done: false },
]

case complete_named(todos, "build") {
  .Ok(updated) => println("updated ${updated}"), // updated [⬜ parse, ⬜ check, ✅ build]
  .Err(msg) => eprintln("error: ${msg}"),
}
```

[Run it.](https://curist.github.io/twinkle/?example=todo)

## Documentation

- **[Language Specification](docs/spec.md):** complete language reference
- **[API Reference](docs/API.md):** built-in and standard-library APIs
- **[Contracts Reference](docs/contracts.md):** `Stringify`, `Eq`, `Ord`, and the contracts for indexing, slicing, and `for`
- **[Contract Design Notes](docs/design/contracts.md):** rationale and design details
- **[Grammar](docs/grammar.ebnf):** formal EBNF grammar
- **[Examples](examples/):** sample Twinkle programs

## Install from npm

Twinkle ships on npm as [`@twinkle-lang/twinkle`](https://www.npmjs.com/package/@twinkle-lang/twinkle),
providing both the `twk` CLI and an embeddable compile/run library:

```bash
npm install -g @twinkle-lang/twinkle   # CLI
npm install @twinkle-lang/twinkle      # library
```

It needs Node.js 22 or newer. Programs that use tasks or channels, and `twk lsp`, need a
version with WebAssembly JSPI, such as 24.24 or 26.

See [docs/js-embedding.md](docs/js-embedding.md) for CLI usage and the
JavaScript embedding/extern-wiring guide.

## CLI Usage

After a global install (`npm install -g @twinkle-lang/twinkle`), use `twk` directly:

```bash
twk run program.tw            # compile and run
twk build program.tw -o out.wasm
twk check program.tw          # type-check only
twk fmt program.tw            # format in place
twk lint program.tw           # report lints and rewrites
twk fix program.tw:12         # make the change that an editor offers on line 12
```

### Native programs

Twinkle programs are WebAssembly by default. `twk build --native` makes a program for the machine instead, which needs
neither Node.js nor a browser. Its tasks run on all processors.

```bash
twk build program.tw --native -o program
./program

twk build program.tw --native --system aarch64-linux-musl -o program   # for Linux on arm64, also from macOS
twk build program.tw --native --system x86_64-linux-musl -o program    # for Linux on x86-64
```

It goes through C, so it needs a C compiler: [zig](https://ziglang.org/download/), or clang if zig is not there. For another
system it has to be zig. `CC` chooses another one. The first build compiles the runtime too. Later ones only
compile what has changed.

macOS and Linux are supported. A program that uses JavaScript through `extern` stays on WebAssembly, and one that calls
C functions has to be native.

### Using C libraries

A native program can call any C library: declare the functions, name the library in `twinkle.toml`, and build with `twk build --native`.
[Using a C library](docs/calling-c.md) shows how, and [examples/sqlite](examples/sqlite) is a larger example.

### Project mode

`fmt`, `lint`, `check`, `build`, `run`, and `test` also work without a file
argument. In that **project mode** they discover the nearest `twinkle.toml`
(walking up from the current directory) and operate on its configured entries:

```toml
# twinkle.toml
[project]
name = "demo"
entries = ["cmd/server.tw"]   # buildable/runnable program roots

[test]
entries = ["tests/main.tw"]   # executable test programs, and folders with test blocks
```

```bash
twk fmt          # format every project-local module reachable from the entries
twk lint         # lint the same set (twk lint --fix applies safe rewrites)
twk check        # type-check the project entries (--all also checks test entries)
twk build        # build the entries to target/<name>.wasm
twk run          # run the single project entry
twk test         # run the test blocks of the project and its test entries
```

A directory inside a project can have a `twinkle.toml` of its own, so that imports
below it resolve from there. If that file lists no entries, the commands and the
language server use the entries that a `twinkle.toml` further up lists for files of
that inner project.

A target name is derived from each entry file stem (`cmd/server.tw` → `server`,
`cmd/server/main.tw` → `main`). With more than one project entry, `build` needs
`--all` or `--target <name>`, and `run` needs `--target <name>`:

```bash
twk build --all              # build every project entry
twk build --target server    # build one, to target/server.wasm
twk run --target server      # run one entry
```

Passing explicit file paths always overrides project mode and operates only on
those files, exactly as before.

`twk test` runs [test blocks](docs/spec.md#83-test-blocks), which stand in any file next to the code, and
test programs, such as those in `[test].entries`:

```bash
twk test                      # all test blocks of the project, and its test entries
twk test src/parser           # those in a folder; a path has to exist
twk test src/parser/number.tw # one file: its blocks, or if it has none, the program that it is
twk test --file parser        # only files whose path in the project contains the text
twk test --filter span        # only tests whose name contains the text
```

All of these go together, and nothing that is left out is compiled. Hidden folders, `node_modules`, `target` and
folders with a `twinkle.toml` of their own are not searched. A folder in `[test].entries` stands for all files with test blocks in it,
by the same rule. It can be one with a `twinkle.toml` of its own, which is then searched like the rest: `entries = ["tests/main.tw", "plugin"]`.
For `fmt`, `lint`, `check --all` and the editor, these files are entries like others. An entry that does not exist is an error. Each test block runs in a new instance of
the program, so a crash, a full memory or `proc.exit` in one is only a failure of that one. Do not count on any order between them, nor on
values of modules that see what a test has written to a file: the native `twk` makes these values once, before the first test, and then runs as many tests at a time as there are processors. What a test block prints is
shown if it fails, and with `--verbose` always. It is an error if no test is chosen.

`--filter` and `--verbose` are the same as the environment variables `TWK_TEST_FILTER` and
`TWK_TEST_REPORT=verbose`. In suites, `TWK_TEST_REPORT=costs` lists the tests that took longest. Tests have no input.
A test program that ends with `proc.exit(0)` counts as failed, also if all went well, and `twk test` shows where the
call is: such a call skips the tests that are left. When all tests are done, let the program run to its end instead, as
`testing.run_all` does. Other codes end it as a failure. This is only about the test program itself, not about programs that it starts.

To run a one-off without installing, invoke it through `npx` by naming the
**package** (the bare bin name `twk` won't resolve to the scoped package):

```bash
npx @twinkle-lang/twinkle run program.tw
```

```text
❯ twk
twk - Twinkle compiler

Usage: twk <command> [options]

Commands:
  run                 Run program
  check               Type-check source
  lint                Review code: report lints and rewrites
  build               Compile to linked WAT or Wasm
  ir                  Compile and print compiler IR
  parse               Parse source and print diagnostics
  fmt                 Format source
  test                Run configured project test entries
  lsp                 Start the Language Server Protocol server
  version             Print Twinkle compiler version
  help                Print help information

Run 'twk <command> --help' for more information.
```

## License

[MIT](LICENSE)

## Acknowledgments

Twinkle is a human-directed, AI-assisted language project. The design, implementation, documentation, and tests were developed primarily through collaboration with LLM coding agents.
