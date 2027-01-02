import { after, test } from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { cpSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { compile } from "../../../src/runtime/js/index.mjs";
import { TWK, isNative, throughC, withoutLongTests } from "./tested_twk.mjs";

// `twk test` is about a test program as a whole. One that ends with `proc.exit(0)` has not run all of its tests, so this is no
// success. The program itself knows nothing of it, and `twk run` lets it end.

const here = dirname(fileURLToPath(import.meta.url));
const TIME_LIMIT_MS = 60_000;
// A program that does not say how many tests it has counts as one, also if it did not come so far.
const ONE_FAILED = "Ran 1 test: 0 passed, 1 failed\n";
const PASSED = "...\nRan 3 tests: 3 passed\n";

const project = mkdtempSync(join(tmpdir(), "twinkle-twk-test-"));
after(() => rmSync(project, { recursive: true, force: true }));
writeFileSync(join(project, "twinkle.toml"), `[project]\nname = "ending"\n\n[test]\nentries = ["tests.tw"]\n`);
cpSync(join(here, "fixtures/ending_tests.tw"), join(project, "tests.tw"));

function twk(args, name, env = {}) {
  throughC(project);
  const { status, stdout, stderr, error } = spawnSync(TWK[0], [...TWK.slice(1), ...args], {
    cwd: project,
    encoding: "utf8",
    timeout: TIME_LIMIT_MS,
    env: { ...process.env, NO_COLOR: "1", TWK_TEST_FILTER: "", TWK_TEST_REPORT: "", CASE: name, ...env },
  });
  if (error) throw new Error(`the process did not end: ${error.message}`);
  return { code: status, stdout: withoutLongTests(stdout), stderr };
}
const run = (name, env) => twk(["run", "tests.tw"], name, env);
const runTests = (name, env) => twk(["test"], name, env);

// The tests of the project are those of `source` during `body`.
function withTests(source, body) {
  writeFileSync(join(project, "tests.tw"), source);
  try {
    body();
  } finally {
    cpSync(join(here, "fixtures/ending_tests.tw"), join(project, "tests.tw"));
  }
}

// The message, and the functions of the program in the trace, the innermost first.
function assertTooEarly({ code, stdout, stderr }, exit, printed, functions) {
  assert.equal(stdout, `${printed}\n${ONE_FAILED}`);
  assert.match(stderr, new RegExp(
    `^error: proc\\.exit\\(${exit}\\) ended the test program, which skips the tests that are left\\. ` +
      "When all tests are done, let the program run to its end instead\\n",
  ));
  const found = [...stderr.matchAll(/^ +at (.*) \(tests\.tw:\d+:\d+\)$/gm)].map((m) => m[1]);
  assert.deepEqual(found.slice(0, functions.length), functions);
  assert.equal(code, 1);
}

for (const [name, exit, printed, functions] of [
  ["exit 0", 0, ".", ["second"]],
  ["exit 256", 256, ".", ["second"]],
  ["in functions", 0, ".saved\n", ["save_and_leave", "finish", "second"]],
  ["in a task", 0, ".", ["<closure>"]],
]) {
  test(`twk test: ${name} is no success`, () => {
    assertTooEarly(runTests(name), exit, printed, functions);
  });
  test(`twk run: ${name} is the end that the program wants`, () => {
    assert.deepEqual(run(name), { code: 0, stdout: printed, stderr: "" });
  });
}

test("twk test: any other code is a failure without a message", () => {
  assert.deepEqual(runTests("exit 3"), { code: 1, stdout: `.\n${ONE_FAILED}`, stderr: "" });
  assert.deepEqual(run("exit 3"), { code: 3, stdout: ".", stderr: "" });
});

// No native program runs Wasm.
test("twk test: a program that a test runs may end with proc.exit(0)", { skip: isNative }, async () => {
  const program = join(project, "other.wasm");
  writeFileSync(program, await compile({ source: "use @std.proc\nproc.exit(0)\n" }));
  assert.deepEqual(runTests("another program", { PROGRAM: program }), { code: 0, stdout: PASSED, stderr: "" });
});

test("twk test: a process that a test starts may end with proc.exit(0)", () => {
  const other = join(project, "other.tw");
  writeFileSync(other, 'use @std.proc\nprintln("other")\nproc.exit(0)\n');
  const words = [...TWK, "run", other].join("\n");
  assert.deepEqual(runTests("another process", { WORDS: words }), { code: 0, stdout: PASSED, stderr: "" });
});

test("twk test: tests without run_all reach the end as well, and do not call proc.exit(0)", () => {
  const byHand = 'use @std.proc\nok := 1 + 1 == 2\nprintln("checked")\n';
  withTests(byHand + "if !ok {\n  proc.exit(1)\n}\n", () => {
    assert.deepEqual(runTests("by hand"), { code: 0, stdout: "checked\nRan 1 test: 1 passed\n", stderr: "" });
  });
  withTests(byHand + "proc.exit(if ok { 0 } else { 1 })\n", () => {
    assertTooEarly(runTests("by hand"), 0, "checked\n", ["<script>"]);
    assert.deepEqual(run("by hand"), { code: 0, stdout: "checked\n", stderr: "" });
  });
});

test("twk test: a program that cleans up after its tests says how many there are", () => {
  const program = `use @std.testing
suite := testing.suite("s").test("one", fn() { .Ok }).test("two", fn() { .Ok }).test("three", fn() { .Ok })
passed := testing.all_pass([suite])
println("cleaned up: \${passed}")
`;
  withTests(program, () => {
    assert.deepEqual(runTests("all_pass"), { code: 0, stdout: "...\ncleaned up: true\nRan 3 tests: 3 passed\n", stderr: "" });
    assert.deepEqual(run("all_pass"), { code: 0, stdout: "...\nRan 3 tests: 3 passed\ncleaned up: true\n", stderr: "" });
  });
});

test("twk test: all tests right is a success, and one wrong is none", () => {
  assert.deepEqual(runTests("right"), { code: 0, stdout: PASSED, stderr: "" });
  const { code, stdout, stderr } = runTests("fails");
  assert.equal(code, 1);
  assert.equal(stderr, "");
  assert.match(stdout, /Ran 3 tests: 2 passed, 1 failed/);
});
