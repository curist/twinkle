// Tasks that the exports of a library start, and what exports may do with tasks and channels.

import { test } from "node:test";
import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";
import { compile, loadLib } from "../../../src/runtime/js/index.mjs";

const here = dirname(fileURLToPath(import.meta.url));

const load = async (source, host = {}) =>
  loadLib(await compile({ source }, { lib: true }), { imports: { host } });
const pause = (ms = 5) => new Promise((resolve) => setTimeout(resolve, ms));
const soon = async (value) => { await pause(); return value; };

async function until(condition) {
  for (let i = 0; i < 400 && !condition(); i++) await pause();
  assert.ok(condition(), "the tasks did not get that far");
}

// Runs a script in a process of its own that loads `source` as `lib`.
function inProcess(source, script) {
  const program = `
import { compile, loadLib } from "./src/runtime/js/index.mjs";
const log = (...args) => console.log(...args);
const lib = await loadLib(await compile({ source: ${JSON.stringify(source)} }, { lib: true }), { imports: { host: { log } } });
${script}
`;
  return new Promise((resolve) => {
    execFile(process.execPath, ["--input-type=module", "-e", program],
      { cwd: join(here, "../../.."), timeout: 10_000 },
      (error, stdout, stderr) => resolve({ code: error ? error.code : 0, stdout, stderr }));
  });
}

const LOG = "extern host fn log(s: String) Void\n";

test("tasks that exports start run in order after the export returned", async () => {
  const log = [];
  const lib = await load(`${LOG}
pub fn start(name: String) String {
  Task.spawn(fn() {
    host.log("\${name}1")
    Task.yield()
    host.log("\${name}2")
    Task.spawn(fn() { host.log("\${name}3") })
  })
  host.log("\${name}0")
  name
}
`, { log: (s) => { log.push(s); } });
  assert.equal(lib.start("a"), "a");
  assert.equal(lib.start("b"), "b");
  assert.deepEqual(log, ["a0", "b0"]);
  await until(() => log.length === 8);
  assert.deepEqual(log, ["a0", "b0", "a1", "b1", "a2", "b2", "a3", "b3"]);
  lib.start("c");
  await until(() => log.length === 12);
  assert.deepEqual(log.slice(8), ["c0", "c1", "c2", "c3"]);
});

test("a task of an export waits for time, the host, tasks and channels", async () => {
  const log = [];
  let lib;
  lib = await load(`use @std.time
extern host {
  fn log(s: String) Void
  fn get(n: Int) Int
  fn now(n: Int) Int
}
replies: Channel<Int> = Channel.new()
pub fn start(n: Int) Int {
  Task.spawn(fn() {
    time.sleep(1)
    other := Task.spawn(fn() { host.get(n + 1) })
    _ := replies.send(host.get(n) + other.await())
  })
  Task.spawn(fn() {
    case replies.recv() { .Some(v) => host.log("got \${v}"), .None => {} }
  })
  host.now(n)
}
pub fn plain(n: Int) Int { host.now(n) }
`, {
    log: (s) => { log.push(s); },
    now: (n) => n * 10n,
    // The host calls exports while tasks run and while they wait.
    get: async (n) => {
      log.push(lib.plain(n));
      const got = await soon(n);
      log.push(lib.plain(n));
      return got;
    },
  });
  assert.equal(lib.start(1), 10n);
  await until(() => log.includes("got 3"));
  assert.deepEqual(log.slice().sort(), [10n, 10n, 20n, 20n, "got 3"]);
});

test("a host function that a task calls can start more tasks through an export", async () => {
  const log = [];
  let lib;
  lib = await loadLib(await compile({ source: `
extern host {
  fn log(s: String) Void
  fn more(n: Int) Void
}
pub fn start(n: Int) Void {
  Task.spawn(fn() {
    host.log("begin \${n}")
    if n > 0 { host.more(n - 1) }
    host.log("end \${n}")
  })
  {}
}
` }, { lib: true }), { imports: { host: {
    log: { sync: true, fn: (s) => { log.push(s); } },
    more: { sync: true, fn: (n) => { lib.start(n); log.push("started"); } },
  } } });
  lib.start(1);
  await until(() => log.length === 5);
  // The task keeps its turn while the host starts another one.
  assert.deepEqual(log, ["begin 1", "started", "end 1", "begin 0", "end 0"]);
});

