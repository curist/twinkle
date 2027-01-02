// Writing in one go, for output that has to be there before the program goes on.
//
// Whoever reads it can be slower. Usually the system lets the program wait then. But a pipe or a terminal can be open in a way that gives
// the error EAGAIN instead (O_NONBLOCK). That belongs to the open file and not to this process, so whoever shares it can have done it: another Node,
// ssh, a service that runs tests. Nobody here may change it back, since the others count on it.
//
// `print` of a program returns only when all is written, so no event can tell when there is room again, and Node has no
// call that waits for that. So this sleeps for a moment and tries again. The moments get longer, up to one that nobody notices and that costs next to nothing.
// Nothing else runs in this process meanwhile, as with a system that waits.

import { writeSync } from "node:fs";

const SHORTEST_MS = 0.1;
const LONGEST_MS = 10;

const nobody = new Int32Array(new SharedArrayBuffer(4));
const sleep = (ms) => { Atomics.wait(nobody, 0, 0, ms); };

/** `writeSome` writes the start of what it gets, and returns how many bytes that was. All errors but those of a slow reader are for the caller. */
export function writeAll(writeSome, bytes, wait = sleep) {
  let moment = SHORTEST_MS;
  for (let done = 0; done < bytes.byteLength;) {
    let written;
    try {
      written = writeSome(bytes.subarray(done));
    } catch (e) {
      if (e?.code === "EINTR") continue;
      if (e?.code !== "EAGAIN" && e?.code !== "EWOULDBLOCK") throw e;
      wait(moment);
      moment = Math.min(2 * moment, LONGEST_MS);
      continue;
    }
    if (written <= 0) throw new Error("stdout write made no progress");
    done += written;
    moment = SHORTEST_MS;
  }
}

export function writeAllFd(fd, bytes) {
  writeAll((rest) => writeSync(fd, rest), bytes);
}

const textEncoder = new TextEncoder();

/** An output of this process, as the runtime wants it. When nobody reads it any more, as with `twk wat ... | head`, the process ends without a word, as
 * others do and native programs too (src/runtime/c/twinkle_output.c). */
export function nodeStream(fd) {
  return {
    fd,
    write(chunk) {
      const bytes = typeof chunk === "string"
        ? textEncoder.encode(chunk)
        : new Uint8Array(chunk.buffer, chunk.byteOffset, chunk.byteLength);
      try {
        writeAllFd(fd, bytes);
      } catch (e) {
        if (e?.code === "EPIPE") process.exit(0);
        throw e;
      }
      return true;
    },
  };
}
