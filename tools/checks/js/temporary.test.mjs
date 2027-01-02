// Temporary files and removing whole folders, where nothing may happen or where there are no files. What they do on a disk is in
// tools/checks/native/programs/temporary_files.tw and tools/checks/native/temporary_check.py.

import { test } from "node:test";
import assert from "node:assert/strict";
import { compile } from "../../../src/runtime/js/index.mjs";
import { createMemoryHost, runWasmBytesAsync } from "../../../src/runtime/js/runtime.mjs";
import { nodeHost } from "../../../src/runtime/js/node_host.mjs";

async function run(source, host, env = {}) {
  let out = "";
  const code = await runWasmBytesAsync(await compile({ source }), {
    host, env, cwd: "/here/below", stdout: { write: (text) => { out += text; } },
  });
  assert.equal(code, 0);
  return out.split("\n").slice(0, -1);
}

test("a path without a name at its end never comes to the host", async () => {
  // This host only writes down what it should remove, so nothing is lost if the check is wrong.
  const asked = [];
  const host = { ...nodeHost, removeAll: (path) => { asked.push(path); } };
  const paths = (list) => `
use @std.fs
for path in ${JSON.stringify(list)} {
  case fs.remove_all(path) {
    .Ok(_) => println("ok"),
    .Err(e) => println(e),
  }
}
`;
  const refused = ["", "/", "//", ".", "./", "..", "../", "../..", "/.", "/..", "/usr/..", "a/.", "a/../", ".//"];
  assert.deepEqual(await run(paths(refused), host),
    refused.map((path) => `${path || "''"}: the path does not end with a name`));
  assert.deepEqual(asked, []);

  const taken = { "a": "/here/below/a", "a//": "/here/below/a", "/x/y": "/x/y", "../z": "/here/z", ".a": "/here/below/.a",
    "a..": "/here/below/a..", "...": "/here/below/...", " ": "/here/below/ " };
  assert.deepEqual(await run(paths(Object.keys(taken)), host), Object.keys(taken).map(() => "ok"));
  assert.deepEqual(asked, Object.values(taken));
});

test("the folder for temporary files is TMPDIR or /tmp", async () => {
  const host = { ...nodeHost, makeTempDir: (above) => `dir in ${above}`, makeTempFile: (above) => `file in ${above}` };
  const source = `
use @std.fs
println(fs.make_temp_dir().unwrap_or(""))
println(fs.make_temp_file().unwrap_or(""))
`;
  for (const [TMPDIR, place] of [[undefined, "/tmp"], ["", "/tmp"], ["/a/b/", "/a/b"], ["c", "/here/below/c"]]) {
    assert.deepEqual(await run(source, host, TMPDIR === undefined ? {} : { TMPDIR }), [`dir in ${place}`, `file in ${place}`]);
  }
});

test("without a disk each of them gives an error that says so", async () => {
  const lines = await run(`
use @std.fs
fn show<T>(result: Result<T, fs.FsError>) {
  println(case result {
    .Err(e) => "\${e}",
    .Ok(_) => "no error",
  })
}
show(fs.make_temp_dir())
show(fs.make_temp_file())
show(fs.remove_all("/file"))
`, createMemoryHost([["/file", new Uint8Array(1)]]));
  assert.deepEqual(lines, [["/tmp", "makeTempDir"], ["/tmp", "makeTempFile"], ["/file", "removeAll"]]
    .map(([path, name]) => `${path}: files here do not have the operation "${name}"`));
});
