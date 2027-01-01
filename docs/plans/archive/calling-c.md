# Calling C, steps 1 and 2

**Done.**

The design is in [calling-c.md](../../design/calling-c.md), the boundary to the other parts of the native backend in [native-boundaries.md](../native-boundaries.md#4-c-functions-compiler-and-runtime).
This plan covers numbers, pointers, strings, `from`, linking and the errors of clang, then `out`, `Buffer` and C files of the project. Long calls, callbacks,
structs and generated bindings come later.

## The way of a C function through the compiler

| Stage | What happens |
| --- | --- |
| Parser | `extern "c" name from "header.h" { … }`. `from` counts only before a string, and `out` only before the name of a parameter |
| Resolver | Makes two things of a declaration: the signature that Twinkle code sees (`Int`, a tuple for `out`), and a description for C (`c_functions.tw`) |
| Lowering, linker | A C function is an import like those of JavaScript, which carries the description and the place of the declaration |
| Code generation | A small adapter for each function turns what C cannot know into plain values: `String?`, `Buffer`, and the tuple. Calls see an ordinary function |
| C backend | One C function for each import, `c/c_calls.tw`, in a file for each header. It checks, copies, calls, checks again. `tw_outside_begin` and `tw_outside_end` will be around the one line with the call |
| Build | `twk build --native` compiles and links what else belongs to the program (`boot/lib/native`). With `--c-files` a list of it is in `outside.txt` |

**For Wasm** the compiler refuses a program that reaches a C function, at the declaration. `twk check` does not, since it does not know the target.

**A pointer of C** is a small object with the address in it. The collector needs a reference that is either an object or null, and an address from C can look like
anything. The address of an object never gets to C.

**Errors of clang** come out at the declaration because the generated lines say with `#line` where they come from.

## Steps

1. Parser, formatter, `twk check`, errors of declarations. Tests in `boot/tests/suites`.
2. Numbers, strings and pointers through all stages, `[c]` with `libraries`, the error for Wasm.
3. Errors of clang at the declaration.
4. `out`, `Buffer`, `files` in `[c]`.
5. Editor: hover, definition, rename. The grammar for tree-sitter. The message of stage0.
6. The spec, `docs/API.md`, the design.

## Files

New: `boot/compiler/c_functions.tw`, `boot/compiler/codegen/emit/c_functions.tw`, `boot/compiler/codegen/c/c_calls.tw`, `tools/native/twinkle_calls.h`, `boot/lib/native/outside.tw`, `boot/lib/native/declarations.tw`,
`tools/native/calls_check.py` and `tools/native/calls/`. Shared files get the lines that call them.

## Tests

- Parser, formatter, resolver and what a declaration may contain: in the test suite of the compiler, without a C compiler.
- `tools/native/calls_check.py`, a part of `run_all.py`: whole projects with a small C file. Each kind of value there and back, the limits of each size of number, null, a zero in a string, errors in a
  task, and strings that C still reads after a collection could have come.
- The same with the sanitizers, with a collection at every allocation, and for Linux.
- Declarations that clang must refuse, each with the line where the error has to be.
- Mistakes built into the generated code once, to see that the tests notice.

## Open questions

- Whether the names for the sizes of numbers are the right ones. Built are those of C's own types.
- `[c]` has `libraries` and `files`. Folders with headers and libraries depend on the machine, so they are options of the build (`-I`, `-L`) for now.
- `errno` needs a function of the standard library, and is not in these two steps.
