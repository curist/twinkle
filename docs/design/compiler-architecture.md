# Compiler Architecture

This document is the durable architecture reference for Twinkle compiler
contributors. It captures the current self-hosted compiler model and the
released npm seed that starts builds.

---

## Goal

Twinkle's canonical compiler is the self-hosted compiler in `src/`, built as a
WebAssembly GC module (`target/boot.wasm`) and a native program, the
`target/twk` CLI.

---

## High-Level Architecture

The boot compiler follows this pipeline:

```text
Twinkle source
  → Lexer
  → Parser (AST with spans)
  → Resolver / type checker (bidirectional, Damas–Milner style)
  → Core IR
  → Monomorphized Core IR
  → ANF IR
  → Optimization passes
  → Wasm GC backend
  → linker/runtime support
  → .wasm or .wat output
```

Boot compiler distribution:

```text
src/main.tw + src/compiler/* + src/lib/*
  └─ the seed builds the new compiler, on Node
       └─ that one builds itself as a native program ─→ target/twk
            └─ twk builds the compiler as Wasm ─→ target/boot.wasm
                 └─ boot.wasm has to build a copy of itself, on Node
```

Runtime / library inputs:

```text
src/prelude/*.tw + src/stdlib/*.tw + src/collector/*.tw (native programs only)
  └─ generated into src/lib/module/core_lib.tw for bootstrap loading

src/compiler/codegen/runtime/* + bridge/runtime helpers
  └─ linked with user modules by the Wasm backend
```

---

### Errors

The parser, the checker and the other stages say what is wrong as a `DiagKind` (`lib/source/diagnostics.tw`), which has facts
and no sentences. `query/diag_render.tw` has the words for all of them, so the command line and an editor say the same.

For a file with errors, `other_syntax.tw` looks at its tokens once more, before anything is shown. It finds what is written as in
another language, such as `let x = 1` or `f()?`, and names that instead of the places where the parser lost its way. It also finds
the bracket without its other half, and leaves out the errors that only follow from an earlier one. It knows only forms that
cannot be right in Twinkle, so it never guesses. What to write instead is in `query/other_languages.tw`. A file without errors does
not get there and pays nothing.

`name_hints.tw` and `similar_names.tw` look for the name that was meant where one does not exist. Such a hint is always a question.

`src/tests/fixtures/first_mistakes.txt` has programs with such mistakes and all that is said of them. A new message belongs there too.

## Operational Model

### Self-hosted CLI (`target/twk`)

The self-hosted compiler is the user-facing compiler. Its CLI is defined in
`src/main.tw` and currently exposes:

```text
run
check
build
ir
parse
lsp
```

`target/twk` is a native program. `tools/build/twk_on_node.sh` is the same compiler in `target/boot.wasm`, run by Node as `twk` from npm does it. It is
for tests where a program has to run as Wasm.

`run`, `check`, `build`, `ir`, and LSP behavior are implemented here.

### Bootstrap targets

The Makefile is the source of truth for bootstrap orchestration:

```text
make bootstrap    # rebuild target/twk and target/boot.wasm, starting with the seed
make build        # the same, and target/renderer.wasm for programs that run as Wasm
make pin-seed VERSION=...   # let builds start from this release
make playground   # build the playground assets using the boot payload
make test         # default tests (TEST=list shows the parts)
```

### Where a build starts

A compiler in Twinkle needs a compiler to build it. That is the **seed**: a released version of `@twinkle-lang/twinkle`, the package on npm.
`tools/build/seed.pin` has its version, and the SHA-256 of the package.

`tools/build/self_host.sh` does the rest. It starts with the first compiler, and makes `target/twk` on the way:

1. The first compiler builds the source, on Node. The result does what the source says, but its code is still written by the old code
   generator.
2. That one builds the source as the native `twk`, also on Node.
3. `twk` builds the source as `boot.wasm`, which takes it a fraction of the time that Node needs.
4. `boot.wasm` builds the source on Node, and has to write a copy of itself. So the result depends only on the source and not on the compiler
   that was the first, and the compiler does the same natively and as Wasm.

`target/twk` and `target/boot.wasm` are replaced only at the end.

**What a machine needs** for that: Python, Node with JSPI (26), and a C compiler. On a Mac that is the clang of `xcode-select --install`, elsewhere clang 21
or later, or zig 0.17, which `tools/checks/native/install_zig.sh` puts into a folder. A build without one of them ends with what is missing. What
the C compiler made stays in a store for all worktrees (`~/.cache/twinkle/native`), so a build only compiles
the files that changed. After a change in the headers of the native runtime that is all of them.

