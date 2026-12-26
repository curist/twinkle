// Can a vector be flat at run time, without a static ownership proof?
//
// Hand-written Wasm GC, no Twinkle compiler involved. Needs `wasm-tools` on the PATH.
//   node bench.mjs
//
// A vector without a root already keeps all elements in its tail. The design under test
// lets that tail have any length ("flat"). An owned flat vector is written in place. A
// shared one that is written either becomes a tree (`flat->tree`) or is copied whole
// (`flat copy`). Becoming a tree rewrites the shared header, so that every holder of the
// old version benefits and the conversion happens once.
//
//   static  a flat array the compiler has proven to be owned; no ownership checks
//   tree    the persistent tree with ownership bits, as in the runtime uniqueness spike
//   flat    the design under test
import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const get = (o, f) => `(struct.get $V $${f} ${o})`;
const L = (n) => `(local.get $${n})`;
const bounds = (v, i) => `(if (i32.ge_u ${i} ${get(v, "len")}) (then (unreachable)))`;
const forLoop = (id, i, from, to, body) => `(local.set $${i} ${from})
  (block $b${id} (loop $l${id} (br_if $b${id} (i32.ge_s ${L(i)} ${to})) ${body}
    (local.set $${i} (i32.add ${L(i)} (i32.const 1))) (br $l${id})))`;

// How each variant reads and writes. `v` names a local; `i` is a side-effect free expression.
const M = (o) => `(struct.get $M $data ${o})`;
const variants = {
  static: {
    ty: "(ref $M)", make: "$mk_static", alias: null,
    get: (v, i) => `(block (result i64) (if (i32.ge_u ${i} (struct.get $M $len ${L(v)})) (then (unreachable))) (array.get $AI ${M(L(v))} ${i}))`,
    set: (v, i, x) => `(if (i32.ge_u ${i} (struct.get $M $len ${L(v)})) (then (unreachable))) (array.set $AI ${M(L(v))} ${i} ${x})`,
  },
  tree: {
    ty: "(ref $V)", make: "$mk_tree",
    get: (v, i) => `(block (result i64) ${bounds(L(v), i)} (call $get_tree ${L(v)} ${i}))`,
    set: (v, i, x) => `${bounds(L(v), i)} (local.set $${v} (call $set_tree ${L(v)} ${i} ${x}))`,
  },
  flat: {
    ty: "(ref $V)", make: "$mk_flat",
    get: (v, i) => `(block (result i64) ${bounds(L(v), i)}
      (if (result i64) (ref.is_null ${get(L(v), "root")}) (then (array.get $AI ${get(L(v), "tail")} ${i}))
        (else (call $get_tree ${L(v)} ${i}))))`,
    set: (v, i, x) => `${bounds(L(v), i)}
      (if (i32.eq ${get(L(v), "own")} (i32.const 4)) (then (array.set $AI ${get(L(v), "tail")} ${i} ${x}))
        (else (local.set $${v} (call $set_flat_slow ${L(v)} ${i} ${x}))))`,
  },
};

