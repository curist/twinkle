# Serving the Web

**Status:** all modules are implemented. `@std.http.client` is for programs that run as Wasm for now, and signals do not stop the server yet.
[API.md](../API.md) describes what is there.

How a Twinkle program serves and calls HTTP, and how a web app is put together on top.
It consists of small modules that ship with `twk`:

| Module | What it is | What it knows of the others |
|---|---|---|
| `@std.net` | TCP connections | Nothing |
| `@std.http` | Request, response, and a server | `@std.net`, JSON |
| `@std.http.client` | Calls to other servers | The types of `@std.http` |
| `@std.http.router` | A list of routes that becomes a `Handler` | The types of `@std.http` |
| `@std.html` | HTML as values | Nothing; it renders to a `String` |
| `@std.json` | JSON values, parsing and decoding | Nothing |

Only `@std.net` and the client touch the host. The rest is Twinkle, and the same on Wasm and
in native programs, see [Two backends](#two-backends).

A proof app in `examples/web/` uses all of them. None may need a private hook into another:
anybody can write a router or an HTML library of their own that fits as well.

## Why

A language is expected to have an answer to "how do you serve the web?". The answer should
be useful out of the box, and feel as light as `fennel-webapp`, an earlier Fennel and redbean
starter, with a firmer contract underneath. That contract comes from Clojure's Ring: an app is
a function from a request to a response.

`fennel-webapp` has Ring's middleware shape but not its contract: what a handler returns
means different things on different routes, middleware writes to the socket directly, and
all requests share one mutable context. As a result an API handler cannot return a 404 in
the normal way, CORS preflight gets a 405, and a page title can leak into the next request
on a connection. The rules below exclude all three.

## Principles

**What a function uses is in its arguments. What it produces, it returns.**

* There is no current request, shared context, container, or implicit scope.
* Handlers return a `Response`. Only the server touches the socket.
* Every module is plain data and plain functions, useful without the rest. See
  [stdlib.md](stdlib.md) for the rule behind this.

## Goals and non-goals

Goals:

* Hello world in a few lines.
* A handler can be tested by calling it, without a server or mocks.
* A forgotten dependency is a compile error.
* A handler can call other services, and its test can replace them.
* Streaming, including server-sent events (SSE), works from the first version.

Not in the first version: WebSockets, HTTP/2, handler timeouts
(tasks cannot be cancelled yet, see
[task-channel-api-maturation.md](../plans/task-channel-api-maturation.md)), Unix sockets, UDP,
streaming request bodies, multipart uploads, live reload, routing by file, and running on several cores. An app as one executable comes with the
native backend and is no work of its own here.

Not wanted at all: [TLS in the server](#behind-a-proxy), a dependency-injection container, middleware registration, HTML builder
blocks with an implicit receiver, and new syntax for HTML.

## The core: `@std.http`

```tw fragment
pub type Method = { Get, Head, Post, Put, Patch, Delete, Options, Other(String) }
pub opaque type Headers

pub type Request = .{
  method: Method,
  path: String,              // as sent, without the query
  query: String,             // as sent, without the "?"
  headers: Headers,
  body: Vector<Byte>,
}

pub type Body = {
  Empty,
  Bytes(Vector<Byte>),
  Stream(fn(Channel<Vector<Byte>>) Void),
}

pub type Response = .{ status: Status, headers: Headers, body: Body }

pub type Handler = fn(Request) Response
```

* **A status is an enum** with a number behind it, see below.
* **Headers are a list with a type of its own**, because `Set-Cookie` may occur several times, and because a `Vector` could not have methods for
  this: `req.headers.get("Host")`, `.all(name)`, `.set(name, value)`, `.add(name, value)`, `.remove(name)`. Names are compared without regard to case.
* **Request bodies are read in full** before the handler runs, up to a limit. A larger body
  gets a 413 and the handler does not run. A body is therefore a value: reading it twice is
  fine.
* `Request` and `Response` are transparent, so that tests can inspect them, and have methods that change them in a chain.

### Status codes

```tw fragment
pub type Status = { Ok, Created, NoContent, SeeOther, BadRequest, NotFound, ..., Other(Int) }

pub fn to_int(s: Status) Int            // .NotFound is 404
pub fn from_int(n: Int) Status          // 404 is .NotFound, 799 is .Other(799)
pub fn to_string(s: Status) String      // "404 Not Found"
pub fn eq(a: Status, b: Status) Bool    // by the number
```

* **Every registered code has a name**, so nobody has to know which ones we chose. `Other` is for the rest: servers send codes that no list has, and a client must not
  fail on them. `Method` works the same way.
* **`eq` compares numbers**, so `Status.Other(404) == .NotFound`. A `case` looks at the variant instead. What comes from the network is therefore always made with `from_int`,
  and never has a known code in `Other`.
* `.Ok` does not get mixed up with that of `Result`: the expected type decides.
* Groups are methods: `is_success`, `is_redirect`, `is_client_error`, `is_server_error`.
* An enum of Twinkle has no numbers of its own as in C. Two functions with a `case` do the same, and need nothing new in the language.

### Modules

`Request` and `Response` both want methods such as `.with_header(name, value)`, and a module can have
only one function of a name. Each type therefore has a module of its own, and `@std.http`
passes the types on:

| Module | Holds |
|---|---|
| `@std.http` | `Handler`, the constructors, `serve`, and the types under their own names |
| `@std.http.request`, `@std.http.response`, `@std.http.status` | The types with their methods |
| `@std.http.method`, `@std.http.headers` | The same for `Method` and `Headers` |
| `@std.http.client` | Calling other servers |
| `@std.http.router` | Routes |
| `@std.http.params` | `Params`: names with their values, from a route, a query or a form |
| `@std.http.parser` | From bytes to requests, for the server |

Methods work wherever a value is, so a small program imports only `@std.http`.

### Helpers

Constructors return an ordinary `Response`, which methods then refine:

```tw fragment
http.text("not found").with_status(.NotFound)
http.html(page.render())
http.json(value)
http.redirect("/users/7")        // 303
http.stream("text/event-stream", fn(out) { ... })
```

| On `Response` | |
|---|---|
| `.with_status(status)` | Replace the status |
| `.with_header(name, value)` | Replace every header of that name |
| `.add_header(name, value)` | Add one, keeping others of that name |
| `.body_text() String?` | Body as UTF-8; `.None` for a stream |
| `.body_json() Result<Json, String>` | Body as JSON; `.Err` for a stream |

| On `Request` | |
|---|---|
| `.with_header(name, value)`, `.add_header(name, value)` | As on `Response` |
| `.with_body(bytes)`, `.with_json(value)`, `.with_form(pairs)` | For tests: the body, with the `Content-Type` that belongs to it |
| `.segments() Vector<String>?` | Path split at `/`, then percent-decoded; `.None` if malformed |
| `.param(name) String?` | First value of a decoded query parameter |
| `.params() Params?` | The whole query; `.None` if a part of it cannot be decoded |
| `.body_text() String?` | Body as UTF-8 |
| `.form() Params?` | URL-encoded form |
| `.body_json() Result<Json, String>` | Body as JSON |

A method may not share the name of a field, hence `with_status` rather than `status`.

`Params` has `.get(name)` for the first value of a name, `.all(name)` for all, as the checkboxes of a form need it, and `.to_vector()`.

`request.new(.Get, "/users?page=2")` makes a request for a test, and `request.new(.Post, "/users").with_form([("name", "Ada")])` one with a form. `/` has the segments `[]`, and `/a/` has `["a", ""]`, so a `/` at the end makes another path.
Neither `form` nor `body_json` looks at `Content-Type`.

### Serving

```tw fragment
pub type Options = .{ host: String, port: Int, max_body: Int, max_connections: Int }
pub type ServeError = { AddressInUse, PermissionDenied, Other(String) }

pub fn to_string(e: ServeError) String  // for messages
pub fn on_port(port: Int) Options       // 127.0.0.1, 1 MiB, 1000
pub fn serve(app: Handler, options: Options) Result<Void, ServeError>
```

```tw fragment
use @std.http

case http.serve(fn(req) { http.text("hello ${req.path}") }, http.on_port(8080)) {
  .Ok(_) => {},
  .Err(e) => error("cannot serve: ${e}"),
}
```

`serve` returns `.Err` if it cannot listen. `start(app, options)` does not wait, and gives a `Server` with `port`, `stop` and `wait`: for tests, which want
any free port and an end, and for programs that do more than serve.

A server that stops accepts nobody, wakes all connections that wait for a client, cuts open streams, and gives running handlers and producers 10 seconds to finish:

* If all finish, `serve` returns `.Ok`, and the program can close its dependencies.
* If not, the server says so on stderr and ends the process with exit code 1. Tasks cannot be
  cancelled, so returning would leave handlers running on closed dependencies. `wait` returns `.StillRunning` with their number instead and leaves the rest to the program.

**Nothing stops `serve` yet.** SIGINT and SIGTERM end the process at once, as they do for any program. The plan is that the first one calls `stop`, and a second one ends the process, see
[Signals](#signals).

### Signals

Not built. A program needs to hear of a signal in a task, and that is all: `proc.on_stop() Channel<Void>`, say, which gets a value at the first SIGINT or SIGTERM. From the
first call on, one signal no longer ends the program, and the second does. `serve` has a task that waits for it and calls `stop`.

| | Needs |
|---|---|
| Wasm | `process.on("SIGINT")` and `"SIGTERM"` in Node and `Deno.addSignalListener` or the same through `node:process`, which wake a task that waits in the host. Such a wait must not keep the program alive: one that is otherwise done has to end |
| Native | A handler that writes a byte into a pipe, and a task that waits for the pipe in `twinkle_wait.c` as for a connection. The same rule for the end of the program, and the default action again after the first signal |
| Both | The search for a deadlock must know such a task: it can still be woken, but only from outside |

## The client: `@std.http.client`

It works on Wasm. Native programs get it [together with TLS](#the-native-client).

A call is a value that is built in a chain, like a response, and sent at the end:

```tw fragment
use @std.http.client
use @std.http.client.{ClientError, Send}

type User = .{ name: String }

user := json.field("name", json.string()).map(fn(name) { User.{ name } })

fn find_user(id: Int) User!String {
  res := try client.get("https://api.example.com/users/${id}").send().map_err(client.to_string)
  if !res.status.is_success() {
    return .Err("the service says ${res.status}")
  }
  user.decode(try res.body_json())
}

fn add_user(token: String) http.Response!ClientError {
  client
    .post("https://api.example.com/users")
    .with_header("Authorization", "Bearer ${token}")
    .with_json(json.object([("name", .Str("Ada"))]))
    .with_timeout(2000)
    .send()
}
```

```tw fragment
pub type Call = .{
  method: Method,
  url: String,
  headers: Headers,
  body: Vector<Byte>,
  timeout_ms: Int,           // 30 seconds, if the program says nothing
  max_body: Int,             // 10 MiB
}

pub type ClientError = {
  BadCall(String),           // nothing was sent: the address, the method or a header is wrong
  Timeout,
  TooLarge,                  // the answer is longer than `max_body`
  Other(String),             // not reached, or the answer broke off
}
```

* `get(url)`, `post`, `put`, `patch`, `delete` and `call(method, url)` make a `Call`.
* The methods are those of `Request`, so there is nothing new to learn: `with_header`, `add_header`, `with_body`, `with_json`, `with_form`. A `Call` has three more:
  `with_param(name, value)` adds to the query and encodes it, and there are `with_timeout(ms)` and `with_max_body(bytes)`.
* `Call` is not `Request`: it has a full URL and limits, which a request that comes in has not.
* **The result is the same `Response` that handlers return**, always with an `Empty` or `Bytes` body. So `res.status`, `res.headers.get(name)`, `res.body_text()` and
  `res.body_json()` are there already.
* **A 404 or a 500 is `.Ok`.** `.Err` means that there is no complete response. One that breaks off is never a short one.
* **The time limit is for all of it**, from the look-up of the name to the last byte. When it is over, the call is cancelled. Only the calling task waits, others go on.
* Redirects are followed, at most 20. There are no retries, cookies or caches.

### A large answer

`open` instead of `send` returns when the head is there, and the program reads the rest in pieces:

```tw fragment
fn size_of(url: String) Int!ClientError {
  reply := try client.get(url).open()
  defer reply.close()
  size := 0
  for true {
    piece := try reply.read()
    if piece.is_empty() {
      break
    }
    size = size + piece.len()
  }
  .Ok(size)
}
```

```tw fragment
pub type Reply = .{
  status: Status,
  headers: Headers,
  read: fn() Vector<Byte>!ClientError,     // empty: the end, as with `@std.net`
  close: fn() Void,
}
```

* The time limit is for the head, and then for each `read`, since nobody knows how long all of it takes. `max_body` has no meaning here.
* The next piece comes only when the program asks for it, so an answer of any length needs little memory.
* This is not a `Response` with the body `Stream`. A channel can only end, and so could not say that the answer broke off.
* A `Reply` that nobody closes keeps its connection until the program ends, like a `Conn`.

### In a handler

A handler that calls out takes a `Send`, like any other dependency. The program passes `client.send`, and a test passes a function:

```tw fragment
pub type Send = fn(Call) Response!ClientError

fn weather(send: Send) Handler {
  fn(req) {
    city := req.param("city").unwrap_or("Taipei")
    case send(client.get("https://weather.example.com/now").with_param("city", city)) {
      .Ok(res) => if res.status.is_success() {
        http.text(res.body_text().unwrap_or(""))
      } else {
        http.from_status(.BadGateway)
      },
      .Err(.Timeout) => http.from_status(.GatewayTimeout),
      .Err(_) => http.from_status(.BadGateway),
    }
  }
}

app := weather(client.send)
test := weather(fn(_) { .Ok(http.text("sunny")) })
```

### The same on every host

It sends with `fetch`, which Node, Deno and browsers have. Where one of them differs from another, the library decides, so that a program sees the same:

* Only `http` and `https` are allowed, without a name and password in the address. The rest is `BadCall`. Deno would open `file:` addresses.
* A body with `GET` or `HEAD`, and the methods `CONNECT` and `TRACE`, are `BadCall`, because `fetch` refuses them. So is a line break in a header.
* Headers are UTF-8 in both directions, as in the server. `fetch` has one character for each byte.
* A `\` in an address is `BadCall`. For `fetch` it is a `/`, so the call would go to another host than it seems.
* The client decides about `Host`, `Content-Length`, `Transfer-Encoding`, `Connection`, `Keep-Alive` and `Accept-Encoding`, and leaves out what the call says about them.
* `fetch` asks for compressed answers and unpacks them, but keeps its `Content-Encoding` and `Content-Length`. The client removes them, so that a handler can pass the response on.
* After 301, 302 and 303, a `POST` goes on as `GET` without the body. After 307 and 308 it stays the same.
* `Authorization`, `Proxy-Authorization` and `Cookie` are not sent on to another server, which is one with another scheme, host or port. Other headers are, so a secret does not belong in them.

What stays different: the texts in `Other`, some ports that `fetch` refuses, and a redirect to an address with a name and a password: Deno follows it, and Node does not. In a browser there is also what
CORS forbids, its cache, and headers such as `Set-Cookie` that do not reach the program.
The client needs JSPI, like the server.

### The native client

Not built yet. Until then, a native program that sends something with the client does not compile, and the error says why. One that only hands calls to a `Send` of
its own compiles.

It will be our own HTTP on `@std.net`, with the rules of the server's parser for the answer, and with [Mbed TLS](https://github.com/Mbed-TLS/mbedtls) between the two:

* TLS is nothing that we should write ourselves.
* Mbed TLS reads and writes through functions that we give it. So a call that waits lets other tasks go on, as everything on `@std.net` does.
* It is plain C, and can be compiled into the program. So a program stays one file, on Linux too.
* libcurl was the alternative. It needs a TLS library as well, and its interface for programs that must not block is more complex. The HTTP that it brings is what we
  have already.
* There is no client without TLS before that. It would be of little use, and an address with `https` must never be asked for with `http`.

**Certificates are always verified.** There is no switch that turns this off, because such switches stay on.

Open until a trial, which comes after the work on the scheduler:

* Which version, where its source comes from, and how it is pinned.
* How much it adds to a program that uses the client. It must add nothing to others.
* Where the trusted certificates are on macOS and on Linux.

## Connections: `@std.net`

```tw fragment
pub type NetError = { AddressInUse, PermissionDenied, Refused, Closed, Timeout, Other(String) }

pub fn listen(host: String, port: Int) Result<Listener, NetError>
pub fn accept(l: Listener) Conn?                     // `.None` once stopped
pub fn stop(l: Listener) Void
pub fn port(l: Listener) Int                         // the real one, if 0 was asked for
pub fn connect(host: String, port: Int, timeout_ms: Int) Result<Conn, NetError>

pub fn read(c: Conn, max: Int, timeout_ms: Int) Result<Vector<Byte>, NetError>   // empty: ended
pub fn write(c: Conn, bytes: Vector<Byte>, timeout_ms: Int) Result<Void, NetError>
pub fn close(c: Conn) Void
```

* `Listener` and `Conn` are opaque. A module can have only one `close`, so a listener has
  `stop`.
* A call that has to wait lets other tasks go on. `write` returns when the system has
  taken all bytes, so a slow client slows down only who writes to it.
* Timeouts are part of the calls, since tasks cannot be cancelled. A server without them can
  be held up by clients that send nothing.
* Closing a connection or stopping a listener wakes a task that waits for it.
* Several tasks that read from one connection, or write to it, get their turn in the order in which they called. The bytes
  of one `write` stay together.
* A `write` that times out closes the connection, because nobody knows how much of it was sent.
* A `Conn` that nobody holds any more stays open until the program ends. When a collector notices that is luck, and JavaScript
  tells programs of it only with a `FinalizationRegistry`, so a program that forgets `close` would work on some days.
* Every limit is a number. One without an end is a large number, and 0 takes only what is there already.
* **The module exists**, in `boot/stdlib/net.tw`. What a first small server on it showed:
  * To close while the client still sends takes away the answer: the system throws away what the client has not received
    yet. A server that refuses a large body has to read on for a while before it closes, or be able to end only its own direction. This
    interface has no call for the second.
  * Parsing from the start again whenever more bytes come is simple and enough for small heads. A head that comes byte by byte costs the square of its length then, so
    `@std.http` should remember how far it has looked, and read a body as a list of pieces.
  * An `Expect: 100-continue` has to be answered before the body comes, so the parser has to be able to say "here is the head" on its own.
* `connect` is for other protocols, and will be for the HTTP client of native programs.

## How the server works

**HTTP/1.1 is written in Twinkle**, on `@std.net`. The alternative was to let the host hand
over finished requests. That is less work on Node and Deno, whose servers parse HTTP, but a
native program has no such server. It would need a second one in C that behaves the same.

One task serves one connection:

```tw fragment
for true {
  case listener.accept() {
    .Some(conn) => { Task.spawn(fn() { serve_connection(app, conn) }) },
    .None => break,           // shut down
  }
}
```

What a server needs of the host is a record of functions: connections, the clock, the log. So the tests of the server say in lists what clients do and how much time passes.

It reads a request, runs the handler, writes the response, and starts again if the client
keeps the connection open. Beyond `max_connections`, new clients wait.

**Parsing is strict**, since a lenient parser is a security problem, above all behind a proxy
that reads the same bytes differently:

* The parser is a pure function from bytes to a request, a need for more bytes, or an error.
  It is tested without sockets, with bytes split at every position, and with random input.
* A request with both `Content-Length` and `Transfer-Encoding`, with several lengths, with
  an unknown encoding, or with a space before the colon of a header gets a 400, and the
  connection is closed. So does one without exactly one `Host` in HTTP/1.1, with a line that ends
  without `\r`, with a header that is not UTF-8, or with a target that is a full URL. RFC 9112 asks servers to take
  such targets, but only proxies get them, and they would be a second name for the host.
* The request line and the headers have a size limit (431), and so has the body (413). What can be sent beside a body in chunks, extensions
  and headers after it, is left out and has the limit of the headers. A
  request that arrives too slowly gets a 408.
* Bodies come with a length or in chunks. `Expect: 100-continue` is answered, unless the body is too large or there already. Any other
  expectation gets a 417.
* The server refuses to send a header with a line break in it and answers with a 500, so
  that input in a header cannot forge others.
* A request has 20 seconds, and one more for each 1000 bytes that have come. Each read alone would not do: a client could send a byte now and then. Between two requests a client may
  be silent for 30 seconds, and it has as long for each 64 KB of an answer.
* Streams go out in chunks. To an HTTP/1.0 client, the end of the connection is their end.

**Each handler runs in a task of its own**, awaited with `try_await`. That is the only
boundary that catches a trap. A trap becomes a plain 500, and the message goes to stderr,
never to the client.

The JavaScript scheduler keeps the result of a task for the life of the program. A handler's
task must therefore return `Void` and hand its `Response` over in a `Cell`, or every body stays
in memory. Failed tasks leave a small record too, which the scheduler should drop once awaited.

**The server produces streams.** `Stream` holds a function, not a channel. The server makes
the channel, runs the function in a task, awaits it with `try_await`, and closes the channel
afterwards:

* If the producer ends or traps, the channel is closed and the response ends. After a trap
  the server cuts the connection, so that the client can tell the body is incomplete.
* If the client leaves, the server closes the channel, and the next `send` returns
  `.Err(.Closed)`. The producer should then return.
* A producer that waits for something else notices only when it next sends. An SSE producer
  should therefore send a comment line regularly.

A `Stream(Channel<...>)` body was tried and rejected: when its producer trapped, nobody
closed the channel, and the reader waited forever.

**`HEAD`** runs the handler as usual, and the server leaves out the body without starting a
stream. The server sets `Content-Length` for `Bytes` and `Empty`, but for `HEAD` only of `Bytes`: a handler may have left out what it would have sent for `GET`.

### Behind a proxy

**The server speaks plain HTTP on every backend, and has no options for certificates.** Who needs `https` puts a proxy in front of it, such as Caddy, nginx or a load
balancer. Certificates, their renewal and their keys are a job of its own. Proxies do it well, and most apps have one anyway. So TLS is only for the client.

The server needs nothing else for that:

* It listens at 127.0.0.1 unless the program says otherwise, so that only the proxy on the same machine reaches it.
* What the proxy adds, such as `X-Forwarded-Proto` and `X-Forwarded-For`, are headers like any other: `req.headers.get("X-Forwarded-Proto")`. The server itself does
  nothing with them. **Without a proxy in front, they prove nothing**, because any client can send them. The same holds for a proxy that passes on what the client
  sent, or adds to it instead of replacing it.
* `http.redirect("/")` works without the scheme and the host.
* The server closes a connection after 30 seconds of silence. A proxy that keeps connections for the next request should give them up earlier.
* Some proxies collect an answer before they pass it on, which holds up events. nginx does not for a response with the header `X-Accel-Buffering: no`.

### Limits to know about

* On Wasm all requests share one thread, so a handler that computes for a long time holds up all others. Native programs answer on all cores, so
  what handlers share is in a `Cell` that they change with `update`, or belongs to one task.
* `defer` does not run on a trap, so a handler that traps may leave a resource open.
* A client that leaves is only noticed at the next read or write.
* After a refusal the server reads on for up to 5 seconds and 16 MiB, so that the client gets the answer. It cannot end only its own direction, so a client that waits for the end of the
  connection waits that long.
* `proc.exit` in a handler does not end the server on Wasm: it is a trap to `try_await`, and
  so a 500. The backends must agree on this.

## Two backends

A native backend that generates C is under way on the branch `native-c-backend`, in
`docs/design/native-backend.md` and `docs/plans/archive/native-tasks.md` there. What a program sees
of these modules is the same on both. Only two things differ below:

| | Wasm | Native |
|---|---|---|
| `@std.net` | `node:net`, in Node and Deno | POSIX sockets and `poll` |
| Sending a `Call` | `fetch` | Not yet, see [The native client](#the-native-client) |

**On Wasm the client is not built on `@std.net`**, because `fetch` has TLS, and a browser offers nothing else.

On Wasm:

* Server and client need JSPI, so Node.js 26 with the npm package. Without it they fail with a
  clear message. In browsers there is no server.
* The standalone `twk` is built with Deno's `--allow-net`, and
  with it every program that `twk` runs can use the network. That is the same trust it has
  for files today.
* Bytes are copied between JavaScript and Twinkle. That takes about ten Wasm
  instructions for a byte in each direction, so about ten million for 1 MB.

What this asks of the native backend:

* Tasks exist there. `poll` waits for sockets to read and to write, for input and for time, in one place
  (`tools/native/twinkle_wait.c`). It gets the list of all connections that somebody waits for each time, so with thousands of idle ones
  every message costs more. `kqueue` and `epoll` do not have that cost, and would change only this file.
* Every waiting task has a stack of at least a page, 16 KB on macOS. The server uses one task
  for a connection, one for a running handler, and one for a stream.
* Looking up a host name blocks in C and would stop all tasks. `connect` leaves it to threads that do only this. The client needs the same.
* Writing to a closed connection is an error and not the signal `SIGPIPE`.
* `SIGINT` and `SIGTERM` have to reach the server as an end of `accept`. The handler of a signal can write a byte into a pipe, a task
  waits for that pipe as for a connection, and stops the listener.

The same tests run on both, through a real socket.

## Middleware and dependencies

Middleware is an ordinary function. There are two kinds, and their types tell them apart.

**It changes a request or a response** (logging, CORS): `Handler` to `Handler`.

```tw fragment
fn with_cors(next: Handler, origin: String) Handler {
  fn(req) {
    res := if req.method == .Options { http.from_status(.NoContent) } else { next(req) }
    res.with_header("Access-Control-Allow-Origin", origin)
  }
}
```

**It provides something** (a user, a session, a transaction): it takes a handler that wants
one more argument, and gives back a `Handler`.

```tw fragment
pub opaque type Admin = .{ who: String }
pub fn with_admin(next: fn(Admin, Request) Response) Handler { ... }
```

Things that live as long as the program are passed once, when the app is built:

```tw fragment
fn dashboard(users: Users) fn(Admin, Request) Response {
  fn(admin, _req) { http.text("${admin.name()} sees ${users.count()} users") }
}

app := auth.with_admin(dashboard(users))
```

`Users` is a capability record (see [traits.md](traits.md)), so a test passes a fake one.
The compiler checks all of it:

| Mistake | Result |
|---|---|
| `with_admin` left out | `expected fn(Request) Response, found fn(Admin, Request) Response` |
| `users` left out | wrong number of arguments |
| An `Admin` made outside `auth` | `Admin` is opaque |

Since only `auth` can make an `Admin`, a handler that takes one cannot run unless the check
ran. This shows that the check ran, not that it is correct.

If several such wrappers nest too deeply, write one for the app that provides a small record
of what those routes share. Do not pass one record with everything to every handler: its
signature would no longer say what it uses. The file that starts the server builds
dependencies, passes them on, and closes them.

## Routes: `@std.http.router`

A list of routes that becomes a `Handler`:

```tw fragment
app := router
  .new()
  .get("/", fn(_) { home(users) })
  .get("/api/users/:id", fn(params) { show_user(users, params) })
  .delete("/api/users/:id", fn(params) { auth.with_admin(delete_user(users, params)) })
  .handler()
```

A route takes a `fn(Params) Handler`, not a `fn(Params, Request) Response`. The parameters
are then an ordinary value by the time the handler is built, and every middleware fits
around it. With the other shape, `with_admin(...)` would not fit into a route at all.

`params.get("id")` gives a `String?`, so a misspelled parameter name is not a compile error.
The first route that matches path and method wins. No matching path is a 404, and one that cannot be decoded a 400. A path that matches with other
methods is a 405 with an `Allow` header. `HEAD` falls back to `GET`. CORS wraps the router
from outside, so preflight never reaches the 405.

Matching on path segments with `case`, as Gleam does, would be nicer, but `case` has no
vector patterns. That is a separate language question.

## HTML: `@std.html`

One `Html` type, functions for elements, and methods for attributes:

```tw fragment
fn user_row(u: User) Html {
  li([a([text(u.name)]).href("/users/${u.id}")])
}

fn page(users: Vector<User>) Html {
  div([
    h1([text("Users")]),
    ul(users.map(user_row)).class("list"),
  ]).class("page")
}
```

* `Html` is a value. A component is a function that returns one, and so is a layout.
* Text and attribute values are escaped. `raw(s)` is the only way around that.
* `fragment(children)` is several pieces without an element around them, and `fragment([])` nothing. `render_document()` begins with the doctype.
* An attribute that is set twice has the last value, also `class`.
* `text(...)` is required, since Twinkle has no implicit conversions.
* `.attr(name, value)` covers attributes without a method of their own, and `.flag(name)`
  those without a value. That is so for `type` and `for`, which are words of the language, and for `title` and others that are an element too. On anything but an element they trap, as that is a bug.
* Void elements such as `br` and `input` take no children.
* Nesting is not checked, and there is no CSS DSL.

## The proof app: `examples/web/`

Six things, each with a test that calls the handler directly:

1. an HTML page that lists users;
2. a JSON endpoint with an ID in the path, with a 404 for an unknown one;
3. a form that adds a user and redirects, and shows an error for an empty name;
4. an SSE stream that sends the seconds since the start, every second (Twinkle has no
   wall clock);
5. deleting a user by the ID in the path, for an admin with a bearer token only. This one
   uses path parameters and a provided `Admin` together;
6. a page that shows data from another HTTP service, with a 502 if that fails and a 504 if it is too slow.
   The example starts a second small server for this, so it needs no internet.

Only `main.tw` sends with the client, so the example does not become a native program yet. Its tests do, because they give the app a function in place of `client.send`.

Users live in a `Cell` behind a capability record. A few tests go through a real socket:
simultaneous slow and fast requests, several
requests on one connection, a trap that becomes a 500, a body that is too large, a
client that leaves a stream, and shutdown.

## Order of the work

Each step is useful alone. The first six are done.

1. `@std.json`, from the code that the compiler has. The compiler uses it too.
2. `@std.html`.
3. The types of `@std.http`, the router, and the HTTP parser.
4. `@std.http.client` on Wasm.
5. The server. Signals do not stop it yet.
6. The proof app.
7. Mbed TLS for native programs, first as a trial that settles [what is open](#the-native-client).
8. The client in native programs, on top of it.
