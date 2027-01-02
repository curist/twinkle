// `@std.net` where programs are embedded: in a process that goes on, in a library, and where there are no sockets. What it does in any
// program is in src/tests/suites/stdlib_net_suite.tw.

import { test } from "node:test";
import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { connect } from "node:net";
import { once } from "node:events";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";
import { openNet } from "../../../src/runtime/js/node_net.mjs";
import { compile, loadLib } from "../../../src/runtime/js/index.mjs";
import { createMemoryHost, runWasmBytesAsync } from "../../../src/runtime/js/runtime.mjs";

const here = dirname(fileURLToPath(import.meta.url));

const collecting = () => {
  const chunks = [];
  return { write: (c) => { chunks.push(typeof c === "string" ? c : new TextDecoder().decode(c)); return true; }, text: () => chunks.join("") };
};

test("what a program leaves open ends with it", async () => {
  // In a process of its own, which can only end if nothing is open any more.
  const program = `
import { runSource } from "./src/runtime/js/index.mjs";
const code = await runSource(${JSON.stringify(`
use @std.net
use @std.proc
l := net.listen("127.0.0.1", 0).unwrap()
c := net.connect("127.0.0.1", l.port(), 600000).unwrap()
d := l.accept().unwrap()
Task.spawn(fn() { l.accept() })
Task.spawn(fn() { c.read(1, 600000) })
Task.yield()
println("done")
proc.exit(0)
`)});
console.log("code", code);
`;
  const { stdout, error } = await new Promise((resolve) => {
    execFile(process.execPath, ["--input-type=module", "-e", program],
      { cwd: join(here, "../../.."), timeout: 60_000 }, (error, stdout, stderr) => resolve({ error, stdout, stderr }));
  });
  assert.equal(error, null);
  assert.equal(stdout, "done\ncode 0\n");
});

test("what is not open yet when a program ends does not stay open", async () => {
  // In a process of its own, which is over also if something stays open.
  const program = `
import { createServer } from "node:net";
import { openNet } from "./src/runtime/js/node_net.mjs";
const other = createServer((socket) => socket.destroy());
await new Promise((resolve) => other.listen(0, "127.0.0.1", resolve));
const net = openNet();
net.listen("127.0.0.1", 0);
net.listen("localhost", 0);
net.connect("127.0.0.1", other.address().port, 600_000);
net.end();
// When this name is found, so is the same one above.
await new Promise((resolve) => createServer().listen(0, "localhost", function () { this.close(resolve); }));
other.close();
for (let i = 0; i < 10; i++) await new Promise((resolve) => setImmediate(resolve));
console.log("still open:", process.getActiveResourcesInfo().filter((what) => /^TCP|Timeout/.test(what)).join());
process.exit();
`;
  const { stdout, error } = await new Promise((resolve) => {
    execFile(process.execPath, ["--input-type=module", "-e", program],
      { cwd: join(here, "../../.."), timeout: 60_000 }, (error, stdout, stderr) => resolve({ error, stdout, stderr }));
  });
  assert.equal(error, null);
  assert.equal(stdout, "still open: \n");
});

test("what came while this process was busy is no timeout", async () => {
  // Node sends at once what it can, so the byte is there before the time is over. Only nobody has looked.
  const net = openNet();
  const listener = await net.listen("127.0.0.1", 0);
  const a = await net.connect("127.0.0.1", net.port(listener), 600_000);
  const b = await net.accept(listener);
  const read = net.read(a, 1, 50);
  const written = net.write(b, new Uint8Array([7]), 600_000);
  const start = performance.now();
  while (performance.now() < start + 60);
  assert.deepEqual([...await read], [7]);
  assert.equal(await written, "");
  net.end();
});

test("a library serves connections", async () => {
  const lib = await loadLib(await compile({ source: `
use @std.net
l := net.listen("127.0.0.1", 0).unwrap()
pub fn serve() Int {
  Task.spawn(fn() {
    c := l.accept().unwrap()
    c.write("got ".utf8_bytes().concat(c.read(100, 600000).unwrap()), 600000).unwrap()
    c.close()
    l.stop()
  })
  l.port()
}
pub fn listen_now() Int {
  net.listen("127.0.0.1", 0).unwrap().port()
}
` }, { lib: true }));
  const socket = connect(Number(await lib.serve()), "127.0.0.1");
  socket.write("it");
  let all = "";
  socket.on("data", (d) => { all += d; });
  await once(socket, "end");
  assert.equal(all, "got it");

  // An export returns its result directly.
  assert.throws(() => lib.listen_now(), /net\.listen has to wait/);
});

test("without sockets there is a clear error", async () => {
  const wasm = await compile({ source: `
use @std.net
case net.listen("127.0.0.1", 0) {
  .Ok(_) => println("a listener"),
  .Err(e) => println(e),
}
case net.connect("127.0.0.1", 80, 1000) {
  .Ok(_) => println("a connection"),
  .Err(e) => println(e),
}
` });
  const stdout = collecting();
  const code = await runWasmBytesAsync(wasm, { host: createMemoryHost(), stdout, stderr: collecting(), guestArgs: [] });
  assert.equal(code, 0);
  const why = "there are no TCP connections here: browsers do not let programs have any\n";
  assert.equal(stdout.text(), why + why);
});