const runtime = `
  (type $AI (array (mut i64)))
  (type $Kids (array (mut eqref)))
  (type $Node (struct (field $kids (ref $Kids)) (field $own (mut i32))))
  ;; own: 1 = tail, 2 = root, 4 = flat and owned. Not zero means that nobody else holds this header.
  (type $V (struct (field $len i32) (field $shift (mut i32)) (field $root (mut (ref null $Node)))
    (field $tail (mut (ref $AI))) (field $own (mut i32))))
  (type $M (struct (field $data (mut (ref $AI))) (field $len (mut i32))))
  (type $Box (struct (field i64)))
  (type $AB (array (mut anyref)))
  (type $VB (struct (field $len i32) (field $tail (ref $AB)) (field $own (mut i32))))
  (global $copy_flat (export "copy_flat") (mut i32) (i32.const 0))

  (func $copy_ai (param $a (ref $AI)) (result (ref $AI)) (local $r (ref $AI))
    (local.set $r (array.new_default $AI (array.len ${L("a")})))
    (array.copy $AI $AI ${L("r")} (i32.const 0) ${L("a")} (i32.const 0) (array.len ${L("a")})) ${L("r")})
  (func $copy_node (param $n (ref $Node)) (result (ref $Node)) (local $k (ref $Kids))
    (local.set $k (array.new_default $Kids (i32.const 32)))
    (array.copy $Kids $Kids ${L("k")} (i32.const 0) (struct.get $Node $kids ${L("n")}) (i32.const 0) (i32.const 32))
    (struct.new $Node ${L("k")} (i32.const 0)))

  (func $get_tree (param $v (ref $V)) (param $i i32) (result i64)
    (local $off i32) (local $n (ref $Node)) (local $s i32)
    (local.set $off (i32.sub ${get(L("v"), "len")} (array.len ${get(L("v"), "tail")})))
    (if (i32.ge_s ${L("i")} ${L("off")})
      (then (return (array.get $AI ${get(L("v"), "tail")} (i32.sub ${L("i")} ${L("off")})))))
    (local.set $n (ref.as_non_null ${get(L("v"), "root")}))
    (local.set $s ${get(L("v"), "shift")})
    (block $done (loop $walk
      (br_if $done (i32.le_s ${L("s")} (i32.const 5)))
      (local.set $n (ref.cast (ref $Node) (array.get $Kids (struct.get $Node $kids ${L("n")})
        (i32.and (i32.shr_u ${L("i")} ${L("s")}) (i32.const 31)))))
      (local.set $s (i32.sub ${L("s")} (i32.const 5))) (br $walk)))
    (array.get $AI (ref.cast (ref $AI) (array.get $Kids (struct.get $Node $kids ${L("n")})
      (i32.and (i32.shr_u ${L("i")} (i32.const 5)) (i32.const 31)))) (i32.and ${L("i")} (i32.const 31))))

  (func $set_tree (param $v (ref $V)) (param $i i32) (param $x i64) (result (ref $V))
    (local $off i32) (local $n (ref $Node)) (local $s i32) (local $bit i32) (local $k i32)
    (local $c (ref $Node)) (local $leaf (ref $AI))
    (local.set $off (i32.sub ${get(L("v"), "len")} (array.len ${get(L("v"), "tail")})))
    (if (i32.eqz ${get(L("v"), "own")}) (then
      (local.set $v (struct.new $V ${get(L("v"), "len")} ${get(L("v"), "shift")} ${get(L("v"), "root")} ${get(L("v"), "tail")} (i32.const 0)))))
    (if (i32.ge_s ${L("i")} ${L("off")}) (then
      (if (i32.eqz (i32.and ${get(L("v"), "own")} (i32.const 1))) (then
        (struct.set $V $tail ${L("v")} (call $copy_ai ${get(L("v"), "tail")}))
        (struct.set $V $own ${L("v")} (i32.or ${get(L("v"), "own")} (i32.const 1)))))
      (array.set $AI ${get(L("v"), "tail")} (i32.sub ${L("i")} ${L("off")}) ${L("x")})
      (return ${L("v")})))
    (if (i32.eqz (i32.and ${get(L("v"), "own")} (i32.const 2))) (then
      (struct.set $V $root ${L("v")} (call $copy_node (ref.as_non_null ${get(L("v"), "root")})))
      (struct.set $V $own ${L("v")} (i32.or ${get(L("v"), "own")} (i32.const 2)))))
    (local.set $n (ref.as_non_null ${get(L("v"), "root")}))
    (local.set $s ${get(L("v"), "shift")})
    (loop $walk
      (local.set $k (i32.and (i32.shr_u ${L("i")} ${L("s")}) (i32.const 31)))
      (local.set $bit (i32.shl (i32.const 1) ${L("k")}))
      (if (i32.gt_s ${L("s")} (i32.const 5)) (then
        (local.set $c (ref.cast (ref $Node) (array.get $Kids (struct.get $Node $kids ${L("n")}) ${L("k")})))
        (if (i32.eqz (i32.and (struct.get $Node $own ${L("n")}) ${L("bit")})) (then
          (local.set $c (call $copy_node ${L("c")}))
          (array.set $Kids (struct.get $Node $kids ${L("n")}) ${L("k")} ${L("c")})
          (struct.set $Node $own ${L("n")} (i32.or (struct.get $Node $own ${L("n")}) ${L("bit")}))))
        (local.set $n ${L("c")})
        (local.set $s (i32.sub ${L("s")} (i32.const 5))) (br $walk))))
    (local.set $leaf (ref.cast (ref $AI) (array.get $Kids (struct.get $Node $kids ${L("n")}) ${L("k")})))
    (if (i32.eqz (i32.and (struct.get $Node $own ${L("n")}) ${L("bit")})) (then
      (local.set $leaf (call $copy_ai ${L("leaf")}))
      (array.set $Kids (struct.get $Node $kids ${L("n")}) ${L("k")} ${L("leaf")})
      (struct.set $Node $own ${L("n")} (i32.or (struct.get $Node $own ${L("n")}) ${L("bit")}))))
    (array.set $AI ${L("leaf")} (i32.and ${L("i")} (i32.const 31)) ${L("x")})
    ${L("v")})

  ;; Give a flat vector a tree, in its own header.
  (func $to_tree (param $v (ref $V)) (local $a (ref $AI)) (local $leaf (ref $AI)) (local $off i32)
    (local $cnt i32) (local $up i32) (local $i i32) (local $j i32) (local $s i32)
    (local $lvl (ref $Kids)) (local $next (ref $Kids)) (local $g (ref $Kids))
    (if (i32.le_s ${get(L("v"), "len")} (i32.const 32)) (then (return)))
    (local.set $a ${get(L("v"), "tail")})
    (local.set $off (i32.and (i32.sub ${get(L("v"), "len")} (i32.const 1)) (i32.const -32)))
    (local.set $cnt (i32.shr_u ${L("off")} (i32.const 5)))
    (local.set $lvl (array.new_default $Kids (select ${L("cnt")} (i32.const 32) (i32.gt_s ${L("cnt")} (i32.const 32)))))
    ${forLoop("leaf", "i", "(i32.const 0)", L("cnt"), `
      (local.set $leaf (array.new_default $AI (i32.const 32)))
      (array.copy $AI $AI ${L("leaf")} (i32.const 0) ${L("a")} (i32.shl ${L("i")} (i32.const 5)) (i32.const 32))
      (array.set $Kids ${L("lvl")} ${L("i")} ${L("leaf")})`)}
    (local.set $s (i32.const 5))
    (block $top (loop $level
      (br_if $top (i32.le_s ${L("cnt")} (i32.const 32)))
      (local.set $up (i32.shr_u (i32.add ${L("cnt")} (i32.const 31)) (i32.const 5)))
      (local.set $next (array.new_default $Kids (select ${L("up")} (i32.const 32) (i32.gt_s ${L("up")} (i32.const 32)))))
      ${forLoop("grp", "i", "(i32.const 0)", L("up"), `
        (local.set $g (array.new_default $Kids (i32.const 32)))
        (local.set $j (i32.sub ${L("cnt")} (i32.shl ${L("i")} (i32.const 5))))
        (if (i32.gt_s ${L("j")} (i32.const 32)) (then (local.set $j (i32.const 32))))
        (array.copy $Kids $Kids ${L("g")} (i32.const 0) ${L("lvl")} (i32.shl ${L("i")} (i32.const 5)) ${L("j")})
        (array.set $Kids ${L("next")} ${L("i")} (struct.new $Node ${L("g")} (i32.const 0)))`)}
      (local.set $lvl ${L("next")}) (local.set $cnt ${L("up")})
      (local.set $s (i32.add ${L("s")} (i32.const 5))) (br $level)))
    (local.set $leaf (array.new_default $AI (i32.sub ${get(L("v"), "len")} ${L("off")})))
    (array.copy $AI $AI ${L("leaf")} (i32.const 0) ${L("a")} ${L("off")} (array.len ${L("leaf")}))
    (struct.set $V $tail ${L("v")} ${L("leaf")})
    (struct.set $V $shift ${L("v")} ${L("s")})
    (struct.set $V $own ${L("v")} (i32.const 0))
    (struct.set $V $root ${L("v")} (struct.new $Node ${L("lvl")} (i32.const 0))))

  (func $set_flat_slow (param $v (ref $V)) (param $i i32) (param $x i64) (result (ref $V))
    (if (ref.is_null ${get(L("v"), "root")}) (then
      (if (i32.or (global.get $copy_flat) (i32.le_s ${get(L("v"), "len")} (i32.const 32))) (then
        (local.set $v (struct.new $V ${get(L("v"), "len")} (i32.const 0) (ref.null $Node) (call $copy_ai ${get(L("v"), "tail")}) (i32.const 4)))
        (array.set $AI ${get(L("v"), "tail")} ${L("i")} ${L("x")})
        (return ${L("v")})))
      (call $to_tree ${L("v")})))
    (call $set_tree ${L("v")} ${L("i")} ${L("x")}))

  (func $data (param $n i32) (param $seed i32) (result (ref $AI)) (local $a (ref $AI)) (local $i i32) (local $z i64)
    (local.set $a (array.new_default $AI ${L("n")}))
    ${forLoop("d", "i", "(i32.const 0)", L("n"), `
      (local.set $z (i64.extend_i32_u ${L("i")}))
      (array.set $AI ${L("a")} ${L("i")} (if (result i64) ${L("seed")}
        (then (i64.rem_s (i64.add (i64.add (i64.mul (i64.mul ${L("z")} ${L("z")}) (i64.const 48271)) (i64.mul ${L("z")} (i64.const 12345))) (i64.const 67)) (i64.extend_i32_u ${L("n")})))
        (else (i64.const 1))))`)} ${L("a")})
  (func $mk_static (param $n i32) (param $seed i32) (result (ref $M)) (struct.new $M (call $data ${L("n")} ${L("seed")}) ${L("n")}))
  (func $mk_flat (param $n i32) (param $seed i32) (result (ref $V))
    (struct.new $V ${L("n")} (i32.const 0) (ref.null $Node) (call $data ${L("n")} ${L("seed")}) (i32.const 4)))
  (func $mk_tree (param $n i32) (param $seed i32) (result (ref $V)) (local $v (ref $V))
    (local.set $v (struct.new $V ${L("n")} (i32.const 0) (ref.null $Node) (call $data ${L("n")} ${L("seed")}) (i32.const 0)))
    (call $to_tree ${L("v")}) ${L("v")})

  (func $get_b (param $v (ref $VB)) (param $i i32) (result i64)
    (struct.get $Box 0 (ref.cast (ref $Box) (array.get $AB (struct.get $VB $tail ${L("v")}) ${L("i")}))))
  (func $set_b (param $v (ref $VB)) (param $i i32) (param $x i64) (result (ref $VB)) (local $a (ref $AB))
    (if (i32.eqz (struct.get $VB $own ${L("v")})) (then
      (local.set $a (array.new_default $AB (array.len (struct.get $VB $tail ${L("v")}))))
      (array.copy $AB $AB ${L("a")} (i32.const 0) (struct.get $VB $tail ${L("v")}) (i32.const 0) (array.len ${L("a")}))
      (local.set $v (struct.new $VB (struct.get $VB $len ${L("v")}) ${L("a")} (i32.const 1)))))
    (array.set $AB (struct.get $VB $tail ${L("v")}) ${L("i")} (struct.new $Box ${L("x")})) ${L("v")})
  (func $mk_boxed (param $n i32) (param $seed i32) (result (ref $VB))
    (struct.new $VB ${L("n")} (array.new $AB (struct.new $Box (i64.const 0)) ${L("n")}) (i32.const 0)))
`;

