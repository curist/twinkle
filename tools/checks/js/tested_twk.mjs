import { existsSync, readFileSync, readdirSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

// The `twk` that the tests of `twk test` are about: that of Node, or the native one at the path in TESTED_TWK (tools/checks/native/tests_check.py).
// Both have to say the same, but for what only a machine without Wasm can know.

export const isNative = Boolean(process.env.TESTED_TWK);
export const TWK = isNative ? [process.env.TESTED_TWK] : [process.execPath, join(dirname(fileURLToPath(import.meta.url)), "../../../src/runtime/js/node_main.mjs")];

// The list of the tests that took long, with its heading and the line of the summary behind it. On a busy machine any test can be in it, so tests that
// compare the whole output take it out. What is in it is for long_tests.test.mjs.
export const LONG_TESTS = /^Took long:\n(?: +[\d.]+ m?s +(?:\d+%)? +.*\n)+(?=Ran \d)/m;
export const withoutLongTests = (stdout) => stdout.replace(LONG_TESTS, "");

const DECLARED = '\nextern "c" unused from "math.h" {\n  fn cos(x: Float) Float\n}\nof_c := if 1 > 2 { unused.cos(0.0) } else { 0.0 }\n';
const LISTED = '\n[c]\nfiles = ["nothing.c"]\n';

// With TESTED_WITH_C the programs below this folder have a file in C, which nobody calls. So they go through the C compiler, and not by our own machine
// code. All of it is at the end of the files, and no place in them moves.
export function throughC(folder) {
  if (!process.env.TESTED_WITH_C) return;
  for (const entry of readdirSync(folder, { withFileTypes: true, recursive: true })) {
    const file = join(entry.parentPath, entry.name);
    const more = entry.name === "twinkle.toml" ? LISTED : entry.name.endsWith(".tw") ? DECLARED : "";
    if (!more || !entry.isFile()) continue;
    const text = readFileSync(file, "utf8");
    if (!text.endsWith(more)) writeFileSync(file, text + more);
    if (more === LISTED && !existsSync(join(dirname(file), "nothing.c"))) writeFileSync(join(dirname(file), "nothing.c"), "int nothing;\n");
  }
}
