// Exports of a library that call functions of the host.

import { test } from "node:test";
import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";
import { promisify } from "node:util";
import { compile, loadLib, run } from "../../../src/runtime/js/index.mjs";
import { loadLib as loadLibWeb } from "../../../src/runtime/js/web.mjs";

const execFileAsync = promisify(execFile);
const here = dirname(fileURLToPath(import.meta.url));

const library = (source) => compile({ source }, { lib: true });
const load = async (source, imports, opts = {}) => loadLib(await library(source), { ...opts, imports });
const soon = (value) => new Promise((resolve) => setTimeout(() => resolve(value), 5));

// Runs `body` and gives the reasons of the rejected Promises that nobody handled.
async function unhandledDuring(body) {
  const reasons = [];
  const note = (reason) => reasons.push(reason);
  process.on("unhandledRejection", note);
  try {
    await body();
    await soon();
  } finally {
    process.off("unhandledRejection", note);
  }
  return reasons;
}

test("an export calls host functions and returns its value directly", async () => {
  const node = { tag: "node" };
  const shown = [];
  const wasm = await library(`extern host {
  type Node
  fn shout(s: String) String
  fn twice(n: Int) Int
  fn half(x: Float) Float
  fn flip(b: Bool) Bool
  fn turned(bytes: Vector<Byte>) Vector<Byte>
  fn node(name: String, n: Int) Node?
  fn show(node: Node) Void
}
pub fn loud(s: String) String { host.shout(s) }
pub fn numbers(n: Int, x: Float, b: Bool) String {
  "\${host.twice(n)} \${host.half(x)} \${host.flip(b)}"
}
pub fn turned(bytes: Vector<Byte>) Vector<Byte> { host.turned(bytes) }
pub fn show(name: String) Bool {
  case host.node(name, 1) {
    .Some(node) => { host.show(node) true },
    .None => false,
  }
}
`);
  const host = {
    shout: (s) => s.toUpperCase(),
    twice: (n) => n * 2n,
    half: (x) => x / 2,
    flip: (b) => !b,
    turned: (bytes) => bytes.reverse(),
    node: (name) => (name === "node" ? node : null),
    show: (n) => { shown.push(n); },
  };
  for (const loader of [loadLib, loadLibWeb]) {
    const lib = await loader(wasm, { imports: { host } });
    assert.equal(lib.loud("abc"), "ABC");
    assert.equal(lib.numbers(21, 5, true), "42 2.5 false");
    assert.deepEqual(lib.turned(Uint8Array.of(1, 2, 3)), Uint8Array.of(3, 2, 1));
    assert.equal(lib.show("node"), true);
    assert.equal(lib.show("other"), false);
    assert.equal(shown.pop(), node);
    assert.equal(shown.length, 0);
  }
});

test("a Promise during a call of an export is an error that names the extern", async () => {
  const source = `extern host fn fetch_it(ok: Bool) Int
pub fn get(ok: Bool) Int { host.fetch_it(ok) }
`;
  const fetch_it = (ok) => (ok ? 7 : Promise.reject(new Error("offline")));
  for (const record of [fetch_it, { fn: fetch_it, sync: true }]) {
    const lib = await load(source, { host: { fetch_it: record } });
    const unhandled = await unhandledDuring(() => {
      assert.throws(() => lib.get(false), /host\.fetch_it returned a Promise, but .* export/);
    });
    assert.deepEqual(unhandled, []);
    assert.equal(lib.get(true), 7n);
  }
  // `await` in JS takes any object with `then` for a Promise.
  const lib = await load(source, { host: { fetch_it: () => ({ then: (done) => done(1) }) } });
  assert.throws(() => lib.get(true), /host\.fetch_it returned a Promise/);
});

test("top-level code of a library waits for a function that its exports call too", async () => {
  let loading = true;
  const lib = await load(`extern host fn word(n: Int) String
first := host.word(1)
pub second := host.word(2)
pub fn words(n: Int) String { "\${first} \${second} \${host.word(n)}" }
`, { host: { word: (n) => (loading ? soon(`later${n}`) : `now${n}`) } });
  loading = false;
  assert.equal(lib.second, "later2");
  assert.equal(lib.words(3), "later1 later2 now3");
});

test("callbacks, closures and exports called by the host reach host functions", async () => {
  const lib = await load(`extern host {
  fn add(a: Int, b: Int) Int
  fn again(n: Int) Int
}
pub fn sum(n: Int) Int { host.add(n, 1) }
pub fn nested(n: Int) Int { host.add(host.again(n), 100) }
pub fn adder(n: Int) fn(Int) Int { fn(m: Int) Int { host.add(n, m) } }
pub fn with(f: fn(Int) Int, n: Int) Int { host.add(f(n), host.add(1, 1)) }
`, { host: { add: (a, b) => a + b, again: (n) => lib.adder(10)(lib.sum(n)) } });
  assert.equal(lib.sum(1), 2n);
  assert.equal(lib.nested(1), 112n);
  assert.equal(lib.adder(3)(4), 7n);
  assert.equal(lib.with((n) => lib.nested(n), 1), 114n);
  assert.throws(() => lib.with(() => { throw new Error("from the host"); }, 1), /from the host/);
  assert.equal(lib.sum(1), 2n);
});