const programs = Object.entries(variants).map(([name, k]) => {
  const plus1 = (e) => `(i32.add ${e} (i32.const 1))`;
  const sum = (id, v) => `(local.set $acc (i64.const 0)) ${forLoop(id, "i", "(i32.const 0)", L("n"),
    `(local.set $acc (i64.add ${L("acc")} (i64.mul (i64.extend_i32_u ${L("i")}) ${k.get(v, L("i"))})))`)}`;
  const shared = name === "static" ? "" : `
  (func (export "shared_bubble_${name}") (param $n i32) (result i64) (local $i i32) (local $acc i64) (local $old ${k.ty}) (local $v ${k.ty}) (local $t i64)
    (local.set $old (call ${k.make} ${L("n")} (i32.const 1)))
    (struct.set $V $own ${L("old")} (i32.const 0))
    (local.set $v (call $bubble_${name} ${L("old")}))
    ${sum("s1", "v")} (local.set $t ${L("acc")}) ${sum("s2", "old")}
    (i64.add (i64.mul ${L("t")} (i64.const 3)) ${L("acc")}))
  ;; One alias, then a write to every element, each round. The alias is kept until the next round.
  (func (export "snapshot_${name}") (param $n i32) (param $rounds i32) (result i64)
    (local $i i32) (local $r i32) (local $acc i64) (local $t i64) (local $old ${k.ty}) (local $v ${k.ty})
    (local.set $v (call ${k.make} ${L("n")} (i32.const 1))) (local.set $old ${L("v")})
    ${forLoop("r", "r", "(i32.const 0)", L("rounds"), `
      (local.set $old ${L("v")}) (struct.set $V $own ${L("v")} (i32.const 0))
      ${forLoop("w", "i", "(i32.const 0)", L("n"), k.set("v", L("i"), `(i64.add ${k.get("v", L("i"))} (i64.const 1))`))}`)}
    ${sum("s1", "v")} (local.set $t ${L("acc")}) ${sum("s2", "old")}
    (i64.add (i64.mul ${L("t")} (i64.const 3)) ${L("acc")}))
  ;; One alias for every write.
  (func (export "alias_each_${name}") (param $n i32) (param $writes i32) (result i64)
    (local $i i32) (local $j i32) (local $r i32) (local $acc i64) (local $t i64) (local $old ${k.ty}) (local $v ${k.ty})
    (local.set $v (call ${k.make} ${L("n")} (i32.const 1))) (local.set $old ${L("v")})
    ${forLoop("r", "r", "(i32.const 0)", L("writes"), `
      (local.set $j (i32.rem_u (i32.mul ${L("r")} (i32.const 7919)) ${L("n")}))
      (local.set $old ${L("v")}) (struct.set $V $own ${L("v")} (i32.const 0))
      ${k.set("v", L("j"), `(i64.add ${k.get("v", L("j"))} (i64.const 1))`)}`)}
    ${sum("s1", "v")} (local.set $t ${L("acc")}) ${sum("s2", "old")}
    (i64.add (i64.mul ${L("t")} (i64.const 3)) ${L("acc")}))
  ;; Every write starts from the same old version.
  (func (export "branch_old_${name}") (param $n i32) (param $writes i32) (result i64)
    (local $i i32) (local $j i32) (local $r i32) (local $acc i64) (local $t i64) (local $old ${k.ty}) (local $v ${k.ty})
    (local.set $old (call ${k.make} ${L("n")} (i32.const 1)))
    (struct.set $V $own ${L("old")} (i32.const 0)) (local.set $v ${L("old")})
    ${forLoop("r", "r", "(i32.const 0)", L("writes"), `
      (local.set $j (i32.rem_u (i32.mul ${L("r")} (i32.const 7919)) ${L("n")}))
      (local.set $v ${L("old")})
      ${k.set("v", L("j"), "(i64.const 5)")}`)}
    ${sum("s1", "v")} (local.set $t ${L("acc")}) ${sum("s2", "old")}
    (i64.add (i64.mul ${L("t")} (i64.const 3)) ${L("acc")}))`;
  return `
  (func $bubble_${name} (param $v ${k.ty}) (result ${k.ty}) (local $n i32) (local $i i32) (local $j i32) (local $m i32) (local $t i64)
    (local.set $n (struct.get ${name === "static" ? "$M" : "$V"} $len ${L("v")}))
    ${forLoop("o", "i", "(i32.const 0)", L("n"), `
      (local.set $m (i32.sub (i32.sub ${L("n")} ${L("i")}) (i32.const 1)))
      ${forLoop("i", "j", "(i32.const 0)", L("m"), `
        (if (i64.gt_s ${k.get("v", L("j"))} ${k.get("v", plus1(L("j")))}) (then
          (local.set $t ${k.get("v", L("j"))})
          ${k.set("v", L("j"), k.get("v", plus1(L("j"))))}
          ${k.set("v", plus1(L("j")), L("t"))}))`)}`)} ${L("v")})
  (func (export "bubble_${name}") (param $n i32) (result i64) (local $i i32) (local $acc i64) (local $v ${k.ty})
    (local.set $v (call $bubble_${name} (call ${k.make} ${L("n")} (i32.const 1)))) ${sum("s", "v")} ${L("acc")})
  (func $clear_${name} (param $v ${k.ty}) (param $i i32) (param $n i32) (result ${k.ty}) (local $k i32)
    (local.set $k (i32.add ${L("i")} ${L("i")}))
    (block $out (loop $go (br_if $out (i32.ge_s ${L("k")} ${L("n")})) ${k.set("v", L("k"), "(i64.const 0)")}
      (local.set $k (i32.add ${L("k")} ${L("i")})) (br $go))) ${L("v")})
  (func (export "sieve_${name}") (param $n i32) (result i64) (local $i i32) (local $acc i64) (local $v ${k.ty})
    (local.set $v (call ${k.make} ${L("n")} (i32.const 0)))
    ${forLoop("s", "i", "(i32.const 2)", L("n"), `(if (i64.ne ${k.get("v", L("i"))} (i64.const 0)) (then
      (local.set $acc (i64.add ${L("acc")} (i64.const 1)))
      (local.set $v (call $clear_${name} ${L("v")} ${L("i")} ${L("n")}))))`)} ${L("acc")})
  ;; Reads only. For tree and flat the vector is a tree, to show what the extra branch costs.
  (func (export "read_tree_${name}") (param $n i32) (param $rounds i32) (result i64) (local $i i32) (local $r i32) (local $j i32) (local $acc i64) (local $v ${k.ty})
    (local.set $v (call ${name === "static" ? "$mk_static" : "$mk_tree"} ${L("n")} (i32.const 1)))
    ${forLoop("r", "r", "(i32.const 0)", L("rounds"), forLoop("i", "i", "(i32.const 0)", L("n"), `
      (local.set $j (i32.rem_u (i32.mul ${L("i")} (i32.const 7919)) ${L("n")}))
      (local.set $acc (i64.add ${L("acc")} (i64.mul ${k.get("v", L("i"))} ${k.get("v", L("j"))})))`))} ${L("acc")})
  ${shared}`;
}).join("\n");

