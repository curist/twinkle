// Connects clients to a program that accepts nobody, for waiting_clients.test.mjs, in Node and in Deno.
//
// Nothing here depends on time. The clients come one after the other, and one that may not wait hears that.

import { connect } from "node:net";
import { setImmediate } from "node:timers/promises";

const MOST = 511;
const FOREVER = Number.MAX_SAFE_INTEGER;

// One without a name only listens. So it gets the same error each time, and not that of a write that comes too late.
async function client(port, name) {
  const socket = connect(port, "127.0.0.1");
  socket.ending = new Promise((resolve) => {
    socket.on("end", () => resolve("the end"));
    socket.on("error", (e) => resolve(e.code));
  });
  // The error can come before it knows that it was connected.
  await Promise.race([new Promise((resolve) => socket.once("connect", resolve)), socket.ending]);
  if (name !== undefined) socket.write(`${name}.`);
  socket.resume();
  return socket;
}

/** What is wrong with the connections of `openNet`, or undefined. */
export async function problemOf(openNet) {
  const net = openNet();
  const clients = [];
  const listener = await net.listen("127.0.0.1", 0);
  const add = async (name) => {
    clients.push(await client(net.port(listener), name));
    return clients.at(-1);
  };
  const nextName = async () => {
    const connection = await net.accept(listener);
    let name = "";
    while (!name.endsWith(".")) name += new TextDecoder().decode(await net.read(connection, 100, FOREVER));
    return name.slice(0, -1);
  };
  try {
    for (let i = 0; i < MOST; i++) await add(`${i}`);
    for (const late of ["late", "later"]) {
      let ending;
      (await add()).ending.then((how) => { ending = how; });
      // Either of the two happens.
      while (!ending) {
        if (net.open.get(listener).arrived.length > MOST) return `${late} waits as well`;
        await setImmediate();
      }
      if (ending !== "ECONNRESET") return `${late} got ${ending}`;
    }
    for (const wanted of ["0", "1"]) {
      const name = await nextName();
      if (name !== wanted) return `${name} was accepted in place of ${wanted}`;
    }
    // Now there is room for two again, and they come last.
    await add("new");
    await add("newer");
    for (const wanted of [...Array.from({ length: MOST - 2 }, (_, i) => `${i + 2}`), "new", "newer"]) {
      const name = await nextName();
      if (name !== wanted) return `${name} was accepted in place of ${wanted}`;
    }
    // Nobody is left.
    const accepting = net.accept(listener);
    net.close(listener);
    return (await accepting) === 0 ? undefined : "an accept goes on after the listener was closed";
  } finally {
    net.end();
    for (const socket of clients) socket.destroy();
  }
}
