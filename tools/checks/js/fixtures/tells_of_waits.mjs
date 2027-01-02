// Comes before a program of Node, for slow_reader.test.mjs. When something cannot be written, and the program sleeps for that for the first
// time, this writes to the file TELLS, or to the one with the number TW_TELLS (tools/checks/native/system/slow_reader.c). Who tries again and again without sleeping ends with the code 71.
// A program that sleeps without a refusal seen here ends with 72: whoever waits for the word would wait for ever.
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
  if (refusals === 0) process.exit(72);
  if (!hasTold) {
    hasTold = true;
    fs.writeFileSync(process.env.TELLS ?? `/dev/fd/${process.env.TW_TELLS}`, "!");
  }
  return wait.apply(Atomics, args);
};

fs.writeSync = noting(writeSync);
syncBuiltinESMExports();
