// Runs a Wasm module of Twinkle, for example one of stage0, in the runtime of the project, without a compiler in the same process.
//
//   node run_wasm_file.mjs MODULE.wasm [ARGUMENT ...]
//
// Ends with the code of the program, and with 1 if it ends with an error.

import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { runWasmBytesAsync } from "./runtime.mjs";
import { enlargeWasmStacks, nodeHost } from "./node_host.mjs";
import { nodeStream } from "./write_all.mjs";

const [modulePath, ...guestArgs] = process.argv.slice(2);
if (!modulePath) {
  console.error("usage: run_wasm_file.mjs MODULE.wasm [ARGUMENT ...]");
  process.exit(2);
}

enlargeWasmStacks();
let code = 1;
try {
  code = await runWasmBytesAsync(readFileSync(resolve(modulePath)), {
    programPath: resolve(modulePath),
    guestArgs,
    cwd: process.cwd(),
    env: { ...process.env },
    stdout: nodeStream(1),
    stderr: nodeStream(2),
    host: nodeHost,
  });
} catch (e) {
  nodeStream(2).write(`${e?.stack || e?.message || e}\n`);
}
process.exit(code);
