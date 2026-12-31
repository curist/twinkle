// Deno-compiled entry wrapper for the Twinkle CLI.
//
// `deno compile` embeds the verified boot compiler Wasm as a data file. This
// wrapper loads that asset, adapts Deno's stdio handles to the shared host
// runtime interface, then delegates to the shared runtime (the JS<->Wasm-GC
// bridge is embedded in runtime.mjs).

import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { runWasmBytesAsync } from "./runtime.mjs";
import { TEST_PROCESS_VARIABLE, nodeHost } from "./node_host.mjs";

const textEncoder = new TextEncoder();
const rootDir = resolve(import.meta.dirname, "../..");

function isBrokenPipe(e) {
  return (Deno.errors && Deno.errors.BrokenPipe && e instanceof Deno.errors.BrokenPipe)
    || (e && (e.code === "EPIPE"
      || (typeof e.message === "string" && e.message.includes("Broken pipe"))));
}

function writeAllSync(stream, bytes) {
  let offset = 0;
  while (offset < bytes.byteLength) {
    let written;
    try {
      written = stream.writeSync(bytes.subarray(offset));
    } catch (e) {
      // Downstream closed the pipe (e.g. `twk wat … | head`). Terminate quietly
      // like a SIGPIPE'd Unix tool instead of dumping a stack trace.
      if (isBrokenPipe(e)) {
        Deno.exit(0);
      }
      throw e;
    }
    if (written <= 0) {
      throw new Error("stdout write made no progress");
    }
    offset += written;
  }
}

function denoStream(stream) {
  return {
    write(chunk) {
      const bytes = typeof chunk === "string"
        ? textEncoder.encode(chunk)
        : new Uint8Array(chunk.buffer, chunk.byteOffset, chunk.byteLength);
      writeAllSync(stream, bytes);
      return true;
    },
  };
}

function readFirst(paths) {
  let lastError = undefined;
  for (const path of paths) {
    try {
      return readFileSync(path);
    } catch (e) {
      lastError = e;
    }
  }
  throw lastError ?? new Error("no paths provided");
}

function loadBootWasm() {
  const override = Deno.env.get("BOOT_WASM");
  if (override) return readFileSync(resolve(override));

  try {
    return readFirst([
      // Embedded by tools/build_deno_cli.sh. The .bin suffix prevents Deno from
      // treating the compiler payload as a statically imported Wasm module.
      `${import.meta.dirname}/../../target/deno-assets/boot.wasm.bin`,
      // Direct `deno run` fallback for development.
      `${rootDir}/target/boot.wasm`,
    ]);
  } catch (e) {
    console.error(`Error: boot compiler wasm not found: ${e.message}`);
    console.error("Build the verified self-hosted payload with:");
    console.error("  cargo build --release");
    console.error("  make stage2");
    Deno.exit(1);
  }
}

// The runtime trap-trace renderer, built as a --lib beside boot.wasm. Optional:
// if absent, child traps propagate as before (no source-mapped trace).
function loadRendererWasm() {
  const override = Deno.env.get("RENDERER_WASM");
  if (override) {
    try { return new Uint8Array(readFileSync(resolve(override))); } catch { return undefined; }
  }
  try {
    return new Uint8Array(readFirst([
      `${import.meta.dirname}/../../target/deno-assets/renderer.wasm.bin`,
      `${rootDir}/target/renderer.wasm`,
    ]));
  } catch {
    return undefined;
  }
}

function loadPackageVersion() {
  const override = Deno.env.get("TWK_VERSION");
  if (override) return override;
  try {
    const pkg = JSON.parse(readFileSync(`${import.meta.dirname}/../../target/deno-assets/package.json`, "utf8"));
    if (typeof pkg.version === "string") return pkg.version;
  } catch (_) {
    // Not running from the Deno standalone asset layout.
  }
  try {
    const pkg = JSON.parse(readFileSync(`${rootDir}/tools/npm/package.json`, "utf8"));
    if (typeof pkg.version === "string") return pkg.version;
  } catch (_) {
    // Development fallback failed; let the compiler report "dev".
  }
  return undefined;
}

// How this program was started, without its arguments.
function ownCommand() {
  if (Deno.build.standalone) return [Deno.execPath()];
  const flags = readFileSync(`${rootDir}/tools/deno_v8_flags`, "utf8").trim();
  return [Deno.execPath(), "run", "-A", `--v8-flags=${flags}`, import.meta.filename];
}

async function main() {
  if (Deno.env.get(TEST_PROCESS_VARIABLE)) {
    const { serveTests } = await import("./test_process.mjs");
    await serveTests((bytes) => writeAllSync(Deno.stdout, bytes), loadRendererWasm());
    Deno.exit(0);
  }
  const bootOverride = Deno.env.get("BOOT_WASM");
  const env = Deno.env.toObject();
  const version = loadPackageVersion();
  if (version !== undefined) env.TWK_VERSION = version;

  const exitCode = await runWasmBytesAsync(loadBootWasm(), {
    programPath: bootOverride ? resolve(bootOverride) : "twk.wasm",
    guestArgs: Deno.args,
    cwd: Deno.cwd(),
    env,
    stdout: denoStream(Deno.stdout),
    stderr: denoStream(Deno.stderr),
    host: nodeHost,
    rendererWasm: loadRendererWasm(),
    ownCommand: ownCommand(),
  });
  Deno.exit(exitCode);
}

function isWasmStackOverflow(e) {
  return e instanceof RangeError && /Maximum call stack size exceeded/.test(e.message ?? "");
}

main().catch((e) => {
  if (e.message?.startsWith("host.error:")) {
    Deno.exit(1);
  }
  if (isWasmStackOverflow(e)) {
    console.error(
      "error: compiler stack exhausted while walking deeply nested IR. "
        + "Split up deeply nested expressions, very long cond/if chains "
        + "or very long functions.",
    );
    Deno.exit(1);
  }
  console.error(e.stack || e.message || e);
  Deno.exit(1);
});
