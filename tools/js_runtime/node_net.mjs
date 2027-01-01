// TCP connections for programs that Node or Deno runs: the part of the host adapter that @std.net uses.
// node_host.mjs loads this when a program first wants a connection.
//
// What it does has to look the same as tools/native/twinkle_net.c. A listener or a connection is
// a number, which is never given out twice. A failure is "closed", "timeout", the name of an error of the system
// such as "ECONNREFUSED", or a text if there is no name for it.

import { lookup } from "node:dns";
import { connect, createServer } from "node:net";

// setTimeout takes no more than this. It is 24 days, and whoever waits longer waits without a limit.
const LONGEST_TIMEOUT = 2 ** 31 - 1;

// How many connections may wait until the program accepts them: as many as it asks the system for natively (`listen` in
// tools/native/twinkle_net.c). There they stay with the system, which says what happens to more. Node cannot leave them there: it takes each one as soon
// as it comes, and can only stop that by giving up the port. So here the next one is closed at once.
const MOST_WAITING = 511;

const nothing = new Uint8Array(0);

// Of a socket that is open or was. ECANCELED is no answer of the system: it is what a write gets that still waited when the
// connection was closed or broke, and only this write may know of it so far.
const wordFor = (e) => (typeof e?.code === "string" && !e.code.startsWith("ERR_") && e.code !== "ECANCELED" ? e.code : "closed");
// Of one that never was.
const reasonFor = (e) => (typeof e?.code === "string" && !e.code.startsWith("ERR_") ? e.code : e?.message || String(e));

// Node leaves out IPv6 addresses here if the machine has only its own one, as in many containers, but not when it listens. So
// "localhost" would be another address for who connects than for who listens.
const allAddresses = (host, options, done) => lookup(host, { ...options, hints: 0 }, done);

/** Calls that wait for the same thing, in the order in which they get their turn. */
class Line {
  waiting = [];

  /** Ends with the value for `settle`, or calls `late` when the time is over. */
  wait(ms, late, more) {
    return new Promise((resolve) => {
      const call = { ...more, resolve, timer: undefined };
      if (ms <= LONGEST_TIMEOUT) {
        call.timer = setTimeout(() => {
          // This process may have been busy until now. So it first looks whether something came in the meantime.
          call.timer = setImmediate(() => late(call));
          call.isImmediate = true;
        }, Math.max(0, ms));
      }
      this.waiting.push(call);
    });
  }

  /** Lets the call go on. Does nothing if it did already. */
  settle(call, value) {
    const at = this.waiting.indexOf(call);
    if (at < 0) return;
    this.waiting.splice(at, 1);
    this.stopTimer(call);
    call.resolve(value);
  }

  settleAll(value) {
    while (this.waiting.length > 0) this.settle(this.waiting[0], value);
  }

  /** Nobody of them goes on, since the program has ended. */
  forget() {
    for (const call of this.waiting) this.stopTimer(call);
    this.waiting = [];
  }

  stopTimer(call) {
    if (call.isImmediate) clearImmediate(call.timer);
    else clearTimeout(call.timer);
  }
}

class Connection {
  readers = new Line();
  writers = new Line();
  error = undefined;

  constructor(socket) {
    this.socket = socket;
    socket.on("readable", () => this.serve());
    socket.on("end", () => this.serve());
    socket.on("error", (e) => { this.error ??= e; });
    socket.on("close", () => this.serve());
  }

  // What a read gives, or undefined if it has to wait.
  take(max) {
    const { socket } = this;
    if (socket.readableLength > 0) {
      const bytes = socket.read(Math.min(max, socket.readableLength));
      if (bytes) return bytes;
    }
    if (this.error) return wordFor(this.error);
    if (socket.readableEnded) return nothing;
    if (socket.destroyed) return "closed";
    // The event "end" comes only after somebody wanted to read.
    socket.read(0);
    return undefined;
  }

  serve() {
    const { waiting } = this.readers;
    while (waiting.length > 0) {
      const taken = this.take(waiting[0].max);
      if (taken === undefined) return;
      this.readers.settle(waiting[0], taken);
    }
  }

  read(max, ms) {
    const result = this.readers.wait(ms, (call) => this.readers.settle(call, "timeout"), { max });
    this.serve();
    return result;
  }

  write(bytes, ms, close) {
    const { socket, writers } = this;
    if (this.error || socket.destroyed) return this.error ? wordFor(this.error) : "closed";
    if (bytes.length === 0) return "";
    const result = writers.wait(ms, (call) => {
      // Nobody can tell how much the other side got, so nobody can go on with it.
      writers.settle(call, "timeout");
      close();
    });
    const call = writers.waiting.at(-1);
    // Node writes in the order of the calls, and tells when the system has all bytes of one.
    socket.write(bytes, (e) => writers.settle(call, e ? wordFor(this.error ?? e) : ""));
    return result;
  }

