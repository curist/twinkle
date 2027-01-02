// What only the host can see of the array that versions of a vector share (docs/design/vector-tails.md).
import { test } from "node:test";
import assert from "node:assert/strict";
import v8 from "node:v8";
import vm from "node:vm";
import { compile, loadLib } from "../../../src/runtime/js/index.mjs";

v8.setFlagsFromString("--expose-gc");
const gc = vm.runInNewContext("gc");

const kept = `
extern host {
  type Node
  fn node(n: Int) Node
}
type State = .{ old: Vector<Node>, new: Vector<Node> }
state := Cell.new(State.{ old: [], new: [] })
fn add(xs: Vector<Node>, n: Int) Vector<Node> { xs.append(host.node(n)) }
fn change(f: fn(State) State) Void { state.update(f) }
pub fn fill(n: Int) Void {
  change(fn(s) {
    for i in 0..n { s.new = add(s.new, i) }
    s
  })
}
pub fn drop_last() Void { change(fn(s) { State.{ old: s.old, new: s.new.drop_last() } }) }
pub fn cut(n: Int) Void { change(fn(s) { State.{ old: s.old, new: s.new.slice(0, n) } }) }
pub fn overwrite(i: Int, n: Int) Void { change(fn(s) { State.{ old: s.old, new: s.new.set_at(i, host.node(n)) } }) }
pub fn keep_old() Void { change(fn(s) { State.{ old: s.new, new: s.new } }) }
pub fn forget_new() Void { change(fn(s) { State.{ old: s.old, new: [] } }) }
pub fn forget_old() Void { change(fn(s) { State.{ old: [], new: s.new } }) }
`;

async function load() {
  const refs = new Map();
  const node = (n) => {
    const made = { n };
    refs.set(Number(n), new WeakRef(made));
    return made;
  };
  const lib = await loadLib(await compile({ source: kept }, { lib: true }), { imports: { host: { node: { fn: node, sync: true } } } });
  // The numbers of the nodes that something still leads to.
  const alive = async () => {
    for (let i = 0; i < 3; i++) {
      await new Promise((done) => setImmediate(done));
      gc();
    }
    return [...refs].filter(([, ref]) => ref.deref()).map(([n]) => n);
  };
  return { lib, alive };
}

test("a vector does not keep an element that was removed from it", async () => {
  const { lib, alive } = await load();
  lib.fill(6);
  assert.deepEqual(await alive(), [0, 1, 2, 3, 4, 5]);
  lib.drop_last();
  assert.deepEqual(await alive(), [0, 1, 2, 3, 4]);
  lib.overwrite(1, 9);
  assert.deepEqual(await alive(), [0, 2, 3, 4, 9]);
  lib.cut(2);
  assert.deepEqual(await alive(), [0, 9]);
});

test("an old version keeps the later elements in its array until it is gone", async () => {
  const { lib, alive } = await load();
  lib.fill(5);
  lib.keep_old();
  lib.fill(7);
  lib.forget_new();
  // The numbers from 0 on were given again to the later elements, in the same array of 8.
  assert.deepEqual(await alive(), [0, 1, 2]);
  lib.forget_old();
  assert.deepEqual(await alive(), []);
});

// Here nothing but the function has the vector, so that it changes in place.
test("a vector that is used as a stack keeps only what is on it", async () => {
  const source = (call) => `
extern host {
  type Node
  fn node(n: Int) Node
  fn check(at: Int) Void
}
// The code that waits has no element in a variable of its own.
fn add(xs: Vector<Node>, from: Int, n: Int) Vector<Node> {
  for i in from..from + n { xs = .append(host.node(i)) }
  xs
}
fn run(size: Int, versions: Bool) Int {
  xs := add([], 0, size)
  old := if versions { xs } else { [] }
  for i in 0..size {
    xs = .drop_last()
    if i % 13 == 0 or xs.len() % 32 < 2 { host.check(xs.len()) }
  }
  xs = add(xs, 1000, 1)
  xs = add(xs, 1001, 40)
  for _ in 0..40 { xs = .drop_last() }
  host.check(xs.len())
  xs.len() + old.len()
}
if ${call} == 0 { error("the vector is gone") }
`;
  for (const [size, versions] of [[70, false], [40, false], [20, false], [70, true]]) {
    const refs = new Map();
    const seen = [];
    const node = (n) => {
      const made = { n };
      refs.set(Number(n), new WeakRef(made));
      return made;
    };
    const check = async (length) => {
      for (let i = 0; i < 2; i++) {
        await new Promise((done) => setImmediate(done));
        gc();
      }
      seen.push([Number(length), [...refs].filter(([, ref]) => ref.deref()).map(([n]) => n)]);
    };
    // Code at the top level can wait for the host.
    const bytes = await compile({ source: source(`run(${size}, ${versions})`) }, { lib: true });
    await loadLib(bytes, { imports: { host: { node: { fn: node, sync: true }, check: { fn: check } } } });
    const last = seen.pop();
    const all = [...Array(size).keys()];
    for (const [length, alive] of seen) {
      assert.deepEqual(alive, versions ? all : all.slice(0, length), `${size} down to ${length}`);
    }
    assert.deepEqual(last[1], versions ? [...all, 1000] : [1000]);
  }
});

test("a list from the host may have null where a Void is", async () => {
  const source = `
pub fn versions(xs: Vector<Void>) Vector<Int> {
  a := xs.append({})
  b := a.append(xs[0]).append({})
  c := a.append({})
  d := b.append(xs[1])
  [xs.len(), a.len(), b.len(), c.len(), d.len(), d.concat(b).len()]
}
`;
  const lib = await loadLib(await compile({ source }, { lib: true }));
  assert.deepEqual(lib.versions([null, null]), [2n, 3n, 5n, 4n, 6n, 11n]);
});
