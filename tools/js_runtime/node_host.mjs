// Node/Deno host adapter for the shared Twinkle runtime.
//
// runtime.mjs is host-agnostic: it routes every filesystem and stdin host
// import through an injected `host` object. This module provides that object
// for Node and Deno (Deno satisfies node:fs / node:path via its node-compat
// layer). A browser supplies its own adapter with the same shape.
//
// Host interface:
//   resolvePath(cwd, p) -> string
//   readFile(path)      -> Uint8Array   (throws on missing)
//   writeFile(path, text)
//   writeBytes(path, bytes: Uint8Array)
//   exists(path)        -> boolean
//   listDir(path)       -> string[]     (throws on missing)
//   entryKind(path)     -> "f" | "d" | "o"   (file, directory, anything else)
//   mkdirp(path)
//   rename(from, to), remove(path), touch(path)   (optional)
//   makeTempDir(above), makeTempFile(above) -> string   (optional; the path of a new one in the folder `above`)
//   removeAll(path)     (optional; also a folder that is not empty, and never what a link leads to)
//   info(path)          -> { kind: "f" | "d" | "o", size, modified }   (optional; modified in seconds since 1970)
//   runProcess(command, args, { cwd, env })
//                       -> Promise<{ code, stdout: Uint8Array, stderr: Uint8Array }>
//                          (optional; rejects if it cannot be started)
//   readStdin(maxBytes, timeoutMs, runtime)      -> Uint8Array   (sync)
//   readStdinAsync(maxBytes, timeoutMs, runtime) -> Promise<Uint8Array>
//   isTerminal(fd, runtime) -> boolean            (fd 0/1/2)
//   randomI64() -> bigint   (optional: 64 random bits, fit for secrets; without it the
//                            runtime takes them from globalThis.crypto)
//   openNet() -> Promise<Net>  (optional: TCP connections, see node_net.mjs; without it
//                            @std.net fails with an error that says so)
//   openTests() -> Promise<{ TestProgram }>   (optional, only for `twk test`: see test_process.mjs)
//
// The stdin helpers set runtime.stdinEof when the stream reaches EOF.

import { setFlagsFromString } from "node:v8";
import {
  readFileSync, writeFileSync, existsSync, readdirSync, mkdirSync, readSync, statSync, lstatSync, renameSync, rmdirSync,
  unlinkSync, utimesSync, mkdtempSync, openSync, closeSync,
} from "node:fs";
import { constants } from "node:os";
import { resolve } from "node:path";

// ---------------------------------------------------------------------------
// Stdin helpers
// ---------------------------------------------------------------------------

function sleepSyncMs(ms) {
  if (ms <= 0) return;
  const sab = new SharedArrayBuffer(4);
  Atomics.wait(new Int32Array(sab), 0, 0, ms);
}

function readStdinTimeout(maxBytes, timeoutMs, runtime) {
  const n = Number(maxBytes);
  const timeout = Number(timeoutMs);
  if (n <= 0) return Buffer.alloc(0);

  // Accessing process.stdin asks Node/libuv to put fd 0 in non-blocking mode
  // for pipes/ttys, which lets fs.readSync report EAGAIN instead of blocking
  // forever when no LSP bytes are currently available.
  void process.stdin;

  const deadline = performance.now() + Math.max(0, timeout);
  const buf = Buffer.allocUnsafe(n);
  while (true) {
    try {
      const read = readSync(0, buf, 0, n, null);
      if (read === 0) runtime.stdinEof = true;
      return buf.subarray(0, read);
    } catch (e) {
      if (e?.code === "EAGAIN" || e?.code === "EWOULDBLOCK") {
        const remaining = deadline - performance.now();
        if (remaining <= 0) return Buffer.alloc(0);
        sleepSyncMs(Math.min(10, remaining));
        continue;
      }
      throw e;
    }
  }
}

function isTerminal(fd) {
  const n = Number(fd);
  const deno = globalThis.Deno;
  if (deno) {
    try {
      if (n === 0 && typeof deno.stdin?.isTerminal === "function") return deno.stdin.isTerminal();
      if (n === 1 && typeof deno.stdout?.isTerminal === "function") return deno.stdout.isTerminal();
      if (n === 2 && typeof deno.stderr?.isTerminal === "function") return deno.stderr.isTerminal();
    } catch (_) {
      return false;
    }
  }

  if (n === 0) return !!process.stdin?.isTTY;
  if (n === 1) return !!process.stdout?.isTTY;
  if (n === 2) return !!process.stderr?.isTTY;
  return false;
}

