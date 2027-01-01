import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

// The `twk` that the tests of `twk test` are about: that of Node, or the native one at the path in TESTED_TWK (tools/native/tests_check.py).
// Both have to say the same, but for what only a machine without Wasm can know.

export const isNative = Boolean(process.env.TESTED_TWK);
export const TWK = isNative ? [process.env.TESTED_TWK] : [process.execPath, join(dirname(fileURLToPath(import.meta.url)), "node_main.mjs")];
