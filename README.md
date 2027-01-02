# Twinkle 🌟

[![CI](https://github.com/curist/twinkle/actions/workflows/ci.yml/badge.svg)](https://github.com/curist/twinkle/actions/workflows/ci.yml)
[![npm](https://img.shields.io/npm/v/%40twinkle-lang%2Ftwinkle)](https://www.npmjs.com/package/@twinkle-lang/twinkle)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

Twinkle is a statically typed language with immutable values. It compiles to WebAssembly GC, and to native
programs for macOS and Linux.

**Try it:** [Twinkle Playground](https://curist.github.io/twinkle/)

## What it is like

Values are immutable, variables are not. An assignment to a field or an element gives the variable a new value:

```twinkle
type Player = .{ name: String, scores: Vector<Int> }

fn with_bonus(player: Player) Player {
  player.scores[0] = player.scores[0] + 10
  player
}

ada := Player.{ name: "Ada", scores: [1, 2, 3] }
better := ada.with_bonus()

println("${ada.scores} ${better.scores}") // [1, 2, 3] [11, 2, 3]
```

Code is written with loops, early returns, and functions called as methods.

- Types are inferred inside of functions. Records and enums are nominal, and functions and types can be generic.
- There is no `null` and there are no exceptions. `Option` and `Result` are ordinary enums, `try` returns early, and `case` has to
  be exhaustive.
- `Vector` and `Dict` are persistent values. `Cell` holds state that changes.
- There are no traits, no macros and no inheritance. A few built-in contracts stand behind interpolation, equality, ordering,
  indexing, and `for`.
- Tasks and channels need no `async`. In native programs, tasks run on several processors.
- `twk` is the compiler, formatter, linter, test runner and language server. It is written in Twinkle.

The language still changes, also in ways that break programs.

## A Larger Example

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
- **[Projects and Tests](docs/projects.md):** `twinkle.toml`, and what the commands do without a file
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

The native `twk run` and `twk test` compile programs directly into memory on Linux (x86-64 and arm64) and macOS arm64.
Programs using C bindings still need a C compiler.

On those hosts the native `twk build` writes a standalone executable by default. A file builds beside
its source, and project entries go in `target/native/`. You can move the executable to another machine
with the same operating system, processor and compatible system libraries. It needs no Twinkle installation.
The Node CLI keeps its WebAssembly defaults.

```bash
twk build program.tw
./program
twk build program.tw --wasm     # program.wasm
twk build program.tw -o out.wat
twk build program.tw --clang    # use the C backend

twk build program.tw --native --system aarch64-linux-musl -o program   # for Linux on arm64, also from macOS
twk build program.tw --native --system x86_64-linux-musl -o program    # for Linux on x86-64
```

The C backend (`--clang` or the existing `--native`) needs a C compiler, either [zig](https://ziglang.org/download/), or clang if zig is not there. For another
system it has to be zig. `CC` chooses another one. The first build compiles the runtime too. Later ones only
compile what has changed.

macOS and Linux are supported. A program that uses JavaScript through `extern` stays on WebAssembly, and one that calls
C functions has to be native.

### Using C libraries

A native program can call any C library: declare the functions, name the library in `twinkle.toml`, and build with `twk build --native`.
[Using a C library](docs/calling-c.md) shows how, and [examples/sqlite](examples/sqlite) is a larger example.

### Projects and tests

Without a file, the commands work on the project around the current folder, which a `twinkle.toml` describes. `twk test` runs the
tests that stand next to the code. [Projects and tests](docs/projects.md) has the details.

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

## Development

Twinkle's compiler is self-hosted. The Rust stage0 compiler was retired in commit
`7e9e909fea66a8e8ced73af8e8d22f1df8a870bf`; from that commit on, builds start from
the released npm package.

## License

[MIT](LICENSE)

## Acknowledgments

Twinkle is a human-directed, AI-assisted language project. The design, implementation, documentation, and tests were developed primarily through collaboration with LLM coding agents.
