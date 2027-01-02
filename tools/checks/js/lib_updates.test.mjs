// `Cell.update` in libraries, with and without tasks: an error leaves no cell locked, and a function that changes the
// cell that it is called for is an error, also if the host is in between.

import { test } from "node:test";
import assert from "node:assert/strict";
import { compile, loadLib } from "../../../src/runtime/js/index.mjs";

const REFUSED = /the function changes the cell/;
const TASK = "Task.spawn(fn() { 1 }).await()\n";

const CELLS = `c := Cell.new(0)
d := Cell.new("")
pub fn get() Int { c.get() }
pub fn set(n: Int) Void { c.set(n) }
pub fn add(n: Int) Int { c.update(fn(old) { old + n }) }
pub fn fail() Int { c.update(fn(_) { error("no") }) }
pub fn fail_inside() Int {
  c.update(fn(n) {
    d.update(fn(_) { error("no") })
    n
  })
}
pub fn change_itself() Int {
  c.update(fn(n) {
    c.set(7)
    n
  })
}
pub fn with(f: fn(Int) Int) Int { c.update(fn(n) { f(n) }) }
pub fn with_it(f: fn(Int) Int) Int { c.update(f) }
pub fn failing() fn(Int) Int {
  fn(n: Int) Int { c.update(fn(_) { error("no \${n}") }) }
}
`;

for (const [kind, more] of [["without tasks", ""], ["with tasks", TASK]]) {
  const library = (source) => compile({ source: source + more }, { lib: true });

  test(`${kind}, a cell can be changed after its update failed`, async () => {
    const lib = await loadLib(await library(CELLS));
    const failing = lib.failing();
    const failures = [
      [() => lib.fail(), /no/],
      [() => lib.fail_inside(), /no/],
      [() => lib.change_itself(), REFUSED],
      [() => failing(3), /no 3/],
      [() => lib.with_it(() => { throw new Error("from the host"); }), /from the host/],
      [() => lib.with(() => { throw new Error("from the host"); }), /from the host/],
    ];
    let value = 0n;
    for (const [fail, message] of failures) {
      assert.throws(fail, message);
      assert.equal(lib.get(), value);
      assert.equal(lib.add(1), value + 1n);
      value += 2n;
      lib.set(value);
    }
  });

  test(`${kind}, the host must not change a cell while it is updated`, async () => {
    const lib = await loadLib(await library(CELLS));
    assert.equal(lib.with((n) => n + lib.get() + 2n), 2n);
    assert.equal(lib.with_it((n) => n * 3n), 6n);
    assert.equal(lib.get(), 6n);
    for (const change of [() => lib.set(5), () => lib.add(5), () => lib.with((n) => n)]) {
      assert.throws(() => lib.with((n) => { change(); return n; }), REFUSED);

      // The host may keep that error to itself. The cell is still being updated then.
      const update = (n) => {
        assert.throws(change, REFUSED);
        assert.throws(change, REFUSED);
        return n + 1n;
      };
      const before = lib.get();
      assert.equal(lib.with(update), before + 1n);
    }
    lib.set(1);
    assert.equal(lib.add(1), 2n);
  });

  test(`${kind}, a cell with an object of the host is updated`, async () => {
    const lib = await loadLib(await library(`extern host {
  type Node
  fn other(node: Node) Node
  fn name(node: Node) String
  fn first() Node
}
c := Cell.new(host.first())
pub fn step() String { host.name(c.update(fn(node) { host.other(node) })) }
pub fn change_itself() Void {
  c.update(fn(node) {
    c.set(node)
    node
  })
  {}
}
`), { imports: { host: {
      first: () => ({ name: "a" }),
      other: (node) => ({ name: `${node.name}b` }),
      name: (node) => node.name,
    } } });
    assert.equal(lib.step(), "ab");
    assert.throws(() => lib.change_itself(), REFUSED);
    assert.equal(lib.step(), "abb");
  });
}
