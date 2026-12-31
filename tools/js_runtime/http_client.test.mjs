// `@std.http.client`, on `fetch`. The calls themselves are in http_client.tw. Here it runs on both engines that `twk` runs on, and there is what
// belongs to where a program is embedded.

import { test } from "node:test";
import assert from "node:assert/strict";
import { execFile, spawn } from "node:child_process";
import { createServer } from "node:http";
import { once } from "node:events";
import { fileURLToPath } from "node:url";
import { openHttp } from "./http_client.mjs";
import { compile, loadLib } from "./index.mjs";
import { createMemoryHost, runWasmBytesAsync } from "./runtime.mjs";

const at = (name) => fileURLToPath(new URL(name, import.meta.url));

const run = (command, args) => new Promise((resolve) => {
  execFile(command, args, { env: { ...process.env, NO_COLOR: "1" } }, (error, stdout, stderr) => resolve({ code: error?.code ?? 0, said: stdout + stderr }));
});

for (const [engine, ...args] of [[process.execPath], ["deno", "run", "--allow-all"]]) {
  test(`calls with the fetch of ${engine === "deno" ? "Deno" : "Node"}`, async () => {
    const { code, said } = await run(engine, [...args, at("node_main.mjs"), "run", at("http_client.tw")]);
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
  const gone = [];
  const server = createServer((request, response) => {
    gone.push(once(response, "close"));
    if (request.url === "/head") response.writeHead(200).write("a");
  });
  const url = await listen(t, server);
  const calls = openHttp();
  const got = await calls.open("GET", `${url}/head`, [], new Uint8Array(0), 600000);
  assert.equal(got[0], "answer");
  const asked = once(server, "request");
  const waits = calls.open("GET", url, [], new Uint8Array(0), 600000);
  await asked;
  calls.end();
  await Promise.all(gone);
  assert.notEqual((await waits)[0], "answer");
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
