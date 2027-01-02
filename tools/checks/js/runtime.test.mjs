import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";
import { resolveExternImports, instantiateBridge } from "../../../src/runtime/js/runtime.mjs";
import { bridgeBytes } from "../../../src/runtime/js/bridge_bytes.mjs";
import { compile, loadLib, run } from "../../../src/runtime/js/index.mjs";

const here = dirname(fileURLToPath(import.meta.url));

test("embedded bridge bytes match src/runtime/js/bridge.wasm (guard against a stale embed)", () => {
  const onDisk = readFileSync(join(here, "../../../src/runtime/js/bridge.wasm"));
  assert.equal(
    Buffer.compare(Buffer.from(bridgeBytes), onDisk),
    0,
    "bridge_bytes.mjs is stale; regenerate with `node tools/build/generate_bridge_bytes.mjs`",
  );
  // The embedded module must be instantiable on its own (it imports nothing).
  new WebAssembly.Instance(new WebAssembly.Module(bridgeBytes));
});

test("scoped imports win over globals", () => {
  const scopedFn = () => "scoped";
  const globalFn = () => "global";
  const { found, missing } = resolveExternImports(
    [{ module: "m", name: "f", kind: "function" }],
    {},
    { m: { f: scopedFn } },
    { m: { f: globalFn } },
  );
  assert.deepEqual(missing, []);
  assert.equal(found.length, 1);
  assert.equal(found[0].fn, scopedFn);
  assert.equal(found[0].recv.f, scopedFn);
});

test("falls back to globals when not scoped", () => {
  const globalFn = () => 1;
  const { found, missing } = resolveExternImports(
    [{ module: "Math", name: "sqrt", kind: "function" }],
    {},
    {},
    { Math: { sqrt: globalFn } },
  );
  assert.deepEqual(missing, []);
  assert.equal(found[0].fn, globalFn);
});

test("aggregates missing imports", () => {
  const { found, missing } = resolveExternImports(
    [
      { module: "a", name: "x", kind: "function" },
      { module: "a", name: "y", kind: "function" },
    ],
    {},
    {},
    {},
  );
  assert.equal(found.length, 0);
  assert.deepEqual(missing, ["a.x", "a.y"]);
});

test("skips already-provided host imports", () => {
  const { found, missing } = resolveExternImports(
    [{ module: "host", name: "print", kind: "function" }],
    { host: { print: () => {} } },
    {},
    {},
  );
  assert.deepEqual(missing, []);
  assert.equal(found.length, 0);
});

test("skips non-function imports", () => {
  const { found, missing } = resolveExternImports(
    [{ module: "env", name: "memory", kind: "memory" }],
    {},
    {},
    {},
  );
  assert.deepEqual(missing, []);
  assert.equal(found.length, 0);
});

test("bridge round-trips boxed int and float", () => {
  const b = instantiateBridge();
  const bi = b.boxed_int_new(9007199254740993n); // > 2^53, must stay exact
  assert.equal(b.boxed_int_get(bi), 9007199254740993n);
  const bf = b.boxed_float_new(3.5);
  assert.equal(b.boxed_float_get(bf), 3.5);
});

test("a library without statements exports functions whose closures are partly unused", async () => {
  const src = [
    "type Foo = .{ n: Int }",
    "fn double_x(foo: Foo) Int { foo.n * 2 }",
    "fn call(f: fn() Int) Int { f() }",
    "pub fn unused(n: Int) Int {",
    "  foo := Foo.{ n }",
    "  f := foo.double_x",
    "  g := fn() { fn() { foo.double_x() } }",
    "  n + 1",
    "}",
    "pub fn used(n: Int) Int {",
    "  foo := Foo.{ n }",
    "  call(foo.double_x) + call(fn() { n })",
    "}",
    "",
  ].join("\n");
  const lib = await loadLib(await compile({ source: src }, { lib: true }));
  assert.equal(lib.unused(4), 5n);
  assert.equal(lib.used(4), 12n);
});

