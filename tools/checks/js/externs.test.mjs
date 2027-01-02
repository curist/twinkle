import { test } from "node:test";
import assert from "node:assert/strict";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";
import { compile, runFile, runSource } from "../../../src/runtime/js/index.mjs";

const here = dirname(fileURLToPath(import.meta.url));
const fix = (name) => join(here, "fixtures", name);

function decodeFunctionNames(section) {
  const bytes = new Uint8Array(section);
  let offset = 0;
  const readU32 = () => {
    let value = 0;
    let shift = 0;
    while (true) {
      const byte = bytes[offset++];
      value |= (byte & 0x7f) << shift;
      if ((byte & 0x80) === 0) return value;
      shift += 7;
    }
  };
  const subsectionId = bytes[offset++];
  assert.equal(subsectionId, 1, "first name subsection describes functions");
  readU32();
  const count = readU32();
  const names = new Map();
  for (let i = 0; i < count; i++) {
    const index = readU32();
    const length = readU32();
    names.set(index, new TextDecoder().decode(bytes.subarray(offset, offset + length)));
    offset += length;
  }
  return names;
}

test("compiler emits the twinkle.externs section with per-arg kinds", async () => {
  const wasm = await compile(fix("extern_ref.tw"));
  const mod = new WebAssembly.Module(wasm);
  const sections = WebAssembly.Module.customSections(mod, "twinkle.externs");
  assert.equal(sections.length, 1);
  const meta = JSON.parse(new TextDecoder().decode(new Uint8Array(sections[0])));
  const byName = Object.fromEntries(meta.map((e) => [`${e.module}.${e.name}`, e]));

  assert.deepEqual(byName["canvas.get_context"], {
    module: "canvas", name: "get_context", args: ["str"], ret: "ref",
  });
  assert.deepEqual(byName["canvas.fill_rect"], {
    module: "canvas", name: "fill_rect", args: ["ref", "f64", "f64", "f64", "f64"], ret: "void",
  });
  assert.deepEqual(byName["probe.record"], {
    module: "probe", name: "record", args: ["str"], ret: "void",
  });
});

test("compiler emits the standard WebAssembly function name section", async () => {
  const wasm = await compile(fix("extern_ref.tw"));
  const mod = new WebAssembly.Module(wasm);
  const sections = WebAssembly.Module.customSections(mod, "name");

  assert.equal(sections.length, 1);
  const names = decodeFunctionNames(sections[0]);
  assert.match(names.get(0), /::extern:/, "imported function occupies index zero");
  assert.ok(
    [...names.entries()].some(
      ([index, name]) => index > 0 && name.startsWith("user__") && !name.includes("::extern:"),
    ),
    "defined Twinkle functions follow imported functions in index space",
  );
});

test("compiler emits the twinkle.debug section with a versioned line program", async () => {
  const wasm = await compile(fix("extern_ref.tw"));
  const mod = new WebAssembly.Module(wasm);
  const sections = WebAssembly.Module.customSections(mod, "twinkle.debug");

  assert.equal(sections.length, 1);
  const u = new Uint8Array(sections[0]);
  let p = 0;
  const uleb = () => {
    let v = 0;
    let s = 0;
    let x;
    do {
      x = u[p++];
      v |= (x & 0x7f) << s;
      s += 7;
    } while (x & 0x80);
    return v;
  };

  const readStr = () => {
    const n = uleb();
    const s = Buffer.from(u.slice(p, p + n)).toString("utf8");
    p += n;
    return s;
  };

  // Version 6: files are paths, relative to the project or `@`-logical, with neither
  // source text nor an absolute path. Origins are files, or functions in them that
  // the optimizer put in place of a call. Entries of a
  // line program are steps from the one before (src/lib/debug/steps.tw), and have
  // line and column, so that the renderer needs no source to print a location.
  assert.equal(u[p++], 6, "version byte");
  const fileCount = uleb();
  assert.ok(fileCount > 0, "file table carries the referenced files");
  for (let i = 0; i < fileCount; i++) {
    assert.ok(readStr().length > 0, "file entry carries a relative/logical path");
  }
  const originCount = uleb();
  assert.ok(originCount >= fileCount, "each file has an origin");
  for (let i = 0; i < originCount; i++) {
    assert.ok(uleb() < fileCount, "an origin is in one of the files");
    readStr(); // the function, or nothing
  }

  const funcCount = uleb();
  assert.ok(funcCount > 0, "at least one function has debug info");

  let sawLine = false;
  let bodyStart = 0;
  for (let i = 0; i < funcCount; i++) {
    bodyStart += uleb();
    assert.ok(bodyStart > 0 && bodyStart < wasm.length, "plausible body_start");
    const lineCount = uleb();
    let origin = -1;
    let line = 0;
    for (let j = 0; j < lineCount; j++) {
      let lines = uleb() & 7; // above it the distance from the last offset
      if (lines === 7) {
        const change = uleb();
        lines = change & 2 ? -((change >> 2) + 1) : change >> 2;
        if (change & 1) origin = uleb() - 1;
      }
      line += lines;
      if (origin < 0) continue; // no position from here on
      const column = uleb();
      const width = uleb();
      assert.ok(origin < originCount, "the origin of an entry is in the table");
      assert.ok(line > 0 && column > 0 && width > 0, "absolute 1-based line/col");
      sawLine = true;
    }
  }
  assert.equal(p, u.length, "nothing is left behind the last function");
  assert.ok(sawLine, "at least one line-program entry maps an offset to a span");
});