// After a read the system is still asked for more input, which would keep this process from ending after the program.
function stopStdin() {
  // Node notices only a little later that a listener is gone.
  setImmediate(() => {
    const readers = process.stdin.listenerCount("readable") + process.stdin.listenerCount("data");
    if (readers === 0) process.stdin.pause();
  });
}

function readStdinTimeoutAsync(maxBytes, timeoutMs, runtime) {
  runtime.stopsStdin ??= runtime.end.onEnd(stopStdin);
  const n = Number(maxBytes);
  const timeout = Number(timeoutMs);
  if (n <= 0) return Promise.resolve(Buffer.alloc(0));

  return new Promise((resolve) => {
    let timer = null;
    let settled = false;

    const finish = (chunk) => {
      if (settled) return;
      settled = true;
      stopWaiting();
      isOver();
      resolve(chunk);
    };

    const stopWaiting = () => {
      if (timer !== null) { clearTimeout(timer); timer = null; }
      process.stdin.removeListener("readable", onReadable);
      process.stdin.removeListener("end", onEnd);
    };
    let isOver = () => {};

    const tryRead = () => {
      // read() with no argument returns whatever is buffered (1..any bytes),
      // matching the sync path's "read up to n" semantics.
      const chunk = process.stdin.read();
      if (chunk !== null) {
        // If the stream returned more than n bytes, push the excess back.
        if (chunk.length > n) {
          process.stdin.unshift(chunk.subarray(n));
          finish(chunk.subarray(0, n));
        } else {
          finish(chunk);
        }
        return true;
      }
      return false;
    };

    const onReadable = () => { tryRead(); };

    const onEnd = () => {
      runtime.stdinEof = true;
      finish(Buffer.alloc(0));
    };

    if (tryRead()) return;

    if (process.stdin.readableEnded) {
      runtime.stdinEof = true;
      resolve(Buffer.alloc(0));
      return;
    }

    timer = setTimeout(() => finish(Buffer.alloc(0)), Math.max(0, timeout));
    // More than once: another task that reads at the same time may have been faster.
    process.stdin.on("readable", onReadable);
    process.stdin.once("end", onEnd);
    isOver = runtime.end.onEnd(stopWaiting);
  });
}

// ---------------------------------------------------------------------------
// Files and processes
// ---------------------------------------------------------------------------

const kindOf = (stat) => stat?.isFile() ? "f" : stat?.isDirectory() ? "d" : "o";

// The error with the same words on all systems.
function failure(e, call, path) {
  const reason = /^[A-Z0-9]+: [^,]*/.exec(e.message)?.[0] ?? e.message;
  return Object.assign(new Error(`${reason}, ${call} '${path}'`), { code: e.code });
}

const temporaryName = (above) => resolve(above, "twinkle_");

function makeTempDir(above) {
  try {
    return mkdtempSync(temporaryName(above));
  } catch (e) {
    throw failure(e, "mkdtemp", `${temporaryName(above)}XXXXXX`);
  }
}

function makeTempFile(above) {
  for (;;) {
    // Somebody may guess the name. That is no use to him, as the file must not be there, not even as a link.
    const path = temporaryName(above) + Math.random().toString(36).slice(2);
    try {
      closeSync(openSync(path, "wx", 0o600));
      return path;
    } catch (e) {
      if (e.code !== "EEXIST") throw failure(e, "mkstemp", `${temporaryName(above)}XXXXXX`);
    }
  }
}

