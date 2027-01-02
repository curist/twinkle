// A record with one field is its field in a compiled library. For the host it is a record.

import { test } from "node:test";
import assert from "node:assert/strict";
import { compile, loadLib, runSource } from "../../../src/runtime/js/index.mjs";

const load = async (source, options) => loadLib(await compile({ source }, { lib: true }), options);

const TYPES = `
pub type Address = .{ at: Int }
pub type Block = .{ start: Address, size: Int }
`;

test("a record with one field goes both ways", async () => {
  const lib = await load(`${TYPES}
pub origin: Address = .{ at: 7 }
pub fn next(a: Address) Address { .{ at: a.at + 1 } }
pub fn block(a: Address) Block { .{ start: a, size: 2 } }
pub fn end(b: Block) Address { .{ at: b.start.at + b.size } }
`);
  assert.deepEqual(lib.origin, { at: 7n });
  assert.deepEqual(lib.next({ at: 1n }), { at: 2n });
  assert.deepEqual(lib.next({ at: 2n ** 62n }), { at: 2n ** 62n + 1n });
  assert.deepEqual(lib.block({ at: 3n }), { start: { at: 3n }, size: 2n });
  assert.deepEqual(lib.end({ start: { at: 5n }, size: 4n }), { at: 9n });
});

for (const [type, a, b] of [["Int", 1n, 2n], ["Float", 1.5, 2.5], ["Bool", true, false], ["Byte", 7, 200],
  ["String", "a", "\u{1F600}"], ["Vector<Int>", [1n], []], ["Vector<Byte>", [1, 2], []],
  ["Dict<String, Int>", { x: 1n }, {}]]) {
  test(`a record that holds only one ${type}, alone and in vectors, dicts and records`, async () => {
    const lib = await load(`
pub type Only = .{ it: ${type} }
pub type Around = .{ only: Only }
pub type Beside = .{ around: Around, n: Int }
pub type All = .{ list: Vector<Around> }
pub fn same(x: Around) Around { x }
pub fn beside(x: Around, n: Int) Beside { .{ around: x, n } }
pub fn turned(all: All) All { .{ list: [all.list[1], all.list[0]] } }
pub fn list(xs: Vector<Only>) Vector<Only> { xs.append(xs[0]) }
pub fn dict(d: Dict<String, Only>) Dict<String, Only> { d["b"] = d["a"].unwrap_or_else(fn() { error("none") }) d }
pub fn besides(xs: Vector<Beside>) Vector<Beside> { xs }
`);
    // Bytes come back in an array of their own type.
    const plain = (value) => value instanceof Uint8Array ? Array.from(value)
      : Array.isArray(value) ? value.map(plain)
      : value && typeof value === "object"
        ? Object.fromEntries(Object.entries(value).map(([k, v]) => [k, plain(v)]))
        : value;
    const only = (it) => ({ only: { it } });
    assert.deepEqual(plain(lib.same(only(a))), only(a));
    assert.deepEqual(plain(lib.beside(only(b), 4n)), { around: only(b), n: 4n });
    assert.deepEqual(plain(lib.turned({ list: [only(a), only(b)] })), { list: [only(b), only(a)] });
    assert.deepEqual(plain(lib.list([{ it: a }, { it: b }])), [{ it: a }, { it: b }, { it: a }]);
    assert.deepEqual(plain(lib.dict({ a: { it: a } })), { a: { it: a }, b: { it: a } });
    const besides = [{ around: only(a), n: 1n }, { around: only(b), n: 2n }];
    assert.deepEqual(plain(lib.besides(besides)), besides);
  });
}

test("only a library that needs a runtime with such records says so", async () => {
  const names = async (source) =>
    WebAssembly.Module.imports(new WebAssembly.Module(await compile({ source }, { lib: true }))).map((i) => i.name);
  const form = "one_field_records";
  assert.deepEqual(await names(`${TYPES}\npub fn next(a: Address) Address { a }`), [form]);
  assert.ok((await names(`${TYPES}\npub fn all(b: Vector<Block>) Int { b.len() }`)).includes(form));
  assert.ok(!(await names(`${TYPES}\npub fn all(b: Vector<Int>) Int { Address.{ at: b.len() }.at }`)).includes(form));
});

