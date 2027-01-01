// Comes before a program of Node or Deno, for slow_reader.test.mjs. When something cannot be written, and the program sleeps for that for the first
// time, this writes to the file TELLS, or to the one with the number TW_TELLS (tools/native/system/slow_reader.c). Who tries again and again without sleeping ends with the code 71.
import fs from "node:fs";
import { syncBuiltinESMExports } from "node:module";

const { writeSync } = fs;
const { wait } = Atomics;
let refusals = 0;
let hasTold = false;

const noting = (write) => (...args) => {
  try {
    const written = write(...args);
    refusals = 0;
    return written;
  } catch (e) {
    if (e.code === "EAGAIN" && ++refusals > 1000) process.exit(71);
    throw e;
  }
};
Atomics.wait = (...args) => {
  if (refusals > 0 && !hasTold) {
    hasTold = true;
    fs.writeFileSync(process.env.TELLS ?? `/dev/fd/${process.env.TW_TELLS}`, "!");
  }
  return wait.apply(Atomics, args);
};

fs.writeSync = noting(writeSync);
syncBuiltinESMExports();
if (globalThis.Deno) {
  for (const stream of [Deno.stdout, Deno.stderr]) stream.writeSync = noting(stream.writeSync.bind(stream));
}