test("runtime auto-marshals from the section: externref raw, strings decoded", async () => {
  const CTX = { tag: "the-real-ctx" };
  let drewWith;
  const labels = [];
  // Plain functions, no per-arg spec — the section drives marshaling.
  const code = await runFile(fix("extern_ref.tw"), {
    imports: {
      canvas: {
        get_context: (id) => {
          assert.equal(id, "2d"); // String arg decoded to a JS string
          return CTX;
        },
        fill_rect: (ctx, x, y, w, h) => {
          drewWith = ctx; // externref passed through untouched
          labels.push(`${x},${y},${w},${h}`);
        },
      },
      probe: { record: (l) => labels.push(l) },
    },
  });

  assert.equal(code, 0);
  assert.equal(drewWith, CTX); // same object, not decoded as a string
  assert.deepEqual(labels, ["1,2,3,4", "ok"]);
});

test("null and undefined of an optional extern type are .None", async () => {
  const seen = [];
  const src = [
    "extern host {",
    "  type Node",
    "  fn find(name: String) Node?",
    "  fn show(node: Node?) Void",
    "}",
    "",
    "for name in [\"null\", \"undefined\", \"node\"] {",
    "  case host.find(name) {",
    "    .Some(node) => host.show(.Some(node)),",
    "    .None => host.show(.None),",
    "  }",
    "}",
    "",
  ].join("\n");
  const node = { name: "node" };
  const nodes = { null: null, undefined, node };
  const code = await runSource(src, {
    imports: { host: { find: (name) => nodes[name], show: (found) => { seen.push(found); } } },
  });
  assert.equal(code, 0);
  assert.deepEqual(seen, [null, null, node]);
  assert.equal(seen[2], node);
});

test("dicts, vectors and channels give a value of the host as an option", async () => {
  const seen = [];
  const source = `extern host {
  type Item
  fn make(n: Int) Item
  fn show(item: Item) Void
}
fn show(item: Item?) Void {
  case item {
    .Some(i) => host.show(i),
    .None => println("none"),
  }
}
d: Dict<String, Item> = Dict.new()
d["a"] = host.make(1)
show(d["a"])
show(d["b"])
v := [host.make(2)]
show(v.get(0))
show(v.get(1))
c: Channel<Item> = Channel.bounded(1)
_ := c.send(host.make(3))
c.close()
show(c.recv())
show(c.recv())
`;
  let out = "";
  const code = await runSource(source, {
    imports: { host: { make: (n) => ({ n: Number(n) }), show: (item) => { seen.push(item.n); } } },
    stdout: { write: (text) => { out += text; } },
  });
  assert.equal(code, 0);
  assert.deepEqual(seen, [1, 2, 3]);
  assert.equal(out, "none\nnone\nnone\n");
});

test("the host cannot return null or undefined for an extern type that is not optional", async () => {
  const src = [
    "extern host {",
    "  type Node",
    "  fn root() Node",
    "  fn show(node: Node?) Void",
    "}",
    "",
    "host.show(.Some(host.root()))",
    "",
  ].join("\n");
  for (const nothing of [null, undefined]) {
    const seen = [];
    await assert.rejects(
      runSource(src, { imports: { host: { root: () => nothing, show: (node) => seen.push(node) } } }),
      TypeError,
    );
    assert.deepEqual(seen, []);
  }
});

// What the program does between two extern calls takes no time, so a job queued by
// the first call runs before the second only if the program was suspended in between.
async function callOrder(record, prelude = "") {
  const log = [];
  const fn = (label) => {
    log.push(label);
    if (label === "one") queueMicrotask(() => log.push("job"));
  };
  const source = `extern probe fn record(label: String)\n${prelude}\nprobe.record("one")\nprobe.record("two")\n`;
  await runSource(source, { imports: { probe: { record: record(fn) } } });
  return log.filter((label) => label !== "job" || log.indexOf("job") < log.indexOf("two"));
}