test("a record that holds nothing", async () => {
  const lib = await load(`
pub type Nothing = .{ it: Void }
pub type Beside = .{ nothing: Nothing, n: Int }
pub fn made() Nothing { .{ it: {} } }
pub fn taken(x: Nothing, n: Int) Int { n }
pub fn beside(n: Int) Beside { .{ nothing: .{ it: {} }, n } }
pub fn many() Vector<Nothing> { [made(), made()] }
pub fn number(b: Beside) Int { b.n }
`);
  assert.deepEqual(lib.made(), { it: undefined });
  assert.equal(lib.taken({ it: undefined }, 3n), 3n);
  assert.deepEqual(lib.beside(2n), { nothing: { it: undefined }, n: 2n });
  assert.equal(lib.number({ nothing: { it: undefined }, n: 5n }), 5n);
  assert.deepEqual(lib.many(), [{ it: undefined }, { it: undefined }]);
});

test("a record that holds a function", async () => {
  const lib = await load(`
pub type Step = .{ go: fn(Int) Int }
pub fn adder(n: Int) Step { .{ go: fn(x: Int) { x + n } } }
pub fn twice(s: Step, x: Int) Int { (s.go)((s.go)(x)) }
pub type Beside = .{ step: Step, n: Int }
pub fn beside(n: Int) Beside { .{ step: adder(n), n } }
`);
  assert.equal(lib.adder(5n).go(1n), 6n);
  assert.equal(lib.twice({ go: (n) => n * 3n }, 2n), 18n);
  // Functions are not for the host beside other fields.
  assert.equal(lib.beside, undefined);
});

test("a function that takes a record with one field is not for the host", async () => {
  const lib = await load(`${TYPES}
pub fn walk(f: fn(Address) Address) Address { f(.{ at: 1 }) }
pub fn one() Int { 1 }
`);
  assert.equal(lib.walk, undefined);
  assert.equal(lib.one(), 1n);
});

test("a record around a value of the host, wherever it is", async () => {
  const seen = [];
  const host = {
    make: (n) => ({ n: Number(n) }),
    find: (n) => n > 1n ? { n: Number(n) } : null,
    show: (item) => { seen.push(item.n); },
  };
  const source = `
extern host {
  type Item
  fn make(n: Int) Item
  fn find(n: Int) Item?
  fn show(item: Item) Void
}
type Held = .{ item: Item }
type Maybe = .{ found: Item? }
type Around = .{ held: Held? }
fn show(h: Held) Void { host.show(h.item) }
fn wrap(n: Int) Held { .{ item: host.make(n) } }
fn find(n: Int) Held? { host.find(n).map(fn(item) { Held.{ item } }) }
fn through<T>(x: T) T { x }

show(through(wrap(1)))
all := collect i in 2..5 { wrap(i) }
all[1] = wrap(9)
for h in all { show(h) }
for i in 1..3 { case find(i) { .Some(h) => show(h), .None => {} } }
maybe := Maybe.{ found: host.find(1) }
println(maybe.found.is_none())
maybe.found = host.find(5)
case through(maybe).found { .Some(item) => host.show(item), .None => {} }
many: Vector<Maybe?> = [.None, .Some(.{ found: .None }), .Some(maybe)]
println(many.map(fn(m) { case m { .None => "none", .Some(x) => if x.found.is_none() { "empty" } else { "full" } } }).join(" "))
around := Around.{ held: find(6) }
f := fn() { around.held.map(show) }
f() {}
d: Dict<String, Held> = Dict.new()
d["a"] = wrap(7)
show(d["a"].unwrap())
c := Cell.new(wrap(8))
show(c.get())
`;
  const out = [];
  await runSource(source, { imports: { host }, stdout: { write: (text) => { out.push(text); } } });
  assert.deepEqual(seen, [1, 2, 9, 4, 2, 5, 6, 7, 8]);
  assert.equal(out.join(""), "true\nnone empty full\n");
});
