// Runs a module in which `object_counts.py` has put a call of `count.made(kind)` after everything
// that makes an object, and writes how often each was called.
//
//   node count_objects.mjs MODULE OUT [ARGUMENT ...]
import { readFileSync, writeFileSync, writeSync } from "node:fs";
import { enlargeWasmStacks, nodeHost } from "../js_runtime/node_host.mjs";
import { runWasmBytesAsync } from "../js_runtime/runtime.mjs";

const [file, out, ...guestArgs] = process.argv.slice(2);
const made = [];
globalThis.count = {
  made: (kind) => {
    made[kind] = (made[kind] ?? 0) + 1;
  },
};

// The same hashes in every run.
let seed = 1;
function randomI64() {
  const number = new BigInt64Array(1);
  const bytes = new Uint8Array(number.buffer);
  for (let i = 0; i < bytes.length; i++) {
    seed = (seed * 48271) % 2147483647;
    bytes[i] = seed >> 8;
  }
  return number[0];
}

// The same times in every run, for programs that print how long they took.
let time = 1700000000000;
Date.now = () => (time += 1);
performance.now = () => Date.now() - 1700000000000;

const encoder = new TextEncoder();
function stream(fd) {
  return {
    write(chunk) {
      let bytes = typeof chunk === "string" ? encoder.encode(chunk) : chunk;
      while (bytes.length > 0) bytes = bytes.subarray(writeSync(fd, bytes));
      return true;
    },
  };
}

enlargeWasmStacks();
let code = 1;
try {
  code = await runWasmBytesAsync(readFileSync(file), {
    programPath: file,
    guestArgs,
    cwd: process.cwd(),
    env: { ...process.env },
    stdout: stream(1),
    stderr: stream(2),
    host: { ...nodeHost, randomI64 },
  });
} catch (_) {
  // An error of the program. Its message is on stderr.
}
writeFileSync(out, JSON.stringify(made));
process.exit(code);
