// `@std.json` against the JSON of JavaScript: what each of them reads, and what it writes.

import { test } from "node:test";
import assert from "node:assert/strict";
import { compile, loadLib } from "../../../src/runtime/js/index.mjs";

const { again, one_string } = await loadLib(await compile({ source: `
use @std.json
// The value of a text, written again, or "!" and what is wrong with it.
pub fn again(text: String) String {
  case json.parse(text) {
    .Ok(value) => value.to_string(),
    .Err(message) => "!".concat(message),
  }
}
pub fn one_string(s: String) String {
  json.Json.Str(s).to_string()
}
` }, { lib: true }));

const theirs = (text) => {
  try {
    return JSON.stringify(JSON.parse(text));
  } catch {
    return "!";
  }
};

// Equal texts for all but the differences that docs/API.md names, which have tests of their own below.
const same = (text) => {
  const ours = again(text);
  const wanted = theirs(text);
  if (wanted === "!") assert.ok(ours.startsWith("!"), `${text} is ${ours} here and an error in JavaScript`);
  // JavaScript puts keys that look like numbers first, also in what it reads from us.
  else if (/"[0-9]+" *:/.test(ours)) assert.equal(theirs(ours), wanted, `of ${text}`);
  else assert.equal(ours, wanted, `of ${text}`);
};

// The same numbers in each run.
const random = (seed) => () => {
  seed = (seed + 0x6d2b79f5) | 0;
  let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
  t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
  return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
};

test("numbers", () => {
  const right = ["0", "-0", "0.0", "-0.0", "1", "-1", "10", "1.0", "1.50", "0.1", "1e3", "1E3", "1e+3", "1e-3", "1.5e300", "1e21",
    "123456789012345680000", "1e-7", "0.000001", "5e-324", "2e-324", "1.7976931348623157e308", "1e309", "-1e309", "9007199254740991",
    "-9007199254740991", "9223372036854775808", "-9223372036854775809", "18446744073709551616", "3.141592653589793238462643383279",
    "0.1e1", "1e00", "1e-00", `1${"0".repeat(400)}`, `0.${"0".repeat(400)}1`, "0.30000000000000004"];
  const wrong = ["-", "+1", "01", "-01", "00", ".5", "5.", "1.e3", "1e", "1e+", "1e1.5", "0x10", "1_000", "NaN", "Infinity", "-Infinity", "1 2",
    "--1", "- 1", "1a", "١"];
  for (const text of [...right, ...wrong]) same(text);
  for (const text of right) assert.ok(!again(text).startsWith("!"), text);
});

test("numbers of any bits", () => {
  const next = random(1);
  const bits = new DataView(new ArrayBuffer(8));
  for (let i = 0; i < 2000; i++) {
    bits.setUint32(0, next() * 2 ** 32);
    bits.setUint32(4, next() * 2 ** 32);
    const x = bits.getFloat64(0);
    // Whole numbers that Int can hold and a double cannot are exact here.
    if (Number.isFinite(x) && !(Number.isInteger(x) && Math.abs(x) >= 2 ** 53 && Math.abs(x) < 2 ** 64)) same(String(x));
  }
});

test("escapes", () => {
  for (const c of 'abcdefghijklmnopqrstuvwxyzABCDEFU0123456789"\\/\'` \n\u0000é') same(`"\\${c}"`);
  for (const text of ['"\\u"', '"\\u1"', '"\\u12"', '"\\u123"', '"\\u12G4"', '"\\u+123"', '"\\u 123"', '"\\u00e9\\u00E9"', '"\\u0000"', '"\\u2028\\u2029"',
    '"\\', '"\\"', '"', '"a', "'a'", '"\\u{41}"', '"\\x41"', '"\ufeff"', '"\u007f\u0080"', '"\\ud83d\\udc4d"', '"\\uD83D\\uDC4D"', '"👍"']) same(text);
  for (let code = 0; code < 0x300; code++) {
    same(`"${String.fromCharCode(code)}"`);
    same(`"\\u${code.toString(16).padStart(4, "0")}"`);
    assert.equal(one_string(String.fromCharCode(code)), JSON.stringify(String.fromCharCode(code)));
  }
});

test("halves of surrogate pairs are an error here, since no String can hold them", () => {
  for (const text of ['"\\ud834"', '"\\udd1e"', '"\\udd1e\\ud834"', '"\\ud834\\ud834"', '"\\ud834x"', '"\\ud834\\n"', '"\\ud834\\u0041"', '{"\\ud834":1}',
    '"\\ud834\\ud834\\udd1e"']) {
    assert.ok(!theirs(text).startsWith("!"), text);
    assert.match(again(text), /^!.*surrogate/, text);
  }
});

test("structure and space", () => {
  for (const text of ["", " ", "[]", "{}", " [ ] ", "\t\n\r [1 , 2]", "[1,]", "[,1]", "[1 2]", "[", "]", "[[]", "{", '{"a"}', '{"a":}', '{"a":1,}', "{a:1}", '{1:2}',
    '{"a":1 "b":2}', '{"a":1,"a":2}', '{"b":1,"a":2,"b":3}', '{"":0}', '{"__proto__":1}', "null", "nul", "nulls", "Null", "true", "True", "false", "falsey",
    "[null,true,false]", "\u00a0[]", "\ufeff[]", "\v[]", "\f[]", "[]\u2028", "//a\n1", "/**/1", "1//", "undefined", "[1,,2]", "\u0000", "1\u0000",
    '{"a":[{"b":{"c":[1,2,{"d":null}]}}]}', "[]]", "{}}", "[}", "{]"]) same(text);
});

test("texts with changes in any place", () => {
  const next = random(2);
  const pieces = ["{", "}", "[", "]", ",", ":", '"', "\\", "\\u00", "d83d", "0", "1", "-", ".", "e", "E", "+", "null", "true", " ", "\n", "\t", "a", "é", "👍", "/", "\u0001"];
  const start = '{"name":"Ada \\u00e9\\n\\"x\\"","list":[1,-2.5e-3,true,null,{"a":""}],"n":123456}';
  let read = 0;
  for (let i = 0; i < 4000; i++) {
    const letters = [...start];
    for (let k = next() * 4; k > 0; k--) {
      letters.splice(next() * letters.length, next() * 3, ...(next() < 0.7 ? [pieces[Math.floor(next() * pieces.length)]] : []));
    }
    const text = letters.join("");
    if (/\\u[dD]/.test(text)) continue;
    same(text);
    if (!theirs(text).startsWith("!")) read++;
  }
  assert.ok(read > 200, `only ${read} texts could be read, so this compares little else`);
});

test("differences that are wanted", () => {
  // Exact, where a double is not.
  assert.equal(again("9007199254740993"), "9007199254740993");
  assert.equal(again("9223372036854775807"), "9223372036854775807");
  // In the order of the text, where JavaScript begins with the keys that look like numbers.
  assert.equal(again('{"b":1,"2":2,"1":3}'), '{"b":1,"2":2,"1":3}');
  // The stack of a server is no place for a hostile text.
  assert.match(again("[".repeat(100000)), /^!nested too deeply/);
});
