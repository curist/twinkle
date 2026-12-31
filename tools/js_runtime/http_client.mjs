// Calls to other servers, for @std.http.client: `fetch` as Node, Deno and browsers have it. Where one of them differs, this makes it the same.

// setTimeout takes no more than this. It is 24 days, and whoever waits longer waits without a limit.
const LONGEST_TIMEOUT = 2 ** 31 - 1;

const nothing = new Uint8Array(0);

const CLOSED = "the reply is closed";

// What `fetch` unpacks. It leaves the headers as they came. Deno asks for these two only, and passes on anything else as it is.
const UNPACKED = globalThis.Deno ? ["gzip", "br"] : ["gzip", "x-gzip", "deflate", "br", "zstd"];

// `fetch` takes and gives one character for each byte of a header, and texts of programs are UTF-8.
const toHeader = (text) => String.fromCharCode(...new TextEncoder().encode(text));
const fromHeader = (value) => {
  try {
    return new TextDecoder("utf-8", { fatal: true }).decode(Uint8Array.from(value, (c) => c.charCodeAt(0)));
  } catch {
    return value;
  }
};

// What Deno says before the reason: "error sending request for url (http://...): client error (Connect): ".
const AROUND = /^error [a-z ]+(from \S+ )?for (url \(\S+\)|\S+ \(\S+\)): (client error \(\w+\): )?/;

// The message of the error itself is often only "fetch failed". Errors of TLS in Node have a short reason besides.
const reasonFor = (e) => (e?.cause?.reason || e?.cause?.message || e?.cause?.code || e?.message || String(e)).replace(AROUND, "");

// Without a body there was nothing to unpack, as after HEAD.
const wasUnpacked = (response) => {
  const encodings = (response.headers.get("content-encoding") ?? "").toLowerCase().split(",").map((s) => s.trim());
  return response.body !== null && encodings.every((name) => UNPACKED.includes(name));
};

// Names and values in turn.
const headersOf = (response) => {
  const left = wasUnpacked(response) ? ["content-encoding", "content-length"] : [];
  return [...response.headers].filter(([name]) => !left.includes(name)).flatMap(([name, value]) => [name, fromHeader(value)]);
};

/** All calls that one program has open. An open answer has a number, which is never given out twice. The tests have a `send` of their own. */
export function openHttp(send = globalThis.fetch) {
  const calls = new Set();
  const answers = new Map();
  let last = 0;

  // The result of `work`, "timeout", `failed(e)`, or why somebody else ended the call. After all but the first the call is over.
  const within = (call, ms, work, failed) => new Promise((resolve) => {
    let timer;
    const settle = (value) => {
      clearTimeout(timer);
      if (call.waiting.delete(settle) && value !== undefined) resolve(value);
    };
    call.waiting.add(settle);
    if (ms <= LONGEST_TIMEOUT) {
      timer = setTimeout(() => {
        // This process may have been busy until now. So it first looks whether something came in the meantime.
        timer = setTimeout(() => end(call, "timeout"), 0);
      }, ms);
    }
    work().then(settle, (e) => end(call, failed(e)));
  });

  // Who waits for the call gets the reason at once, whatever `fetch` does when it is told. Without a reason nobody goes on.
  const end = (call, why) => {
    if (!calls.delete(call)) return;
    answers.delete(call.id);
    for (const settle of [...call.waiting]) settle(why);
    call.controller.abort();
  };

  return {
    /** ["answer", number, status, name, value, ...], ["wrong", why], ["timeout"], or ["failed", why]. */
    async open(method, url, headers, body, ms) {
      try {
        new URL(url);
      } catch {
        return ["wrong", "`fetch` cannot read the address"];
      }
      const pairs = [];
      for (let i = 0; i < headers.length; i += 2) pairs.push([headers[i], toHeader(headers[i + 1])]);
      const call = { controller: new AbortController(), id: ++last, waiting: new Set() };
      calls.add(call);
      const response = await within(call, ms, () => send(url, {
        method,
        headers: pairs,
        body: body.length > 0 ? body : undefined,
        credentials: "omit",
        signal: call.controller.signal,
      }), (e) => ["failed", reasonFor(e)]);
      if (response === "timeout") return ["timeout"];
      if (Array.isArray(response)) return response;
      call.reader = response.body?.getReader();
      answers.set(call.id, call);
      return ["answer", String(call.id), String(response.status), ...headersOf(response)];
    },

    /** The next bytes, none at the end, or a text that says what failed. */
    async read(id, ms) {
      const call = answers.get(id);
      if (!call) return CLOSED;
      const piece = await within(call, ms, async () => {
        for (;;) {
          const { done, value } = await (call.reader?.read() ?? { done: true });
          if (done) return nothing;
          if (value.length > 0) return value;
        }
      }, reasonFor);
      if (piece === nothing) end(call, nothing);
      return piece;
    },

    close(id) {
      const call = answers.get(id);
      if (call) end(call, CLOSED);
    },

    /** How many calls have not ended. */
    count: () => calls.size,

    /** The program has ended. What waits in it does not go on. */
    end() {
      for (const call of [...calls]) end(call);
    },
  };
}
