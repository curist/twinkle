// The host part of `@std.http.client`: which calls are open, that `fetch` is told when one ends, and that nobody waits for longer.
// http_client.test.mjs runs this with Node and with Deno before anything else.
//
// A mistake here must not become a test that waits forever. So no test waits for a call itself, but for `soon`, time passes only when a test
// says so, and a test looks at what `fetch` was told before it waits for a server to see what `fetch` did.

import { test } from "node:test";
import assert from "node:assert/strict";
import { createServer } from "node:http";
import { once } from "node:events";
import { openHttp } from "./http_client.mjs";

// So long that there is no timer for it.
const EVER = 2 ** 40;
const nothing = new Uint8Array(0);

// What a call gives when nothing outside has to happen any more. It has some rounds of the event loop for that.
const soon = async (promise) => {
  let result = "it still waits";
  promise.then((value) => { result = value; });
  for (let i = 0; i < 10; i++) await new Promise(setImmediate);
  return result;
};

// ── With a stand-in for `fetch` ────────────────────────────────────────

// Answers with these pieces, or says nothing for "http://silent/". After the last piece it says nothing either, unless that is `null`. It
// gives errors when it is told that a call ended, as `fetch` does.
const standIn = (...pieces) => {
  const signals = [];
  const silence = (signal) => new Promise((_, reject) => signal.addEventListener("abort", () => reject(signal.reason)));
  const calls = openHttp(async (url, { signal }) => {
    signals.push(signal);
    if (url === "http://silent/") return silence(signal);
    const read = async () => {
      if (pieces.length === 0) return silence(signal);
      const piece = pieces.shift();
      return piece === null ? { done: true } : { done: false, value: Uint8Array.from(piece) };
    };
    return { status: 200, headers: new Headers(), body: { getReader: () => ({ read }) } };
  });
  return {
    calls,
    open: (url = "http://there/", ms = EVER) => calls.open("GET", url, [], nothing, ms),
    // All calls ended, and `fetch` knows it.
    assertOver: () => {
      assert.equal(calls.count(), 0, "a call is still open");
      assert.deepEqual(signals.map((signal) => signal.aborted), signals.map(() => true), "fetch was not told");
    },
  };
};

// Timers that go off when the test says so.
const timers = (t) => {
  const waiting = new Map();
  let last = 0;
  // Without `t.mock`, which Deno does not have for globals.
  const { setTimeout, clearTimeout } = globalThis;
  t.after(() => Object.assign(globalThis, { setTimeout, clearTimeout }));
  globalThis.setTimeout = (f, ms) => {
    waiting.set(++last, { f, ms });
    return last;
  };
  globalThis.clearTimeout = (id) => waiting.delete(id);
  return {
    limits: () => [...waiting.values()].map(({ ms }) => ms),
    goOff: () => {
      const all = [...waiting.values()];
      waiting.clear();
      for (const { f } of all) f();
    },
  };
};

const opened = async (answer) => {
  const [what, id] = await soon(answer);
  assert.equal(what, "answer");
  return Number(id);
};

test("a time limit ends a call without an answer", async (t) => {
  const time = timers(t);
  const { open, assertOver } = standIn();
  const waits = open("http://silent/", 20);
  assert.deepEqual(time.limits(), [20]);
  time.goOff();
  assert.equal(await soon(waits), "it still waits", "it has to look once more");
  time.goOff();
  assert.deepEqual(await soon(waits), ["timeout"]);
  assertOver();
});

test("a time limit ends a call in its answer", async (t) => {
  const time = timers(t);
  const { calls, open, assertOver } = standIn([1]);
  const id = await opened(open("http://there/", 20));
  assert.deepEqual([...await soon(calls.read(id, 30))], [1]);
  assert.deepEqual(time.limits(), [], "a timer is left");
  const waits = calls.read(id, 40);
  assert.deepEqual(time.limits(), [40]);
  time.goOff();
  time.goOff();
  assert.equal(await soon(waits), "timeout");
  assert.equal(await soon(calls.read(id, 50)), "the reply is closed");
  assert.deepEqual(time.limits(), []);
  assertOver();
});