test("loadLib exposes primitive and String pub exports and skips ineligible ones", async () => {
  const src = [
    "pub fn add(a: Int, b: Int) Int {",
    "  a + b",
    "}",
    "",
    "pub fn is_positive(n: Int) Bool {",
    "  n > 0",
    "}",
    "",
    "pub pi: Float = 3.14159",
    "",
    // String args and returns cross the boundary via the embedded bridge.
    "pub fn greet(name: String) String {",
    "  \"hello, ${name}\"",
    "}",
    "",
    "pub greeting: String = \"hi\"",
    "",
    // Non-pub functions are never exported.
    "fn secret() Int {",
    "  42",
    "}",
  ].join("\n");

  const wasm = await compile({ source: src }, { lib: true });
  const lib = await loadLib(wasm);

  // Int args accept plain numbers; Int returns come back as BigInt (no downcast).
  assert.equal(lib.add(2, 3), 5n);
  // Bool round-trips as a JS boolean.
  assert.equal(lib.is_positive(5), true);
  assert.equal(lib.is_positive(-1), false);
  // Value globals are read once after start and exposed as a property.
  assert.ok(Math.abs(lib.pi - 3.14159) < 1e-9);
  // String args (JS string → guest String) and returns (guest String → JS string).
  assert.equal(lib.greet("world"), "hello, world");
  // A String value global reads back as a plain JS string.
  assert.equal(lib.greeting, "hi");
  // Non-pub members are absent from the surface.
  assert.equal(lib.secret, undefined);
});

test("loadLib round-trips Vector args and returns", async () => {
  const src = [
    "pub fn dbl(xs: Vector<Int>) Vector<Int> {",
    "  collect x in xs { x * 2 }",
    "}",
    "pub fn shout(ws: Vector<String>) Vector<String> {",
    "  collect w in ws { \"${w}!\" }",
    "}",
  ].join("\n");
  const lib = await loadLib(await compile({ source: src }, { lib: true }));
  assert.deepEqual(lib.dbl([1n, 2n, 3n]), [2n, 4n, 6n]);
  assert.deepEqual(lib.shout(["a", "b"]), ["a!", "b!"]);
});

test("loadLib round-trips Vector<Byte> args and returns via bulk copy", async () => {
  const src = [
    "pub fn total(bytes: Vector<Byte>) Int {",
    "  sum := 0",
    "  for b in bytes { sum = sum + b.to_int() }",
    "  sum",
    "}",
    "pub fn echo(bytes: Vector<Byte>) Vector<Byte> {",
    "  bytes",
    "}",
  ].join("\n");
  const lib = await loadLib(await compile({ source: src }, { lib: true }));
  // Accepts a Uint8Array as the Vector<Byte> argument.
  assert.equal(lib.total(new Uint8Array([1, 2, 3, 250])), 256n);
  // A returned Vector<Byte> decodes to a Uint8Array preserving the bytes.
  const out = lib.echo(new Uint8Array([0, 127, 255]));
  assert.ok(out instanceof Uint8Array);
  assert.deepEqual(Array.from(out), [0, 127, 255]);
});

test("loadLib round-trips a record", async () => {
  const src = [
    "pub type Pt = .{ x: Int, y: Int }",
    "pub fn mk(a: Int, b: Int) Pt { Pt.{ x: a, y: b } }",
    "pub fn swap(p: Pt) Pt { Pt.{ x: p.y, y: p.x } }",
  ].join("\n");
  const lib = await loadLib(await compile({ source: src }, { lib: true }));
  assert.deepEqual(lib.mk(1n, 2n), { x: 1n, y: 2n });
  assert.deepEqual(lib.swap({ x: 3n, y: 4n }), { x: 4n, y: 3n });
});

test("loadLib tells records of the same name apart", async () => {
  const lib = await loadLib(await compile(join(here, "fixtures", "same_name_records", "main.tw"), { lib: true }));
  assert.deepEqual(lib.size(1n, 2n), { w: 1n, h: 2n });
  assert.equal(lib.area({ w: 3n, h: 4n }), 12n);
  assert.deepEqual(lib.label("a"), { text: "a" });
  assert.equal(lib.text({ text: "b" }), "b");
});