// permute: six elements, so never a tree. What differs is boxing and the state record.
const permute = [
  { name: "static", ty: "(ref $M)", mk: "$mk_static", ...variants.static, state: false },
  { name: "unboxed", ty: "(ref $V)", mk: "$mk_flat", ...variants.flat, state: true },
  { name: "unboxed_no_record", ty: "(ref $V)", mk: "$mk_flat", ...variants.flat, state: false },
  { name: "boxed", ty: "(ref $VB)", mk: "$mk_boxed", state: true,
    get: (v, i) => `(call $get_b ${L(v)} ${i})`, set: (v, i, x) => `(local.set $${v} (call $set_b ${L(v)} ${i} ${x}))` },
].map((k) => {
  const swap = `(func $swap_${k.name} (param $v ${k.ty}) (param $i i32) (param $j i32) (result ${k.ty}) (local $a i64) (local $b i64)
    (local.set $a ${k.get("v", L("i"))}) (local.set $b ${k.get("v", L("j"))})
    ${k.set("v", L("i"), L("b"))} ${k.set("v", L("j"), L("a"))} ${L("v")})`;
  const n1 = `(i32.sub ${L("n")} (i32.const 1))`;
  const run = (call) => `(func (export "permute_${k.name}") (param $reps i32) (result i64) (local $r i32) (local $acc i64)
    ${forLoop("r", "r", "(i32.const 0)", L("reps"), `(local.set $acc (i64.add ${L("acc")} ${call}))`)} ${L("acc")})`;
  if (!k.state) return `${swap}
  (func $perm_${k.name} (param $v ${k.ty}) (param $c i64) (param $n i32) (result ${k.ty} i64) (local $i i32)
    (local.set $c (i64.add ${L("c")} (i64.const 1)))
    (if ${L("n")} (then
      (call $perm_${k.name} ${L("v")} ${L("c")} ${n1}) (local.set $c) (local.set $v)
      (local.set $i ${n1})
      (loop $go
        (local.set $v (call $swap_${k.name} ${L("v")} ${n1} ${L("i")}))
        (call $perm_${k.name} ${L("v")} ${L("c")} ${n1}) (local.set $c) (local.set $v)
        (local.set $v (call $swap_${k.name} ${L("v")} ${n1} ${L("i")}))
        (local.set $i (i32.sub ${L("i")} (i32.const 1)))
        (br_if $go (i32.ge_s ${L("i")} (i32.const 0))))))
    ${L("v")} ${L("c")})
  (func $once_${k.name} (result i64) (local $c i64) (call $perm_${k.name} (call ${k.mk} (i32.const 6) (i32.const 0)) (i64.const 0) (i32.const 6)) (local.set $c) (drop) ${L("c")})
  ${run(`(call $once_${k.name})`)}`;
  const S = `$S_${k.name}`, f = (x) => `(struct.get ${S} $${x} ${L("s")})`;
  return `${swap}
  (type ${S} (struct (field $v ${k.ty}) (field $c i64)))
  (func $perm_${k.name} (param $s (ref ${S})) (param $n i32) (result (ref ${S})) (local $i i32)
    (local.set $s (struct.new ${S} ${f("v")} (i64.add ${f("c")} (i64.const 1))))
    (if ${L("n")} (then
      (local.set $s (call $perm_${k.name} ${L("s")} ${n1}))
      (local.set $i ${n1})
      (loop $go
        (local.set $s (struct.new ${S} (call $swap_${k.name} ${f("v")} ${n1} ${L("i")}) ${f("c")}))
        (local.set $s (call $perm_${k.name} ${L("s")} ${n1}))
        (local.set $s (struct.new ${S} (call $swap_${k.name} ${f("v")} ${n1} ${L("i")}) ${f("c")}))
        (local.set $i (i32.sub ${L("i")} (i32.const 1)))
        (br_if $go (i32.ge_s ${L("i")} (i32.const 0))))))
    ${L("s")})
  ${run(`(struct.get ${S} $c (call $perm_${k.name} (struct.new ${S} (call ${k.mk} (i32.const 6) (i32.const 0)) (i64.const 0)) (i32.const 6)))`)}`;
}).join("\n");

