# Compiler Architecture

This document is the durable architecture reference for Twinkle compiler
contributors. It captures the current self-hosted compiler model and the Rust
stage0 bootstrap role.

---

## Goal

Twinkle's canonical compiler is the self-hosted compiler in `boot/`, built as a
WebAssembly GC module (`target/boot.wasm`) and a native program, the
`target/twk` CLI.

The Rust compiler in `src/` is stage0. Its job is to bootstrap the self-hosted
compiler from source and to remain a compact correctness/reference
implementation for the build pipeline. Day-to-day compiler behavior belongs in
`boot/`.

---

## High-Level Architecture

Both stage0 and the boot compiler follow the same broad pipeline:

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
boot/main.tw + boot/compiler/* + boot/lib/*
  └─ the seed builds the new compiler, on Node
       └─ that one builds itself as a native program ─→ target/twk
            └─ twk builds the compiler as Wasm ─→ target/boot.wasm
                 └─ boot.wasm has to build a copy of itself, on Node
```

Runtime / library inputs:

```text
boot/prelude/*.tw + boot/stdlib/*.tw + boot/collector/*.tw (native programs only)
  └─ generated into boot/lib/module/core_lib.tw for bootstrap loading

boot/compiler/codegen/runtime/* + bridge/runtime helpers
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

`tests/fixtures/first_mistakes.txt` has programs with such mistakes and all that is said of them. A new message belongs there too.

## Operational Model

### Rust stage0 (`src/`)

Stage0 exists to get the boot compiler running from a clean checkout. It should
stay focused on build/check/bootstrap functionality and avoid accumulating
product-facing features.

Current stage0 CLI surface is intentionally smaller than the boot CLI:

```text
parse
check
lower
lower-anf
opt
run
build
runtime-dump
```

The Rust LSP implementation has been removed; LSP support lives in the boot
compiler.

Longer-term direction: stage0 should become even smaller, ideally a compiler that
can build Wasm artifacts without also acting as the normal Twinkle runner.

### Self-hosted CLI (`target/twk`)

The self-hosted compiler is the user-facing compiler. Its CLI is defined in
`boot/main.tw` and currently exposes:

```text
run
check
build
ir
parse
lsp
```

`target/twk` is a native program. `tools/twk_on_node.sh` is the same compiler in `target/boot.wasm`, run by Node as `twk` from npm does it. It is
for tests where a program has to run as Wasm.

`run`, `check`, `build`, `ir`, and LSP behavior should be implemented here first.
Rust stage0 should only be updated when needed to keep bootstrapping possible or
to preserve a useful reference implementation.

### Bootstrap targets

The Makefile is the source of truth for bootstrap orchestration:

```text
make bootstrap    # rebuild target/twk and target/boot.wasm, starting with the seed
make build        # the same, and target/renderer.wasm for programs that run as Wasm
make test TEST=check-stage0 # build it through the Rust stage0 too, and compare
make pin-seed     # let builds start from the compiler of the current commit
make playground   # build the playground assets using the boot payload
make test         # default tests (TEST=list shows the parts)
```

### Where a build starts

A compiler in Twinkle needs a compiler to build it. There are two, and both lead to the same bytes:

- **The seed**, for every normal build. It is the `boot.wasm` of an earlier commit, which was itself built through
  stage0, on the same machine. `tools/seed.pin` has the commit and the SHA-256 of the seed. The seed is not in the
  repository.
- **stage0**, the Rust compiler, for `make boot-from-stage0`. It makes the seeds, and it is the independent check
  that no compiler from a file is needed to build this one.

`tools/self_host.sh` does the rest for both. It starts with the first compiler, and makes `target/twk` on the way:

1. The first compiler builds the source, on Node. The result does what the source says, but its code is still written by the old code
   generator.
2. That one builds the source as the native `twk`, also on Node.
3. `twk` builds the source as `boot.wasm`, which takes it a fraction of the time that Node needs.
4. `boot.wasm` builds the source on Node, and has to write a copy of itself. So the result depends only on the source and not on the compiler
   that was the first, and the compiler does the same natively and as Wasm.

`target/twk` and `target/boot.wasm` are replaced only at the end.

**What a machine needs** for that: Python, Node with JSPI (26), and a C compiler. On a Mac that is the clang of `xcode-select --install`, elsewhere clang 21
or later, or zig 0.17, which `tools/native/install_zig.sh` puts into a folder. A build without one of them ends with what is missing. Only
a missing seed needs Rust. What the C compiler made stays in a store for all worktrees (`~/.cache/twinkle/native`), so a build only compiles
the files that changed. After a change in the headers of the native runtime that is all of them.

**The place of the seeds** is `~/.cache/twinkle/seeds` (or below `XDG_CACHE_HOME`; `TWINKLE_SEEDS` chooses another
folder). All worktrees of a machine share it, and each seed has its checksum as its name. `tools/seed.py`
compares the checksum each time. If the seed is missing or damaged, it is made: from a copy of the pinned commit,
with `make boot-from-stage0`, which needs Rust. A result with another checksum than the pin is an error, and is
not kept. Only one build at a time makes seeds, others wait for it. Seeds of older pins stay, for older
branches; it is always safe to delete the folder.

**A new pin** is needed when the source of the compiler uses something that the seed does not know: a feature of
the language, or a module of the library, since a compiler only finds the library that it contains. The build then
ends with a message that says so. Commit, run `make pin-seed`, which builds that commit through stage0, and commit
`tools/seed.pin`. The best order is one in which every commit can be built from its own seed:

1. Teach the feature to the compiler, and to stage0 if it has to know it. Commit.
2. `make pin-seed`, and commit the pin.
3. Use the feature in `boot/`.

The pinned commit has to stay reachable, so a branch with a new pin is merged and not squashed or rebased. If two
branches moved the pin, merge the rest with either pin, commit, and run `make pin-seed`.

**What may not have an influence.** The same commit has to give the same bytes in each folder and on each system,
or the checksum would mean nothing. So nothing in the source may depend on what else is on the machine. An
example: `boot/lib/module/core_lib.tw`, which contains the library, was once formatted only if `target/twk` was
there. The compiler has the lines of its source in its debug info, and so there were two of each compiler. Now
`tools/generate_core_lib.py` writes the file as the formatter would.

`make test TEST=check-stage0` belongs before each merge into `main`, and CI does it there. Without it nobody would notice
that stage0 can no longer build the compiler, until the next seed is needed.

---

## Design Principles

1. **Boot compiler is canonical**
   Implement new compiler behavior in `boot/` first. Treat Rust stage0 as a
   bootstrap/reference path, not the product compiler.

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
   Keep `boot/` continuously bootstrap-able from stage0 (`make test TEST=check-stage0`) and verify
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
  boot/                   # self-hosted compiler and user-facing CLI
    main.tw               # boot CLI entry
    commands/             # run/check/build/ir/parse/lsp commands
    compiler/             # lexer/parser/resolver/checker/IR/opt/codegen
    lib/                  # compiler support libs, argparse, LSP, source utils
    tests/                # boot compiler tests

  src/                    # Rust stage0 bootstrap compiler
    main.rs               # stage0 CLI entry
    cli/                  # stage0 commands
    syntax/               # lexer, parser, AST, spans, pretty-printer
    types/                # check/resolve/patterns/type env
    ir/                   # Core IR, monomorphization, ANF lowering
    opt/                  # optimization pipeline/passes
    codegen/              # backend planning and WAT/Wasm emission
    runtime/              # runtime modules (arr/dict/str/core/types)
    wasm/                 # linker/runtime IR emit

  boot/prelude/           # auto-imported language APIs
  boot/stdlib/            # @std modules
  playground/             # browser playground
  tree-sitter-twinkle/    # syntax grammar and highlighting queries
  tools/                  # JS runtime, native runtime, build scripts, generators
  tests/                  # Rust stage0 tests
  docs/                   # spec, design notes, internals, plans
```
