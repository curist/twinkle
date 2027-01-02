import { after, test } from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { cpSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { msOfTime, whyStopped, TEST_LIMITS } from "../../../src/runtime/js/test_limits.mjs";

// The limits of a test block on Wasm. tools/checks/native/test_limits_check.py has the native ones.

const here = dirname(fileURLToPath(import.meta.url));
const RUNTIME = join(here, "../../../src/runtime/js");
const folder = mkdtempSync(join(tmpdir(), "twinkle-test-limits-"));
after(() => rmSync(folder, { recursive: true, force: true }));

test("test limits: the native ones are the same", () => {
  const header = readFileSync(join(here, "../../../src/runtime/c/twinkle_test_limits.h"), "utf8");
  const limit = (name) => Number(new RegExp(`^#define TW_TEST_${name}_MS (\\d+)$`, "m").exec(header)[1]);
  assert.deepEqual({ work: limit("WORK"), clock: limit("CLOCK") }, TEST_LIMITS);
});

test("test limits: reads what ps says on macOS and Linux", () => {
  const times = { "  0:00.02\n": 20, "12:34.50": 754500, "00:01:10": 70000, "2-03:00:01": 183601000, "": null, "TIME": null };
  for (const [text, ms] of Object.entries(times)) assert.equal(msOfTime(text), ms, text);
});

test("test limits: says which limit it was, and how much of the time it worked", () => {
  const limits = { work: 10000, clock: 60000 };
  const said = (took, worked) => whyStopped({ took, worked }, limits);
  assert.equal(said(9000, 10000), "error: stopped after 10 s of work");
  assert.equal(said(60000, 2), "error: stopped after 60 s. It worked for 2 ms, and waited the rest of the time");
  assert.equal(said(60000, 14999.9 / 2), "error: stopped after 60 s. It worked for 7.4 s, and waited the rest of the time");
  assert.equal(whyStopped({ took: 60000, worked: 15000 }, { ...limits, work: 99000 }), "error: stopped after 60 s. It worked for 15 s of processor time");
  assert.equal(said(60000, null), "error: stopped after 60 s");
  assert.equal(whyStopped({ took: 1, worked: 300 }, { work: 300, clock: 1 }), "error: stopped after 300 ms of work");
});

const FILES = {
  "loop.tw": `test "works without an end" {
  n := 0
  println("before")
  for n >= 0 {
    n = (n + 1) % 1000
  }
}

test "goes on" {}
`,
  "wait.tw": `use @std.time

test "waits without an end" {
  time.sleep(1000000000)
}
`,
};

// `twk test` from a copy of this folder with other limits.
function twkTest(name, limits, chosen) {
  const runtime = join(folder, name);
  cpSync(RUNTIME, runtime, { recursive: true });
  const file = join(runtime, "test_limits.mjs"), text = readFileSync(file, "utf8");
  const changed = text.replace(/work: \d+, clock: \d+ \}\);/, `work: ${limits.work}, clock: ${limits.clock} });`);
  assert.notEqual(changed, text);
  writeFileSync(file, changed);
  const project = join(folder, `${name}_project`);
  cpSync(join(here, "fixtures/ending_blocks/twinkle.toml"), join(project, "twinkle.toml"));
  writeFileSync(join(project, chosen), FILES[chosen]);
  const target = join(here, "../../../target");
  const { status, stdout, stderr } = spawnSync(process.execPath, [join(runtime, "node_main.mjs"), "test"], {
    cwd: project,
    encoding: "utf8",
    env: { BOOT_WASM: join(target, "boot.wasm"), RENDERER_WASM: join(target, "renderer.wasm"), ...process.env, NO_COLOR: "1", TWK_TEST_FILTER: "", TWK_TEST_REPORT: "" },
  });
  return { status, stdout, stderr };
}

test("test limits: a loop ends after so much work, and the other tests go on", () => {
  const { status, stdout, stderr } = twkTest("work", { work: 1000, clock: 1000000000 }, "loop.tw");
  assert.deepEqual([status, stderr], [1, ""]);
  // The limit is no time of the test, so it is not in the list of those that took long.
  assert.match(stdout, /^x\.\n\nFailed tests:\nloop\.tw\n  x works without an end\n    error: stopped after 1 s of work\n    printed:\n    before\n\n[^]*Ran 2 tests: 1 passed, 1 failed\n$/);
  assert.doesNotMatch(stdout, /works without an end \(|%  loop\.tw: test "works/);
});

test("test limits: a test that waits ends by the clock", () => {
  const { status, stdout, stderr } = twkTest("clock", { work: 1000000000, clock: 1000 }, "wait.tw");
  assert.deepEqual([status, stderr], [1, ""]);
  assert.match(stdout, /^x\n\nFailed tests:\nwait\.tw\n  x waits without an end\n    error: stopped after 1 s\. It worked for \d+ ms, and waited the rest of the time\n\nRan 1 test: 0 passed, 1 failed\n$/);
});
