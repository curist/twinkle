// Whoever reads what a program prints can be slower, and the pipe can be one that gives an error instead of letting the program wait
// (O_NONBLOCK). Nothing may get lost then, and the programs are those of tools/native/output_check.py. On Wasm no other task goes on meanwhile.
//
// Nothing here depends on time: the pipe is full before the program starts, and nobody reads before the program says that it waits.

import { after, test } from "node:test";
import assert from "node:assert/strict";
import { execFileSync, spawn, spawnSync } from "node:child_process";
import { constants, cpSync, mkdtempSync, openSync, readFileSync, readdirSync, readSync, rmSync, writeFileSync, writeSync } from "node:fs";
import { Socket } from "node:net";
import { once } from "node:events";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { writeAll } from "./write_all.mjs";

const here = dirname(fileURLToPath(import.meta.url));
const root = join(here, "../..");
const PROGRAM = join(here, "../native/system/slow_reader.tw");
const HOOK = join(here, "fixtures/tells_of_waits.mjs");
const V8_FLAGS = readFileSync(join(root, "tools/deno_v8_flags"), "utf8").trim();
const hasDeno = spawnSync("deno", ["--version"]).status === 0;

const folder = mkdtempSync(join(tmpdir(), "twinkle-slow-"));
after(() => rmSync(folder, { recursive: true, force: true }));

// `twk` from the files in this folder.
const HOSTS = {
  node: (runtime) => ["node", "--import", HOOK, join(runtime, "node_main.mjs")],
  deno: (runtime) => ["deno", "run", "--no-check", "-A", `--v8-flags=${V8_FLAGS}`, "--preload", HOOK, join(runtime, "deno_main.mjs")],
};
const environment = { ...process.env, BOOT_WASM: join(root, "target/boot.wasm"), RENDERER_WASM: join(root, "target/renderer.wasm"), NO_COLOR: "1" };


function readUntilEmpty(fd) {
  const pieces = [];
  const piece = Buffer.alloc(1 << 16);
  try {
    for (let n; (n = readSync(fd, piece)) > 0;) pieces.push(Buffer.from(piece.subarray(0, n)));
  } catch (e) {
    if (e.code !== "EAGAIN") throw e;
  }
  return Buffer.concat(pieces);
}

const NOW = constants.O_NONBLOCK;
let fifos = 0;
function newFifo() {
  const path = join(folder, `pipe${++fifos}`);
  execFileSync("mkfifo", [path]);
  return path;
}

/** Both outputs of the command go to a pipe that is full. Gives the code, and what came out after it was read. */
async function withSlowReader(command, { goesAway = false } = {}) {
  const path = newFifo(), TELLS = newFifo();
  const from = openSync(path, constants.O_RDONLY | NOW), to = openSync(path, constants.O_WRONLY | NOW);
  const tells = new Socket({ fd: openSync(TELLS, constants.O_RDONLY | NOW), readable: true, writable: false });
  // Node changes the pipe so that it waits when it starts a program. So this one starts only when the pipe is as it was.
  const child = spawn("sh", ["-c", 'read go; exec "$@"', "sh", ...command], { stdio: ["pipe", to, to], env: { ...environment, TELLS } });
  const keeper = new Socket({ fd: to, readable: false, writable: true });
  let filled = 0;
  for (let size = 1000; size > 0; size = size === 1 ? 0 : 1) {
    try {
      for (;;) filled += writeSync(to, new Uint8Array(size));
    } catch (e) {
      assert.equal(e.code, "EAGAIN");
    }
  }
  const told = once(tells, "data").then(() => true);
  const closed = once(child, "close");
  child.stdin.end("go\n");
  const hasWaited = await Promise.race([told, closed.then(() => false)]);
  tells.destroy();
  const input = new Socket({ fd: from, readable: true, writable: false });
  const pieces = [];
  if (goesAway) {
    input.destroy();
  } else {
    input.on("data", (piece) => pieces.push(piece));
  }
  const [code] = await closed;
  if (!goesAway) {
    // Nobody writes any more, so what is left is there already.
    input.pause();
    pieces.push(readUntilEmpty(from));
    input.destroy();
  }
  keeper.destroy();
  return { code, hasWaited, printed: Buffer.concat(pieces).subarray(filled).toString() };
}

