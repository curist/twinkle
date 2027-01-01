// `writeAll` for the outputs of Deno, which has a buffer of its own for stdout (the `LineWriter` of Rust) and empties it in each call of
// `writeSync`. If that fails, the error does not say how much is in the buffer or written already. Whoever writes the same again prints it twice, and
// whoever does not loses it. So stdout gets only pieces for which one answer is certain:
//
// - Without the end of a line, and not too long: all of it is in the buffer. A call with nothing tries to empty that again.
// - With the end of a line, and so short that the system takes all or nothing: nothing was taken.
//
// A file of its own for the same place, `Deno.openSync("/dev/fd/1")`, has no such buffer and is faster. But Deno allows that only with --allow-all, which
// `twk` does not ask for. And Linux opens nothing for a socket, or for the pipe of another user (after `su`), so these would need the pieces anyway.

import { fstatSync } from "node:fs";
import { writeAll } from "./write_all.mjs";

const LINE_END = 10;
// What a pipe takes as a whole on every system (PIPE_BUF). Less than the buffer of Deno.
const WHOLE = 512;
const nothing = new Uint8Array(0);

let kind;
function kindOfStdout() {
  const about = fstatSync(1);
  return about.isFile() ? "file" : about.isFIFO() ? "pipe" : "other";
}

function nextPiece(bytes) {
  // Most lines, which need nothing else.
  if (kind === "pipe" && bytes.byteLength <= WHOLE && bytes.at(-1) === LINE_END) return bytes;
  const piece = bytes.subarray(0, WHOLE);
  if (kind === "pipe") return piece.subarray(0, piece.lastIndexOf(LINE_END) + 1 || WHOLE);
  // A terminal or a socket can take a part of anything but a single byte.
  const end = piece.indexOf(LINE_END);
  return end < 0 ? piece : piece.subarray(0, end || 1);
}

function writePiece(piece) {
  if (piece.at(-1) === LINE_END) {
    writeAll((rest) => Deno.stdout.writeSync(rest), piece);
    return;
  }
  let given = piece;
  writeAll(() => {
    const now = given;
    given = nothing;
    Deno.stdout.writeSync(now);
    return piece.byteLength;
  }, piece);
}

/** `stream` is Deno.stdout or Deno.stderr. */
export function writeToDeno(stream, bytes) {
  if (stream === Deno.stdout) kind ??= kindOfStdout();
  // No error asks to try again in a file.
  if (stream !== Deno.stdout || kind === "file") {
    writeAll((rest) => stream.writeSync(rest), bytes);
    return;
  }
  for (let rest = bytes; rest.byteLength > 0;) {
    const piece = nextPiece(rest);
    writePiece(piece);
    rest = rest.subarray(piece.byteLength);
  }
}
