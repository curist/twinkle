// Calls to other servers, for @std.http.client: `fetch` as Node, Deno and browsers have it. Where one of them differs, this makes it the same.

// setTimeout takes no more than this. It is 24 days, and whoever waits longer waits without a limit.
const LONGEST_TIMEOUT = 2 ** 31 - 1;

const nothing = new Uint8Array(0);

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

// The message of the error is often only "fetch failed".
const reasonFor = (e) => e?.cause?.message || e?.cause?.code || e?.message || String(e);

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

/** All calls that one program has open. An open answer has a number, which is never given out twice. */
export function openHttp() {
  const calls = new Set();
  const answers = new Map();
  let last = 0;

  // The result of `work`, or "timeout", or `failed(e)`. After the last two the call is over.
  const within = async (call, ms, work, failed) => {
    let late = false;
    let timer;
    if (ms <= LONGEST_TIMEOUT) {
      timer = setTimeout(() => {
        // This process may have been busy until now. So it first looks whether something came in the meantime.
        timer = setTimeout(() => {
          late = true;
          end(call);
        }, 0);
      }, ms);
    }
    try {
      return await work();
    } catch (e) {
      end(call);
      return late ? "timeout" : failed(e);
    } finally {
      clearTimeout(timer);
    }
  };

  const end = (call) => {
    if (!calls.delete(call)) return;
    answers.delete(call.id);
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
      const call = { controller: new AbortController(), id: ++last };
      calls.add(call);
      const response = await within(call, ms, () => fetch(url, {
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
      if (!call) return "the reply is closed";
      const piece = await within(call, ms, async () => {
        for (;;) {
          const { done, value } = await (call.reader?.read() ?? { done: true });
          if (done) return nothing;
          if (value.length > 0) return value;
        }
      }, reasonFor);
      if (piece === nothing) end(call);
      return piece;
    },

    close(id) {
      const call = answers.get(id);
      if (call) end(call);
    },

    /** The program has ended. */
    end() {
      for (const call of [...calls]) end(call);
    },
  };
}
