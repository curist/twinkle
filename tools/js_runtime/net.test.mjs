// `@std.net` where programs are embedded: in a process that goes on, in a library, and where there are no sockets. What it does in any
// program is in boot/tests/suites/stdlib_net_suite.tw.

import { test } from "node:test";
import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { connect } from "node:net";
import { once } from "node:events";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";
import { openNet } from "./node_net.mjs";
import { compile, loadLib } from "./index.mjs";
import { createMemoryHost, runWasmBytesAsync } from "./runtime.mjs";

const here = dirname(fileURLToPath(import.meta.url));

const collecting = () => {
  const chunks = [];
  return { write: (c) => { chunks.push(typeof c === "string" ? c : new TextDecoder().decode(c)); return true; }, text: () => chunks.join("") };
};

test("what a program leaves open ends with it", async () => {
  // In a process of its own, which can only end if nothing is open any more.
  const program = `
import { runSource } from "./tools/js_runtime/index.mjs";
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
      { cwd: join(here, "../.."), timeout: 60_000 }, (error, stdout, stderr) => resolve({ error, stdout, stderr }));
  });
  assert.equal(error, null);
  assert.equal(stdout, "done\ncode 0\n");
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