test("loadLib round-trips a record whose vector fields are stored unboxed", async () => {
  // Building each field with `collect` and only indexing it lets the compiler keep
  // the vector unboxed inside the record; the host still sees plain arrays.
  const src = [
    "pub type Cols = .{ ints: Vector<Int>, floats: Vector<Float>, bools: Vector<Bool>, bytes: Vector<Byte> }",
    "fn byte(i: Int) Byte { case Byte.from_int(i) { .Some(b) => b, .None => error(\"byte\") } }",
    "pub fn mk(n: Int) Cols {",
    "  Cols.{",
    "    ints: collect i in 0..n { i },",
    "    floats: collect i in 0..n { i.to_float() + 0.5 },",
    "    bools: collect i in 0..n { i == 1 },",
    "    bytes: collect i in 0..n { byte(i + 7) },",
    "  }",
    "}",
    "pub fn at(c: Cols, i: Int) Float {",
    "  if c.bools[i] { c.floats[i] + (c.ints[i] + c.bytes[i].to_int()).to_float() } else { 0.0 }",
    "}",
  ].join("\n");
  const lib = await loadLib(await compile({ source: src }, { lib: true }));
  const cols = lib.mk(3n);
  assert.deepEqual(cols.ints, [0n, 1n, 2n]);
  assert.deepEqual(cols.floats, [0.5, 1.5, 2.5]);
  assert.deepEqual(cols.bools, [false, true, false]);
  assert.deepEqual(Array.from(cols.bytes), [7, 8, 9]);
  assert.equal(lib.at(cols, 1n), 10.5);
  assert.equal(lib.at(cols, 0n), 0);
});

test("loadLib round-trips a Dict", async () => {
  const src = [
    "pub fn inc_all(m: Dict<String, Int>) Dict<String, Int> {",
    "  out := m",
    "  for k, v in m { out[k] = v + 1 }",
    "  out",
    "}",
  ].join("\n");
  const lib = await loadLib(await compile({ source: src }, { lib: true }));
  assert.deepEqual(lib.inc_all({ a: 1n, b: 2n }), { a: 2n, b: 3n });
});

// The host gives and takes keys as objects, compiled code uses numbers.
for (const [ty, num, js] of [["Int", "k", (n) => BigInt(n)], ["Byte", "k.to_int()", (n) => n]]) {
  test(`a Dict with ${ty} keys is the same for the host and the guest`, async () => {
    const src = `
pub fn change(d: Dict<${ty}, Int>, gone: ${ty}, again: ${ty}) Dict<${ty}, Int> {
  d = .remove(gone)
  d[again] = d.get(again).unwrap_or(0) + 1
  for k, v in d { d[k] = v * 1000 + ${num} }
  d
}`;
    const lib = await loadLib(await compile({ source: src }, { lib: true }));
    for (const n of [2, 9, 100]) {
      const given = new Map();
      for (let i = 0; i < n; i++) given.set(js(i), BigInt(i));
      const want = new Map();
      for (let i = 0; i < n; i++) if (i !== 1) want.set(js(i), BigInt((i === 0 ? 1 : i) * 1000 + i));
      const got = lib.change(given, js(1), js(0));
      assert.deepEqual([...got], [...want]);
      assert.deepEqual([...lib.change(got, js(200), js(0))].length, n - 1);
    }
  });
}

test("loadLib round-trips nested compounds", async () => {
  const src = [
    "pub type Row = .{ id: Int, tags: Vector<String> }",
    "pub fn rows() Vector<Row> {",
    "  collect i in range(2) { Row.{ id: i, tags: [\"t${i}\"] } }",
    "}",
    "pub fn group(xs: Vector<Int>) Dict<String, Vector<Int>> {",
    "  out: Dict<String, Vector<Int>> = Dict.new()",
    "  out[\"all\"] = xs",
    "  out",
    "}",
  ].join("\n");
  const lib = await loadLib(await compile({ source: src }, { lib: true }));
  assert.deepEqual(lib.rows(), [
    { id: 0n, tags: ["t0"] },
    { id: 1n, tags: ["t1"] },
  ]);
  assert.deepEqual(lib.group([1n, 2n, 3n]), { all: [1n, 2n, 3n] });
});

