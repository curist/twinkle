// Runs times.tw with timers that are made up, for wait_check.py: when nothing else can go on, time jumps to the next one, and what the
// runtime waits for is a line of the output, as in the lists of waits.c. Only the timers: what connections, input and other programs
// ask of Node has no counterpart there.
//
//     node waits.mjs FOLDER_OF_RUNTIME PROGRAM_WASM CASE
import { readFileSync } from "node:fs";
import { pathToFileURL } from "node:url";

const [runtime, programPath, name] = process.argv.slice(2);
const timers = [];
const { setImmediate } = globalThis;
let now = 1_000_000;
let willStep = false;

// As in Node, the shortest time is 1 ms, and those with the same time go on in the order in which they came, one at a time.
globalThis.setTimeout = (call, ms = 0, ...more) => {
  const timer = { until: now + Math.max(1, Math.trunc(ms)), call: () => call(...more) };
  timers.push(timer);
  stepLater();
  return timer;
};
globalThis.clearTimeout = (timer) => {
  const at = timers.indexOf(timer);
  if (at >= 0) timers.splice(at, 1);
};
Date.now = () => now;

// An immediate comes after all tasks that can go on, since these are microtasks.
function stepLater() {
  if (willStep) return;
  willStep = true;
  setImmediate(() => {
    willStep = false;
    if (timers.length === 0) return;
    const next = timers.reduce((a, b) => (b.until < a.until ? b : a));
    if (next.until > now) {
      console.log(`wait ${next.until - now} ms`);
      now = next.until;
    }
    clearTimeout(next);
    next.call();
    stepLater();
  });
}

const { runWasmBytesAsync } = await import(pathToFileURL(`${runtime}/runtime.mjs`));
const { nodeHost: host } = await import(pathToFileURL(`${runtime}/node_host.mjs`));
const stdout = { write: (text) => process.stdout.write(text) };
await runWasmBytesAsync(readFileSync(programPath), { guestArgs: [name], programPath, host, stdout, stderr: stdout });
