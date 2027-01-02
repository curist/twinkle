// Execute the Wasm reference for check.py with the same arguments as twk run.
// The comparison needs the trap message, without a rendered source trace.
import { readFileSync } from "node:fs";
import { enlargeWasmStacks, nodeHost } from "../../../src/runtime/js/node_host.mjs";
import { runWasmBytesAsync } from "../../../src/runtime/js/runtime.mjs";
import { nodeStream } from "../../../src/runtime/js/write_all.mjs";

const [wasm, programPath, ...guestArgs] = process.argv.slice(2);
enlargeWasmStacks();
const stderr = nodeStream(2);
process.exit(await runWasmBytesAsync(readFileSync(wasm), {
  programPath, guestArgs, host: nodeHost, cwd: process.cwd(), env: { ...process.env },
  stdout: nodeStream(1), stderr,
  childTrapHandler({ message }) {
    stderr.write(`error: ${message}\n`);
    return 1;
  },
}));