test("exports exchange values with tasks through a channel", async () => {
  const log = [];
  const lib = await load(`${LOG}
jobs: Channel<Int> = Channel.bounded(2)
pub fn worker() Void {
  Task.spawn(fn() {
    for job in jobs { host.log("job \${job}") }
    host.log("closed")
  })
  {}
}
pub fn put(n: Int) Bool { jobs.send(n).is_ok() }
pub fn take() Int { case jobs.recv() { .Some(n) => n, .None => -1 } }
pub fn stop() Void { jobs.close() }
`, { log: (s) => { log.push(s); } });
  // An operation that has its answer at once needs no waiting.
  assert.equal(lib.put(1), true);
  assert.equal(lib.take(), 1n);
  assert.throws(() => lib.take(), /Channel\.recv has to wait, but .* export/);
  assert.equal(lib.put(2), true);
  assert.equal(lib.put(3), true);
  assert.throws(() => lib.put(4), /Channel\.send has to wait, but .* export/);
  lib.worker();
  await until(() => log.length === 2);
  // The worker waits for a job in the meantime, which is no deadlock.
  await pause();
  assert.equal(lib.put(5), true);
  await until(() => log.length === 3);
  lib.stop();
  await until(() => log.length === 4);
  assert.deepEqual(log, ["job 2", "job 3", "job 5", "closed"]);
  assert.equal(lib.put(6), false);
  assert.equal(lib.take(), -1n);
});

test("an export that has to wait throws and leaves the tasks as they are", async () => {
  const log = [];
  const lib = await load(`use @std.time
${LOG}
tasks: Channel<Task<Int>> = Channel.bounded(1)
pub fn await_it() Int { Task.spawn(fn() { host.log("ran") 1 }).await() }
pub fn try_it() Int { Task.spawn(fn() { host.log("ran") 1 }).try_await().unwrap_or(0) }
pub fn nap() Void { time.sleep(1) }
pub fn turn() Void { Task.yield() }
pub fn start() Void { _ := tasks.send(Task.spawn(fn() { host.log("ran") 7 })) }
pub fn finish() Int { case tasks.recv() { .Some(t) => t.await(), .None => 0 } }
`, { log: (s) => { log.push(s); } });
  assert.throws(() => lib.await_it(), /Task\.await has to wait, but .* export/);
  assert.throws(() => lib.try_it(), /Task\.try_await has to wait, but .* export/);
  assert.throws(() => lib.nap(), /sleep has to wait, but .* export/);
  assert.throws(() => lib.turn(), /Task\.yield has to wait, but .* export/);
  // The tasks that they started run all the same.
  await until(() => log.length === 2);
  lib.start();
  await until(() => log.length === 3);
  assert.equal(lib.finish(), 7n);
});

test("top-level code of a library sleeps", async () => {
  const lib = await load(`use @std.time
time.sleep(1)
pub fn one() Int { 1 }
`);
  assert.equal(lib.one(), 1n);
});

const FAILING = `${LOG}
pub fn start() Int {
  Task.spawn(fn() { error("lost") })
  Task.spawn(fn() { host.log("other") })
  1
}
pub fn caught() Void {
  t := Task.spawn(fn() Int { error("found") })
  Task.spawn(fn() { case t.try_await() { .Ok(_) => {}, .Err(e) => host.log(e) } })
  {}
}
`;

test("a task of an export that fails without an await is an unhandled rejection", async () => {
  const ended = await inProcess(FAILING, "console.log(lib.start());");
  assert.equal(ended.code, 1);
  assert.equal(ended.stdout, "1n\nother\n");
  assert.match(ended.stderr, /lost/);

  const kept = await inProcess(FAILING, `
process.on("unhandledRejection", (e) => console.log("host got", e.twinkleMessage));
lib.start();
await new Promise((resolve) => setTimeout(resolve, 20));
lib.caught();
`);
  assert.equal(kept.stdout, "other\nhost got lost\nfound\n");
  assert.equal(kept.code, 0);
});

test("a process ends when the tasks of a library have nothing to do", async () => {
  const ended = await inProcess(`${LOG}
jobs: Channel<Int> = Channel.new()
pub fn worker() Void { Task.spawn(fn() { for job in jobs { host.log("job \${job}") } }) {} }
pub fn put(n: Int) Void { Task.spawn(fn() { jobs.send(n) }) {} }
`, "lib.worker(); lib.put(1);");
  assert.deepEqual(ended, { code: 0, stdout: "job 1\n", stderr: "" });
});