test("loadLib gives the guest vectors that nobody writes in place", async () => {
  // A row that is read twice out of an argument has two names, whatever the host put it in.
  const kinds = [
    ["Int", "7", [1n, 2n], 7n],
    ["Bool", "true", [false, false], true],
    ["Float", "7.5", [1.5, 2.5], 7.5],
    ["Byte", "Byte.from_int(7).unwrap()", [1, 2], 7],
  ];
  for (const [ty, literal, row, seven] of kinds) {
    const src = `
pub type P = .{ xs: Vector<${ty}>, k: Int }
pub type Q = .{ ps: Vector<P>, d: Dict<String, Vector<${ty}>> }
fn put(xs: Vector<${ty}>) Vector<${ty}> { xs[0] = ${literal}  xs }
pub fn rows(n: Vector<Vector<${ty}>>) Vector<Vector<${ty}>> { a := n[0]  a[0] = ${literal}  return [a, n[0]] }
pub fn grown(n: Vector<Vector<${ty}>>) Vector<Vector<${ty}>> { a := n[0]  a = .append(${literal})  return [a, n[0]] }
pub fn cut(n: Vector<Vector<${ty}>>) Vector<Vector<${ty}>> { a := n[0]  a = .drop_last()  return [a, n[0]] }
pub fn records(ps: Vector<P>) Vector<P> { a := ps[0]  a.xs[0] = ${literal}  return [a, ps[0]] }
pub fn field(p: P) Vector<Vector<${ty}>> { a := p.xs  a[0] = ${literal}  return [a, p.xs] }
pub fn values(d: Dict<String, Vector<${ty}>>) Dict<String, Vector<${ty}>> {
  v := d.get("k").unwrap()
  v[0] = ${literal}
  d["new"] = v
  d
}
pub fn deep(q: Q) Vector<Vector<${ty}>> {
  [put(q.ps[0].xs), q.ps[0].xs, put(q.d.get("k").unwrap()), q.d.get("k").unwrap()]
}
pub fn options(n: Vector<Vector<${ty}>>) Vector<Vector<${ty}>> {
  o := n.get(0)
  [put(o.unwrap()), o.unwrap(), n[0]]
}
`;
    const lib = await loadLib(await compile({ source: src }, { lib: true }));
    const plain = (rows) => rows.map((xs) => Array.from(xs));
    const changed = [seven, row[1]];
    assert.deepEqual(plain(lib.rows([row])), [changed, row], `rows of ${ty}`);
    assert.deepEqual(plain(lib.grown([row])), [[...row, seven], row], `grown ${ty}`);
    assert.deepEqual(plain(lib.cut([row])), [[row[0]], row], `cut ${ty}`);
    assert.deepEqual(plain(lib.records([{ xs: row, k: 0 }]).map((p) => p.xs)), [changed, row], `records of ${ty}`);
    assert.deepEqual(plain(lib.field({ xs: row, k: 0 })), [changed, row], `field of ${ty}`);
    const values = lib.values({ k: row });
    assert.deepEqual(plain([values.new, values.k]), [changed, row], `values of ${ty}`);
    assert.deepEqual(
      plain(lib.deep({ ps: [{ xs: row, k: 0 }], d: { k: row } })), [changed, row, changed, row], `deep ${ty}`,
    );
    assert.deepEqual(plain(lib.options([row])), [changed, row, row], `options of ${ty}`);
  }
});

test("loadLib returns a callable closure", async () => {
  const src = [
    "pub fn adder(n: Int) fn(Int) Int {",
    "  fn(x: Int) { x + n }",
    "}",
    "pub fn greeter(prefix: String) fn(String) String {",
    "  fn(name: String) { \"${prefix}${name}\" }",
    "}",
  ].join("\n");
  const lib = await loadLib(await compile({ source: src }, { lib: true }));
  const add5 = lib.adder(5n);
  assert.equal(add5(10n), 15n);
  assert.equal(add5(1n), 6n);
  const hi = lib.greeter("hi, ");
  assert.equal(hi("bob"), "hi, bob");
});

test("loadLib drives host callbacks (Void and value-returning)", async () => {
  const src = [
    "pub fn each_word(text: String, f: fn(String) Void) Void {",
    "  for w in text.split(\" \") {",
    "    f(w)",
    "  }",
    "}",
    "",
    "pub fn transform(n: Int, f: fn(Int) Int) Int {",
    "  f(n)",
    "}",
  ].join("\n");
  const wasm = await compile({ source: src }, { lib: true });
  const lib = await loadLib(wasm);

  const seen = [];
  lib.each_word("a b c", (w) => seen.push(w));
  assert.deepEqual(seen, ["a", "b", "c"]);

  // Value-returning callback: JS return marshalled back into the guest.
  assert.equal(lib.transform(21n, (n) => n * 2n), 42n);
});

test("loadLib returned closures can call escaped host callbacks", async () => {
  const src = [
    "pub fn keep(f: fn(Int) Int) fn(Int) Int {",
    "  f",
    "}",
  ].join("\n");
  const lib = await loadLib(await compile({ source: src }, { lib: true }));

  const kept = lib.keep((n) => n + 1n);

  assert.equal(kept(41n), 42n);
});

