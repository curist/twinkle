import { test } from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { compile, loadLib, run } from "../../../src/runtime/js/index.mjs";

const here = dirname(fileURLToPath(import.meta.url));
const TIME_LIMIT_MS = 10_000;
const DEADLOCK = /task deadlock/;

/** Fails instead of hanging when a program never settles. */
async function withinTimeLimit(promise) {
  let timer;
  const limit = new Promise((_, reject) => {
    timer = setTimeout(() => reject(new Error("the program did not end")), TIME_LIMIT_MS);
  });
  try {
    return await Promise.race([promise, limit]);
  } finally {
    clearTimeout(timer);
  }
}

/** Runs a program and returns what it printed and the error it ended with, if any. */
async function runProgram(source, imports = {}) {
  const wasm = await compile({ source });
  let stdout = "";
  let stderr = "";
  let error = null;
  try {
    await withinTimeLimit(run(wasm, {
      imports,
      stdout: { write(chunk) { stdout += chunk; return true; } },
      stderr: { write(chunk) { stderr += chunk; return true; } },
    }));
  } catch (e) {
    error = e;
  }
  return { stdout, stderr, error };
}

function prints(name, source, expected, imports) {
  test(name, async () => {
    const result = await runProgram(source, imports);
    assert.equal(result.error, null);
    assert.equal(result.stdout, expected);
  });
}

function failsWith(name, source, message, stdout = "") {
  test(name, async () => {
    const result = await runProgram(source);
    assert.match(String(result.error?.message), message);
    assert.equal(result.stdout, stdout);
  });
}

// --- a task handed over through a value, awaited by whoever receives it ---

prints("a task received from a bounded channel can be awaited", `
c: Channel<Task<Int>> = Channel.bounded(2)
_ := c.send(Task.spawn(fn() { 3 }))
case c.recv() { .Some(t) => println("\${t.await()}"), .None => {} }
println("end")
`, "3\nend\n");

prints("a task received from an unbuffered channel can be awaited", `
c: Channel<Task<Int>> = Channel.new()
Task.spawn(fn() { c.send(Task.spawn(fn() { 3 })) })
case c.recv() { .Some(t) => println("\${t.await()}"), .None => {} }
`, "3\n");

prints("several tasks in a bounded channel are awaited in order", `
c: Channel<Task<Int>> = Channel.bounded(4)
for i in 0..4 { _ := c.send(Task.spawn(fn() { i * 10 })) }
c.close()
for t in c { println("\${t.await()}") }
`, "0\n10\n20\n30\n");

prints("a task that finished before it was sent can be awaited", `
c: Channel<Task<Int>> = Channel.bounded(1)
t := Task.spawn(fn() { 3 })
t.await()
_ := c.send(t)
case c.recv() { .Some(t) => println("\${t.await()}"), .None => {} }
`, "3\n");

prints("a task that is still working when it is received can be awaited", `
use @std.time
c: Channel<Task<Int>> = Channel.bounded(1)
_ := c.send(Task.spawn(fn() {
  for _ in 0..5 { Task.yield() }
  time.sleep(10)
  3
}))
case c.recv() { .Some(t) => println("\${t.await()}"), .None => {} }
`, "3\n");

prints("a received task is awaited by another task", `
c: Channel<Task<Int>> = Channel.bounded(1)
_ := c.send(Task.spawn(fn() { 3 }))
reader := Task.spawn(fn() {
  case c.recv() { .Some(t) => t.await() + 1, .None => 0 }
})
println("\${reader.await()}")
`, "4\n");

prints("a received task is awaited twice and by two tasks", `
c: Channel<Task<Int>> = Channel.bounded(1)
_ := c.send(Task.spawn(fn() { 3 }))
case c.recv() {
  .Some(t) => {
    other := Task.spawn(fn() { t.await() + 1 })
    println("\${t.await()} \${t.await()} \${other.await()}")
  },
  .None => {},
}
`, "3 3 4\n");

prints("a received task that nobody awaits still runs", `
c: Channel<Task<Int>> = Channel.bounded(1)
_ := c.send(Task.spawn(fn() { println("work") 3 }))
c.recv()
println("end")
`, "end\nwork\n");

