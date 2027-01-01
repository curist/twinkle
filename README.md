# Twinkle 🌟

[![Test](https://github.com/curist/twinkle/actions/workflows/test.yml/badge.svg)](https://github.com/curist/twinkle/actions/workflows/test.yml)
[![npm](https://img.shields.io/npm/v/%40twinkle-lang%2Ftwinkle)](https://www.npmjs.com/package/@twinkle-lang/twinkle)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

Twinkle is a small, statically typed language with immutable values and everyday syntax. The same program
can become a native program for macOS or Linux, or WebAssembly for Node.js and the browser.

**Try it:** [Twinkle Playground](https://curist.github.io/twinkle/)

## Why Twinkle

Immutable values make programs easier to trust: nobody can change what you hold. But they often come with a style in
which a simple loop turns into a puzzle. Twinkle keeps the values and drops the puzzle:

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

It looks like a change, and it is a new value for one variable. `ada` stays as it was. Where nobody else
holds the old value, the program reuses its memory instead of copying it.

- **Plain code.** Loops, early returns, and functions called as methods: `ada.with_bonus()`.
- **Types that help and stay out of the way.** They are inferred inside of functions. There is no `null` and there are no
  exceptions: `Option` and `Result` say what can be missing or fail, `try` passes it on, and `case` has to cover everything.
- **Small on purpose.** No traits, no macros, no inheritance. Shared state that changes exists only where you ask for it, with `Cell`.
- **Tasks and channels.** They read like ordinary code, without `async`. In native programs they run on all processors.
- **Tools included.** `twk` is the compiler, formatter, linter, test runner and language server.
- **Made with itself.** The compiler and its tools are written in Twinkle, and so is the garbage collector of native programs.

Twinkle is young, and it still changes in ways that break programs when that makes the language better.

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

## License

[MIT](LICENSE)

## Acknowledgments

Twinkle is a human-directed, AI-assisted language project. The design, implementation, documentation, and tests were developed primarily through collaboration with LLM coding agents.
