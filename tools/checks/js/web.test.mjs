import { test, before } from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import { execFile } from "node:child_process";
import { promisify } from "node:util";
import { command } from "../../../src/runtime/js/web.mjs";
import { createMemoryHost } from "../../../src/runtime/js/runtime.mjs";

const execFileAsync = promisify(execFile);

before(() => {
  globalThis.fetch = async (url) => {
    const buf = await readFile(fileURLToPath(url));
    return {
      ok: true,
      arrayBuffer: async () => buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength),
    };
  };
});

// First, while the compiler is not loaded yet.
test("web command loads the compiler again after a failed download", async () => {
  const working = globalThis.fetch;
  const format = () => command(["fmt", "/input/main.tw"], { source: "x:=1\n" });
  try {
    globalThis.fetch = async () => { throw new TypeError("Failed to fetch"); };
    await assert.rejects(format(), /Failed to fetch/);
    globalThis.fetch = async () => ({ ok: false, status: 404, arrayBuffer: async () => new ArrayBuffer(4) });
    await assert.rejects(format(), /could not load the compiler: HTTP 404/);
  } finally {
    globalThis.fetch = working;
  }
  assert.equal((await format()).exitCode, 0);
});

test("web command formats source in the memory host", async () => {
  const result = await command(["fmt", "/input/main.tw"], {
    source: "x:=1\nprintln(x)\n",
    env: { NO_COLOR: "1" },
  });

  assert.equal(result.exitCode, 0);
  assert.equal(result.text("/input/main.tw"), "x := 1\nprintln(x)\n");
  assert.match(result.stdout, /Formatted: \/input\/main\.tw/);
});

test("web command returns non-zero compiler exits instead of throwing", async () => {
  const result = await command(["check", "/input/main.tw"], {
    source: "x := \n",
    env: { NO_COLOR: "1" },
  });

  assert.notEqual(result.exitCode, 0);
  assert.match(result.stderr, /expected expression/);
});

test("web run falls back to extern metadata when import introspection is unavailable", async () => {
  const originalImports = WebAssembly.Module.imports;
  WebAssembly.Module.imports = () => { throw new Error("import introspection unavailable"); };
  try {
    const result = await command(["run", "/input/main.tw"], {
      source: "extern Math fn floor(x: Float) Float\nprintln(Math.floor(2.7).to_string())\n",
      env: { NO_COLOR: "1" },
    });

    assert.equal(result.exitCode, 0);
    assert.match(result.stdout, /2/);
  } finally {
    WebAssembly.Module.imports = originalImports;
  }
});

test("web run retries missing externs when all import metadata APIs are unavailable", async () => {
  const originalImports = WebAssembly.Module.imports;
  const originalCustomSections = WebAssembly.Module.customSections;
  WebAssembly.Module.imports = () => { throw new Error("import introspection unavailable"); };
  WebAssembly.Module.customSections = () => { throw new Error("custom sections unavailable"); };
  try {
    const result = await command(["run", "/input/main.tw"], {
      source: "extern performance fn now() Float\nprintln((performance.now() >= 0.0).to_string())\n",
      env: { NO_COLOR: "1" },
    });

    assert.equal(result.exitCode, 0);
    assert.match(result.stdout, /true/);
  } finally {
    WebAssembly.Module.imports = originalImports;
    WebAssembly.Module.customSections = originalCustomSections;
  }
});

test("web command installs task scheduler when GC module metadata is unavailable", async () => {
  const originalImports = WebAssembly.Module.imports;
  const originalExports = WebAssembly.Module.exports;
  WebAssembly.Module.imports = () => { throw new Error("import introspection unavailable"); };
  WebAssembly.Module.exports = () => { throw new Error("export introspection unavailable"); };
  try {
    const result = await command(["run", "/input/main.tw"], {
      source: "println(\"hello\")\n",
      env: { NO_COLOR: "1" },
    });

    assert.equal(result.exitCode, 0);
    assert.match(result.stdout, /hello/);
  } finally {
    WebAssembly.Module.imports = originalImports;
    WebAssembly.Module.exports = originalExports;
  }
});

