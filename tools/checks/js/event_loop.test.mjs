// Tasks and the event loop of JavaScript. The order of tasks must not depend on when the loop has a turn, and the loop must have one while tasks
// keep each other busy. The clock comes from the tests, so a turn can be due whenever a task runs, or never.

import { test } from "node:test";
import assert from "node:assert/strict";
import { compile } from "../../../src/runtime/js/index.mjs";
import { createMemoryHost, runWasmBytesAsync } from "../../../src/runtime/js/runtime.mjs";

/**
 * An event loop that has a turn at the steps for which `isDue` says so. `stuck` fails when tasks do not go on after a turn. That takes a
 * number of turns and no time, since tasks here always have something to do.
 */
function eventLoop(isDue) {
  let time = 0;
  let isStuck;
  const loop = {
    looks: 0,
    stuck: new Promise((_, reject) => { isStuck = () => reject(new Error("no task goes on")); }),
    now() {
      if (isDue(loop.looks++)) time += 1000;
      return time;
    },
    afterTurn(f) {
      setImmediate(() => {
        f();
        const before = loop.looks;
        let turns = 0;
        const watch = () => {
          if (loop.looks !== before) return;
          if (++turns === 1000) isStuck();
          else setImmediate(watch);
        };
        watch();
      });
    },
  };
  loop.stuck.catch(() => {});
  return loop;
}

const always = () => true;
const never = () => false;

// One byte of input is there at once. Two have to be waited for, as for somebody who types.
const host = () => ({
  ...createMemoryHost(),
  readStdinAsync: (max) => Number(max) === 1 ? Promise.resolve(new Uint8Array(1)) : new Promise((resolve) => setImmediate(resolve, new Uint8Array(2))),
});

/** Runs a program with `loop`, or with the one of Node. */
const run = (wasm, write, loop) => Promise.race([
  runWasmBytesAsync(wasm, { host: host(), stdout: { write }, stderr: { write }, eventLoop: loop }),
  ...(loop ? [loop.stuck] : []),
]);

async function output(wasm, loop) {
  let text = "";
  const write = (chunk) => { text += chunk; return true; };
  const code = await run(wasm, write, loop);
  assert.equal(code, 0, text);
  return text;
}

const orders = {
  "tasks that yield": [`
fn say(name: String) Task<Void> {
  Task.spawn(fn() {
    for i in 1..4 {
      print("\${name}\${i}")
      Task.yield()
    }
  })
}
a := say("A")
b := say("B")
c := say("C")
a.await()
b.await()
c.await()
`, "A1B1C1A2B2C2A3B3C3"],
  // The third one is done at any time, and must not let the second one overtake the first.
  "tasks that yield while the host is busy": [`
use @std.io.stdin
fn say(name: String) Task<Void> {
  Task.spawn(fn() {
    for i in 1..5 {
      print("\${name}\${i}")
      Task.yield()
    }
  })
}
c := Task.spawn(fn() {
  for _ in 0..3 {
    _ := stdin.read_chunk(1)
  }
})
a := say("A")
b := say("B")
a.await()
b.await()
c.await()
`, "A1B1A2B2A3B3A4B4"],
  "a task that yields and one that waits for a channel": [`
ch: Channel<Int> = Channel.new()
a := Task.spawn(fn() {
  for i in 1..4 {
    print("s\${i}")
    _ := ch.send(i)
  }
  ch.close()
})
b := Task.spawn(fn() {
  for i in 1..5 {
    print("y\${i}")
    Task.yield()
  }
})
for n in ch {
  print("r\${n}")
}
a.await()
b.await()
`, null],
  "tasks that share a channel with room": [`
ch: Channel<String> = Channel.bounded(2)
fn put(name: String) Task<Void> {
  Task.spawn(fn() {
    for i in 1..5 {
      _ := ch.send("\${name}\${i}")
    }
  })
}
a := put("A")
b := put("B")
for _ in 0..8 {
  print(ch.recv().unwrap())
}
a.await()
b.await()
`, null],
  "a task that starts and awaits others": [`
fn count(n: Int) Int {
  print("\${n}")
  if n == 0 {
    return 0
  }
  a := Task.spawn(fn() { count(n - 1) })
  b := Task.spawn(fn() {
    Task.yield()
    print("b\${n}")
    1
  })
  a.await() + b.await()
}
print(" \${count(4)}")
`, null],
};

for (const [name, [source, expected]] of Object.entries(orders)) {
  test(`the order does not depend on the clock: ${name}`, async () => {
    const wasm = await compile({ source });
    const wanted = expected ?? await output(wasm, eventLoop(never));
    const dues = [never, always, (n) => n % 2 === 0, (n) => n % 2 === 1, (n) => n % 3 === 0, (n) => n === 0, (n) => n === 1, (n) => n === 4];
    for (const isDue of dues) {
      assert.equal(await output(wasm, eventLoop(isDue)), wanted, String(isDue));
    }
    assert.equal(await output(wasm), wanted);
  });
}

// Ways to keep tasks running without a pause. \`step\` ends the round of the top level.
const busy = {
  "yields": ["", "Task.yield()"],
  "a channel": [`
there: Channel<Bool> = Channel.new()
_ := Task.spawn(fn() { for there.send(true).is_ok() {} })
`, "_ := there.recv()", "there.close()"],
  // Writes to a client that takes everything are like this.
  "calls of the host that are done at once": ["", "_ := stdin.read_chunk(1)"],
};

for (const [name, [before, step, after = ""]] of Object.entries(busy)) {
  // The limit is a number of steps, far above what this takes, so that a loop without a turn ends as a failed test.
  const program = (wait) => `
use @std.io.stdin
use @std.time
came := Cell.new(false)
_ := Task.spawn(fn() {
  ${wait}
  came.set(true)
})
${before}
steps := 0
for !came.get() and steps < 2000000 {
  ${step}
  steps = .inc()
}
${after}
println("\${came.get()}")
`;
  for (const [what, wait] of [["a timer", "time.sleep(1)"], ["input", "_ := stdin.read_chunk(2)"]]) {
    test(`${what} gets its chance while tasks run on through ${name}`, async () => {
      const wasm = await compile({ source: program(wait) });
      assert.equal(await output(wasm, eventLoop(always)), "true\n");
      assert.equal(await output(wasm), "true\n");
    });
  }
}

test("a pause for the event loop is neither the end nor a deadlock, and hides none", async () => {
  const blocked = await compile({ source: `
ch: Channel<Int> = Channel.new()
_ := Task.spawn(fn() {
  Task.yield()
  print("a")
  _ := ch.recv()
})
Task.yield()
print("b")
` });
  const ends = await compile({ source: `
_ := Task.spawn(fn() {
  for _ in 0..5 { Task.yield() }
  print("late")
})
` });
  for (const isDue of [never, always]) {
    let text = "";
    const write = (chunk) => { text += chunk; return true; };
    await assert.rejects(run(blocked, write, eventLoop(isDue)), /task deadlock/);
    assert.match(text, /^ba/);
    assert.equal(await output(ends, eventLoop(isDue)), "late");
  }
});