  close() {
    // Whoever waits goes on: Node gives up each write (see `wordFor`), and readers get the event "close".
    this.socket.destroy();
  }

  abandon() {
    this.readers.forget();
    this.writers.forget();
    this.socket.destroy();
  }
}

class Listener {
  acceptors = new Line();
  arrived = []; // connections that nobody has accepted yet

  constructor(server) {
    this.server = server;
    this.port = server.address().port;
    server.on("connection", (socket) => {
      if (this.arrived.length >= MOST_WAITING) {
        // With a reset, so that the client gets an error and not the end of an empty answer.
        socket.on("error", () => {});
        socket.resetAndDestroy();
        return;
      }
      this.arrived.push(new Connection(socket));
      this.serve();
    });
    // For example too many open files. It goes on when there are fewer.
    server.on("error", () => {});
  }

  serve() {
    while (this.arrived.length > 0 && this.acceptors.waiting.length > 0) {
      this.acceptors.settle(this.acceptors.waiting[0], this.arrived.shift());
    }
  }

  accept() {
    const result = this.acceptors.wait(Infinity);
    this.serve();
    return result;
  }

  close() {
    this.server.close();
    for (const connection of this.arrived) connection.close();
    this.arrived = [];
    this.acceptors.settleAll(undefined);
  }

  abandon() {
    this.acceptors.forget();
    this.close();
  }
}

/** All that one program has open. */
class Net {
  open = new Map();
  starting = new Set(); // what gives up a listener or a connection that is not open yet
  last = 0;

  add(opened) {
    this.open.set(++this.last, opened);
    return this.last;
  }

  /** The number, or an object with the `failure`. */
  listen(host, port) {
    return new Promise((resolve) => {
      const failed = (e) => {
        this.starting.delete(giveUp);
        resolve({ failure: reasonFor(e) });
      };
      const server = createServer({ allowHalfOpen: true, noDelay: true });
      const giveUp = () => server.close();
      this.starting.add(giveUp);
      server.once("error", failed);
      server.once("listening", () => {
        server.off("error", failed);
        this.starting.delete(giveUp);
        resolve(this.add(new Listener(server)));
      });
      try {
        server.listen({ host, port });
      } catch (e) {
        failed(e);
      }
    });
  }

  port(id) {
    return this.open.get(id)?.port ?? 0;
  }

  /** The number, or 0 when the listener is stopped. */
  async accept(id) {
    const listener = this.open.get(id);
    if (!(listener instanceof Listener)) return 0;
    const connection = await listener.accept();
    return connection ? this.add(connection) : 0;
  }

  connect(host, port, ms) {
    return new Promise((resolve) => {
      let timer;
      let socket;
      const giveUp = () => {
        clearTimeout(timer);
        socket.destroy();
      };
      const settle = (result) => {
        clearTimeout(timer);
        this.starting.delete(giveUp);
        resolve(result);
      };
      const failed = (e) => settle({ failure: e?.code === "ETIMEDOUT" ? "timeout" : reasonFor(e) });
      try {
        socket = connect({ host, port, lookup: allAddresses, allowHalfOpen: true, noDelay: true });
      } catch (e) {
        failed(e);
        return;
      }
      this.starting.add(giveUp);
      socket.once("error", failed);
      const connected = () => {
        const connection = new Connection(socket);
        socket.off("error", failed);
        settle(this.add(connection));
      };
      socket.once("connect", connected);
      if (ms <= LONGEST_TIMEOUT) {
        const late = () => {
          if (!socket.connecting) return;
          socket.off("connect", connected);
          socket.destroy();
          settle({ failure: "timeout" });
        };
        timer = setTimeout(() => setImmediate(late), Math.max(0, ms));
      }
    });
  }

  /** The bytes, or the word for a failure. */
  async read(id, max, ms) {
    const connection = this.open.get(id);
    return connection instanceof Connection ? connection.read(max, ms) : "closed";
  }

  /** "", or the word for a failure. */
  async write(id, bytes, ms) {
    const connection = this.open.get(id);
    return connection instanceof Connection ? connection.write(bytes, ms, () => this.close(id)) : "closed";
  }

  close(id) {
    const opened = this.open.get(id);
    this.open.delete(id);
    opened?.close();
  }

  /** The program has ended, but this process may go on. */
  end() {
    for (const giveUp of this.starting) giveUp();
    this.starting.clear();
    for (const opened of this.open.values()) opened.abandon();
    this.open.clear();
  }
}

export const openNet = () => new Net();