test("task scheduler runs other tasks while a Promise-returning extern is pending", async () => {
  const src = [
    "extern host {",
    "  fn delay(ms: Int) Void",
    "}",
    "Task.spawn(fn() {",
    "  println(\"a\")",
    "  host.delay(20)",
    "  println(\"b\")",
    "})",
    "Task.spawn(fn() {",
    "  println(\"c\")",
    "})",
  ].join("\n");
  const wasm = await compile({ source: src });
  let stdout = "";

  await run(wasm, {
    stdout: { write(chunk) { stdout += chunk; return true; } },
    imports: {
      host: {
        delay: (ms) => new Promise((resolve) => setTimeout(resolve, Number(ms))),
      },
    },
  });

  assert.equal(stdout, "a\nc\nb\n");
});

test("try_await returns Ok with the value for a successful task", async () => {
  const src = [
    "t := Task.spawn(fn() Int { 21 * 2 })",
    "case t.try_await() {",
    "  .Ok(v) => println(\"ok ${v}\"),",
    "  .Err(msg) => println(\"err ${msg}\"),",
    "}",
  ].join("\n");
  const wasm = await compile({ source: src });
  let stdout = "";

  await run(wasm, {
    stdout: { write(chunk) { stdout += chunk; return true; } },
  });

  assert.equal(stdout, "ok 42\n");
});

test("try_await recovers a failed task as Err with the message", async () => {
  const src = [
    "t := Task.spawn(fn() Int { error(\"boom\") })",
    "case t.try_await() {",
    "  .Ok(v) => println(\"ok ${v}\"),",
    "  .Err(msg) => println(\"err ${msg}\"),",
    "}",
  ].join("\n");
  const wasm = await compile({ source: src });
  let stdout = "";
  let stderr = "";

  await run(wasm, {
    stdout: { write(chunk) { stdout += chunk; return true; } },
    stderr: { write(chunk) { stderr += chunk; return true; } },
  });

  assert.equal(stdout, "err boom\n");
  assert.equal(stderr, "");
});

test("try_await recovers a task runtime trap as Err", async () => {
  const src = [
    "t := Task.spawn(fn() Int {",
    "  xs := collect i in range(1) { i }",
    "  xs[2]",
    "})",
    "case t.try_await() {",
    "  .Ok(v) => println(\"ok ${v}\"),",
    "  .Err(msg) => println(\"err ${msg}\"),",
    "}",
  ].join("\n");
  const wasm = await compile({ source: src });
  let stdout = "";
  let stderr = "";

  await run(wasm, {
    stdout: { write(chunk) { stdout += chunk; return true; } },
    stderr: { write(chunk) { stderr += chunk; return true; } },
  });

  assert.match(stdout, /^err index 2 out of bounds for length 1\n$/);
  assert.equal(stderr, "");
});

test("try_await recovers a native Wasm trap as Err", async () => {
  const src = [
    "fn divide(a: Int, b: Int) Int { a / b }",
    "t := Task.spawn(fn() Int { divide(1, 0) })",
    "case t.try_await() {",
    "  .Ok(v) => println(\"ok ${v}\"),",
    "  .Err(msg) => println(\"err ${msg}\"),",
    "}",
  ].join("\n");
  const wasm = await compile({ source: src });
  let stdout = "";
  let stderr = "";

  await run(wasm, {
    stdout: { write(chunk) { stdout += chunk; return true; } },
    stderr: { write(chunk) { stderr += chunk; return true; } },
  });

  assert.match(stdout, /^err .*divide by zero\n$/);
  assert.equal(stderr, "");
});

test("auto-bridged extern Int arguments arrive as precise BigInts", async () => {
  const src = [
    "extern host {",
    "  fn take(n: Int) Void",
    "}",
    "host.take(9007199254740993)",
  ].join("\n");
  const wasm = await compile({ source: src });
  let seen;

  await run(wasm, {
    imports: {
      host: { take: (n) => { seen = n; } },
    },
  });

  assert.equal(typeof seen, "bigint");
  assert.equal(seen, 9007199254740993n);
});

test("Float.from_string rejects strings with trailing junk", async () => {
  const src = [
    "case Float.from_string(\"1x\") {",
    "  .Some(_) => println(\"some\"),",
    "  .None => println(\"none\"),",
    "}",
  ].join("\n");
  const wasm = await compile({ source: src });
  let stdout = "";

  await run(wasm, {
    stdout: { write(chunk) { stdout += chunk; return true; } },
  });

  assert.equal(stdout, "none\n");
});

