// The server of `@std.http` in a process of its own. What a server does inside of one process is in src/tests and examples/web.

import { test } from "node:test";
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { connect } from "node:net";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

const main = fileURLToPath(new URL("../../../src/runtime/js/node_main.mjs", import.meta.url));

test("a stream that never waits does not keep other clients waiting", async () => {
  const folder = mkdtempSync(join(tmpdir(), "twinkle-http-"));
  const program = join(folder, "main.tw");
  writeFileSync(program, `
use @std.http
piece: Vector<Byte> = Vector.make(20, 'x')
server := http.start(fn(req) {
  if req.path == "/stream" {
    http.stream("text/plain", fn(out) { for out.send(piece).is_ok() {} })
  } else {
    http.text("hello")
  }
}, http.on_port(0)).unwrap()
println(server.port().to_string())
_ := server.wait()
`);
  const server = spawn(process.execPath, [main, "run", program], { stdio: ["ignore", "pipe", "inherit"] });
  try {
    const port = Number(await new Promise((resolve) => server.stdout.once("data", resolve)));
    assert.ok(Number.isInteger(port) && port > 0, `the OS-assigned port, not ${port}`);
    const ask = (path) => {
      const socket = connect(port, "127.0.0.1");
      socket.write(`GET ${path} HTTP/1.1\r\nHost: here\r\n\r\n`);
      return socket;
    };
    const stream = ask("/stream");
    await new Promise((resolve) => stream.once("data", resolve));
    const other = ask("/");
    // The other one asks first and has its turn, so this is far more than it should take, and no time.
    const answer = await new Promise((resolve) => {
      let bytes = 0;
      other.once("data", (data) => resolve(String(data)));
      stream.on("data", (data) => {
        bytes += data.length;
        if (bytes > 20_000_000) resolve("only the stream");
      });
    });
    stream.destroy();
    other.destroy();
    assert.match(answer, /^HTTP\/1.1 200 OK\r\n[^]*hello$/);
  } finally {
    server.kill();
    rmSync(folder, { recursive: true });
  }
});