const dir = mkdtempSync(join(tmpdir(), "flat-storage-"));
writeFileSync(join(dir, "m.wat"), `(module ${runtime} ${programs} ${permute})`);
execFileSync("wasm-tools", ["parse", join(dir, "m.wat"), "-o", join(dir, "m.wasm")], { stdio: "inherit" });
const bytes = readFileSync(join(dir, "m.wasm"));
rmSync(dir, { recursive: true });
const x = new WebAssembly.Instance(new WebAssembly.Module(bytes)).exports;

// The expected values, computed on plain JS arrays that are copied for every new version.
const init = (n) => Array.from({ length: n }, (_, i) => Number((BigInt(i) * BigInt(i) * 48271n + BigInt(i) * 12345n + 67n) % BigInt(n)));
const dot = (a) => a.reduce((s, e, i) => s + BigInt(e) * BigInt(i), 0n);
const pair = (v, old) => dot(v) * 3n + dot(old);
const sorted = (n) => init(n).sort((a, b) => a - b);
const steps = (n, w, fromOld) => {
  let v = init(n), old = v;
  for (let r = 0; r < w; r++) {
    const j = (Math.imul(r, 7919) >>> 0) % n;
    if (!fromOld) old = v;
    v = old.slice();
    v[j] = fromOld ? 5 : v[j] + 1;
  }
  return pair(v, old);
};
const model = {
  bubble: (n) => dot(sorted(n)),
  shared_bubble: (n) => pair(sorted(n), init(n)),
  snapshot: (n, r) => pair(init(n).map((e) => e + r), init(n).map((e) => e + r - 1)),
  alias_each: (n, w) => steps(n, w, false),
  branch_old: (n, w) => steps(n, w, true),
};