// Removes what it can, and throws the first error. The folders that are not empty yet are in a list and not on the stack.
//
// JavaScript has no calls that start from an open folder. So somebody who can write in there, and puts a link in place of a folder
// at the right moment, could lead this elsewhere. Native programs do not have this weakness (tools/native/twinkle_host_temporary.h).
function removeAll(path) {
  let first;
  // What is gone in the meantime is no error, except for `path` itself before anything happened.
  const attempt = (at, act) => {
    try {
      return act();
    } catch (e) {
      if (e.code === "ENOENT" || first) return;
      first = failure(e, "remove", at);
      // The runtime has a word for some codes. But the caller does not know what this is about, so only the message helps.
      if (at !== path) delete first.code;
    }
  };
  // True for a folder that has to be emptied first.
  const isFull = (at) => {
    if (!lstatSync(at).isDirectory()) {
      unlinkSync(at);
      return false;
    }
    try {
      rmdirSync(at);
      return false;
    } catch (e) {
      if (e.code === "ENOTEMPTY" || e.code === "EEXIST") return true;
      throw e;
    }
  };
  const folders = [];
  const enter = (at) => folders.push({ at, names: attempt(at, () => readdirSync(at)) ?? [] });

  try {
    lstatSync(path);
  } catch (e) {
    throw failure(e, "remove", path);
  }
  if (attempt(path, () => isFull(path))) enter(path);
  while (folders.length) {
    const { at, names } = folders.at(-1);
    if (names.length) {
      const next = `${at}/${names.pop()}`;
      if (attempt(next, () => isFull(next))) enter(next);
    } else {
      attempt(at, () => rmdirSync(at));
      folders.pop();
    }
  }
  if (first) throw first;
}

async function runProcess(command, args, options, end) {
  // Only now, since hardly any program needs it, and loading it takes a while.
  const { spawn } = await import("node:child_process");
  return new Promise((resolve, reject) => {
    if (end.reached) return;
    const child = spawn(command, args, { ...options, stdio: ["ignore", "pipe", "pipe"] });
    const stdout = [], stderr = [];
    child.stdout?.on("data", (chunk) => stdout.push(chunk));
    child.stderr?.on("data", (chunk) => stderr.push(chunk));
    child.on("error", reject);
    // The other program goes on without this one, as after any other program that started it and ended.
    const isOver = end.onEnd(() => {
      child.unref();
      child.stdout?.destroy();
      child.stderr?.destroy();
    });
    child.on("close", (code, signal) => {
      isOver();
      resolve({
        code: signal ? 128 + constants.signals[signal] : code,
        stdout: Buffer.concat(stdout),
        stderr: Buffer.concat(stderr),
      });
    });
  });
}

// ---------------------------------------------------------------------------
// Adapter
// ---------------------------------------------------------------------------

export const nodeHost = {
  resolvePath(cwd, p) { return resolve(cwd, p); },
  readFile(path) { return readFileSync(path); },
  writeFile(path, text) { writeFileSync(path, text); },
  writeBytes(path, bytes) { writeFileSync(path, bytes); },
  exists(path) { return existsSync(path); },
  listDir(path) { return readdirSync(path); },
  entryKind(path) { return kindOf(statSync(path, { throwIfNoEntry: false })); },
  mkdirp(path) { mkdirSync(path, { recursive: true }); },
  rename(from, to) { renameSync(from, to); },
  remove(path) { (lstatSync(path).isDirectory() ? rmdirSync : unlinkSync)(path); },
  makeTempDir,
  makeTempFile,
  removeAll,
  touch(path) {
    const now = new Date();
    utimesSync(path, now, now);
  },
  info(path) {
    const stat = statSync(path);
    return { kind: kindOf(stat), size: stat.size, modified: Math.floor(stat.mtimeMs / 1000) };
  },
  runProcess,
  readStdin: readStdinTimeout,
  readStdinAsync: readStdinTimeoutAsync,
  isTerminal,
  // Loaded only for programs that use it, since each start of twk would take longer otherwise.
  async openNet() { return (await import("./node_net.mjs")).openNet(); },
  // The same, for `twk test`.
  async openTests() { return await import("./test_process.mjs"); },
};

/** Tells a `twk` that `twk test` started that it is there to run tests, see test_process.mjs. */
export const TEST_PROCESS_VARIABLE = "TWK_TEST_PROCESS";

// 128 MB, the size tools/deno_v8_flags gives the Deno builds.
const WASM_STACK_KB = 131072;

/**
 * Gives the compiler and the programs it runs more room than V8's default of about 1 MB.
 *
 * Both run on stacks made for suspendable Wasm, whose size is the smaller of these two V8
 * flags at the time each stack is made. The main thread fixed its own limit when it started
 * and keeps it, so runaway JavaScript still ends in a RangeError. The memory is reserved,
 * not used, until a program recurses that deep. This works in Node; Deno reads the sizes
 * only when the process starts.
 */
export function enlargeWasmStacks() {
  setFlagsFromString(`--stack-size=${WASM_STACK_KB}`);
  setFlagsFromString(`--wasm-stack-switching-stack-size=${WASM_STACK_KB}`);
}