test("web command satisfies internal task imports without JSPI when they are unused", async () => {
  const script = String.raw`
    import { readFile } from "node:fs/promises";
    import { fileURLToPath } from "node:url";
    globalThis.fetch = async (url) => {
      const buf = await readFile(fileURLToPath(url));
      return { ok: true, arrayBuffer: async () => buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength) };
    };
    WebAssembly.Module.imports = () => { throw new Error("import introspection unavailable"); };
    WebAssembly.Module.exports = () => { throw new Error("export introspection unavailable"); };
    Object.defineProperty(WebAssembly, "Suspending", { value: undefined, configurable: true });
    Object.defineProperty(WebAssembly, "promising", { value: undefined, configurable: true });
    const { command } = await import("./src/runtime/js/web.mjs");
    const result = await command(["run", "/input/main.tw"], {
      source: "println(\"hello\")\n",
      env: { NO_COLOR: "1" },
    });
    console.log(JSON.stringify({ exitCode: result.exitCode, stdout: result.stdout }));
  `;

  const { stdout } = await execFileAsync(process.execPath, ["--input-type=module", "-e", script], {
    cwd: fileURLToPath(new URL("../../..", import.meta.url)),
  });
  const result = JSON.parse(stdout);
  assert.equal(result.exitCode, 0);
  assert.match(result.stdout, /hello/);
});

test("web run compiles a long condition on the engine's own stack", async () => {
  // Safari gives a worker so little stack that forty parts were too many.
  const parts = Array.from({ length: 600 }, (_, i) => `x == ${i}`).join(" or ");
  const result = await command(["run", "/input/main.tw"], {
    source: `fn known(x: Int) Bool {\n  ${parts}\n}\nprintln("\${known(599)} \${known(600)}")\n`,
    env: { NO_COLOR: "1" },
  });

  assert.equal(result.exitCode, 0, result.stderr);
  assert.equal(result.stdout.trim(), "true false");
});

test("web run compiles a function of many statements on the engine's own stack", async () => {
  // The browser sets the stack size, so here only the compiler's own economy helps.
  const count = 180;
  let expected = 0;
  let body = "";
  for (let i = 0; i < count; i++) {
    expected = (expected * 3 + 3 + (i % 4)) % 1009;
    body += `  s = (s * 3 + v[${i % 4}]) % 1009\n`;
  }
  const result = await command(["run", "/input/main.tw"], {
    source: `fn f(v: Vector<Int>) Int {\n  s := 0\n${body}  s\n}\nprintln(f([3, 4, 5, 6]))\n`,
    env: { NO_COLOR: "1" },
  });

  assert.equal(result.exitCode, 0, result.stderr);
  assert.equal(result.stdout.trim(), String(expected));
});

test("web run reads the clock of the machine", async () => {
  const before = Date.now();
  const result = await command(["run", "/input/main.tw"], {
    source: "use @std.timestamp\nprintln(timestamp.now().to_unix_ms())\n",
    env: { NO_COLOR: "1" },
  });
  const after = Date.now();

  assert.equal(result.exitCode, 0, result.stderr);
  const now = Number(result.stdout);
  assert.ok(before <= now && now <= after, `${before} <= ${now} <= ${after}`);
});

test("the files in memory tell what kind they are, their size, and when they changed", (t) => {
  t.mock.timers.enable({ apis: ["Date"], now: 5_000_900 });
  const host = createMemoryHost([["/a/b.tw", new Uint8Array(3)]]);
  assert.deepEqual(host.info("/a/b.tw"), { kind: "f", size: 3, modified: 5000 });
  assert.equal(host.info("/a").kind, "d");
  assert.throws(() => host.info("/a/c.tw"), { code: "ENOENT" });

  t.mock.timers.setTime(9_000_000);
  assert.equal(host.info("/a/b.tw").modified, 5000);
  host.files.set("/a/b.tw", new Uint8Array(3));
  assert.equal(host.info("/a/b.tw").modified, 9000);
});
