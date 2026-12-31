import { after, test } from "node:test";
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { cpSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { createServer } from "node:net";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { compile, loadLib, run } from "./index.mjs";

// `proc.exit` ends the whole program, whichever task calls it. The programs of tools/native/system/exit.tw have to do
// the same on both backends.

const here = dirname(fileURLToPath(import.meta.url));
const SYSTEM = join(here, "../native/system");
const HOST = join(here, "fixtures/exit_host.mjs");
const TIME_LIMIT_MS = 10_000;
const CASES = JSON.parse(readFileSync(join(SYSTEM, "exit.json"), "utf8"));

const folder = mkdtempSync(join(tmpdir(), "twinkle-exit-"));
after(() => rmSync(folder, { recursive: true, force: true }));

/** The file with the compiled program. */
async function compiled(name, input, opts) {
  const path = join(folder, `${name}.wasm`);
  writeFileSync(path, await compile(input, opts));
  return path;
}
let cases;
const casesPath = () => (cases ??= compiled("cases", join(SYSTEM, "exit.tw")));

/** Runs node with an input that stays open. Both outputs go to the same place. */
function node(args, { input = "", env = {}, cwd } = {}) {
  return new Promise((resolve, reject) => {
    const child = spawn("sh", ["-c", 'exec node "$@" 2>&1', "sh", ...args], {
      stdio: ["pipe", "pipe", "inherit"],
      env: { ...process.env, ...env },
      cwd,
    });
    child.stdin.on("error", () => {}).write(input);
    let output = "";
    const limit = setTimeout(() => {
      child.kill("SIGKILL");
      reject(new Error(`the process did not end, after ${JSON.stringify(output.slice(-300))}`));
    }, TIME_LIMIT_MS);
    child.stdout.setEncoding("utf8").on("data", (text) => { output += text; });
    child.on("close", (code) => {
      clearTimeout(limit);
      resolve({ code, output });
    });
  });
}

/** The exit code and the output of a program that runs in this process. `afterwards` is for what the host does then. */
async function runHere(source, { imports, afterwards } = {}) {
  const wasm = await compile({ source });
  let stdout = "";
  let timer;
  const limit = new Promise((_, reject) => {
    timer = setTimeout(() => reject(new Error(`the program did not end, after ${JSON.stringify(stdout)}`)), TIME_LIMIT_MS);
  });
  try {
    const program = run(wasm, { imports, stdout: { write(text) { stdout += text; return true; } } });
    const code = await Promise.race([program, limit]);
    afterwards?.();
    await someTurns();
    return { code, stdout };
  } finally {
    clearTimeout(timer);
  }
}

/** Whatever a program has left to do without waiting for the system happens in this time. */
async function someTurns() {
  for (let i = 0; i < 10; i++) await new Promise((resolve) => setImmediate(resolve));
}

const inHost = (program, args, input) => node([HOST, here, program, ...args], { input });

for (const [name, { code, output }] of Object.entries(CASES)) {
  test(`exit: ${name}`, async () => {
    const got = await inHost(await casesPath(), [name]);
    assert.deepEqual(got, { code: 0, output: `${output}the host goes on after ${code}\n` });
  });
}

function assertAllOutput(output) {
  const line = "0123456789".repeat(9);
  const want = Array.from({ length: 3000 }, (_, i) =>
    `${i} ${line}\n${i % 1000 === 999 ? `error ${i}\n` : ""}`).join("");
  assert.equal(output.slice(0, want.length), want);
  assert.equal(output.slice(want.length), "no line break");
}

test("exit: all output before it is written, in order", async () => {
  const { code, output } = await node([join(here, "node_main.mjs"), "run", join(SYSTEM, "exit.tw"), "--", "all output"]);
  assertAllOutput(output);
  assert.equal(code, 3);
});

test("exit: twk run ends with the code of a task that somebody waits for", async () => {
  const got = await node([join(here, "node_main.mjs"), "run", join(SYSTEM, "exit.tw"), "--", "others wait outside"]);
  assert.deepEqual(got, { code: 3, output: "before\n" });
});

// The other program connects to this one, so it is known to run when this one ends. It ends when the test closes its connection.
test("exit: another program that a task waits for does not hold up the host", async () => {
  const goOn = createServer();
  await new Promise((resolve) => goOn.listen(0, "127.0.0.1", resolve));
  const accepted = new Promise((resolve) => goOn.once("connection", resolve));
  const other = `
const { connect } = require("node:net");
const [program, test] = process.argv.slice(1);
connect(test, "127.0.0.1").on("close", () => process.exit()).on("connect", () => {
  connect(program, "127.0.0.1").on("error", () => {});
});
`;
  try {
    const got = await inHost(await compiled("other_program", { source: `
use @std.net
use @std.proc
l := net.listen("127.0.0.1", 0).unwrap()
_ := Task.spawn(fn() {
  _ := proc.command(["node", "-e", ${JSON.stringify(other)}, l.port().to_string(), proc.args()[1]]).run()
  println("never")
})
_ := l.accept().unwrap()
r := Task.spawn(fn() { proc.exit(3) }).try_await()
case r { .Ok(_) => println("never"), .Err(_) => println("never") }
` }), [String(goOn.address().port)]);
    assert.deepEqual(got, { code: 0, output: "the host goes on after 3\n" });
  } finally {
    (await accepted).destroy();
    goOn.close();
  }
});

test("exit: a program that has read some input does not hold up the host", async () => {
  const got = await inHost(await compiled("reads", { source: `
use @std.io.stdin
use @std.proc
proc.exit(stdin.read_chunk(100).len())
` }), [], "four");
  assert.deepEqual(got, { code: 0, output: "the host goes on after 4\n" });
});

// The one that exits has the turn from the send until the end.
test("exit: a task that could go on gets no turn any more", async () => {
  const got = await runHere(`
use @std.proc
go: Channel<Bool> = Channel.new()
ready: Channel<Bool> = Channel.new()
_ := Task.spawn(fn() {
  _ := ready.send(true)
  _ := go.recv()
  println("never")
})
_ := ready.recv()
_ := Task.spawn(fn() {
  _ := Task.spawn(fn() { println("never") })
  _ := go.send(true)
  proc.exit(3)
}).try_await()
`);
  assert.deepEqual(got, { code: 3, stdout: "" });
});

test("exit: a Promise of the host that is fulfilled later wakes nobody", async () => {
  let fulfil;
  const got = await runHere(`
use @std.proc
extern host {
  fn later() Int
}
ready: Channel<Bool> = Channel.new()
_ := Task.spawn(fn() {
  _ := ready.send(true)
  println("never: \${host.later()}")
})
_ := ready.recv()
_ := Task.spawn(fn() { proc.exit(3) }).try_await()
`, {
    imports: { host: { later: () => new Promise((resolve) => { fulfil = resolve; }) } },
    afterwards: () => fulfil(1),
  });
  assert.deepEqual(got, { code: 3, stdout: "" });
});

test("exit: a Wasm program that this one runs ends with it", async () => {
  const inner = await compiled("inner", { source: `
use @std.net
use @std.proc
use @std.time
_ := Task.spawn(fn() {
  time.sleep(600000)
  println("never")
})
port := proc.args()[1].utf8_bytes().fold(0, fn(n, digit) { n * 10 + digit.to_int() - 48 })
c := net.connect("127.0.0.1", port, 600000).unwrap()
_ := c.read(1, 600000)
println("never")
` });
  const outer = await compiled("outer", { source: `
use @std.fs
use @std.net
use @std.proc
l := net.listen("127.0.0.1", 0).unwrap()
_ := Task.spawn(fn() {
  bytes := fs.read_bytes(proc.args()[1]).unwrap_or([])
  _ := proc.run_wasm(bytes, ["inner", l.port().to_string()], "")
  println("never")
})
_ := l.accept().unwrap()
_ := Task.spawn(fn() { proc.exit(3) }).try_await()
` });
  const got = await inHost(outer, [inner]);
  assert.deepEqual(got, { code: 0, output: "the host goes on after 3\n" });
});

// --- a test that calls it is no success ---

const SUITES = `
use @std.proc
use @std.testing

testing.run_all([
  testing.suite("some")
    .test("before", fn() { .Ok })
    .test("in a task", fn() {
      code := proc.env("CODE").unwrap() == "0"
      t := Task.spawn(fn() Int { proc.exit(if code { 0 } else { 7 }) })
      _ := t.try_await()
      .Ok
    })
    .test("after", fn() { .Ok }),
])
`;

for (const [code, ends] of [["0", 1], ["7", 7]]) {
  test(`exit: a test that calls proc.exit(${code}) fails the run`, async () => {
    const project = mkdtempSync(join(folder, "tests-"));
    writeFileSync(join(project, "twinkle.toml"), `[project]\nname = "some"\n\n[test]\nentries = ["tests.tw"]\n`);
    writeFileSync(join(project, "tests.tw"), SUITES);
    const twk = (args) => node([join(here, "node_main.mjs"), ...args], { env: { CODE: code, NO_COLOR: "1" }, cwd: project });
    const message =
      `.\nerror: the test some::in a task called proc.exit(${code}), which ended the program before all tests were done\n`;
    assert.deepEqual(await twk(["run", "tests.tw"]), { code: ends, output: message });
    assert.deepEqual(await twk(["test"]), { code: 1, output: message });
  });
}

// --- libraries: the host goes on, and the library does not ---

const isExit = (code) => (e) => e.name === "HostExit" && e.code === code;

test("exit: a library that ends while it loads", async () => {
  const wasm = await compile({ source: `
use @std.proc
_ := Task.spawn(fn() { proc.exit(3) }).try_await()
pub fn one() Int { 1 }
` }, { lib: true });
  await assert.rejects(loadLib(wasm), isExit(3));
});

test("exit: a library that ended has no exports to call any more", async () => {
  let stdout = "";
  const wasm = await compile({ source: `
use @std.proc
go: Channel<Bool> = Channel.new()
pub fn start() Void {
  _ := Task.spawn(fn() {
    _ := go.recv()
    println("never: it waited")
  })
}
pub fn start_another() Void {
  _ := Task.spawn(fn() { println("never: it started") })
}
pub fn end(code: Int) Void {
  _ := go.send(true)
  proc.exit(code)
}
pub fn one() Int { 1 }
` }, { lib: true });
  const lib = await loadLib(wasm, { stdout: { write(text) { stdout += text; return true; } } });
  assert.equal(lib.one(), 1n);
  lib.start();
  await someTurns();
  lib.start_another();
  assert.throws(() => lib.end(3), isExit(3));
  assert.throws(() => lib.one(), isExit(3));
  await someTurns();
  assert.equal(stdout, "");
});

test("exit: a library without tasks ends too", async () => {
  const wasm = await compile({ source: `
use @std.proc
pub fn end(code: Int) Void { proc.exit(code) }
pub fn one() Int { 1 }
` }, { lib: true });
  const lib = await loadLib(wasm);
  assert.equal(lib.one(), 1n);
  assert.throws(() => lib.end(0), isExit(0));
  assert.throws(() => lib.one(), isExit(0));
});

test("exit: in a library, a function of the host cannot hide it", async () => {
  let stdout = "";
  let lib;
  const wasm = await compile({ source: `
use @std.proc
extern host {
  fn call_end() Void
}
pub fn end() Void { proc.exit(3) }
pub fn through_host() Void {
  host.call_end()
  println("never")
}
pub fn through_callback(f: fn() Void) Void {
  f()
  println("never")
}
` }, { lib: true });
  const hide = () => { try { lib.end(); } catch {} };
  const load = () => loadLib(wasm, {
    imports: { host: { call_end: hide } },
    stdout: { write(text) { stdout += text; return true; } },
  });
  lib = await load();
  assert.throws(() => lib.through_host(), isExit(3));
  lib = await load();
  assert.throws(() => lib.through_callback(hide), isExit(3));
  assert.equal(stdout, "");
});

test("exit: a task of a library that is loaded tells the host as a whole", async () => {
  const wasm = await compiled("told", { source: `
use @std.proc
pub fn start() Void {
  _ := Task.spawn(fn() { proc.exit(3) })
}
pub fn one() Int { 1 }
` }, { lib: true });
  const script = `
import { readFileSync } from "node:fs";
import { loadLib } from ${JSON.stringify(new URL("./index.mjs", import.meta.url).href)};
process.on("unhandledRejection", (e) => {
  console.log("told", e.name, e.code);
  try { lib.one(); } catch (e) { console.log("refused", e.name, e.code); }
});
const lib = await loadLib(readFileSync(process.argv[1]));
lib.start();
`;
  const got = await node(["--input-type=module", "-e", script, wasm]);
  assert.deepEqual(got, { code: 0, output: "told HostExit 3\nrefused HostExit 3\n" });
});