const V = (name, fn, copy = 0) => ({ name, fn, copy });
const sharedSet = (p) => [V("tree", `${p}_tree`), V("flat->tree", `${p}_flat`), V("flat copy", `${p}_flat`, 1)];
const plain = (p) => [V("static", `${p}_static`), V("tree", `${p}_tree`), V("flat", `${p}_flat`)];
const cases = [
  ["bubble in a helper, 2000", "bubble", [2000], plain("bubble")],
  ["sieve, writes in a helper, 5000", "sieve", [5000], plain("sieve")],
  ["permute, 6 elements", "permute", [100], ["static", "unboxed_no_record", "unboxed", "boxed"].map((n) => V(n, `permute_${n}`))],
  ["read a tree, 100000", "read_tree", [100000, 1], plain("read_tree")],
  ["read a small vector, 20", "read_tree", [20, 5000], plain("read_tree")],
  ["bubble on a vector that was shared, 2000", "shared_bubble", [2000], sharedSet("shared_bubble")],
  ["snapshot, then write all, 10000", "snapshot", [10000, 20], sharedSet("snapshot")],
  ...[100, 1000, 10000, 100000].map((n) => [`share before every write, ${n}`, "alias_each", [n, 2000], sharedSet("alias_each")]),
  ["write an old version again, 10000", "branch_old", [10000, 2000], sharedSet("branch_old")],
];

