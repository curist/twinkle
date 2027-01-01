// Clients that connect while the program accepts nobody: only so many may wait, and the others are told at once. Natively they wait in the system,
// which has its own limit (`listen` in tools/native/twinkle_net.c), and says what it wants to the others. So only Wasm can be tested with a number.

import { after, test } from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { problemOf } from "./fixtures/waiting_clients.mjs";

const here = dirname(fileURLToPath(import.meta.url));

const folder = mkdtempSync(join(tmpdir(), "twinkle-clients-"));
after(() => rmSync(folder, { recursive: true, force: true }));

// A file with the connections of a program, where `text` is replaced.
function changed(name, text, replacement) {
  const before = readFileSync(join(here, "node_net.mjs"), "utf8");
  assert.equal(before.split(text).length, 2);
  const path = join(folder, name);
  writeFileSync(path, before.replace(text, () => replacement));
  return pathToFileURL(path);
}

test("only so many clients wait in Node", async () => {
  const { openNet } = await import("./node_net.mjs");
  assert.equal(await problemOf(openNet), undefined);
});

const hasDeno = spawnSync("deno", ["--version"]).status === 0;
test("and in Deno", { skip: hasDeno ? false : "there is no Deno" }, () => {
  const script = `
import { problemOf } from ${JSON.stringify(pathToFileURL(join(here, "fixtures/waiting_clients.mjs")))};
import { openNet } from ${JSON.stringify(pathToFileURL(join(here, "node_net.mjs")))};
console.log(await problemOf(openNet));
process.exit(0);
`;
  writeFileSync(join(folder, "deno.mjs"), script);
  const { stdout, stderr } = spawnSync("deno", ["run", "--no-check", "-A", join(folder, "deno.mjs")], { encoding: "utf8" });
  assert.equal(stdout, "undefined\n", stderr);
});

for (const [name, text, replacement, shows] of [
  ["all of them wait", "this.arrived.length >= MOST_WAITING", "false", "late waits as well"],
  ["who is too much gets an empty answer", "socket.resetAndDestroy();", "socket.destroy();", "late got the end"],
]) {
  test(`noticed: ${name}`, async () => {
    const { openNet } = await import(changed(`${name.replaceAll(" ", "_")}.mjs`, text, replacement));
    assert.equal(await problemOf(openNet), shows);
  });
}
