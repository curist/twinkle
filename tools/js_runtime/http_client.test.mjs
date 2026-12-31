// `@std.http.client`, on `fetch`. The calls themselves are in http_client.tw. Here it runs on both engines that `twk` runs on, and there is what
// belongs to where a program is embedded.

import { test } from "node:test";
import assert from "node:assert/strict";
import { execFile, spawn } from "node:child_process";
import { createServer } from "node:http";
import { once } from "node:events";
import { fileURLToPath } from "node:url";
import { compile, loadLib, runSource } from "./index.mjs";
import { createMemoryHost, runWasmBytesAsync } from "./runtime.mjs";

const at = (name) => fileURLToPath(new URL(name, import.meta.url));

// Without the variable that tells Node that it runs inside of a test, and so says nothing of its own.
const { NODE_TEST_CONTEXT, ...env } = { ...process.env, NO_COLOR: "1" };
const run = (command, args) => new Promise((resolve) => {
  execFile(command, args, { env }, (error, stdout, stderr) => resolve({ code: error?.code ?? 0, said: stdout + stderr }));
});

// http_calls.test.mjs notices at once what would let the tests here wait forever, so nothing begins before it has passed.
const engines = [
  { name: "Node", run: [process.execPath], test: [process.execPath, "--test"] },
  { name: "Deno", run: ["deno", "run", "--allow-all"], test: ["deno", "test", "--allow-all"] },
];
for (const engine of engines) {
  const [command, ...args] = engine.test;
  const { code, said } = await run(command, [...args, at("http_calls.test.mjs")]);
  assert.equal(code, 0, `the calls of the host with the fetch of ${engine.name}:\n${said}`);
}

for (const engine of engines) {
  test(`calls with the fetch of ${engine.name}`, async () => {
    const [command, ...args] = engine.run;
    const { code, said } = await run(command, [...args, at("node_main.mjs"), "run", at("http_client.tw")]);
    assert.equal(code, 0, said);
  });
}

// Its address. It ends with the test, also after a mistake: it would keep this process from ending.
const listen = async (t, server) => {
  t.after(() => {
    server.close();
    server.closeAllConnections();
  });
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  return `http://127.0.0.1:${server.address().port}`;
};

test("what a program leaves open ends with it", async (t) => {
  const url = await listen(t, createServer((request, response) => response.writeHead(200).write("a")));
  const signals = [];
  const real = globalThis.fetch;
  t.mock.method(globalThis, "fetch", (address, init) => {
    signals.push(init.signal);
    return real(address, init);
  });
  const code = await runSource(`
use @std.http.client
reply := client.get("${url}").with_timeout(600000).open().unwrap()
_ := reply.read()
`, { stdout: process.stderr, stderr: process.stderr });
  assert.equal(code, 0);
  assert.deepEqual(signals.map((signal) => signal.aborted), [true]);
});

test("examples/web asks its second server", async () => {
  // Any free port, which it prints.
  const app = spawn(process.execPath, [at("node_main.mjs"), "run", at("../../examples/web/main.tw"), "--", "0"], { stdio: ["ignore", "pipe", "inherit"] });
  try {
    const [address] = await once(app.stdout, "data");
    const response = await fetch(`${String(address).trim()}weather?city=New+York`);
    assert.equal(response.status, 200);
    assert.match(await response.text(), /<p>New York: 3 degrees<\/p>/);
  } finally {
    app.kill();
  }
});

// What browsers use, which have no host adapter with files or sockets.
test("calls without a system below", async (t) => {
  const url = await listen(t, createServer((request, response) => response.end("hello")));
  const wasm = await compile({ source: `
use @std.http.client
println(client.get("${url}").with_timeout(600000).send().unwrap().body_text().unwrap())
` });
  let said = "";
  const stdout = { write: (c) => { said += typeof c === "string" ? c : new TextDecoder().decode(c); return true; } };
  assert.equal(await runWasmBytesAsync(wasm, { host: createMemoryHost(), stdout, stderr: stdout, guestArgs: [] }), 0);
  assert.equal(said, "hello\n");
});

test("a library calls other servers in a task", async (t) => {
  const url = await listen(t, createServer((request, response) => response.end("hello")));
  const lib = await loadLib(await compile({ source: `
use @std.http.client
seen: Cell<String> = Cell.new("")
pub fn ask() Void {
  Task.spawn(fn() { seen.set(client.get("${url}").with_timeout(600000).send().unwrap().body_text().unwrap()) })
}
pub fn answer() String { seen.get() }
pub fn ask_now() Bool { client.get("${url}").send().is_ok() }
` }, { lib: true }));
  await lib.ask();
  while (lib.answer() === "") await new Promise(setImmediate);
  assert.equal(lib.answer(), "hello");

  // An export returns its result directly.
  assert.throws(() => lib.ask_now(), /http\.open has to wait/);
});
