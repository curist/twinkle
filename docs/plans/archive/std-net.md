# TCP connections: `@std.net`

**Status:** done. The module is in `boot/stdlib/net.tw`, and [web.md](../../design/web.md) has what it showed for the server.

**Goal:** the module that [web.md](../../design/web.md#connections-stdnet) describes, the same on Wasm and in native programs, and a tiny HTTP server on top of it in
`examples/web/hello_net.tw` that shows whether the interface is enough. Not here: `@std.http`, routes, HTML, TLS, signals.

## Host functions

Few, and with as little meaning as possible. What an error is called and what is refused before asking the system is in `net.tw`, once for both backends.

| Function | Gives |
| --- | --- |
| `net_listen(host, port) String!String` | The number of a listener as text, or the word for a failure |
| `net_port(id) Int` | The port that the listener has |
| `net_accept(id) Int` | The number of a connection, or 0 once stopped |
| `net_stop(id) Void` | |
| `net_connect(host, port, ms) String!String` | As `net_listen` |
| `net_read(id, max, ms) Vector<Byte>!String` | |
| `net_write(id, bytes, ms) String` | `""`, or the word for a failure |
| `net_close(id) Void` | |

- **A listener or a connection is a number** that is never given out twice. So a `Conn` that is closed never means another one, as a reused number of the system would.
- **Words for failures** are those of the system (`ECONNREFUSED`), which JavaScript and C both have, and `timeout` and `closed`.
- `accept`, `connect`, `read`, `write` and `listen` let other tasks go on, always, also when they have their answer at once. Otherwise a connection that always
  has more to read would keep all others from their turn, and the order would differ between the backends.

## Steps

1. **Native waiting in a file of its own.** `twinkle_wait.c` gets what `twinkle_tasks.c` knows of time and input. A task waits for a time, for a file number to be ready, or for both. `poll` for all
   of them, one mechanism. The scheduler keeps two calls: is anybody waiting, and wake whoever is next.
2. **Native sockets** in `twinkle_net.c`, which only programs with `@std.net` contain, and the looking up of names in a thread that knows nothing of tasks and objects.
3. **Wasm:** `node_net.mjs`, loaded when a program first uses a socket. A host without sockets gives an `Err` that says so.
4. `boot/stdlib/net.tw`, `--allow-net` for the standalone `twk`.
5. The server in `examples/web`, with tests of its parts and through a socket.
6. Documentation, and what the design of `@std.http` has to know.

## Tests

- One suite for both backends, in `boot/tests/suites`: `twk test` runs it on Wasm, and `suite_check.py` natively, with collections too.
- One program in `tools/native/programs`, compared between the backends, with all builds and a collection at every allocation.
- What only one side has (no signal `SIGPIPE`, closed on exec, too many open files, a name that takes long to look up, leftover sockets at the end of an embedded program) in checks of their own.
- Mistakes put in on purpose, in C and in JavaScript, each of which the tests have to notice.
- All of it on Linux in a container, for both processors.
- Nothing waits for a time that has to be long enough. A timeout is tested with a peer that stays silent until the timeout has come.

## Decisions

The author can still want something else.

1. **Two readers of one connection** take turns, in the order in which they called, like receivers of a channel. Writers too, and what one `write` sends stays in one piece.
2. **A `Conn` that nobody holds any more** stays open until the program ends. JavaScript could only tell with a `FinalizationRegistry`, and when is up to the collector.
3. **A `write` that times out** has sent nobody knows how much. The connection is of no use then, so it is closed.
4. **Closing while the client still sends** makes the system drop what we sent last, on every system. A server that answers before it has read everything needs a way around it.
5. **`SIGINT` and `SIGTERM`** as the end of `accept` belong to the server, later.

## What it costs

- **Waiting:** each time that no task can go on, `poll` gets every connection that somebody waits for. One message there and back takes two such calls, or three when
  the connection was silent before. So with 1000 silent connections the system looks at about 2500 entries for each message, and with 10 at 25. `kqueue` or `epoll`
  would make that independent of the number, and is worth it for servers with more than some hundred connections that stay open. It would change only `twinkle_wait.c`.
  `tools/native/net_bench.py` measures it.
- **Bytes on Wasm:** one copy in JavaScript and about ten Wasm instructions for each byte, in each direction.
- **Programs without the module** contain nothing of it. Those that sleep or read input are about a kilobyte larger, because there is one way to wait for everything.
