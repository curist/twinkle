// Runs the programs of `twk test` in a process of their own, one run after the other.
//
// It is `twk` itself, started once more, with TEST_PROCESS_VARIABLE. A full heap ends a whole process in V8, and a
// loop without an end keeps it from doing anything else. Neither may happen to the process that shows the report. If the
// process ends too early, only the run in it has failed, and the next run starts another one.
//
// What the two sides send each other are frames: a kind, a length, and that many bytes.

import { spawn } from "node:child_process";
import { TEST_PROCESS_VARIABLE, nodeHost } from "./node_host.mjs";
import { runTest } from "./runtime.mjs";
import { TEST_LIMITS, watchLimits } from "./test_limits.mjs";

// To the process: PROGRAM (JSON) and MODULE (Wasm) once, and then START (JSON) for each run.
const PROGRAM = 1, MODULE = 2, START = 3;
// From it: that a run begins (the ms that the process has worked before), what the program prints, as it comes, and at last how the run went (JSON).
const STDOUT = 1, STDERR = 2, ENDED = 3, STARTED = 4;

const HEADER = 5;

function frame(kind, content) {
  const bytes = Buffer.from(content);
  const all = Buffer.alloc(HEADER + bytes.length);
  all.writeUInt8(kind, 0);
  all.writeUInt32LE(bytes.length, 1);
  bytes.copy(all, HEADER);
  return all;
}

/** Calls `take` with each frame that a stream brings, whatever parts it comes in. */
function frameReader(take) {
  let parts = [], size = 0;
  return (chunk) => {
    parts.push(chunk);
    size += chunk.length;
    for (;;) {
      if (size < HEADER) return;
      if (parts[0].length < HEADER) parts = [Buffer.concat(parts)];
      const end = HEADER + parts[0].readUInt32LE(1);
      if (size < end) return;
      const all = Buffer.concat(parts);
      parts = [all.subarray(end)];
      size -= end;
      take(all.readUInt8(0), all.subarray(HEADER, end));
    }
  };
}

// ---------------------------------------------------------------------------
// The side of `twk test`
// ---------------------------------------------------------------------------

/** A test program that is ready to run. `command` starts `twk`. */
export class TestProgram {
  #command;
  #env;
  #start;
  #process = null;

  constructor(command, wasmBytes, { env, ...program }) {
    this.#command = command;
    this.#env = env;
    this.#start = [frame(PROGRAM, JSON.stringify(program)), frame(MODULE, wasmBytes)];
  }