test("without JSPI an export that starts a task gives a clear error", async () => {
  const program = `
for (const name of ["Suspending", "promising"]) Object.defineProperty(WebAssembly, name, { value: undefined, configurable: true });
const { compile, loadLib } = await import("./src/runtime/js/index.mjs");
const lib = await loadLib(await compile({ source: "use @std.time\\npub fn start() Void { Task.spawn(fn() { 1 }) {} }\\npub fn one() Int { 1 }\\npub fn nap() Void { time.sleep(1) }\\n" }, { lib: true }));
console.log(lib.one());
for (const f of [lib.start, lib.nap]) { try { f(); } catch (e) { console.log(e.message); } }
`;
  const { stdout } = await new Promise((resolve) => {
    execFile(process.execPath, ["--input-type=module", "-e", program], { cwd: join(here, "../../..") },
      (error, out, err) => resolve({ stdout: out + err }));
  });
  assert.match(stdout, /^1n\nTask concurrency requires a JSPI-capable runtime.*\n.*sleep has to wait, but .* export/);
});

test("tasks that have ended can be awaited late and more than once", async () => {
  const lib = await load(`
kept: Channel<Task<String?>> = Channel.bounded(8)
quiet: Channel<Task<Void>> = Channel.bounded(8)
failing: Channel<Task<Int>> = Channel.bounded(8)
pub fn start() Int {
  _ := kept.send(Task.spawn(fn() String? { .Some("kept") }))
  _ := kept.send(Task.spawn(fn() String? { .None }))
  _ := quiet.send(Task.spawn(fn() Void { {} }))
  _ := failing.send(Task.spawn(fn() Int { error("broken") }))
  Task.spawn(fn() { case failing.recv() { .Some(t) => { _ := t.try_await() _ := failing.send(t) }, .None => {} } })
  1
}
pub fn more(n: Int) Int { for i in 0..n { Task.spawn(fn() { i }) } n }
pub fn read() String {
  case kept.recv() {
    .Some(t) => {
      _ := kept.send(t)
      "\${t.await()} \${t.try_await()}"
    },
    .None => "closed",
  }
}
pub fn quiet_twice() Bool {
  case quiet.recv() {
    .Some(t) => { _ := quiet.send(t) t.await() t.try_await().is_ok() },
    .None => false,
  }
}
pub fn failure() String {
  case failing.recv() {
    .Some(t) => {
      _ := failing.send(t)
      "\${t.try_await()} \${t.try_await()}"
    },
    .None => "closed",
  }
}
`);
  lib.start();
  await pause();
  lib.more(1000);
  await pause();
  for (let i = 0; i < 2; i++) {
    assert.equal(lib.read(), 'Some("kept") Ok(Some("kept"))');
    assert.equal(lib.read(), "None Ok(None)");
    assert.equal(lib.quiet_twice(), true);
    assert.equal(lib.failure(), 'Err("broken") Err("broken")');
  }
});

test("a closed channel stays closed, and gives what is still in it", async () => {
  const lib = await load(`
c: Channel<Int> = Channel.bounded(2)
pub fn state() String { "\${c.send(9).is_ok()} \${c.recv()} \${c.recv()} \${c.recv()}" }
pub fn fill() Void { _ := c.send(1) _ := c.send(2) c.close() }
pub fn close() Void { c.close() }
`);
  lib.fill();
  assert.equal(lib.state(), "false Some(1) Some(2) None");
  lib.close();
  assert.equal(lib.state(), "false None None None");
});

// What is left after many tasks and channels.
const MANY = `extern host fn all_ran() Void
pub fn tell() Void { Task.spawn(fn() { host.all_ran() }) }
pub fn tasks(n: Int) Int { for _ in 0..n { Task.spawn(fn() Void { {} }) } n }
pub fn numbers(n: Int) Int { for i in 0..n { Task.spawn(fn() { i }) } n }
pub fn channels(n: Int) Int { for _ in 0..n { c: Channel<Int> = Channel.new() c.close() } n }
fn large(i: Int) Vector<Int> { collect k in 0..100 { i + k } }
type Link = .{ next: Channel<Link>, value: Vector<Int> }
pub fn results(n: Int) Int { for i in 0..n { Task.spawn(fn() { large(i) }) } n }
pub fn open_channels(n: Int) Int {
  for i in 0..n { c: Channel<Vector<Int>> = Channel.bounded(2) _ := c.send(large(i)) }
  n
}
pub fn circles(n: Int) Int {
  for i in 0..n {
    a: Channel<Link> = Channel.bounded(1)
    b: Channel<Link> = Channel.bounded(1)
    _ := a.send(.{ next: b, value: large(i) })
    _ := b.send(.{ next: a, value: large(i) })
  }
  n
}
`;