/** What is wrong when a program prints, or undefined. */
async function problemOf(host, name, runtime = here, options = {}) {
  const command = [...HOSTS[host](runtime), "run", PROGRAM, "--", name];
  const got = await withSlowReader(command, options);
  if (!got.hasWaited) return `ended with ${got.code}, and never waited`;
  if (options.goesAway) return got.code;
  const usual = spawnSync("sh", ["-c", '"$@" 2>&1; echo "code $?"', "sh", ...command], { env: environment, maxBuffer: 1 << 28 });
  // So that the same error twice is not taken for the output.
  assert.match(usual.stdout.toString(), /line|long one|on purpose/);
  return `${got.printed}code ${got.code}\n` === usual.stdout.toString() ? undefined : "printed something else";
}

for (const host of Object.keys(HOSTS)) {
  const skip = host === "deno" && !hasDeno ? "there is no Deno" : false;
  for (const name of ["little", "much", "both", "much as an error", "fails", "only fails", "exits"]) {
    test(`${host}: a program waits for a slow reader: ${name}`, { skip }, async () => {
      assert.equal(await problemOf(host, name), undefined);
    });
  }
  // As without waiting: Node makes an error of it.
  test(`${host}: a program ends when the slow reader goes away`, { skip }, async () => {
    assert.equal(await problemOf(host, "much", here, { goesAway: true }), host === "node" ? 1 : 0);
  });
}

// The runtime in another folder, where `file` is changed.
function withMistake(name, file, text, replacement) {
  // The flags of Deno are found from there.
  const changed = join(folder, name, "tools/js_runtime");
  cpSync(join(root, "tools/deno_v8_flags"), join(folder, name, "tools/deno_v8_flags"));
  for (const f of readdirSync(here)) {
    if (f.endsWith(".mjs") && !f.endsWith(".test.mjs")) cpSync(join(here, f), join(changed, f));
  }
  const before = readFileSync(join(changed, file), "utf8");
  assert.equal(before.split(text).length, 2);
  writeFileSync(join(changed, file), before.replace(text, () => replacement));
  return changed;
}

for (const [host, file, name, text, replacement, shows] of [
  ["node", "write_all.mjs", "a slow reader is an error", 'e?.code !== "EAGAIN"', "true", "ended with 1, and never waited"],
  ["node", "write_all.mjs", "it asks all the time", "wait(moment);", "", "ended with 71, and never waited"],
  ["node", "write_all.mjs", "it starts again from the beginning", "bytes.subarray(done)", "bytes", "printed something else"],
  ["node", "write_all.mjs", "it forgets the rest", "done += written;", "done = bytes.byteLength;", "printed something else"],
  ["deno", "deno_output.mjs", "Deno gets all at once", 'kind === "file"', "true", "printed something else"],
  ["deno", "deno_output.mjs", "what Deno keeps is written again", "given = nothing;", "", "printed something else"],
]) {
  test(`noticed: ${name}`, { skip: host === "deno" && !hasDeno ? "there is no Deno" : false }, async () => {
    const program = host === "node" ? "much as an error" : "much";
    assert.equal(await problemOf(host, program, withMistake(name.replaceAll(" ", "_"), file, text, replacement)), shows);
  });
}

test("the moments get longer until something was written", () => {
  const says = (code) => Object.assign(new Error(code), { code });
  const answers = [...Array(9).fill(says("EAGAIN")), says("EINTR"), 2, says("EAGAIN"), 1];
  const pieces = [], moments = [];
  writeAll((rest) => {
    const answer = answers.shift();
    if (answer instanceof Error) throw answer;
    pieces.push(...rest.subarray(0, answer));
    return answer;
  }, new Uint8Array([1, 2, 3]), (ms) => moments.push(ms));
  assert.deepEqual(pieces, [1, 2, 3]);
  assert.deepEqual(moments, [0.1, 0.2, 0.4, 0.8, 1.6, 3.2, 6.4, 10, 10, 0.1]);
  assert.throws(() => writeAll(() => { throw says("ENOSPC"); }, new Uint8Array(1), () => {}), { code: "ENOSPC" });
});