test("tasks of a library wait for the host while it loads", async () => {
  let loading = true;
  const lib = await load(`extern host fn get(n: Int) Int
both := [1, 2].map(fn(n) { Task.spawn(fn() { host.get(n) }) })
pub sum := host.get(3) + both[0].await() + both[1].await()
pub fn get(n: Int) Int { host.get(n) }
`, { host: { get: (n) => (loading ? soon(n * 10n) : n) } });
  loading = false;
  assert.equal(lib.sum, 60n);
  assert.equal(lib.get(4), 4n);
});

test("two modules may declare one host function with different types", async () => {
  const shown = [];
  const wasm = await compile(join(here, "fixtures", "extern_two_types", "main.tw"), { lib: true });
  const lib = await loadLib(wasm, { imports: { host: { show: (value) => { shown.push(value); } } } });
  assert.deepEqual(shown, ["word", 1.5]);
  lib.show_both();
  assert.deepEqual(shown, ["word", 1.5, "word", 1.5]);
});

test("each declaration of a host function converts by its own types", async () => {
  const path = join(here, "fixtures", "extern_conversions", "main.tw");
  const asLibrary = await compile(path, { lib: true });
  const asProgram = await compile(path);
  // Answers with a value of the kind that it got.
  const give = (value) => {
    if (typeof value === "string") return `${value}!`;
    if (typeof value === "bigint") return value + 1n;
    assert.ok(value instanceof Uint8Array, `unexpected ${typeof value}`);
    return value.reverse();
  };
  const expected = "a word! [3, 2, 1] 6";
  for (const record of [give, { fn: give, sync: true }, async (value) => give(value)]) {
    const shown = [];
    const imports = { host: { give: record, show: (text) => { shown.push(text); } } };
    assert.equal(await run(asProgram, { imports }), 0);
    const lib = await loadLib(asLibrary, { imports });
    assert.deepEqual(shown, [expected, expected]);
    if (record.constructor.name !== "AsyncFunction") assert.equal(lib.again(5), expected);
  }
});

// The same library in a process of its own, where `setup` takes something from the engine.
async function outcomeAfter(setup) {
  const script = `
${setup}
const { compile, loadLib } = await import("./src/runtime/js/index.mjs");
const web = await import("./src/runtime/js/web.mjs");
const wasm = await compile({ source: \`extern host {
  fn shout(s: String) String
  fn later(n: Int) Int
}
greeting := host.shout("hi")
pub fn loud(s: String) String { greeting.concat(host.shout(s)) }
pub fn later(n: Int) Int { host.later(n) }
\` }, { lib: true });
for (const load of [loadLib, web.loadLib]) {
  const lib = await load(wasm, { imports: { host: { shout: (s) => s.toUpperCase(), later: async (n) => { throw new Error("no"); } } } });
  console.log(lib.loud("abc"));
  try { lib.later(1); } catch (e) { console.log(e.message); }
}
`;
  const { stdout } = await execFileAsync(process.execPath, ["--input-type=module", "-e", script], {
    cwd: join(here, "../../.."),
  });
  return stdout.trim().split("\n");
}

test("exports call host functions the same way in engines with less", async () => {
  const usual = await outcomeAfter("");
  assert.equal(usual.length, 4);
  assert.equal(usual[0], "HIABC");
  assert.match(usual[1], /host\.later returned a Promise, but .* export/);
  assert.deepEqual(usual.slice(2), usual.slice(0, 2));

  const without = (...names) => names
    .map((name) => `Object.defineProperty(WebAssembly, "${name}", { value: undefined, configurable: true });`)
    .join("\n");
  assert.deepEqual(await outcomeAfter(without("Suspending", "promising")), usual);
  assert.deepEqual(await outcomeAfter(
    'WebAssembly.Module.imports = () => { throw new Error("import introspection unavailable"); };',
  ), usual);
});

test("an export returns a record, also where the other functions only take its fields", async () => {
  const lib = await load(`pub type P = .{ x: Int, y: Float }
pub fn made(n: Int) P {
  for n > 1000 { n = n / 2 }
  .{ x: n, y: 0.5 }
}
pub fn again(n: Int) P {
  if n > 1000 { return made(0) }
  return made(n + 1)
}
pub fn total(n: Int) Int {
  sum := 0
  for i in 0..n { sum = sum + made(i).x + again(i).x }
  sum
}
pub fn width(p: P) Float { p.x.to_float() + p.y }`);
  assert.deepEqual({ ...lib.made(3n) }, { x: 3n, y: 0.5 });
  assert.deepEqual({ ...lib.again(3n) }, { x: 4n, y: 0.5 });
  assert.equal(lib.total(4n), 16n);
  assert.equal(lib.width(lib.made(3n)), 3.5);
});