const samples = 11, minMs = 12;
const time = (v, args, reps) => {
  x.copy_flat.value = v.copy;
  const t = performance.now();
  for (let i = 0; i < reps; i++) x[v.fn](...args);
  return (performance.now() - t) / reps;
};
let wrong = 0;
for (const [title, prog, args, vs] of cases) {
  const results = vs.map((v) => { x.copy_flat.value = v.copy; return x[v.fn](...args); });
  const want = model[prog] ? model[prog](...args) : results[0];
  results.forEach((r, i) => { if (r !== want) { wrong++; console.log(`WRONG ${title} ${vs[i].name}: ${r}, expected ${want}`); } });
  const reps = vs.map((v) => {
    const until = performance.now() + 60; // long enough to reach optimized code
    let n = 0, last = Infinity;
    while (performance.now() < until || n < 3) { last = Math.min(last, time(v, args, 1)); n++; }
    return Math.max(1, Math.ceil(minMs / last));
  });
  const ts = vs.map(() => []);
  for (let s = 0; s < samples; s++) vs.forEach((v, i) => ts[i].push(time(v, args, reps[i])));
  console.log(`\n${title}`);
  const med = ts.map((a) => a.sort((p, q) => p - q)[samples >> 1]);
  vs.forEach((v, i) => console.log(`  ${v.name.padEnd(18)} ${med[i].toFixed(3).padStart(9)} ms  [${ts[i][0].toFixed(3)}-${ts[i][samples - 1].toFixed(3)}]  median ${(med[i] / med[0]).toFixed(2)}x, fastest ${(ts[i][0] / ts[0][0]).toFixed(2)}x`));
}
console.log(wrong ? `\n${wrong} WRONG RESULTS` : "\nall results as expected");
process.exitCode = wrong ? 1 : 0;