**How the seed gets here.** `tools/build/seed.py` fetches the package once, as one file from `registry.npmjs.org`, and keeps it in
`~/.cache/twinkle/seeds` (or below `XDG_CACHE_HOME`; `TWINKLE_SEEDS` chooses another folder). All worktrees of a machine share it, and after
that a build needs no network. Nothing is installed, and npm is not used: each build unpacks the file into a folder of its own, and runs the
compiler with the JavaScript that came with it, since the interface between the two changes from release to release. That is why the
checksum is the one of the whole package. It is compared each time. A file with another checksum is an error, and is not kept. Without
a network, the message says where to put the file by hand. Packages of older pins stay, for older branches; it is always safe to delete
the folder.

**What `src/` may use.** A feature of the language, or a module of the library, only once a released version knows it, since a compiler only
finds the library that it contains. So a new feature goes this way:

1. Teach it to the compiler. The sources in `src/` do not use it. Only tests may, which the new compiler runs, but not `src/tests/gen_bridge_wasm.tw`, which
   the seed runs.
2. [Release](#a-release) a version with it, which then becomes the seed.
3. Use the feature in `src/`.

A build that starts with a version that is too old ends with a message that says so. If two branches moved the pin, the newer version is the right one.

**What may not have an influence.** The same commit gives the same bytes in each folder and on each system, whatever compiler it
started with. So nothing in the source may depend on what else is on the machine. An
example: `src/lib/module/core_lib.tw`, which contains the library, was once formatted only if `target/twk` was
there. The compiler has the lines of its source in its debug info, and so there were two of each compiler. Now
`tools/build/generate_core_lib.py` writes the file as the formatter would.

### A release

The package is the seed of all later commits, so the order matters:

1. Set the new version in `tools/build/npm/package.json` and commit. `make build` puts that number into the compiler.
2. `make test`.
3. `make npm-publish`, after `npm login`. `make npm-pack` makes the same file without publishing it, as `target/npm/twinkle-lang-twinkle-VERSION.tgz`.
4. `make pin-seed VERSION=...` fetches what was published, and writes its version and checksum into `tools/build/seed.pin`. `make build` shows that it
   builds the source. Commit.
5. Push `main`. Not earlier: on GitHub, and on every other machine, a build fetches the pinned version from npm.

A commit before the release can already be pinned to a package from `make npm-pack`, which is then only on the machine that made it. That package
comes from an earlier commit than the published one, so its checksum is another one, and step 4 is needed in any case. To pin it, put it where a
registry has it, and name that folder:

```bash
mkdir -p /tmp/npm/@twinkle-lang/twinkle/-
cp target/npm/twinkle-lang-twinkle-0.24.0.tgz /tmp/npm/@twinkle-lang/twinkle/-/twinkle-0.24.0.tgz
TWINKLE_REGISTRY=file:///tmp/npm make pin-seed VERSION=0.24.0
```

---

## Design Principles

1. **Boot compiler is canonical**
   Implement new compiler behavior in `src/`. There is no separate Rust
   compiler to keep in step; builds start from the released seed.

2. **Pure compiler core**
   Keep compiler stages as pure transformations over in-memory values; isolate
   host I/O in thin command/runtime edges.

3. **Core IR as semantic backbone**
   Lower language constructs (`collect`, `try`, variants, `for`, update syntax)
   into a small, explicit Core IR before backend-specific concerns.

4. **ANF for backend friendliness**
   Preserve explicit evaluation order and backend-oriented structure through ANF.

5. **Wasm backend as production path**
   Treat Wasm GC emission/linking as the production artifact. WAT output is a
   debugging format selected by using a `.wat` output path.

6. **Persistent runtime is deliberate**
   `Vector` and `Dict` are persistent collections implemented by Twinkle's own
   runtime structures, not assumptions about host-level immutable arrays/maps.

7. **Incremental self-hosting**
   Keep `src/` continuously bootstrap-able from the released seed and verify
   the boot-compiled fixed point in every build.

8. **Shared helper boundaries**
   Keep semantic type helpers independent from backend facts and Wasm encoding
   details. In the boot compiler, `compiler.type_util` owns pure `MonoType`
   traversal/substitution, `compiler.backend.facts` owns prepared backend IR
   fact accessors, and `compiler.codegen.wasm_type_util` owns format-neutral
   Wasm IR type comparisons.

---

## Repository Layout

```text
twinkle/
  src/                   # self-hosted compiler and user-facing CLI
    main.tw               # boot CLI entry
    commands/             # run/check/build/ir/parse/lsp commands
    compiler/             # lexer/parser/resolver/checker/IR/opt/codegen
    lib/                  # compiler support libs, argparse, LSP, source utils
    tests/                # boot compiler tests

  src/prelude/           # auto-imported language APIs
  src/stdlib/            # @std modules
  playground/             # browser playground
  tree-sitter-twinkle/    # syntax grammar and highlighting queries
  tools/                  # JS runtime, native runtime, build scripts, generators
  docs/                   # spec, design notes, internals, plans
```