prints("a task from a cell, a vector, a record, a closure or another task can be awaited", `
type Job = .{ task: Task<Int> }
ready: Channel<Int> = Channel.bounded(1)
_ := ready.send(0)
cell := Cell.new(Task.spawn(fn() { 1 }))
println("\${cell.get().await()}")
ready.recv()
tasks := collect i in 0..2 { Task.spawn(fn() { i + 2 }) }
for t in tasks { println("\${t.await()}") }
job := Job.{ task: Task.spawn(fn() { 4 }) }
println("\${job.task.await()}")
captured := Task.spawn(fn() { 5 })
get := fn() { captured.await() }
println("\${get()}")
nested := Task.spawn(fn() { Task.spawn(fn() { 6 }) })
println("\${nested.await().await()}")
`, "1\n2\n3\n4\n5\n6\n");

// --- a failing task ---

failsWith("the failure of a received task reaches the awaiter", `
c: Channel<Task<Int>> = Channel.bounded(1)
_ := c.send(Task.spawn(fn() Int { error("boom") }))
case c.recv() { .Some(t) => println("\${t.await()}"), .None => {} }
`, /boom/);

prints("the failure of a received task can be recovered", `
c: Channel<Task<Int>> = Channel.bounded(1)
_ := c.send(Task.spawn(fn() Int { error("boom") }))
case c.recv() {
  .Some(t) => case t.try_await() {
    .Ok(v) => println("ok \${v}"),
    .Err(m) => println("err \${m}"),
  },
  .None => {},
}
`, "err boom\n");

failsWith("the failure of a received task that nobody awaits ends the program", `
c: Channel<Task<Int>> = Channel.bounded(1)
_ := c.send(Task.spawn(fn() Int { error("boom") }))
c.recv()
println("end")
`, /boom/, "end\n");

test("an error at top level is printed after a channel operation", async () => {
  const result = await runProgram(`
c: Channel<Int> = Channel.bounded(1)
Task.spawn(fn() { 3 })
_ := c.send(1)
error("top level failed")
`);
  assert.notEqual(result.error, null);
  assert.match(result.stderr, /top level failed/);
});

// --- a program lasts as long as its tasks have work ---

prints("a task that uses a channel without waiting finishes after top level ends", `
Task.spawn(fn() {
  c: Channel<Int> = Channel.bounded(1)
  sum := 0
  for i in 0..100 {
    _ := c.send(i)
    case c.recv() { .Some(v) => { sum = sum + v }, .None => {} }
  }
  println("\${sum}")
})
c: Channel<Int> = Channel.bounded(1)
_ := c.send(0)
println("end")
`, "end\n4950\n");

prints("a task that awaits finished tasks completes after top level ends", `
a := Task.spawn(fn() { 1 })
Task.spawn(fn() {
  println("\${a.await()}")
  println("\${a.await()}")
})
`, "1\n1\n");

prints("one task runs at a time while a host call completes", `
extern host {
  fn soon(n: Int) Int
}
c: Channel<Int> = Channel.bounded(1)
worker := Task.spawn(fn() {
  sum := 0
  for i in 0..20 { sum = sum + host.soon(i) }
  sum
})
sum := 0
for i in 0..200 {
  _ := c.send(i)
  case c.recv() { .Some(v) => { sum = sum + v }, .None => {} }
}
println("\${sum} \${worker.await()}")
`, "19900 190\n", { host: { soon: (n) => Promise.resolve(n) } });

test("a library may await a received task while it loads", async () => {
  const wasm = await compile({ source: `
c: Channel<Task<Int>> = Channel.bounded(1)
_ := c.send(Task.spawn(fn() { 3 }))
got := case c.recv() { .Some(t) => t.await(), .None => 0 }
pub fn value() Int { got }
` }, { lib: true });
  const lib = await withinTimeLimit(loadLib(wasm));
  assert.equal(lib.value(), 3n);
});

// --- a real deadlock is still reported ---

const SELF_AWAIT = `
self: Channel<Task<Int>> = Channel.bounded(1)
t := Task.spawn(fn() Int {
  case self.recv() { .Some(me) => me.await(), .None => 0 }
})
_ := self.send(t)
println("start")
`;

failsWith("a task that awaits itself is a deadlock", SELF_AWAIT, DEADLOCK, "start\n");

failsWith("two tasks that await each other are a deadlock", `
to_a: Channel<Task<Int>> = Channel.bounded(1)
to_b: Channel<Task<Int>> = Channel.bounded(1)
a := Task.spawn(fn() Int { case to_a.recv() { .Some(t) => t.await(), .None => 0 } })
b := Task.spawn(fn() Int { case to_b.recv() { .Some(t) => t.await(), .None => 0 } })
_ := to_a.send(b)
_ := to_b.send(a)
println("\${a.await()}")
`, DEADLOCK);

