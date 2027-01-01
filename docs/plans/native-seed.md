# The seed as a native program

**Status:** an idea, not begun.

A build starts with the seed on Node, and the new compiler also builds the native `twk` on Node
([where a build starts](../design/compiler-architecture.md#where-a-build-starts)). Most of the time of a build is that the compiler runs on Node. A native compiler
does the same work in less than half of the time.

With a native seed:

1. Each machine compiles the seed once as a native program, and keeps it beside the seed.
2. The native seed builds the source as a native program. Its code is still written by the old code generator.
3. That one builds `target/twk` and `target/boot.wasm`.
4. `boot.wasm` builds a copy of itself on Node, as today.

To decide and to measure first:

- A change in the code generator for C compiles all files twice: as the old generator writes them, and as the new one does.
- What a native seed depends on besides its commit: the C compiler and the system. Is it made anew when those change?
- `tools/seed.py` compares a checksum before each use. For a native seed there is none that is the same everywhere.