test("loadLib passes bytes of any length alone, in records, vectors and dicts", async () => {
  const lib = await loadLib(await compile({ source: `
pub type Part = .{ name: String, bytes: Vector<Byte>, rows: Vector<Vector<Byte>> }
fn mark(v: Vector<Byte>) Vector<Byte> {
  w := v.append("!"[0])
  w[0] = "?"[0]
  w
}
pub fn part(p: Part) Part { .{ name: p.name, bytes: mark(p.bytes), rows: p.rows.map(mark) } }
pub fn all(p: Part) Vector<Vector<Byte>> { p.rows.append(p.bytes) }
pub fn dict(d: Dict<String, Vector<Byte>>) Dict<String, Vector<Byte>> { d["b"] = mark(d["a"].unwrap())  d }
pub fn text(bytes: Vector<Byte>) String { String.from_utf8(bytes).unwrap_or("invalid") }
pub fn bytes(text: String) Vector<Byte> { text.utf8_bytes() }
pub fn join(v: Vector<Byte>, w: Vector<Byte>) Vector<Byte> { v.concat(w) }
` }, { lib: true }));
  const marked = (v) => Uint8Array.from([63, ...v.slice(1), ...(v.length ? [33] : [])]);
  for (const n of [0, 1, 7, 8, 9, 31, 32, 33, 200, 70003]) {
    const v = Uint8Array.from({ length: n }, (_, i) => (i * 37 + (i >> 8)) & 0xff);
    const w = v.slice().reverse();
    const p = { name: "p", bytes: v, rows: [w, v] };
    assert.deepEqual(lib.part(p), { name: "p", bytes: marked(v), rows: [marked(w), marked(v)] });
    assert.deepEqual(lib.all(p), [w, v, v]);
    assert.deepEqual(lib.dict({ a: v }), { a: v, b: marked(v) });
    assert.deepEqual(lib.join(v, w), Uint8Array.from([...v, ...w]));
    const text = "héllo wörld, ".repeat(n).slice(0, n);
    assert.equal(lib.text(new TextEncoder().encode(text)), text);
    assert.deepEqual(lib.bytes(text), new Uint8Array(new TextEncoder().encode(text)));
  }
  assert.equal(lib.text(Uint8Array.of(97, 0xff)), "invalid");
});

// A module that only has the imports [module, name] and the exports of the first of them.
function importing(names, exported = []) {
  const text = (s) => [s.length, ...new TextEncoder().encode(s)];
  const section = (id, items) => {
    const body = [items.length, ...items.flat()];
    return items.length ? [id, body.length, ...body] : [];
  };
  return Uint8Array.from([
    0, 0x61, 0x73, 0x6d, 1, 0, 0, 0, 1, 4, 1, 0x60, 0, 0,
    ...section(2, names.map(([m, n]) => [...text(m), ...text(n), 0, 0])),
    ...section(7, exported.map((n) => [...text(n), 0, 0])),
  ]);
}

test("a program from before the current form of values says what to do", async () => {
  const load = (wasm) => run(wasm);
  await assert.rejects(
    () => load(importing([["twinkle_runtime", "stdin_eof"]])),
    /older version of the compiler made this program.*build the program again/,
  );
  await assert.rejects(
    () => load(importing([["twinkle_runtime", "abi_3"], ["twinkle_runtime", "stdin_eof"]])),
    /does not have twinkle_runtime\.abi_3.*update the @twinkle-lang\/twinkle package/,
  );
  assert.equal(await load(importing([["twinkle_runtime", "abi_2"], ["twinkle_runtime", "stdin_eof"]])), 0);
});

test("only a module that exchanges values with its host names their form", async () => {
  const names = async (source) =>
    WebAssembly.Module.imports(new WebAssembly.Module(await compile({ source }, { lib: true })))
      .map((i) => i.name)
      .sort();
  assert.deepEqual(await names("pub fn id(n: Int) Int { n }"), []);
  // Checked arithmetic traps with a message, which goes to the host `error` import.
  assert.deepEqual(await names("pub fn twice(n: Int) Int { n * 2 }"), ["abi_2", "error"]);
  assert.deepEqual(await names("pub fn size(v: Vector<Byte>) Int { v.len() }"), ["abi_2"]);
  assert.ok(WebAssembly.Module.imports(new WebAssembly.Module(await compile({ source: 'println("hi")' })))
    .some((i) => i.name === "abi_2"));
});