test("what came while this process was busy is no timeout", async (t) => {
  const time = timers(t);
  const { calls, open } = standIn([1], [2]);
  const id = await opened(open());
  const waits = calls.read(id, 20);
  time.goOff();
  assert.deepEqual([...await soon(waits)], [1]);
  time.goOff();
  assert.deepEqual([...await soon(calls.read(id, EVER))], [2]);
  assert.equal(calls.count(), 1);
});

test("a limit that is longer than any timer is none", async (t) => {
  const time = timers(t);
  const { calls, open } = standIn();
  const id = await opened(open());
  calls.read(id, 2 ** 31);
  assert.deepEqual(time.limits(), []);
});

test("a call is closed, also while somebody reads", async () => {
  const { calls, open, assertOver } = standIn([1]);
  const id = await opened(open());
  await soon(calls.read(id, EVER));
  const reads = calls.read(id, EVER);
  assert.equal(calls.count(), 1);
  calls.close(id);
  assert.equal(await soon(reads), "the reply is closed");
  assert.equal(await soon(calls.read(id, EVER)), "the reply is closed");
  assertOver();
});

test("at the end of a program all calls end, and nothing in it goes on", async (t) => {
  const time = timers(t);
  const { calls, open, assertOver } = standIn();
  const id = await opened(open());
  const reads = calls.read(id, 20);
  const waits = open("http://silent/", 20);
  assert.equal(calls.count(), 2);
  calls.end();
  assert.equal(await soon(reads), "it still waits");
  assert.equal(await soon(waits), "it still waits");
  assert.deepEqual(time.limits(), [], "a timer keeps the process from ending");
  assertOver();
});

test("an empty piece is not the end", async () => {
  const { calls, open, assertOver } = standIn([], [1, 2], [], [], [3], null);
  const id = await opened(open());
  assert.deepEqual([...await soon(calls.read(id, EVER))], [1, 2]);
  assert.deepEqual([...await soon(calls.read(id, EVER))], [3]);
  assert.equal(calls.count(), 1);
  assert.deepEqual([...await soon(calls.read(id, EVER))], []);
  assertOver();
});

test("a reason without what is around it", async () => {
  const unknown = "dns error: failed to lookup address information: nodename nor servname provided, or not known";
  for (const [cause, want] of [
    [{ message: `error sending request for url (http://nobody.invalid/x?key=secret): client error (Connect): ${unknown}` }, unknown],
    [{ message: "error sending request from 127.0.0.1:5 for http://127.0.0.1:6/ (127.0.0.1:6): client error (SendRequest): it broke" }, "it broke"],
    [{ message: "error sending request for url (http://there/): it broke" }, "it broke"],
    [{ message: "getaddrinfo ENOTFOUND nobody.invalid", code: "ENOTFOUND" }, "getaddrinfo ENOTFOUND nobody.invalid"],
    [{ message: "80FF:error:0A00010B:SSL routines:x:wrong version number:ssl/x.c:71:\n", reason: "wrong version number" }, "wrong version number"],
    [{ message: "", code: "ECONNREFUSED" }, "ECONNREFUSED"],
    [undefined, "fetch failed"],
  ]) {
    const calls = openHttp(async () => { throw new TypeError("fetch failed", { cause }); });
    assert.deepEqual(await soon(calls.open("GET", "http://there/", [], nothing, EVER)), ["failed", want]);
    assert.equal(calls.count(), 0);
  }
});

// ── With the real one ──────────────────────────────────────────────────

test("the server sees that a call ended", async () => {
  const gone = [];
  const server = createServer((request, response) => {
    gone.push(once(response, "close"));
    if (request.url !== "/silent") response.writeHead(200).write("a");
  });
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  const url = `http://127.0.0.1:${server.address().port}`;
  const signals = [];
  const calls = openHttp((address, init) => {
    signals.push(init.signal);
    return fetch(address, init);
  });
  try {
    const [, id] = await calls.open("GET", `${url}/`, [], nothing, EVER);
    const asked = once(server, "request");
    calls.open("GET", `${url}/silent`, [], nothing, EVER);
    await asked;
    calls.close(Number(id));
    calls.end();
    // If `fetch` was told, the rest is its work.
    assert.deepEqual(signals.map((signal) => signal.aborted), [true, true]);
    await Promise.all(gone);
  } finally {
    server.closeAllConnections();
    server.close();
  }
});
