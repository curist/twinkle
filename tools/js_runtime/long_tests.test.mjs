import { after, test } from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { LONG_TESTS, TWK, throughC } from "./tested_twk.mjs";

// That the real times arrive in the list of tests that took long. What is in it for which times is in boot/tests/library/long_tests.tw.
//
// A busy machine only makes times longer. So the tests here sleep, and each run has so few of them that the longest one is always in
// the list. Nothing here says that a test is not in it, and no number is compared but for one that is a sum.

const project = mkdtempSync(join(tmpdir(), "twinkle-long-tests-"));
after(() => rmSync(project, { recursive: true, force: true }));

const SLEEP = "time.sleep(400)";
const suite = (name, body, more = "") =>
  `use @std.testing\nuse @std.time\ntesting.run_all([testing.suite("${name}").test("waits", fn() {\n  ${SLEEP}\n  ${body}\n})${more}])\n`;

function twk(name, files, args, env = {}) {
  const cwd = join(project, name);
  for (const [file, text] of Object.entries({ "twinkle.toml": "", ...files })) {
    mkdirSync(dirname(join(cwd, file)), { recursive: true });
    writeFileSync(join(cwd, file), text);
  }
  throughC(cwd);
  const { status, stdout, stderr, error } = spawnSync(TWK[0], [...TWK.slice(1), ...args], {
    cwd,
    encoding: "utf8",
    env: { ...process.env, NO_COLOR: "1", TWK_TEST_FILTER: "", TWK_TEST_REPORT: "", ...env },
  });
  if (error) throw error;
  assert.equal(stderr, "");
  // Around the list, and its lines as time, part and name.
  const [before, behind] = stdout.split(LONG_TESTS);
  const rows = (stdout.match(LONG_TESTS)?.[0] ?? "").split("\n").slice(1, -1).map((line) => {
    const [, time, part, name] = line.match(/^ +([\d.]+ m?s) +(?:(\d+)%)? +(.*)$/);
    return { time, part: part && Number(part), name };
  });
  return { code: status, stdout, before, behind, rows };
}

test("twk test: a test block that waits is named, and how little it worked", () => {
  const { code, before, behind, rows } = twk("block", { "a.tw": `use @std.time\ntest "waits" { ${SLEEP} }\n` }, ["test"]);
  assert.deepEqual([code, before, behind], [0, ".\n", "Ran 1 test: 1 passed\n"]);
  assert.equal(rows.length, 1);
  assert.equal(rows[0].part, 100);
  assert.match(rows[0].name, /^a\.tw: test "waits" \(worked \d+ ms\)$/);
});

test("twk test: one list for several programs, measured against all", () => {
  const files = {
    "twinkle.toml": `[test]\nentries = ["one.tw", "two.tw", "three.tw"]\n`,
    "one.tw": suite("one", ".Ok"),
    "two.tw": suite("two", ".Ok"),
    // It says nothing about its tests, and so is one.
    "three.tw": `use @std.time\n${SLEEP}\n`,
  };
  const { code, before, behind, rows } = twk("programs", files, ["test"]);
  assert.deepEqual([code, before, behind], [0, ".\n.\n", "Ran 3 tests: 3 passed\n"]);
  const names = rows.map(({ name }) => name.replace(/ \(worked .*\)$/, ""));
  for (const name of names) assert.ok(["one::waits", "two::waits", "three.tw", "one.tw, all of it", "two.tw, all of it"].includes(name), name);
  const parts = rows.map(({ part }) => part).filter((part) => part !== undefined);
  assert.ok(parts.length > 0);
  // Each is rounded.
  const sum = parts.reduce((a, b) => a + b);
  assert.ok(sum <= 101, `together they are ${sum}%`);
});

test("twk test: the failures come first, and the last line is the same", () => {
  const files = { "tests.tw": suite("s", `.Err("on purpose")`) };
  const { code, before, behind, rows } = twk("fails", files, ["test", "tests.tw"]);
  assert.equal(before, "x\n\nFailed tests:\n  x s::waits\n    -> on purpose\n\n");
  assert.deepEqual([code, behind], [1, "Ran 1 test: 0 passed, 1 failed\n"]);
  // The only test of the run. The program itself is there too, if it hardly worked.
  assert.ok(rows.some(({ part, name }) => part === 100 && name === "s::waits"), "the test is not in the list");
});

test("twk run: a program names its long tests itself", () => {
  const { code, before, behind, rows } = twk("alone", { "tests.tw": suite("s", ".Ok") }, ["run", "tests.tw"]);
  assert.deepEqual([code, before, behind], [0, ".\n", "Ran 1 test: 1 passed\n"]);
  assert.deepEqual(rows.map(({ part, name }) => [part, name]), [[100, "s::waits"]]);
});

test("twk run: TWK_TEST_REPORT=costs lists suites and tests, also the quick ones", () => {
  const files = { "tests.tw": suite("s", ".Ok", `.test("quick", fn() { .Ok })`) };
  const { code, before } = twk("costs", files, ["run", "tests.tw"], { TWK_TEST_REPORT: "costs" });
  assert.equal(code, 0);
  assert.match(before, /^\.\.\nSuites that took longest:\n +[\d.]+ m?s +100%  s\n\nTests that took longest:\n.*  s::.*\n.*  s::.*\n\n$/);
});

test("twk run: a suite without times is in no list", () => {
  const source = suite("s", ".Ok").replace("])\n", ".without_times()])\n");
  const { code, stdout } = twk("without", { "tests.tw": source }, ["run", "tests.tw"]);
  assert.deepEqual([code, stdout], [0, ".\nRan 1 test: 1 passed\n"]);
});
