#!/usr/bin/env node
// Node.js entry wrapper for the Twinkle CLI (twk).
//
// Mirrors tools/js_runtime/deno_main.mjs using Node APIs. The full self-hosted
// compiler (boot.wasm) handles every subcommand (build/run/ir/fmt/check/lsp);
// this wrapper only loads the embedded payloads, adapts stdio, and forwards
// process.argv into the shared runtime.

import { readFileSync, writeSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { writeAll } from "./write_all.mjs";

const textEncoder = new TextEncoder();
const here = dirname(fileURLToPath(import.meta.url));

function writeAllFd(fd, bytes) {
  writeAll((rest) => writeSync(fd, rest), bytes);
}

function nodeStream(fd) {
  return {
    fd,
    write(chunk) {
      const bytes = typeof chunk === "string"
        ? textEncoder.encode(chunk)
        : new Uint8Array(chunk.buffer, chunk.byteOffset, chunk.byteLength);
      writeAllFd(fd, bytes);
      return true;
    },
  };
}

// What `console.error` says can get lost, since `process.exit` does not wait for a slow reader. This is the last word, so nobody can hear that
// it failed.
function complain(text) {
  try {
    writeAllFd(2, textEncoder.encode(`${text}\n`));
  } catch {}
}

function readFirst(paths) {
  let lastError;
  for (const p of paths) {
    try { return readFileSync(p); } catch (e) { lastError = e; }
  }
  throw lastError ?? new Error("no paths provided");
}

function loadBootWasm() {
  const override = process.env.BOOT_WASM;
  if (override) return readFileSync(resolve(override));
  try {
    return readFirst([
      `${here}/boot.wasm`,              // packaged (flat layout)
      `${here}/../../target/boot.wasm`, // dev fallback
    ]);
  } catch (e) {
    complain(`Error: boot compiler wasm not found: ${e.message}`);
    complain("Build it with: make stage2");
    process.exit(1);
  }
}

// The runtime trap-trace renderer, built as a --lib beside boot.wasm. Optional:
// if absent, child traps propagate as before (no source-mapped trace).
function loadRendererWasm() {
  const override = process.env.RENDERER_WASM;
  if (override) {
    try { return new Uint8Array(readFileSync(resolve(override))); } catch { return undefined; }
  }
  try {
    return new Uint8Array(readFirst([
      `${here}/renderer.wasm`,              // packaged (flat layout)
      `${here}/../../target/renderer.wasm`, // dev fallback
    ]));
  } catch {
    return undefined;
  }
}

function loadPackageVersion() {
  if (process.env.TWK_VERSION) return process.env.TWK_VERSION;
  try {
    const pkg = JSON.parse(readFileSync(`${here}/package.json`, "utf8"));
    if (typeof pkg.version === "string") return pkg.version;
  } catch (_) {
    // Not running from the packaged npm layout.
  }
  try {
    const pkg = JSON.parse(readFileSync(`${here}/../npm/package.json`, "utf8"));
    if (typeof pkg.version === "string") return pkg.version;
  } catch (_) {
    // Development fallback failed; let the compiler report "dev".
  }
  return undefined;
}

// A module with one empty struct type, which only engines with Wasm GC accept.
const WASM_GC_PROBE = new Uint8Array([0, 97, 115, 109, 1, 0, 0, 0, 1, 3, 1, 95, 0]);

async function main() {
  if (!WebAssembly.validate(WASM_GC_PROBE)) {
    complain(`error: twk needs Node.js 22 or newer; this is Node.js ${process.versions.node}`);
    process.exit(1);
  }
  // Loaded only now, so that an older Node.js gets the message above and not a stack trace.
  const { runWasmBytesAsync } = await import("./runtime.mjs");
  const { TEST_PROCESS_VARIABLE, enlargeWasmStacks } = await import("./node_host.mjs");
  const { nodeOnlyHost } = await import("./node_only_host.mjs");
  enlargeWasmStacks();
  if (process.env[TEST_PROCESS_VARIABLE]) {
    const { serveTests } = await import("./test_process.mjs");
    await serveTests((bytes) => writeAllFd(1, bytes), loadRendererWasm());
    process.exit(0);
  }
  const bootOverride = process.env.BOOT_WASM;
  const env = { ...process.env };
  const version = loadPackageVersion();
  if (version !== undefined) env.TWK_VERSION = version;

  const exitCode = await runWasmBytesAsync(loadBootWasm(), {
    programPath: bootOverride ? resolve(bootOverride) : "twk.wasm",
    guestArgs: process.argv.slice(2),
    cwd: process.cwd(),
    env,
    stdout: nodeStream(1),
    stderr: nodeStream(2),
    host: nodeOnlyHost,
    rendererWasm: loadRendererWasm(),
    ownCommand: [process.execPath, ...process.execArgv, fileURLToPath(import.meta.url)],
  });
  process.exit(exitCode);
}

function isWasmStackOverflow(e) {
  return e instanceof RangeError && /Maximum call stack size exceeded/.test(e.message ?? "");
}

main().catch((e) => {
  if (e.message?.startsWith("host.error:")) process.exit(1);
  if (e.code === "TWINKLE_NO_JSPI") {
    complain(
      `error: tasks, channels and \`twk lsp\` need WebAssembly JSPI, which Node.js ${process.versions.node}`
        + " does not have; Node.js 26 has it",
    );
    process.exit(1);
  }
  if (isWasmStackOverflow(e)) {
    complain(
      "error: compiler stack exhausted while walking deeply nested IR. "
        + "Split up deeply nested expressions, very long cond/if chains "
        + "or very long functions.",
    );
    process.exit(1);
  }
  complain(e.stack || e.message || e);
  process.exit(1);
});
