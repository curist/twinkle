// The runtime gives every program that has dicts the random numbers for the hash of its keys.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { compile, loadLib, run } from "../../../src/runtime/js/index.mjs";
import { nodeHost } from "../../../src/runtime/js/node_host.mjs";

const fixture = (name) =>
  readFileSync(fileURLToPath(new URL(`../../../src/tests/fixtures/dict_secrets/${name}.tw`, import.meta.url)), "utf8");

// Runs `body` while the host has `randomI64`, if that is given, and `crypto` is the getter of
// `globalThis.crypto`.
async function withSources(randomI64, crypto, body) {
  const original = Object.getOwnPropertyDescriptor(globalThis, "crypto");
  const ofHost = nodeHost.randomI64;
  Object.defineProperty(globalThis, "crypto", { get: crypto, configurable: true });
  nodeHost.randomI64 = randomI64;
  try {
    return await body();
  } finally {
    nodeHost.randomI64 = ofHost;
    Object.defineProperty(globalThis, "crypto", original);
  }
}

// Runs `body` while `value` is the `crypto` of this process and the host has no source.
const withCrypto = (value, body) => withSources(undefined, () => value, body);

function numbers(next) {
  const source = {
    drawn: 0,
    getRandomValues(array) {
      for (let i = 0; i < array.length; i++) array[i] = next(BigInt(source.drawn++));
      return array;
    },
  };
  return source;
}

const forced = [
  (i) => (i + 1n) * 0x9e3779b97f4a7c15n,
  (i) => (i + 7n) * 0xd6e8feb86659fd93n,
  (i) => (i + 1n) ** 5n * 0xa24baed4963ee407n,
];

test("the compiler makes the same bytes with all secrets", async () => {
  const source = fixture("behaviour");
  const expected = await compile({ source });
  for (const next of forced) {
    const crypto = numbers(next);
    const wasm = await withCrypto(crypto, () => compile({ source }));
    assert.ok(crypto.drawn > 0, "the compiler has dicts itself");
    assert.equal(Buffer.compare(Buffer.from(wasm), Buffer.from(expected)), 0);
  }
});

test("programs and libraries behave the same with all secrets", async () => {
  const program = await compile({ source: fixture("behaviour") });
  const lib = await compile(
    { source: "pub fn count(d: Dict<String, Int>) Dict<Int, String> {\n  out: Dict<Int, String> = Dict.new()\n  for k, v in d {\n    out[v] = k\n  }\n  out\n}\n" },
    { lib: true },
  );
  for (const next of forced) {
    await withCrypto(numbers(next), async () => {
      assert.equal(await run(program), 0);
      const { count } = await loadLib(lib);
      assert.deepEqual([...count(new Map([["b", 2n], ["a", 1n], ["c", 2n]]))], [[2n, "c"], [1n, "a"]]);
    });
  }
});

test("each start of a program has secrets of its own", async () => {
  const program = await compile({ source: fixture("behaviour") });
  const crypto = numbers((i) => i);
  await withCrypto(crypto, async () => {
    await run(program);
    const once = crypto.drawn;
    await run(program);
    assert.ok(once > 0);
    assert.equal(crypto.drawn, 2 * once);
  });
});

test("the source of the host comes first, and then nothing else is touched", async () => {
  const program = await compile({ source: fixture("behaviour") });
  let drawn = 0;
  const untouched = () => { throw new Error("globalThis.crypto is slow to set up"); };
  await withSources(() => BigInt(++drawn) * 0x9e3779b97f4a7c15n & 0x7fffffffffffffffn, untouched, async () => {
    assert.equal(await run(program), 0);
  });
  assert.ok(drawn > 0);
});

test("Node has a source of its own, with new numbers on each call", () => {
  const seen = new Set(Array.from({ length: 100 }, () => nodeHost.randomI64()));
  assert.equal(seen.size, 100);
  assert.ok([...seen].some((x) => x < 0n) && [...seen].some((x) => x > 0xffffffffn));
});

test("a program without dicts needs no source of random numbers", async () => {
  const program = await compile({ source: fixture("no_dicts") });
  const imports = WebAssembly.Module.imports(new WebAssembly.Module(program)).map((i) => i.name);
  assert.ok(imports.includes("println") && !imports.includes("random_i64"));
  await withCrypto(undefined, async () => assert.equal(await run(program, { stdout: { write: () => true } }), 0));
});

test("a program with dicts does not load without a source of random numbers", async () => {
  const program = await compile({ source: fixture("behaviour") });
  for (const crypto of [undefined, {}]) {
    await withCrypto(crypto, () => assert.rejects(
      () => run(program),
      /twinkle_runtime\.random_i64.*globalThis\.crypto\.getRandomValues, which is missing/,
    ));
  }
});

test("a program for a newer runtime says what to do", async () => {
  // (module (import "twinkle_runtime" "later" (func)))
  const text = (s) => [s.length, ...Buffer.from(s)];
  const imported = [1, ...text("twinkle_runtime"), ...text("later"), 0, 0];
  const wasm = Uint8Array.from([
    0, 0x61, 0x73, 0x6d, 1, 0, 0, 0, 1, 4, 1, 0x60, 0, 0, 2, imported.length, ...imported,
  ]);
  await assert.rejects(() => run(wasm), /does not have twinkle_runtime\.later.*update the @twinkle-lang\/twinkle package/);
});
