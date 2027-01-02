import { after, before, test } from "node:test";
import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { compile, loadLib, run } from "../../../src/runtime/js/index.mjs";

// What a program does whose top-level statements meet an error at a `try`. tools/checks/native/trace_check.py compares the native
// programs with these.

const here = dirname(fileURLToPath(import.meta.url));
const TRACES = join(here, "../native/traces");
const CASES = JSON.parse(readFileSync(join(TRACES, "top_level/cases.json"), "utf8"));

const folder = mkdtempSync(join(tmpdir(), "twinkle-top-level-try-"));
after(() => rmSync(folder, { recursive: true, force: true }));

const twk = (args) => new Promise((resolve) => {
  execFile("node", [join(here, "../../../src/runtime/js/node_main.mjs"), ...args], { cwd: TRACES, env: { ...process.env, NO_COLOR: "1" } },
    (error, stdout, stderr) => resolve({ code: error?.code ?? 0, stdout, stderr }));
});

const program = join(folder, "program.wasm");
before(async () => writeFileSync(program, await compile(join(TRACES, "top_level/main.tw"))));

for (const [name, { code, stdout, error, place }] of Object.entries(CASES)) {
  test(`top-level try: ${name}`, async () => {
    const got = await twk(["run", "top_level/main.tw", "--", name]);
    assert.equal(got.stdout, stdout.map((line) => `${line}\n`).join(""));
    if (error === undefined) {
      assert.equal(got.stderr, "");
    } else {
      const said = `error: ${error}\n`;
      assert.equal(got.stderr.slice(0, said.length), said);
      assert.match(got.stderr, new RegExp(`^ +--> top_level/${place.replaceAll(".", "\\.")}$`, "m"));
      assert.match(got.stderr, new RegExp(`^  at <script> \\(top_level/${place.replaceAll(".", "\\.")}\\)$`, "m"));
      // Once, however the program ends.
      assert.equal(got.stderr.split("error: ").length, 2, got.stderr);
    }
    assert.equal(got.code, code);
  });
}

// As for any other error of a program.
for (const name of ["a value", "an exit in a defer"]) {
  test(`top-level try: in a host that runs the program, ${name}`, async () => {
    let stdout = "", stderr = "";
    await assert.rejects(run(readFileSync(program), {
      args: [name],
      stdout: { write(text) { stdout += text; return true; } },
      stderr: { write(text) { stderr += text; return true; } },
    }), { message: CASES[name].error });
    assert.equal(stdout, CASES[name].stdout.map((line) => `${line}\n`).join(""));
    assert.equal(stderr, `${CASES[name].error}\n`);
  });
}

test("top-level try: a library is not loaded", async () => {
  const source = `
fn get(ok: Bool) Int!String { if ok { .Ok(1) } else { .Err("no limit") } }
first := try get(true)
limit := try get(false)
pub fn sum(n: Int) Int { n + limit + first }
`;
  const wasm = await compile({ source }, { lib: true });
  await assert.rejects(async () => loadLib(wasm, { stderr: { write: () => true } }), /no limit/);
  const good = await compile({ source: source.replace("get(false)", "get(true)") }, { lib: true });
  assert.equal((await loadLib(good)).sum(1n), 3n);
});