failsWith("a receive that nobody answers is a deadlock", `
c: Channel<Int> = Channel.new()
c.recv()
println("unreachable")
`, DEADLOCK);

failsWith("a receive that nobody answers is a deadlock after other work", `
use @std.time
c: Channel<Int> = Channel.bounded(1)
_ := c.send(1)
c.recv()
Task.yield()
time.sleep(5)
c.recv()
println("unreachable")
`, DEADLOCK);

failsWith("a send that nobody receives is a deadlock", `
c: Channel<Int> = Channel.bounded(1)
Task.spawn(fn() { _ := c.send(1) c.send(2) })
println("end")
`, DEADLOCK, "end\n");

test("the CLI exits with a failure code on a deadlock and with zero without one", () => {
  const dir = mkdtempSync(join(tmpdir(), "twinkle-deadlock-"));
  try {
    const twk = (name, source) => {
      const path = join(dir, name);
      writeFileSync(path, source);
      return spawnSync("node", [join(here, "../../../src/runtime/js/node_main.mjs"), "run", path], {
        encoding: "utf8",
        timeout: TIME_LIMIT_MS,
      });
    };
    const blocked = twk("blocked.tw", SELF_AWAIT);
    assert.equal(blocked.status, 1);
    assert.match(blocked.stderr, DEADLOCK);
    const fine = twk("fine.tw", `
c: Channel<Task<Int>> = Channel.bounded(2)
_ := c.send(Task.spawn(fn() { 3 }))
case c.recv() { .Some(t) => println("\${t.await()}"), .None => {} }
`);
    assert.equal(fine.stderr, "");
    assert.equal(fine.stdout, "3\n");
    assert.equal(fine.status, 0);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

failsWith("of several tasks that failed, the one started first ends the program", `
use @std.time
Task.spawn(fn() { time.sleep(5) error("first") })
Task.spawn(fn() { error("second") })
t := Task.spawn(fn() Int { error("handled") })
_ := t.try_await()
println("end")
`, /first/, "end\n");

test("a program of an older compiler ends with a clear error when it makes a task or channel", async () => {
  // (import "task" "channel_new" (func $new (result i32)))
  // (import "task" "task_create" (func (param anyref) (result i32)))
  // (import "task" "channel_send" (func $send (param i32 anyref) (result i32)))
  // (func (export "__twinkle_start") (drop (call $send (call $new) (ref.null any))))
  // (func (export "__task_run") (param anyref) (result anyref) (local.get 0))
  const wasm = Buffer.from(
    "AGFzbQEAAAABGAVgAAF/YAFuAX9gAn9uAX9gAABgAW4BbgI7AwR0YXNrC2NoYW5uZWxfbmV3AAAEdGFzawt0YXNrX2NyZWF0ZQABBHRhc2sMY2hhbm5lbF9zZW5kAAIDAwIDBAcgAg9fX3R3aW5rbGVfc3RhcnQAAwpfX3Rhc2tfcnVuAAQKEAIJABAA0G4QAhoLBAAgAAs=",
    "base64",
  );
  await assert.rejects(withinTimeLimit(run(wasm)), /compiled by an older version of Twinkle.* Compile it again/);
});

test("a cell of host objects loses no update either", async () => {
  const nodes = ["a", "b", "c"].map((name) => ({ name }));
  const { stdout, error } = await runProgram(
    `
extern host {
  type Node
  fn node(n: Int) Node
  fn after(node: Node) Node
  fn name(node: Node) String
}
c := Cell.new(host.node(0))
started: Channel<Bool> = Channel.new()
go_on: Channel<Bool> = Channel.new()
calls := Cell.new(0)
t := Task.spawn(fn() {
  c.update(fn(node) {
    if calls.update(fn(n) { n + 1 }) == 1 {
      _ := started.send(true)
      _ := go_on.recv()
    }
    host.after(node)
  })
})
_ := started.recv()
c.set(host.node(1))
_ := go_on.send(true)
println("\${host.name(t.await())} \${host.name(c.get())} \${calls.get()}")
same := c.update(fn(node) { node })
println(host.name(same))
`,
    { host: { node: (n) => nodes[n], after: (x) => nodes[nodes.indexOf(x) + 1], name: (x) => x.name } },
  );
  assert.equal(error, null);
  assert.equal(stdout, "c c 2\nc\n");
});
