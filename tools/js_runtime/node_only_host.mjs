// The host adapter for Node alone: that of node_host.mjs with random numbers from node:crypto.
//
// Without this the runtime takes them from globalThis.crypto, which Node sets up on first use.
// That costs a program more of its start than loading node:crypto. In Deno it is the other way
// round, so deno_main.mjs must not import this module.

import { randomFillSync } from "node:crypto";
import { nodeHost } from "./node_host.mjs";

export const nodeOnlyHost = {
  ...nodeHost,
  randomI64() { return randomFillSync(new BigInt64Array(1))[0]; },
};
