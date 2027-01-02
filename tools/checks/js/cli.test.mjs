import { test } from "node:test";
import assert from "node:assert/strict";
import { execFileSync, spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";
import { mkdtempSync, mkdirSync, writeFileSync, readFileSync, existsSync, readdirSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { runWasmBytesAsync, loadLibBytes } from "../../../src/runtime/js/runtime.mjs";
import { nodeHost } from "../../../src/runtime/js/node_host.mjs";

const here = dirname(fileURLToPath(import.meta.url));
const entry = join(here, "../../../src/runtime/js/node_main.mjs");
const repoRoot = join(here, "..", "..", "..");

test("twk CLI runs a Twinkle program", () => {
  const out = execFileSync("node", [entry, "run", join(repoRoot, "examples", "fizzbuzz.tw")], {
    encoding: "utf8",
  });
  assert.match(out, /Fizz/);
});

test("twk works in folders and on files with names that are not ASCII", () => {
  const root = mkdtempSync(join(tmpdir(), "twk-names-"));
  try {
    for (const name of ["café", "日本"]) {
      const dir = join(root, name);
      mkdirSync(dir);
      writeFileSync(join(dir, "é.tw"), 'pub fn hi() String { "hi" }\n');
      writeFileSync(join(dir, "main.tw"), "println(1)\n");
      const run = (args, cwd) =>
        spawnSync("node", [entry, ...args], { cwd, encoding: "utf8" });
      assert.equal(run(["run", `${name}/main.tw`], root).stdout, "1\n");
      assert.equal(run(["run", "main.tw"], dir).stdout, "1\n");
      assert.equal(run(["check", "é.tw"], dir).status, 0);
    }
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test("an error of a file names it once, as it was given", () => {
  const root = mkdtempSync(join(tmpdir(), "twk-errors-"));
  try {
    writeFileSync(join(root, "main.tw"), "println(1)\n");
    for (const [args, message] of [
      [["parse", "none.tw"], "error: failed to read none.tw: no such file or directory\n"],
      [["build", "main.tw", "-o", "main.tw/out.wasm"], "error: failed to create main.tw: file already exists\n"],
      [["run", "none.tw"], "error: cannot read none.tw: no such file or directory\n"],
      [["test", "./src/none.tw"], "error: src/none.tw: no such file or directory\n"],
    ]) {
      const { status, stderr } = spawnSync("node", [entry, ...args], {
        cwd: root,
        encoding: "utf8",
        env: { ...process.env, NO_COLOR: "1" },
      });
      assert.deepEqual([args[0], status, stderr], [args[0], 1, message]);
    }
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

// Build the renderer lib into `dir` so tests do not depend on a stray
// target/renderer.wasm being present, and return its path for RENDERER_WASM.
function buildRenderer(dir) {
  const rendererPath = join(dir, "renderer.wasm");
  execFileSync(
    "node",
    [entry, "build", join(repoRoot, "src", "runtime_trace_renderer.tw"), "--lib", "-o", rendererPath],
    { encoding: "utf8" },
  );
  return rendererPath;
}

test("twk run renders a full source snippet for a trap in user code (file present on disk)", () => {
  // Divide-by-zero traps directly on the `a / b` instruction inside the
  // user's own function — no prelude frame sits between the trap and the
  // user's source, so the primary frame resolves to a real, on-disk file and
  // the renderer's disk-backed snippet path (build_disk_registry / snippet_ok
  // in src/lib/debug/trace.tw) renders a full snippet + caret.
  const root = mkdtempSync(join(tmpdir(), "twk-trace-"));
  try {
    const rendererPath = buildRenderer(root);

    const trapPath = join(root, "trap.tw");
    writeFileSync(
      trapPath,
      "fn divide(a: Int, b: Int) Int {\n  a / b\n}\n\nx := divide(10, 0)\nprintln(\"never ${x}\")\n",
    );

    let status = 0;
    let stderr = "";
    try {
      execFileSync("node", [entry, "run", trapPath], {
        encoding: "utf8",
        stdio: ["ignore", "pipe", "pipe"],
        env: { ...process.env, RENDERER_WASM: rendererPath, NO_COLOR: "1" },
      });
    } catch (e) {
      status = e.status ?? 1;
      stderr = e.stderr?.toString() ?? "";
    }

    assert.notEqual(status, 0);
    // The trap message headline, a source location + caret into the user
    // file, and a backtrace frame — printed exactly once.
    assert.match(stderr, /error: divide by zero/);
    assert.match(stderr, /trap\.tw:2:\d+/);
    assert.match(stderr, /\^\^/);
    assert.match(stderr, /a \/ b/);
    assert.match(stderr, /at .*\(.*trap\.tw:/);
    assert.equal(stderr.match(/error: divide by zero/g).length, 1);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test("a result that does not fit an Int shows its operands and its place", () => {
  const root = mkdtempSync(join(tmpdir(), "twk-trace-"));
  try {
    const rendererPath = buildRenderer(root);
    for (const [code, numbers, message] of [
      ["a + b", "9223372036854775807, 1", "9223372036854775807 + 1"],
      ["a - b", "-9223372036854775808, 1", "-9223372036854775808 - 1"],
      ["a * b", "4294967296, -4294967296", "4294967296 * -4294967296"],
      ["a / b", "-9223372036854775808, -1", "-9223372036854775808 / -1"],
      ["-a + b", "-9223372036854775808, 1", "0 - -9223372036854775808"],
    ]) {
      const path = join(root, "trap.tw");
      writeFileSync(path, `fn f(a: Int, b: Int) Int {\n  ${code}\n}\n\nn := f(${numbers})\nprintln("never \${n}")\n`);
      const { status, stderr } = spawnSync("node", [entry, "run", path], {
        encoding: "utf8",
        env: { ...process.env, RENDERER_WASM: rendererPath, NO_COLOR: "1" },
      });
      assert.equal(status, 1);
      assert.ok(stderr.includes(`error: ${message} does not fit an \`Int\`\n`), stderr);
      assert.match(stderr, /-->.*trap\.tw:2:3/);
      assert.ok(stderr.includes(code), stderr);
      assert.match(stderr, /at f \(.*trap\.tw:2:3\)\n  at <script>/);
    }
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test("a trace shows the caller of a plain call, not of a returned one", () => {
  // `return f(x)` gives up the frame of the function it is in. A plain call as the last
  // expression keeps it, just so that the function shows up here.
  const root = mkdtempSync(join(tmpdir(), "twk-trace-"));
  try {
    const trapPath = join(root, "trap.tw");
    writeFileSync(
      trapPath,
      'fn fails(n: Int) Void {\n  if n > 0 { error("kaboom") }\n  println("unreached")\n}\n' +
        "fn returned(n: Int) Void { return fails(n) }\n" +
        "fn plain(n: Int) Void { returned(n) }\n" +
        "plain(1)\n",
    );
    const { status, stderr } = spawnSync("node", [entry, "run", trapPath], {
      encoding: "utf8",
      env: { ...process.env, RENDERER_WASM: buildRenderer(root), NO_COLOR: "1" },
    });

    assert.notEqual(status, 0);
    const frames = [...stderr.matchAll(/^\s*at (\S+)/gm)].map((m) => m[1]);
    assert.deepEqual(frames, ["fails", "plain", "<script>"]);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test("an error in a small helper that a loop calls names the line in the helper", () => {
  // The code of the helper is in the loop, so there is one frame for both, with the name of the function that the line is in. How it is
  // written, straight or with branches, makes no difference to what is shown. The record is there
  // because one with branches only goes in place where that saves a record, which a single field is not.
  const root = mkdtempSync(join(tmpdir(), "twk-trace-"));
  try {
    const env = { ...process.env, RENDERER_WASM: buildRenderer(root), NO_COLOR: "1" };
    const bodies = {
      straight: "  xs[p.n + 2]\n",
      returned: "  if p.n < 0 { return 0 }\n  if p.n == 0 { return 1 }\n  xs[p.n + 2]\n",
      arm: "  case p.n {\n    0 => 1,\n    _ => xs[p.n + 2],\n  }\n",
    };
    for (const [name, body] of Object.entries(bodies)) {
      const trapPath = join(root, `${name}.tw`);
      const source =
        "type P = .{ n: Int, m: Int }\n" +
        `fn helper(xs: Vector<Int>, p: P) Int {\n${body}}\n` +
        "fn sum(xs: Vector<Int>) Int {\n  t := 0\n  for i in 0..9 { t = t + helper(xs, .{ n: i, m: i }) }\n  t\n}\n" +
        "println(sum([1, 2, 3]))\n";
      writeFileSync(trapPath, source);
      const { status, stderr } = spawnSync("node", [entry, "run", trapPath], { encoding: "utf8", env });

      assert.notEqual(status, 0);
      const line = source.slice(0, source.indexOf("xs[")).split("\n").length;
      const frames = [...stderr.matchAll(/^\s*at (\S+) \(.*?:(\d+):/gm)].map((m) => [m[1], Number(m[2])]);
      assert.deepEqual(frames, [["helper", line], ["<script>", source.split("\n").length - 1]], stderr);
    }
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test("a recursion that passes new records fails at the same place, with the same trace", () => {
  const root = mkdtempSync(join(tmpdir(), "twk-trace-"));
  try {
    const renderer = buildRenderer(root);
    const run = (name, src) => {
      writeFileSync(join(root, name), "type P = .{ x: Int, y: Int }\n" + src);
      const { status, stdout, stderr } = spawnSync("node", [entry, "run", name], {
        cwd: root,
        encoding: "utf8",
        env: { ...process.env, RENDERER_WASM: renderer, NO_COLOR: "1" },
      });
      assert.notEqual(status, 0);
      assert.match(stderr, /divide by zero/);
      return [stdout, [...stderr.matchAll(/^\s*at (.*)/gm)].map((m) => m[1])];
    };

    const waiting =
      'fn g(n: Int, p: P) Int {\n  println("${n} ${p.x}")\n  if n == 0 { return 100 / p.x }\n' +
      "  p.y + g(n - 1, .{ x: p.x - 1, y: START / p.y })\n}\n" +
      "fn start(n: Int) Int { g(n, .{ x: n, y: 1 }) + 1 }\nprintln(start(2))\n";
    const end = ["g (a.tw:5:9)", "start (a.tw:7:24)", "<script> (a.tw:8:9)"];
    assert.deepEqual(run("a.tw", waiting.replace("START", "1")), [
      "2 2\n1 1\n0 0\n",
      ["g (a.tw:4:22)", "g (a.tw:5:9)", ...end],
    ]);
    // The field is computed before the call, and only one that can be reached.
    assert.deepEqual(run("a.tw", waiting.replace("START", "(n - 2)")), [
      "2 2\n1 1\n",
      ["g (a.tw:5:36)", ...end],
    ]);

    // The last step of a function gives up its frame, whichever way the record comes.
    const last =
      "kept: Vector<P> = [.{ x: 0, y: 0 }]\n" +
      "fn g(n: Int, p: P) Int {\n  if n == 0 { 100 / p.x } else if n % 2 == 0 {\n" +
      "    g(n - 1, .{ x: p.y, y: n })\n  } else {\n    g(n - 1, kept[0])\n  }\n}\n" +
      "println(g(5, .{ x: 1, y: 2 }))\n";
    assert.deepEqual(run("b.tw", last), ["", ["g (b.tw:4:15)", "<script> (b.tw:10:9)"]]);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test("a function that returns the fields of its record is in a trace once, as before", () => {
  const root = mkdtempSync(join(tmpdir(), "twk-trace-"));
  try {
    const renderer = buildRenderer(root);
    const slow = "  for n > 1000 { n = n / 2 }\n";
    const start =
      "type P = .{ x: Int, y: Int }\nkept: Vector<P> = [.{ x: 1, y: 2 }]\n" +
      `fn deep(n: Int) P {\n${slow}  .{ x: 100 / n, y: n }\n}\n` +
      `fn plain(n: Int) P {\n${slow}  deep(n - 1)\n}\n` +
      `fn left(n: Int) P {\n${slow}  return plain(n - 1)\n}\n` +
      `fn old(n: Int) P {\n${slow}  if n == 77 { return kept[0] }\n  plain(n - 1)\n}\n` +
      `fn gone(n: Int) P {\n${slow}  if n == 77 { return kept[0] }\n  return plain(n - 1)\n}\n` +
      "fn call(f: fn(Int) P, n: Int) Int { if n == 0 { f(2).x } else { call(f, n - 1) + 1 } }\n" +
      "println(left(9).x + left(8).y)\n";
    const trace = (end) => {
      writeFileSync(join(root, "a.tw"), start + end + "\n");
      const { status, stdout, stderr } = spawnSync("node", [entry, "run", "a.tw"], {
        cwd: root,
        encoding: "utf8",
        env: { ...process.env, RENDERER_WASM: renderer, NO_COLOR: "1" },
      });
      assert.notEqual(status, 0);
      assert.equal(stdout, "20\n");
      assert.match(stderr, /divide by zero/);
      return [...stderr.matchAll(/^\s*at (.*)/gm)].map((m) => m[1]);
    };
    const inside = ["deep (a.tw:5:9)", "plain (a.tw:9:3)"];
    const cases = [
      ["println(plain(1).x)", ["<script> (a.tw:27:9)"]],
      ["println(left(2).x)", ["<script> (a.tw:27:9)"]],
      ["println(gone(2).x)", ["<script> (a.tw:27:9)"]],
      ["println(old(2).x)", ["old (a.tw:18:3)", "<script> (a.tw:27:9)"]],
      ["kept = kept.append(plain(1))", ["<script> (a.tw:27:20)"]],
      ["println(call(left, 0))", ["call (a.tw:25:49)", "<script> (a.tw:27:9)"]],
    ];
    for (const [end, callers] of cases) {
      assert.deepEqual(trace(end), [...inside, ...callers], end);
    }
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test("twk run points the caret at the user's error() call site (not the prelude shim)", () => {
  // `error(...)` traps through the prelude `error` frame (an @std/... logical
  // path with no on-disk file), but its caller is user code. Phase 4.1 makes
  // the primary snippet/caret land on the first USER frame — the user's
  // `error("kaboom")` call site (trap.tw line 2) — with a full snippet, and
  // suppresses the stdlib frame from the backtrace. (This replaces the earlier
  // test that asserted the deferred location-only-on-prelude behavior.)
  const root = mkdtempSync(join(tmpdir(), "twk-trace-"));
  try {
    const rendererPath = buildRenderer(root);

    const trapPath = join(root, "trap.tw");
    writeFileSync(
      trapPath,
      'fn boom(n: Int) Int {\n  if n <= 0 { error("kaboom") }\n  boom(n - 1)\n}\n\nx := boom(2)\nprintln("never ${x}")\n',
    );

    let status = 0;
    let stderr = "";
    try {
      execFileSync("node", [entry, "run", trapPath], {
        encoding: "utf8",
        stdio: ["ignore", "pipe", "pipe"],
        env: { ...process.env, RENDERER_WASM: rendererPath, NO_COLOR: "1" },
      });
    } catch (e) {
      status = e.status ?? 1;
      stderr = e.stderr?.toString() ?? "";
    }

    assert.notEqual(status, 0);
    assert.match(stderr, /error: kaboom/);
    // Primary snippet + caret on the user's error() call line (line 2), a real
    // file readable under the (no-manifest, entry-dir) project root.
    assert.match(stderr, /-->[^\n]*trap\.tw:2:/);
    assert.equal(stderr.includes("^^"), true);
    assert.doesNotMatch(stderr, /source unavailable/);
    // The prelude/stdlib frame is suppressed from the backtrace.
    assert.equal(stderr.includes("@std"), false);
    // Printed exactly once.
    assert.equal(stderr.match(/error: kaboom/g).length, 1);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

// Runs `twk run <trap.tw>` for `src` in a fresh temp dir with the built
// renderer, returning { status, stderr }. Shared by the out-of-bounds cases.
function runTrap(src) {
  const root = mkdtempSync(join(tmpdir(), "twk-trace-"));
  try {
    const rendererPath = buildRenderer(root);
    const trapPath = join(root, "trap.tw");
    writeFileSync(trapPath, src);

    let status = 0;
    let stderr = "";
    try {
      execFileSync("node", [entry, "run", trapPath], {
        encoding: "utf8",
        stdio: ["ignore", "pipe", "pipe"],
        env: { ...process.env, RENDERER_WASM: rendererPath },
      });
    } catch (e) {
      status = e.status ?? 1;
      stderr = e.stderr?.toString() ?? "";
    }

    return { status, stderr };
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
}

test("twk run renders a rich out-of-bounds message for an indexed read", () => {
  // Reading past the end of a length-3 vector traps with the rich
  // `index N out of bounds for length L` message (from the emit-site
  // __panic_oob guard) plus a source-mapped snippet + caret on the xs[i] site.
  const { status, stderr } = runTrap('xs := [10, 20, 30]\nprintln(xs[5])\n');
  assert.notEqual(status, 0);
  assert.match(stderr, /index 5 out of bounds for length 3/);
  assert.match(stderr, /-->[^\n]*trap\.tw:2:/);
  assert.equal(stderr.includes("^^"), true);
});

test("twk run renders a rich out-of-bounds message for an indexed write", () => {
  // Writing past the end reaches the rt.arr set/set_in_place bounds guard added
  // in this phase; the write site (line 2) carries the rich message + caret.
  const { status, stderr } = runTrap(
    "fn w(xs: Vector<Int>, i: Int) Vector<Int> {\n  xs[i] = 1\n  xs\n}\n\nprintln(w([1, 2, 3], 5))\n",
  );
  assert.notEqual(status, 0);
  assert.match(stderr, /index 5 out of bounds for length 3/);
  assert.match(stderr, /-->[^\n]*trap\.tw:2:/);
  assert.equal(stderr.includes("^^"), true);
});

test("twk run renders a rich out-of-bounds message for a string index", () => {
  // String byte indexing routes through the same __panic_oob helper as Vector,
  // so a strings-only program (no vector ops) still keeps the helper + its deps
  // alive through DCE and reports `index N out of bounds for length L` where L
  // is the string's byte length.
  const { status, stderr } = runTrap('s := "hi"\nb := s[5]\nprintln(b.to_string())\n');
  assert.notEqual(status, 0);
  assert.match(stderr, /index 5 out of bounds for length 2/);
  assert.match(stderr, /-->[^\n]*trap\.tw:2:/);
  assert.equal(stderr.includes("^^"), true);
});

test("twk run catches a negative index via the unsigned bounds guard", () => {
  // A negative index arrives as a large unsigned i32; the single I32GeU compare
  // catches it, and the raw index renders as `-1`.
  const { status, stderr } = runTrap('xs := [10, 20, 30]\nprintln(xs[-1])\n');
  assert.notEqual(status, 0);
  assert.match(stderr, /index -1 out of bounds for length 3/);
});

test("twk run names the index of a write that is negative or does not fit 32 bits", () => {
  for (const [elem, value] of [["Int", "1"], ["String", '"a"']]) {
    for (const index of ["-1", "4294967297"]) {
      const { status, stderr } = runTrap(
        `fn w(xs: Vector<${elem}>, i: Int) Vector<${elem}> {\n  xs[i] = ${value}\n  xs\n}\n\n` +
          `println(w([${value}, ${value}, ${value}], ${index}))\n`,
      );
      assert.notEqual(status, 0);
      assert.ok(stderr.includes(`index ${index} out of bounds for length 3`), stderr);
    }
  }
});

test("a loop stops at the write that is out of range, after the ones before it", () => {
  const program = join(repoRoot, "src/tests/fixtures/loops/trap_halfway.tw");
  const { status, stdout, stderr } = spawnSync("node", [entry, "run", program], { encoding: "utf8" });
  assert.notEqual(status, 0);
  assert.equal(stdout, "wrote 0\nwrote 1\nwrote 2\nwhole 4\nwrote 0\nwrote 1\nwrote 2\n");
  assert.match(stderr, /index 3 out of bounds for length 3/);
});

test("twk run names the index of a read that does not fit 32 bits", () => {
  const { status, stderr } = runTrap("xs := [10, 20, 30]\nprintln(xs[4294967297])\n");
  assert.notEqual(status, 0);
  assert.match(stderr, /index 4294967297 out of bounds for length 3/);
});

test("twk run exits 0 for an in-bounds index (guard does not false-fire)", () => {
  // Sanity: a valid indexing program still runs to completion.
  const root = mkdtempSync(join(tmpdir(), "twk-trace-"));
  try {
    const okPath = join(root, "ok.tw");
    writeFileSync(okPath, 'xs := [10, 20, 30]\nprintln(xs[1])\n');
    const stdout = execFileSync("node", [entry, "run", okPath], { encoding: "utf8" });
    assert.match(stdout, /20/);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test("twk build --strip-debug produces an artifact that traps without a source-mapped trace", async () => {
  const root = mkdtempSync(join(tmpdir(), "twk-strip-"));
  try {
    const rendererPath = buildRenderer(root);
    const trapPath = join(root, "trap.tw");
    writeFileSync(
      trapPath,
      "fn divide(a: Int, b: Int) Int {\n  a / b\n}\n\nx := divide(10, 0)\nprintln(\"never ${x}\")\n",
    );
    const outPath = join(root, "trap.wasm");

    // Build with --strip-debug through the real CLI (should succeed).
    execFileSync("node", [entry, "build", trapPath, "--strip-debug", "-o", outPath], {
      encoding: "utf8",
      stdio: ["ignore", "pipe", "pipe"],
      env: { ...process.env, RENDERER_WASM: rendererPath, NO_COLOR: "1" },
    });

    // `twk run` always recompiles from source (run.tw's run_file calls
    // pipeline.compile_entry_path on its argument), so it cannot execute a
    // pre-built artifact directly. Drive the stripped bytes through the
    // runtime bridge instead, the same way the disk-backed-debug-info
    // degrade test above does, and confirm the renderer falls all the way
    // back: with no name/twinkle.debug sections at all it can't resolve
    // frame names, let alone a source-mapped location.
    const artifactBytes = new Uint8Array(readFileSync(outPath));
    const rendererBytes = new Uint8Array(readFileSync(rendererPath));

    const out = collector();
    const err = collector();

    const exitCode = await runWasmBytesAsync(artifactBytes, {
      programPath: outPath,
      guestArgs: [],
      cwd: root,
      env: { ...process.env, NO_COLOR: "1" },
      stdout: out.stream,
      stderr: err.stream,
      host: nodeHost,
      imports: {},
      childTrapHandler: async (trapInfo, childBytes) => {
        const lib = await loadLibBytes(rendererBytes, {
          programPath: "<renderer>.wasm",
          guestArgs: [],
          cwd: root,
          env: { ...process.env, NO_COLOR: "1" },
          stdout: { write: () => true },
          stderr: { write: () => true },
          host: nodeHost,
          imports: {},
        });
        const rendered = lib.render_runtime_trace(childBytes, trapInfo.stack, trapInfo.message);
        err.stream.write(rendered + "\n");
        return 1;
      },
    });

    assert.equal(exitCode, 1);
    assert.match(err.text, /no Twinkle stack trace available/);
    assert.doesNotMatch(err.text, /trap\.tw:\d+:\d+/); // no source-mapped location
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

// Minimal writable stream collector for the direct-runtime test below: no
// child process is spawned, so stdout/stderr are plain in-memory sinks rather
// than pipes read back from a subprocess.
function collector() {
  const state = { text: "" };
  state.stream = {
    write(chunk) {
      state.text += typeof chunk === "string" ? chunk : chunk.toString();
      return true;
    },
  };
  return state;
}

test("running a pre-built artifact directly degrades to a location-only trace once its source is gone", async () => {
  // This exercises the disk-backed-debug-info degradation path: `twinkle.debug`
  // (v3) carries project-relative/@-logical paths + line/col but no embedded
  // source text, and a pre-built artifact run directly gets NO `source_root`
  // (the 4th `render_runtime_trace` arg is omitted below) — so per the M2
  // "no source_root ⇒ location-only for every frame" rule it can only recover
  // `file:line:col` + backtrace, not a snippet. Deleting the source dir first
  // makes the degrade unconditional. Reuses the divide-by-zero fixture (traps
  // directly in user code, not through the prelude `error()` shim) so this
  // isolates the no-root/disk-unavailable degrade path specifically, distinct
  // from the separate prelude-frame case above. Unlike the tests above, this
  // goes straight through src/runtime/js's runtime.mjs (no `twk run`
  // recompile of the fixture) to mirror "run a pre-built .wasm" directly.
  const srcRoot = mkdtempSync(join(tmpdir(), "twk-artifact-src-"));
  const outRoot = mkdtempSync(join(tmpdir(), "twk-artifact-out-"));
  try {
    const rendererPath = buildRenderer(outRoot);

    const fixturePath = join(srcRoot, "trap.tw");
    writeFileSync(
      fixturePath,
      "fn divide(a: Int, b: Int) Int {\n  a / b\n}\n\nx := divide(10, 0)\nprintln(\"never ${x}\")\n",
    );

    const artifactPath = join(outRoot, "trap.wasm");
    execFileSync("node", [entry, "build", fixturePath, "-o", artifactPath], { encoding: "utf8" });

    const artifactBytes = new Uint8Array(readFileSync(artifactPath));
    const rendererBytes = new Uint8Array(readFileSync(rendererPath));

    // Delete the source directory entirely so the disk registry's read of the
    // (still-absolute) embedded path fails at render time — the point of this
    // case. The artifact itself lives under outRoot, untouched.
    rmSync(srcRoot, { recursive: true, force: true });

    const out = collector();
    const err = collector();

    const exitCode = await runWasmBytesAsync(artifactBytes, {
      programPath: artifactPath,
      guestArgs: [],
      cwd: outRoot,
      env: { ...process.env, NO_COLOR: "1" },
      stdout: out.stream,
      stderr: err.stream,
      host: nodeHost,
      imports: {},
      // Render the trap ourselves rather than going through `twk run`'s
      // compile step (which is what "no compile" rules out): load the
      // renderer lib and call render_runtime_trace WITHOUT a source_root
      // (the CLI's childTrapHandler passes one only for `twk run`; a raw
      // pre-built artifact gets none) — the omitted 4th arg forces the
      // location-only path.
      childTrapHandler: async (trapInfo, childBytes) => {
        const lib = await loadLibBytes(rendererBytes, {
          programPath: "<renderer>.wasm",
          guestArgs: [],
          cwd: outRoot,
          env: { ...process.env, NO_COLOR: "1" },
          stdout: { write: () => true },
          stderr: { write: () => true },
          host: nodeHost,
          imports: {},
        });
        const rendered = lib.render_runtime_trace(childBytes, trapInfo.stack, trapInfo.message);
        err.stream.write(rendered + "\n");
        return 1;
      },
    });

    assert.equal(exitCode, 1);
    assert.match(err.text, /error: divide by zero/);
    assert.match(err.text, /trap\.tw:2:\d+/);
    assert.match(err.text, /at .*\(.*trap\.tw:/);
    assert.match(err.text, /source unavailable/);
    // No snippet: neither the caret underline nor the source line text itself.
    assert.equal(err.text.includes("^^"), false);
    assert.equal(err.text.includes("a / b"), false);
  } finally {
    rmSync(srcRoot, { recursive: true, force: true });
    rmSync(outRoot, { recursive: true, force: true });
  }
});

test("twk run resolves a project-relative snippet path when launched from the project root", () => {
  // The B1 regression case: a project whose `twinkle.toml` sits at the launch
  // CWD makes `find_project_root("src")` return `"."`. The producer's
  // absolutization (module_compiler.abspath) turns that into the absolute CWD
  // so files still classify as in-root RELATIVE ("src/main.tw"), and `run_file`
  // forwards that absolute root as `source_root` so the renderer safe-joins and
  // reads the snippet — while the *rendered* frame path stays project-relative
  // and no absolute build path leaks into the trace.
  const projectDir = mkdtempSync(join(tmpdir(), "twk-proj-"));
  const rendererDir = mkdtempSync(join(tmpdir(), "twk-renderer-"));
  try {
    const rendererPath = buildRenderer(rendererDir);
    writeFileSync(join(projectDir, "twinkle.toml"), '[project]\nname = "demo"\n');
    mkdirSync(join(projectDir, "src"));
    writeFileSync(
      join(projectDir, "src", "main.tw"),
      "fn divide(a: Int, b: Int) Int {\n  a / b\n}\n\nx := divide(10, 0)\nprintln(\"never ${x}\")\n",
    );

    let status = 0;
    let stderr = "";
    try {
      execFileSync("node", [entry, "run", join("src", "main.tw")], {
        cwd: projectDir,
        encoding: "utf8",
        stdio: ["ignore", "pipe", "pipe"],
        env: { ...process.env, RENDERER_WASM: rendererPath, NO_COLOR: "1" },
      });
    } catch (e) {
      status = e.status ?? 1;
      stderr = e.stderr?.toString() ?? "";
    }

    assert.notEqual(status, 0);
    assert.match(stderr, /error: divide by zero/);
    // Frame path is the project-relative "src/main.tw", not an absolute path.
    assert.match(stderr, /src\/main\.tw:2:\d+/);
    assert.match(stderr, /\^\^/);
    assert.match(stderr, /a \/ b/);
    // The absolute project directory must never appear in the trace.
    assert.equal(stderr.includes(projectDir), false);
  } finally {
    rmSync(projectDir, { recursive: true, force: true });
    rmSync(rendererDir, { recursive: true, force: true });
  }
});

test("a stack that runs out has a message of ours, and a trace that ends somewhere", () => {
  const dir = mkdtempSync(join(tmpdir(), "twk-overflow-"));
  const rendererDir = mkdtempSync(join(tmpdir(), "twk-renderer-"));
  try {
    const rendererPath = buildRenderer(rendererDir);
    const file = join(dir, "down.tw");
    writeFileSync(file, `fn down(n: Int) Int {
  1 + down(n + 1)
}

case Task.spawn(fn() { down(0) }).try_await() {
  .Ok(n) => println(n),
  .Err(e) => println("task: \${e}"),
}
println(down(0))
`);
    const run = spawnSync("node", [entry, "run", file], {
      encoding: "utf8",
      env: { ...process.env, RENDERER_WASM: rendererPath, NO_COLOR: "1" },
    });
    assert.equal(run.status, 1);
    assert.equal(run.stdout, "task: stack overflow\n");
    assert.match(run.stderr, /^error: stack overflow\n --> down\.tw:2:7\n/);
    assert.match(run.stderr, /\n\n  at down \(down\.tw:2:7\)\n  \.\.\. the same call over and over\n$/);
  } finally {
    rmSync(dir, { recursive: true, force: true });
    rmSync(rendererDir, { recursive: true, force: true });
  }
});

test("twk run ./foo.tw with no manifest resolves its snippet via the entry-dir fallback", () => {
  // No `twinkle.toml` anywhere: `find_project_root(".")` returns `"."`, the
  // producer absolutizes it to the CWD (which contains the file), and the
  // relative entry "foo.tw" resolves from disk. Exercises the manifest-less
  // relative-entry path (distinct from the absolute-entry no-manifest case).
  const dir = mkdtempSync(join(tmpdir(), "twk-nomanifest-"));
  const rendererDir = mkdtempSync(join(tmpdir(), "twk-renderer-"));
  try {
    const rendererPath = buildRenderer(rendererDir);
    writeFileSync(
      join(dir, "foo.tw"),
      "fn divide(a: Int, b: Int) Int {\n  a / b\n}\n\nx := divide(10, 0)\nprintln(\"never ${x}\")\n",
    );

    let status = 0;
    let stderr = "";
    try {
      execFileSync("node", [entry, "run", "./foo.tw"], {
        cwd: dir,
        encoding: "utf8",
        stdio: ["ignore", "pipe", "pipe"],
        env: { ...process.env, RENDERER_WASM: rendererPath, NO_COLOR: "1" },
      });
    } catch (e) {
      status = e.status ?? 1;
      stderr = e.stderr?.toString() ?? "";
    }

    assert.notEqual(status, 0);
    assert.match(stderr, /error: divide by zero/);
    assert.match(stderr, /foo\.tw:2:\d+/);
    assert.match(stderr, /\^\^/);
    assert.match(stderr, /a \/ b/);
    assert.equal(stderr.includes(dir), false);
  } finally {
    rmSync(dir, { recursive: true, force: true });
    rmSync(rendererDir, { recursive: true, force: true });
  }
});

// Run `twk <args...>` inside a project directory. Returns { status, stdout,
// stderr } without throwing so rejection paths (nonzero exit) can be asserted.
function twk(cwd, args) {
  try {
    // Pipe stderr (rather than the default inherit) so the negative-path tests
    // below can assert on it without the child's diagnostics leaking into the
    // test runner's own output.
    const stdout = execFileSync("node", [entry, ...args], {
      cwd,
      encoding: "utf8",
      stdio: ["ignore", "pipe", "pipe"],
    });
    return { status: 0, stdout, stderr: "" };
  } catch (e) {
    return { status: e.status ?? 1, stdout: e.stdout?.toString() ?? "", stderr: e.stderr?.toString() ?? "" };
  }
}

// Scaffold a minimal lib project in a fresh temp dir and return its root.
function makeLibProject(toml, files) {
  const root = mkdtempSync(join(tmpdir(), "twk-build-"));
  writeFileSync(join(root, "twinkle.toml"), toml);
  for (const [name, content] of Object.entries(files)) {
    writeFileSync(join(root, name), content);
  }
  return root;
}

const ADD_LIB = "pub fn add(a: Int, b: Int) Int { a + b }\n";

test("twk build --lib writes the grouped raw wasm", () => {
  const root = makeLibProject('[lib]\nentry = "demo.tw"\n', { "demo.tw": ADD_LIB });
  try {
    const r = twk(root, ["build", "--lib"]);
    assert.equal(r.status, 0, r.stderr);
    assert.ok(existsSync(join(root, "target", "demo", "demo.lib.wasm")));
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test("twk build --node emits a bundle with a copied wasm and pinned package.json", () => {
  const root = makeLibProject('[lib]\nentry = "demo.tw"\n', { "demo.tw": ADD_LIB });
  try {
    const r = twk(root, ["build", "--node"]);
    assert.equal(r.status, 0, r.stderr);
    const nodeDir = join(root, "target", "demo", "node");
    assert.ok(existsSync(join(nodeDir, "demo.lib.wasm")), "wasm copied into bundle");
    assert.ok(existsSync(join(nodeDir, "main.mjs")));
    const pkg = readFileSync(join(nodeDir, "package.json"), "utf8");
    assert.match(pkg, /@twinkle-lang\/twinkle/);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test("twk build rejects -o combined with --node", () => {
  const root = makeLibProject('[lib]\nentry = "demo.tw"\n', { "demo.tw": ADD_LIB });
  try {
    const r = twk(root, ["build", "--node", "-o", "out.wasm"]);
    assert.equal(r.status, 1);
    assert.match(r.stderr, /-o\/--output cannot be combined with --node\/--web/);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test("twk build --c-files writes C into a folder, with a list of what belongs to the program", () => {
  const root = mkdtempSync(join(tmpdir(), "twk-c-"));
  try {
    writeFileSync(join(root, "a.tw"), 'println("a")\n');
    const list = join(root, "made/c/files.txt");
    const build = () => twk(root, ["build", "a.tw", "--c-files", "made/c"]);
    assert.equal(build().status, 0);
    const names = readFileSync(list, "utf8");
    assert.deepEqual(names.trimEnd().split("\n").concat("files.txt", "outside.txt", "traces.txt", "version.txt").sort(), readdirSync(join(root, "made/c")).sort());
    assert.match(readFileSync(join(root, "made/c/program.c"), "utf8"), /^#include "twinkle\.h"\n/);

    const traces = () => readFileSync(join(root, "made/c/traces.txt"), "utf8");
    assert.equal(traces(), "yes\n");
    assert.match(readFileSync(join(root, "made/c/version.txt"), "utf8"), /^[0-9a-f]+\n$/);
    assert.equal(twk(root, ["build", "a.tw", "--c-files", "made/c", "--strip-debug"]).status, 0);
    assert.equal(traces(), "", "a stripped program has no tables");
    assert.ok(!readFileSync(list, "utf8").includes("positions.c"));

    writeFileSync(join(root, "made/c/earlier.c"), "");
    assert.equal(build().status, 0);
    assert.equal(readFileSync(list, "utf8"), names, "the list has only this program");
    assert.ok(existsSync(join(root, "made/c/earlier.c")), "nothing is deleted");
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test("twk build names --c-files for -o x.c, and rejects it with other outputs", () => {
  const root = mkdtempSync(join(tmpdir(), "twk-c-"));
  try {
    writeFileSync(join(root, "a.tw"), 'println("a")\n');
    for (const [options, message] of [
      [["-o", "a.c"], /use --c-files DIR in place of -o a\.c/],
      [["-o", "a.wasm", "--c-files", "c"], /cannot be combined with --c-files/],
      [["--lib", "--c-files", "c"], /--c-files cannot be combined with --lib/],
      [["--node", "--c-files", "c"], /--c-files cannot be combined with --lib/],
    ]) {
      const r = twk(root, ["build", "a.tw", ...options]);
      assert.notEqual(r.status, 0);
      assert.match(r.stderr, message);
    }
    assert.deepEqual(readdirSync(root), ["a.tw"]);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test("twk build --all builds every lib entry; bare build is ambiguous", () => {
  const root = makeLibProject('[lib]\nentries = ["math.tw", "text.tw"]\n', {
    "math.tw": ADD_LIB,
    "text.tw": "pub fn twice(n: Int) Int { n * 2 }\n",
  });
  try {
    const ambiguous = twk(root, ["build", "--lib"]);
    assert.equal(ambiguous.status, 1);
    assert.match(ambiguous.stderr, /multiple lib entries/);

    const all = twk(root, ["build", "--lib", "--all"]);
    assert.equal(all.status, 0, all.stderr);
    assert.ok(existsSync(join(root, "target", "math", "math.lib.wasm")));
    assert.ok(existsSync(join(root, "target", "text", "text.lib.wasm")));

    const one = twk(root, ["build", "--lib", "--target", "text"]);
    assert.equal(one.status, 0, one.stderr);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test("twk build regeneration preserves unrelated bundle files", () => {
  const root = makeLibProject('[lib]\nentry = "demo.tw"\n', { "demo.tw": ADD_LIB });
  try {
    assert.equal(twk(root, ["build", "--node"]).status, 0);

    // Simulate a user's install: a lockfile and a node_modules dir.
    const nodeDir = join(root, "target", "demo", "node");
    writeFileSync(join(nodeDir, "package-lock.json"), "{}\n");
    mkdirSync(join(nodeDir, "node_modules"));
    writeFileSync(join(nodeDir, "node_modules", "sentinel"), "keep\n");

    assert.equal(twk(root, ["build", "--node"]).status, 0, "rebuild");

    assert.ok(existsSync(join(nodeDir, "package-lock.json")), "lockfile survives");
    assert.ok(existsSync(join(nodeDir, "node_modules", "sentinel")), "node_modules survives");
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test("a warning is shown and does not change what a command does", () => {
  const root = mkdtempSync(join(tmpdir(), "twk-warning-"));
  try {
    writeFileSync(join(root, "twinkle.toml"), "");
    writeFileSync(join(root, "block.tw"), "pub s :=\n  \\\\one\n\nprintln(s)\n");
    writeFileSync(join(root, "wrong.tw"), "use block\n\nn: Int = block.s\n");
    const twk = (...args) =>
      spawnSync("node", [entry, ...args], { cwd: root, encoding: "utf8", env: { ...process.env, NO_COLOR: "1" } });

    const commands = [
      ["check"],
      ["run"],
      ["build", "-o", "out.wasm"],
      ["build", "--lib", "-o", "lib.wasm"],
      ["ir"],
      ["wat"],
      ["lint"],
    ];
    for (const [command, ...options] of commands) {
      const good = twk(command, "block.tw", ...options);
      assert.equal(good.status, 0, `${command}: ${good.stderr}`);
      assert.equal(good.stderr.match(/warning: single-line/g)?.length, 1, command);

      const wrong = twk(command, "wrong.tw", ...options);
      assert.equal(wrong.status, 1, command);
      assert.match(wrong.stderr, /type mismatch/, command);
    }
    assert.equal(twk("run", "block.tw").stdout, "one\n");
    assert.equal(existsSync(join(root, "out.wasm")), true);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test("a warning that several entries reach is shown once", () => {
  const root = mkdtempSync(join(tmpdir(), "twk-warning-"));
  try {
    mkdirSync(join(root, "src"));
    writeFileSync(
      join(root, "twinkle.toml"),
      '[project]\nname = "p"\nentries = ["src/one.tw", "src/two.tw"]\n\n[lib]\nentries = ["src/one.tw", "src/two.tw"]\n',
    );
    // The formatter leaves a file with this warning as it is.
    writeFileSync(join(root, "src", "block.tw"), "pub s :=\n  \\\\one\n");
    writeFileSync(join(root, "src", "one.tw"), "use src.block\n\npub fn one() Int { block.s.len() }\n");
    writeFileSync(join(root, "src", "two.tw"), "use src.block\n\npub fn two() Int { block.s.len() }\n");
    writeFileSync(join(root, "src", "wrong.tw"), "use src.block\n\nn: Int = block.s\n");
    const twk = (...args) =>
      spawnSync("node", [entry, ...args], { cwd: root, encoding: "utf8", env: { ...process.env, NO_COLOR: "1" } });
    const warnings = (run) => run.stderr.match(/warning: single-line/g)?.length ?? 0;

    for (const args of [
      ["check", "src/one.tw", "src/two.tw"],
      ["check", "--all"],
      ["build", "--all"],
      ["build", "--lib", "--all"],
      ["build", "--node", "--all"],
      ["fmt"],
    ]) {
      const run = twk(...args);
      assert.equal(run.status, 0, `${args}: ${run.stderr}`);
      assert.equal(warnings(run), 1, `${args}: ${run.stderr}`);
      assert.doesNotMatch(run.stderr, /parse:/, `${args}`);
    }

    // Among the errors of one entry and the warnings of another, in both orders.
    for (const files of [["src/one.tw", "src/wrong.tw"], ["src/wrong.tw", "src/one.tw"]]) {
      const run = twk("check", ...files);
      assert.equal(run.status, 1);
      assert.equal(warnings(run), 1, run.stderr);
      assert.match(run.stderr, /type mismatch/);
    }
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test("twk lsp ends with the reason when the input is not of the protocol", () => {
  const r = spawnSync("node", [entry, "lsp"], { input: "no header\r\n\r\n", encoding: "utf8" });
  assert.equal(r.status, 1);
  assert.equal(r.stderr, "error: invalid LSP frame: invalid header line\n");
  assert.equal(r.stdout, "");
});

test("twk lsp still publishes the errors of a file it was given when the input ends", () => {
  const frame = (message) => {
    const text = JSON.stringify({ jsonrpc: "2.0", ...message });
    return `Content-Length: ${Buffer.byteLength(text)}\r\n\r\n${text}`;
  };
  const input = frame({ id: 1, method: "initialize", params: { capabilities: {} } })
    + frame({
      method: "textDocument/didOpen",
      params: { textDocument: { uri: "file:///nowhere/a.tw", languageId: "twinkle", version: 1, text: 'x: Int = "a"\n' } },
    });
  const r = spawnSync("node", [entry, "lsp"], { input, encoding: "utf8" });
  assert.equal(r.status, 0);
  assert.match(r.stdout, /publishDiagnostics.*type mismatch/);
});
