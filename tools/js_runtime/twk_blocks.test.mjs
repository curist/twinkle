import { after, test } from "node:test";
import assert from "node:assert/strict";
import { spawn, spawnSync } from "node:child_process";
import { cpSync, mkdirSync, mkdtempSync, rmSync, watch, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { TWK, isNative, throughC, withoutLongTests } from "./tested_twk.mjs";

// `twk test` with test blocks: each runs as if it were alone, however the others end, and the report says how it went.

const here = dirname(fileURLToPath(import.meta.url));

const project = mkdtempSync(join(tmpdir(), "twinkle-twk-blocks-"));
after(() => rmSync(project, { recursive: true, force: true }));

// Files by their path in the folder `name`, which is a project.
function write(name, files) {
  for (const [file, text] of Object.entries({ "twinkle.toml": `name = "blocks"\n`, ...files })) {
    mkdirSync(dirname(join(project, name, file)), { recursive: true });
    writeFileSync(join(project, name, file), text);
  }
  return join(project, name);
}

const environment = (env) => ({ ...process.env, NO_COLOR: "1", TWK_TEST_FILTER: "", TWK_TEST_REPORT: "", ...env });

function twkTest(cwd, args, env = {}) {
  throughC(cwd);
  const { status, stdout, stderr, error } = spawnSync(TWK[0], [...TWK.slice(1), "test", ...args], { cwd, encoding: "utf8", env: environment(env) });
  if (error) throw error;
  return { code: status, stdout: withoutLongTests(stdout), stderr };
}

const ends = join(project, "ends");
cpSync(join(here, "fixtures/ending_blocks"), ends, { recursive: true });

const FAILURES = [
  // The name, the message, the function in the first line of the trace, and what it printed.
  ["an error with a type of its own", "no name", `test "an error with a type of its own"`, "before\ncleaned up"],
  ["nothing there", "`try` met `.None`", `test "nothing there"`],
  ["a trap", "index 0 out of bounds for length 0", `test "a trap"`],
  ["a full stack", "stack overflow", "deep"],
  isNative ? ["a full memory", "out of memory: the program holds too much for 600 MB", "grow", "fills it"] : ["a full memory", "out of memory", null, "fills it"],
  ["exit 0", "proc.exit(0) ended the program before the end of the test", `test "exit 0"`],
  ["exit 3 in a task", "proc.exit(3) ended the program before the end of the test", "<closure>"],
  ["a deadlock", "task deadlock: remaining tasks are all blocked on channels/awaits", `test "a deadlock"`],
];

test("twk test: each way to fail ends only its own test", () => {
  // The compiler needs a part of this as well.
  const { code, stdout, stderr } = twkTest(ends, [], { NODE_OPTIONS: "--max-old-space-size=1000", TW_HEAP_MB: "600" });
  assert.equal(stderr, "");
  assert.equal(code, 1);
  const [marks, report] = stdout.split("\n\nFailed tests:\nends.tw\n");
  assert.equal(marks, "...xxxxxxxx..");
  assert.match(report, /\nRan 13 tests: 5 passed, 8 failed\n$/);
  const parts = report.split(/^  x /m).slice(1);
  assert.deepEqual(parts.map((part) => part.split("\n")[0]), FAILURES.map(([name]) => name));
  for (const [i, [, message, inside, printed]] of FAILURES.entries()) {
    const lines = parts[i].split("\n").map((line) => line.trim());
    // The native message of a full memory goes on with numbers.
    assert.equal(isNative ? lines[1].replace(/ \(TW_HEAP_MB.*/, "") : lines[1], `error: ${message}`);
    const trace = lines.filter((line) => line.startsWith("at "));
    if (inside === null) assert.deepEqual(trace, []);
    else assert.match(trace[0], new RegExp(`^at ${inside.replace(/[<>]/g, "\\$&")} \\(ends\\.tw:\\d+:\\d+\\)$`));
    const at = lines.indexOf("printed:");
    assert.equal(at < 0 ? undefined : lines.slice(at + 1).join("\n").split("\n\n")[0].trim(), printed);
  }
});

test("twk test: what a test printed is only shown with --verbose if it is right", () => {
  assert.deepEqual(twkTest(ends, ["--filter", "right"]), { code: 0, stdout: "...\nRan 3 tests: 3 passed, 10 left out\n", stderr: "" });
  const { code, stdout } = twkTest(ends, ["--filter", "right", "--verbose"]);
  assert.equal(code, 0);
  assert.equal(stdout, `── ends.tw ──
  ✓ right
    printed:
    count 1
    cleaned up
  ✓ right again
    printed:
    count 0
  ✓ right at the end
Ran 3 tests: 3 passed, 10 left out
`);
});

const suite = (name) => `use @std.testing\ntesting.run_all([testing.suite("${name}").test("${name} by hand", fn() { .Ok })])\n`;
const chosen = write("chosen", {
  "twinkle.toml": `[project]\nname = "chosen"\n\n[test]\nentries = ["tests/all.tw", "src/part/checks.tw"]\n`,
  "src/a.tw": `use @std.testing.assert\nuse .part.b\ntest "one" { try assert.equal(b.two(), 2) }\ntest "other" { }\n`,
  "src/part/b.tw": `pub fn two() Int { 2 }\ntest "two" { println("in b") }\n`,
  "src/part/checks.tw": suite("checks"),
  "src/plain.tw": "pub fn f() Int { 1 }\n",
  "tests/all.tw": suite("all"),
  // Nobody asks for these.
  "src/statements.tw": `println("a program")\n`,
  ".hidden/c.tw": `test "hidden" { broken }\n`,
  "node_modules/m/d.tw": `test "of a package" { broken }\n`,
  "target/e.tw": `test "generated" { broken }\n`,
  "inner/twinkle.toml": `name = "inner"\n`,
  "inner/f.tw": `test "of another project" { }\n`,
});

for (const [what, args, stdout] of [
  ["the whole project", [], "...\n.\n.\nRan 5 tests: 5 passed\n"],
  ["a file with blocks", ["src/part/b.tw"], ".\nRan 1 test: 1 passed\n"],
  ["a test program", ["tests/all.tw"], ".\nRan 1 test: 1 passed\n"],
  ["one that is not an entry", ["src/statements.tw"], "a program\nRan 1 test: 1 passed\n"],
  ["a folder, with the entries in it", ["src/part"], ".\n.\nRan 2 tests: 2 passed\n"],
  ["several paths, and one of them twice", ["src/a.tw", "tests", "src/a.tw"], "..\n.\nRan 3 tests: 3 passed\n"],
  ["a part of the path", ["--file", "part/"], ".\n.\nRan 2 tests: 2 passed\n"],
  ["a part of the path of an entry", ["--file", "all"], ".\nRan 1 test: 1 passed\n"],
  ["a part of the name", ["--filter", "two"], ".\nfilter: two\nfilter: two\nRan 1 test: 1 passed, 4 left out\n"],
  ["all of them", ["src", "--file", "a.tw", "--filter", "oth"], ".\nRan 1 test: 1 passed, 1 left out\n"],
  ["another project", ["inner/f.tw"], ".\nRan 1 test: 1 passed\n"],
]) {
  test(`twk test: chooses ${what}`, () => assert.deepEqual(twkTest(chosen, args), { code: 0, stdout, stderr: "" }));
}

// The folder is a project of its own, which is not searched without its name.
const named = write("named", {
  "twinkle.toml": `[test]\nentries = ["tests/all.tw", "inner", "src", "src/a.tw"]\n`,
  "tests/all.tw": suite("all"),
  "src/a.tw": `test "a" { }\n`,
  "inner/twinkle.toml": "",
  "inner/b.tw": `test "b" { }\ntest "b too" { }\n`,
  "inner/statements.tw": `println("nobody asks for it")\n`,
  "other/twinkle.toml": "",
  "other/c.tw": `test "c" { broken }\n`,
});

for (const [what, args, stdout, cwd = named] of [
  ["is searched, and nothing runs twice", [], ".\n..\n.\nRan 4 tests: 4 passed\n"],
  ["goes with --file", ["--file", "b.tw"], "..\nRan 2 tests: 2 passed\n"],
  ["goes with --filter", ["--filter", "too"], ".\nfilter: too\nRan 1 test: 1 passed, 3 left out\n"],
  ["counts below a path", [".", "--file", ".tw"], ".\n..\n.\nRan 4 tests: 4 passed\n"],
  ["is searched from inside", [], "..\nRan 2 tests: 2 passed\n", join(named, "inner")],
]) {
  test(`twk test: a folder in [test].entries ${what}`, () => assert.deepEqual(twkTest(cwd, args), { code: 0, stdout, stderr: "" }));
}

for (const entry of ["gone", "gone.tw"]) {
  test(`twk test: the entry ${entry}, which does not exist, is an error`, () => {
    const cwd = write(`without ${entry}`, { "twinkle.toml": `[test]\nentries = ["${entry}"]\n`, "a.tw": `test "a" { }\n` });
    const { code, stdout, stderr } = twkTest(cwd, []);
    assert.deepEqual([code, stdout], [1, ""]);
    assert.match(stderr, new RegExp(`^error: .*${entry}.*\n$`));
  });
}

for (const [args, message] of [
  [["src/nothing.tw"], "src/nothing.tw: no such file or directory"],
  [["src/plain.tw"], "src/plain.tw has no tests, and no statements that could test something"],
  [["--filter", "nobody", "src/a.tw"], "no test is chosen"],
  [["--file", "nobody"], "no test is chosen"],
]) {
  test(`twk test: ${args.join(" ")} is an error`, () => {
    assert.deepEqual(twkTest(chosen, args), { code: 1, stdout: "", stderr: `error: ${message}\n` });
  });
}

test("twk test: a project without tests is an error", () => {
  const { code, stdout, stderr } = twkTest(write("empty", { "a.tw": "pub fn f() Int { 1 }\n" }), []);
  assert.deepEqual([code, stdout], [1, ""]);
  assert.match(stderr, /^error: there are no tests; write `test "name" \{ \.\.\. \}`/);
});

test("twk test: a file that is not right fails, and the others run", () => {
  const broken = write("broken", { "a.tw": `test "a" { x := }\n`, "tests/main.tw": suite("main") });
  const { code, stdout, stderr } = twkTest(broken, []);
  assert.deepEqual([code, stdout], [1, ".\nRan 1 test: 1 passed\n"]);
  assert.match(stderr, /a\.tw:1:/);
});

test("twk test: a test program that ends too early has failed, and says so", () => {
  const early = write("early", { "tests/main.tw": `println("started")\nx: Vector<Int> = []\nprintln("\${x[1]}")\n` });
  const { code, stdout, stderr } = twkTest(early, []);
  assert.deepEqual([code, stdout], [1, "started\n\nRan 1 test: 0 passed, 1 failed\n"]);
  assert.match(stderr, /^error: index 1 out of bounds for length 0\n/);
});

test("twk test: who interrupts it gets to know which test was running, and what has failed", async () => {
  const cwd = write("interrupted", {
    "a.tw": `use @std.fs

test "wrong" {
  none: Vector<Int> = []
  println(none[0])
}

test "without an end" {
  _ := fs.write_text("started", "")
  n := 0
  for n >= 0 {
    n = (n + 1) % 1000
  }
}
`,
  });
  throughC(cwd);
  const child = spawn(TWK[0], [...TWK.slice(1), "test"], { cwd, env: environment() });
  let stdout = "", stderr = "", hasStarted = false, isOver = false;
  const look = () => {
    // Once: a second signal would end it before its report.
    if (isOver || !hasStarted || !stdout.startsWith("x")) return;
    isOver = true;
    child.kill("SIGINT");
  };
  child.stdout.on("data", (text) => {
    stdout += text;
    look();
  });
  child.stderr.on("data", (text) => stderr += text);
  const watcher = watch(cwd, (_, file) => {
    hasStarted ||= file === "started";
    look();
  });
  const code = await new Promise((resolve) => child.on("close", resolve));
  watcher.close();
  assert.equal(code, 130);
  assert.match(stdout, /^x\n\nFailed tests:\na\.tw\n  x wrong\n    error: index 0 out of bounds for length 0\n[^]*\n      at test "wrong" \(a\.tw:5:\d+\)\n\n$/);
  // V8 does not say where a test is.
  const where = isNative ? `    the test works\n      at test "without an end" (a.tw:12:5)\n` : "";
  assert.equal(stderr.replace(/a\.tw:1\d:\d+/, "a.tw:12:5"), `interrupted while this was running: a.tw: test "without an end"\n${where}`);
});

test("twk test: a failed `try` in the values that the tests share", () => {
  const cwd = write("values", {
    "a.tw": `fn get() Int!String { .Err("no limit") }\nlimit := try get()\ntest "one" { println("never: \${limit}") }\n`,
  });
  const { code, stdout } = twkTest(cwd, []);
  assert.equal(code, 1);
  assert.match(stdout, /x one\n +error: no limit\n +--> a\.tw:2:10\n/);
  assert.doesNotMatch(stdout, /never/);
});