  #newProcess() {
    const [file, ...args] = this.#command;
    const child = spawn(file, args, {
      cwd: process.cwd(),
      env: { ...this.#env, [TEST_PROCESS_VARIABLE]: "1" },
      stdio: ["pipe", "pipe", "pipe"],
    });
    // It can end before it has read everything. Then its end says enough.
    child.stdin.on("error", () => {});
    for (const part of this.#start) child.stdin.write(part);
    return child;
  }

  /**
   * One run. `print(isError, bytes)` gets what the program prints. The result is that of `runTest`, and `took`: the microseconds
   * of the run, without the start of the process, and those in which the process worked, if it lived to say so. What other
   * processes did for the test is not in the second number. `took` is empty if a limit ended the run. If somebody interrupts `twk`, the
   * result is only `interrupted`, the code for `twk` to end with.
   */
  run(test, print) {
    const child = this.#process ??= this.#newProcess();
    return new Promise((resolve, reject) => {
      const said = [];
      let started = null, endWatch = () => {}, whyStopped = null;
      const onStderr = (chunk) => said.push(chunk);
      const onFrame = frameReader((kind, content) => {
        if (kind === STARTED) {
          started = performance.now();
          if (test >= 0) {
            endWatch = watchLimits(child.pid, Number(content.toString()), TEST_LIMITS, (why) => {
              // Nothing else can end a loop. What it has printed comes before its end.
              whyStopped = why;
              child.kill("SIGKILL");
            });
          }
        } else if (kind === ENDED) finish(resolve, JSON.parse(content.toString()));
        else print(kind === STDERR, content);
      });
      const interrupted = (signal) => {
        child.kill("SIGKILL");
        this.#process = null;
        finish(resolve, { interrupted: signal === "SIGINT" ? 130 : 143 });
      };
      const onClose = (code, signal) => {
        // From a terminal, both processes get the signal.
        if (signal === "SIGINT" || signal === "SIGTERM") return interrupted(signal);
        this.#process = null;
        const report = whyStopped ?? `error: ${reasonOfEnd(Buffer.concat(said).toString(), code, signal)}`;
        finish(resolve, { code: 1, report, counts: "", times: "" });
      };
      const onError = (e) => finish(reject, e);
      const finish = (settle, result) => {
        endWatch();
        child.stdout.off("data", onFrame);
        child.stderr.off("data", onStderr);
        child.off("close", onClose);
        child.off("error", onError);
        process.off("SIGINT", interrupted);
        process.off("SIGTERM", interrupted);
        if (settle === resolve) {
          const us = started === null ? 0 : Math.round((performance.now() - started) * 1000);
          result.took = whyStopped ? "" : `${us} ${result.worked ?? ""}`;
        }
        settle(result);
      };
      child.stdout.on("data", onFrame);
      child.stderr.on("data", onStderr);
      child.on("close", onClose);
      child.on("error", onError);
      process.on("SIGINT", interrupted);
      process.on("SIGTERM", interrupted);
      child.stdin.write(frame(START, JSON.stringify({ test })));
    });
  }

  /** Lets the process go, which would keep this one from ending. */
  close() {
    this.#process?.stdin.end();
    this.#process = null;
  }
}

function reasonOfEnd(said, code, signal) {
  if (/out of memory/i.test(said)) return "out of memory";
  return `the process of the test ended with ${signal ?? `code ${code}`}\n${said}`.trimEnd();
}

// ---------------------------------------------------------------------------
// The side of the process
// ---------------------------------------------------------------------------

/** Runs what the other side asks for, until that ends. `write` puts bytes out at once. */
export async function serveTests(write, rendererWasm) {
  const stream = (kind) => ({
    write(chunk) {
      write(frame(kind, typeof chunk === "string" ? chunk : new Uint8Array(chunk.buffer, chunk.byteOffset, chunk.byteLength)));
      return true;
    },
  });
  const noInput = (_bytes, _ms, runtime) => {
    runtime.stdinEof = true;
    return new Uint8Array(0);
  };
  // The programs do not see the variable, and a `twk` that they start is an ordinary one.
  delete process.env[TEST_PROCESS_VARIABLE];
  const opts = {
    env: { ...process.env },
    cwd: process.cwd(),
    stdout: stream(STDOUT),
    stderr: stream(STDERR),
    // The input of the process is for the frames, and nobody looks at a terminal.
    host: { ...nodeHost, readStdin: noInput, readStdinAsync: async (...args) => noInput(...args), isTerminal: () => false },
    rendererWasm,
  };
  let wasmBytes, module;
  let last = Promise.resolve();
  const read = frameReader((kind, content) => {
    if (kind === PROGRAM) Object.assign(opts, JSON.parse(content.toString()));
    else if (kind === MODULE) {
      wasmBytes = new Uint8Array(content);
      module = new WebAssembly.Module(wasmBytes);
    } else {
      const { test } = JSON.parse(content.toString());
      last = last.then(async () => {
        const before = process.cpuUsage();
        write(frame(STARTED, `${Math.round((before.user + before.system) / 1000)}`));
        const result = await runTest(wasmBytes, { ...opts, module, test });
        const { user, system } = process.cpuUsage(before);
        write(frame(ENDED, JSON.stringify({ ...result, worked: Math.round(user + system) })));
      });
    }
  });
  for await (const chunk of process.stdin) read(chunk);
  await last;
}
