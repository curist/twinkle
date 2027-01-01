# @twinkle-lang/twinkle

Twinkle is a small, statically typed language with immutable values and everyday syntax.
Programs become WebAssembly or native programs. This package ships both the `twk` command-line compiler and an embeddable JS library
for compiling and running Twinkle programs from Node.js.

## Install

```bash
npm install @twinkle-lang/twinkle
```

## CLI

```bash
npx twk run path/to/program.tw
npx twk build path/to/program.tw -o out.wasm
npx twk fmt path/to/program.tw
```

## Node library

```js
import { compile, run, runFile } from "@twinkle-lang/twinkle";

// Host functions declared in Twinkle as `extern canvas { fn draw_rect(...) }`
// are wired by passing a scoped imports object — no globalThis pollution.
await runFile("game.tw", {
  imports: {
    canvas: { draw_rect: (x, y, w, h) => { /* ... */ } },
  },
});

// Host globals (Math, console, crypto, ...) resolve automatically:
await runFile("calc.tw");

// Compile once, run many times:
const wasm = await compile("game.tw");
await run(wasm, { imports: { canvas } });
```

A missing extern import produces a clear error naming the exact `module.fn`.

A host function may return a Promise: the program is suspended until it settles. The price
is that every call goes through that machinery, also when no Promise comes back. Mark
functions that never return one, and that are called often, with `sync: true`:

```js
await run(wasm, {
  imports: {
    canvas: {
      next_frame: () => new Promise(requestAnimationFrame),
      draw_rect: { fn: (x, y, w, h) => { /* ... */ }, sync: true },
    },
    // Without `fn` the function of globalThis is used.
    Math: { hypot: { sync: true } },
  },
});
```

A function marked `sync` that returns a Promise all the same stops the program with an error.

In a library from `twk build --lib`, top-level code can wait for a Promise while `loadLib` loads
it. An export cannot, because it returns its result directly: if a host function returns a
Promise during a call of an export, the export throws an error that names the function. A
function that returns an ordinary value needs no mark for this. An export may start tasks, which
can wait: they run after it has returned.

```js
import { loadLib } from "@twinkle-lang/twinkle";

const lib = await loadLib("shapes.lib.wasm", { imports: { canvas } });
const area = lib.area(3, 4); // not a Promise
```

## Browser library

```js
import { command, run, load } from "@twinkle-lang/twinkle/web";

await load(); // optional prefetch

const result = await command(["fmt", "/input/main.tw"], {
  source: editor.getValue(),
  env: { NO_COLOR: "1" },
});

if (result.exitCode === 0) {
  editor.setValue(result.text("/input/main.tw"));
}
```

`command(args, opts)` runs the shipped compiler payload against an in-memory
filesystem and returns `{ exitCode, stdout, stderr, files, text(path), bytes(path) }`.
Compiler failures are returned as non-zero exit codes; host/runtime failures throw.
The existing browser `run(source, opts)` helper is still available and returns an
exit code.

Requires Node.js ≥ 22. Programs that use tasks or channels, and `twk lsp`, also need
WebAssembly JSPI (`WebAssembly.Suspending`/`promising`), which Node.js 26 has. Without it they
stop with a message that says so. Browser APIs require WebAssembly GC, and JSPI for the same
programs.

`compile` and `run` (also through `runFile` and `runSource`) and the `twk` CLI set V8's stack
size for suspendable Wasm to 128 MB for the whole process (`--stack-size` and
`--wasm-stack-switching-stack-size`), so that long programs compile. They overwrite a value
that the host process set itself, even a larger `--stack-size`. `loadLib` does not change the
size, so a bundle from `twk build --node` runs with the stack size of its host process. The
main thread keeps the limit it started with. In a browser the engine's own size of about
1 MB applies, and the compiler reaches it at a few hundred statements in one function.