test("an extern marked sync is called without suspending the program", async () => {
  assert.deepEqual(await callOrder((fn) => ({ fn, sync: true })), ["one", "two"]);
  const withTask = "Task.spawn(fn() { 1 }).await()";
  assert.deepEqual(await callOrder((fn) => ({ fn, sync: true }), withTask), ["one", "two"]);
  assert.deepEqual(await callOrder((fn) => fn, withTask), ["one", "job", "two"]);
});

test("sync marks a function of globalThis without replacing it", async () => {
  globalThis.sync_probe = { twice: (n) => n * 2 };
  try {
    let out = "";
    const code = await runSource("extern sync_probe fn twice(n: Float) Float\nprintln(sync_probe.twice(21.5))\n", {
      imports: { sync_probe: { twice: { sync: true } } },
      stdout: { write: (s) => { out += s; } },
    });
    assert.equal(code, 0);
    assert.equal(out, "43\n");
  } finally {
    delete globalThis.sync_probe;
  }
});

test("a Promise from an extern marked sync is an error that names it", async () => {
  let err = "";
  let thrown = "";
  try {
    await runSource('extern probe fn later() Int\nTask.yield()\nprintln("${probe.later()}")\n', {
      imports: { probe: { later: { fn: async () => 1, sync: true } } },
      stderr: { write: (s) => { err += s; } },
    });
  } catch (e) {
    thrown = e.message;
  }
  assert.match(thrown + err, /probe\.later returned a Promise, but the host declared it with "sync: true"/);
});

test("functions of Math are called without suspending the program", async () => {
  const log = [];
  const record = { sync: true, fn: (label) => {
    log.push(label);
    if (label === "one") queueMicrotask(() => log.push("job"));
  } };
  const source = `use @std.math
extern probe fn record(label: String)
x := 0.5
probe.record("one")
x = x.sin() + x.cos().pow(2.0) + math.random()
probe.record("two")
println(x > 0.0)
`;
  await runSource(source, { imports: { probe: { record } }, stdout: { write() {} } });
  assert.deepEqual(log.slice(0, 2), ["one", "two"]);
});

const byteLengths = [0, 1, 7, 8, 9, 31, 32, 33, 200, 1057, 70003];
const pattern = (n, seed = 0) => Uint8Array.from({ length: n }, (_, i) => (i * 37 + (i >> 8) + seed) & 0xff);

// The same bytes as vectors that the program keeps in different ways, sent to `host.take`; the
// one that comes back is changed, so that it must be the program's own.
const bytesSource = `extern host {
  fn size(k: Int) Int
  fn take(form: Int, bytes: Vector<Byte>) Void
  fn turned(bytes: Vector<Byte>) Vector<Byte>
}
fn byte(n: Int) Byte { Byte.from_int(n % 256).unwrap() }
fn forms(n: Int) Vector<Vector<Byte>> {
  filled := collect i in 0..n { byte(i * 37 + i / 256) }
  room: Vector<Byte> = []
  for b in filled { room = .append(b) }
  short := room.append(byte(255)).drop_last()
  if n == 0 { return [filled, room, short] }
  tree := room.append(byte(1)).drop_last()
  kept := tree
  tree[n / 2] = byte(1)
  tree[n / 2] = kept[n / 2]
  [filled, room, short, tree, [byte(255)].concat(tree).slice(1, n + 1)]
}
for k in 0..${byteLengths.length} {
  n := host.size(k)
  for v, form in forms(n) {
    host.take(form, v)
    back := host.turned(v)
    first := back
    back = .append(byte(1))
    back[0] = byte(2)
    host.take(form, v)
    host.take(-1, first)
  }
}
`;

for (const [name, wrap] of [["sync", (fn) => fn], ["async", (fn) => async (...args) => fn(...args)]]) {
  test(`byte vectors cross in both directions (${name} externs)`, async () => {
    let size = 0;
    const takes = [];
    const shared = new Uint8Array(70003);
    await runSource(bytesSource, {
      imports: { host: {
        size: (k) => { size = byteLengths[Number(k)]; return size; },
        take: wrap((form, bytes) => {
          assert.ok(bytes instanceof Uint8Array && bytes.buffer.byteLength === bytes.length);
          assert.deepEqual(bytes, form < 0n ? pattern(size).reverse() : pattern(size));
          takes.push(bytes);
        }),
        // The host uses its memory again right after the call.
        turned: wrap((bytes) => {
          const view = shared.subarray(0, bytes.length);
          view.set(bytes.reverse());
          return view;
        }),
      } },
    });
    // What the host got stays as it was.
    assert.equal(takes.length, 3 * (3 + 5 * (byteLengths.length - 1)));
    assert.deepEqual(takes[takes.length - 2], pattern(70003));
  });
}
