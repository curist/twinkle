import { test } from "node:test";
import assert from "node:assert/strict";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";
import { compile, runFile, runSource } from "../../../src/runtime/js/index.mjs";

const here = dirname(fileURLToPath(import.meta.url));
const fix = (name) => join(here, "fixtures", name);

test("compile returns wasm bytes", async () => {
  const wasm = await compile(fix("scoped_extern.tw"));
  assert.ok(wasm instanceof Uint8Array);
  assert.deepEqual([...wasm.slice(0, 4)], [0x00, 0x61, 0x73, 0x6d]); // "\0asm"
});

test("concurrent compiles do not collide on output path", async () => {
  const [a, b] = await Promise.all([
    compile(fix("scoped_extern.tw")),
    compile(fix("global_extern.tw")),
  ]);
  assert.deepEqual([...a.slice(0, 4)], [0x00, 0x61, 0x73, 0x6d]);
  assert.deepEqual([...b.slice(0, 4)], [0x00, 0x61, 0x73, 0x6d]);
});

test("scoped imports receive marshaled values", async () => {
  const seen = [];
  const code = await runFile(fix("scoped_extern.tw"), {
    imports: { host_app: { emit: (msg) => { seen.push(msg); } } },
  });
  assert.equal(code, 0);
  assert.deepEqual(seen, ["hello from twinkle"]);
});

test("missing import throws naming the symbol", async () => {
  await assert.rejects(
    () => runFile(fix("scoped_extern.tw")), // no imports; host_app not global
    /Missing host import\(s\): host_app\.emit/,
  );
});

test("host globals auto-resolve without wiring", async () => {
  const code = await runFile(fix("global_extern.tw"));
  assert.equal(code, 0);
});

test("imports shadow globals", async () => {
  const lines = [];
  const code = await runFile(fix("global_extern.tw"), {
    imports: { console: { log: (m) => lines.push(m) } },
  });
  assert.equal(code, 0);
  assert.equal(lines.length, 1);
  assert.match(lines[0], /sqrt 16 = 4/);
});

test("a program of many statements compiles and runs", async () => {
  const count = 1000;
  const lines = Array.from({ length: count }, (_, i) => `g = g + ${i}\nprintln(get())\n`);
  let out = "";
  const code = await runSource(`g := 0\nfn get() Int { g }\n${lines.join("")}`, {
    stdout: { write: (chunk) => { out += typeof chunk === "string" ? chunk : new TextDecoder().decode(chunk); return true; } },
  });
  assert.equal(code, 0);
  assert.equal(out.trim().split("\n").at(-1), String((count * (count - 1)) / 2));
});

test("runaway recursion still ends in a RangeError, in Twinkle and in JavaScript", async () => {
  await assert.rejects(
    () => runSource("fn down(n: Int) Int { 1 + down(n + 1) }\nprintln(down(0))\n"),
    RangeError,
  );
  const recurse = () => recurse() + 1;
  assert.throws(recurse, RangeError);
});