test("tasks and channels that nobody can reach leave nothing behind", async () => {
  const { setFlagsFromString } = await import("node:v8");
  const { runInNewContext } = await import("node:vm");
  setFlagsFromString("--expose-gc");
  const collect = runInNewContext("gc");
  const heap = async () => {
    for (let i = 0; i < 4; i++) { await pause(1); collect(); }
    return process.memoryUsage().heapUsed;
  };
  let all_ran;
  const lib = await load(MANY, { all_ran: () => all_ran() });
  // Tasks run in the order in which they are started, but the event loop can have turns in between.
  const run = async (name) => {
    lib[name](1000);
    lib.tell();
    await new Promise((resolve) => { all_ran = resolve; });
  };
  // Each of the last three has a value of more than 800 bytes.
  // One entry in a list takes 8 bytes. So nothing is kept that later tasks would have to go through.
  for (const name of ["tasks", "channels", "numbers", "results", "open_channels", "circles"]) {
    await run(name);
    const before = await heap();
    for (let i = 0; i < 50; i++) await run(name);
    const each = (await heap() - before) / 50_000;
    assert.ok(each < 4, `${name}: ${each} bytes each`);
  }
});

const UPDATES = `${LOG}
extern host fn call_back(n: Int) Void
c := Cell.new(0)
go_on: Channel<Bool> = Channel.new()
pub fn fail_in_update() Int { c.update(fn(_) { error("no") }) }
pub fn set(n: Int) Int {
  c.set(n)
  c.get()
}
pub fn update_and_call_back(n: Int) Int {
  c.update(fn(old) {
    host.call_back(n)
    old + 1
  })
}
pub fn update_later() Void {
  Task.spawn(fn() {
    r := c.update(fn(n) {
      go_on.recv()
      n + 100
    })
    host.log("\${r}")
  })
}
pub fn let_go_on() Void { Task.spawn(fn() { _ := go_on.send(true) }) }
`;

test("exports change a cell while a task is updating it, and after an export that failed", async () => {
  const log = [];
  const lib = await load(UPDATES, { log: (s) => { log.push(s); }, call_back: () => {} });
  assert.throws(() => lib.fail_in_update(), /no/);
  assert.equal(lib.set(1), 1n);
  assert.throws(() => lib.fail_in_update(), /no/);
  assert.equal(lib.set(2), 2n);

  // The task waits in the middle of its update.
  lib.update_later();
  await pause();
  assert.equal(lib.set(5), 5n);
  assert.throws(() => lib.fail_in_update(), /no/);
  lib.let_go_on();
  await pause();
  lib.let_go_on();
  await until(() => log.length === 1);
  assert.deepEqual(log, ["105"]);
});

test("an export that the host calls inside of an update must not change that cell", async () => {
  let lib;
  let caught = "";
  lib = await load(UPDATES, {
    log: () => {},
    call_back(n) {
      if (n === 1n || n === 1) lib.set(7);
      else try { lib.fail_in_update(); } catch (e) { caught = String(e.message); }
    },
  });
  assert.throws(() => lib.update_and_call_back(1), /the function changes the cell/);
  assert.equal(lib.set(3), 3n);

  // The host may keep the error of an inner export to itself. Then the outer update goes on as before.
  assert.equal(lib.update_and_call_back(2), 4n);
  assert.match(caught, /the function changes the cell/);
  assert.equal(lib.set(9), 9n);
});

test("how many tasks can run at once is 1, and asking needs no JSPI", async () => {
  const program = `
for (const name of ["Suspending", "promising"]) Object.defineProperty(WebAssembly, name, { value: undefined, configurable: true });
const { compile, loadLib, run } = await import("./src/runtime/js/index.mjs");
const asks = "pub fn most() Int { Task.parallelism() }\\nprintln(most())\\n";
const wasm = await compile({ source: asks });
console.log(WebAssembly.Module.imports(new WebAssembly.Module(wasm)).filter((i) => i.module === "task").length);
await run(wasm);
const lib = await loadLib(await compile({ source: asks }, { lib: true }));
console.log(lib.most());
`;
  const { stdout } = await new Promise((resolve) => {
    execFile(process.execPath, ["--input-type=module", "-e", program], { cwd: join(here, "../../..") },
      (error, out, err) => resolve({ stdout: out + err }));
  });
  assert.equal(stdout, "0\n1\n1\n1n\n");
});
