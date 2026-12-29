#!/usr/bin/env python3
"""Random libraries whose vectors come from JavaScript, checked against a list model.

    host.py NEW.wasm REFERENCE.wasm FIRST_SEED LAST_SEED

The runtime makes such vectors and may put them straight into a vector, dict or record, or into
the result of reading a file, where the ownership pass has not seen them. Each function gets
all of these, takes vectors out of them, writes, resizes and
stores them, and returns everything it knows. It is called twice with the same arguments.
"""
import json
import os
import random
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

sys.dont_write_bytecode = True
from modes import OUT, RUNTIME, V8_FLAGS, modes

MODES = modes(sys.argv[1], sys.argv[2])
seeds = range(int(sys.argv[3]), int(sys.argv[4]))
SIZES = [1, 2, 3, 31, 32, 33, 64, 65, 100, 1057]
FUNCTIONS = 12
# Type, an element from a number, and its source.
KINDS = [
    ('Int', lambda n: n % 101, str),
    ('Bool', lambda n: n % 3 == 0, lambda v: str(v).lower()),
    ('Float', lambda n: n % 101 / 4, lambda v: f'{float(v)}'),
    ('Byte', lambda n: n % 256, lambda v: f'Byte.from_int({v}).unwrap()'),
]
HEAD = """extern twinkle_runtime {
  fn read_file(path: String) Vector<Byte>!String
}
extern host {
  fn bytes(n: Int) Vector<Byte>
}
pub type P = .{ xs: Vector<ELEM>, ys: Vector<ELEM> }
pub type Q = .{ p: P, rows: Vector<Vector<ELEM>> }
pub type All = .{
  rows: Vector<Vector<ELEM>>,
  dict: Dict<String, Vector<ELEM>>,
  recs: Vector<P>,
  q: Q,
}
type Held = { No, One(Vector<ELEM>) }
fn put(xs: Vector<ELEM>, i: Int, v: ELEM) Vector<ELEM> { xs[i % xs.len()] = v  xs }
fn same(xs: Vector<ELEM>) Vector<ELEM> { xs }
// A library may call the host only while it is loaded.
given := host.bytes(100)
"""
DRIVER = """import { readFileSync, writeFileSync } from 'node:fs';
const [source, calls, runtime] = process.argv.slice(2);
const { compile, loadLib } = await import(runtime);
const plain = (v) => {
  if (typeof v === 'bigint') return Number(v);
  if (v instanceof Uint8Array || Array.isArray(v)) return Array.from(v, plain);
  return v && typeof v === 'object' ? Object.fromEntries(Object.entries(v).map(([k, x]) => [k, plain(x)])) : v;
};
const imports = { host: { bytes: (n) => Uint8Array.from({ length: Number(n) }, (_, i) => i * 7) } };
const lib = await loadLib(await compile(source, { lib: true }), { imports });
const { all, xs, file } = JSON.parse(readFileSync(calls, 'utf8'));
writeFileSync(calls + '.bin', Uint8Array.from(file));
for (const name of Object.keys(lib).filter((n) => n.startsWith('t'))) {
  for (let round = 0; round < 2; round++) console.log(JSON.stringify(plain(lib[name](all, xs, calls + '.bin'))));
}
"""
driver = f'{OUT}/host_driver.mjs'
with open(driver, 'w') as f:
    f.write(DRIVER)


def function(r, t, kind, arguments):
    """The source of one function, and what it returns."""
    ty, elem, lit = kind
    rows = [x[:] for x in arguments['all']['rows']]
    dict_ = {k: x[:] for k, x in arguments['all']['dict'].items()}
    recs = [dict(p) for p in arguments['all']['recs']]
    p, inner = dict(arguments['all']['q']['p']), list(arguments['all']['q']['rows'])
    vs = {'a': arguments['xs'], 'b': arguments['xs'], 'c': rows[0]}
    held = None
    out = ['a := xs', 'b := xs', 'c := all.rows[0]', 'held: Held = .No']
    if ty == 'Byte':
        out.append('file := twinkle_runtime.read_file(path)')
    for _ in range(r.randrange(8, 24)):
        v, x = r.choice('abc'), r.choice('abc')
        i, n = r.randrange(1100), r.randrange(1000)
        j, k = r.randrange(len(rows)), r.choice('kl')
        field = r.choice(['xs', 'ys'])
        w = elem(n)

        def written(xs):
            return xs[:i % len(xs)] + [w] + xs[i % len(xs) + 1:]

        c = r.randrange(24)
        if c < 4:
            out.append(f'{v}[{i} % {v}.len()] = {lit(w)}')
            vs[v] = written(vs[v])
        elif c == 4:
            out.append(f'{v} = .append({lit(w)})')
            vs[v] = vs[v] + [w]
        elif c == 5:
            out.append(f'if {v}.len() > 1 {{ {v} = .drop_last() }}')
            vs[v] = vs[v][:-1] if len(vs[v]) > 1 else vs[v]
        elif c == 6:
            out.append(f'{v} = put({x}, {i}, {lit(w)})')
            vs[v] = written(vs[x])
        elif c == 7:
            out.append(f'{v} = same({x})')
            vs[v] = vs[x]
        elif c < 10:
            out.append(f'{v} = all.rows[{j}]')
            vs[v] = rows[j]
        elif c < 12:
            out.append(f'{v} = all.dict.get("{k}").unwrap()')
            vs[v] = dict_[k]
        elif c == 12:
            out.append(f'{v} = all.recs[0].{field}')
            vs[v] = recs[0][field]
        elif c == 13:
            out.append(f'{v} = all.q.p.{field}')
            vs[v] = p[field]
        elif c == 14:
            out.append(f'{v} = all.q.rows[0]')
            vs[v] = inner[0]
        elif c == 15:
            out.append(f'all.rows[{j}] = {v}')
            rows[j] = vs[v]
        elif c == 16:
            out.append(f'all.rows[{j}][{i} % all.rows[{j}].len()] = {lit(w)}')
            rows[j] = written(rows[j])
        elif c == 17:
            out.append(f'all.dict["{k}"] = {v}')
            dict_[k] = vs[v]
        elif c == 18:
            out.append(f'all.q.p.{field}[{i} % all.q.p.{field}.len()] = {lit(w)}')
            p[field] = written(p[field])
        elif c == 19:
            out.append(f'all.recs[0].{field}[{i} % all.recs[0].{field}.len()] = {lit(w)}')
            recs[0] = {**recs[0], field: written(recs[0][field])}
        elif c == 20:
            out.append(f'held = .One({v})')
            held = vs[v]
        elif c == 21:
            out.append(f'{v} = case held {{ .One(h) => h, .No => {x} }}')
            vs[v] = vs[x] if held is None else held
        elif c == 22 and ty == 'Byte':
            out.append(f'{v} = case file {{ .Ok(content) => content, .Err(_) => {x} }}')
            vs[v] = arguments['file']
        elif c == 23 and ty == 'Byte':
            out.append(f'{v} = given')
            vs[v] = [m * 7 % 256 for m in range(100)]
        else:
            out.append(f'all.q.p.{field} = {v}')
            p[field] = vs[v]
    out.append('return .{ vs: [a, b, c], all }')
    source = f'pub fn t{t}(all: All, xs: Vector<{ty}>, path: String) Out {{\n' + ''.join(f'  {l}\n' for l in out) + '}\n'
    want = {'vs': [vs['a'], vs['b'], vs['c']],
            'all': {'rows': rows, 'dict': dict_, 'recs': recs, 'q': {'p': p, 'rows': inner}}}
    return source, want


def one(seed):
    r = random.Random(seed)
    kind = KINDS[seed % len(KINDS)]
    elem = kind[1]

    def vec():
        n, k = r.choice(SIZES), r.randrange(100)
        return [elem(i * 7 + k) for i in range(n)]

    arguments = {
        'all': {
            'rows': [vec() for _ in range(3)],
            'dict': {'k': vec(), 'l': vec()},
            'recs': [{'xs': vec(), 'ys': vec()}],
            'q': {'p': {'xs': vec(), 'ys': vec()}, 'rows': [vec()]},
        },
        'xs': vec(),
        'file': [i * 7 % 256 for i in range(r.choice(SIZES))],
    }
    parts = [function(r, t, kind, arguments) for t in range(FUNCTIONS)]
    source = (HEAD + 'pub type Out = .{ vs: Vector<Vector<ELEM>>, all: All }\n').replace('ELEM', kind[0])
    want = [w for _, w in parts for _ in range(2)]
    path, calls = f'{OUT}/host_{seed}.tw', f'{OUT}/host_{seed}.json'
    with open(path, 'w') as f:
        f.write(source + ''.join(s for s, _ in parts))
    with open(calls, 'w') as f:
        json.dump(arguments, f)
    problems = []
    for mode, (compiler, env) in MODES.items():
        p = subprocess.run(['deno', 'run', f'--v8-flags={V8_FLAGS}', '-A', driver, path, calls,
                            os.path.join(os.path.dirname(os.path.abspath(env.get('RUNTIME', RUNTIME))), 'index.mjs')],
                           env={**os.environ, 'BOOT_WASM': compiler, **env}, capture_output=True, text=True,
                           timeout=600)
        got = [json.loads(line) for line in p.stdout.splitlines()]
        if got != want:
            differ = [i // 2 for i, w in enumerate(want) if i >= len(got) or got[i] != w]
            problems.append(f'{seed} {mode} differs in {sorted(set(differ))}: {p.stderr[-400:]}')
    os.remove(calls + '.bin')
    if not problems:
        os.remove(path)
        os.remove(calls)
    return problems


bad = 0
with ThreadPoolExecutor(4) as ex:
    for problems in ex.map(one, seeds):
        for p in problems:
            print(p)
            bad += 1
print('programs', len(seeds), 'problems', bad)
sys.exit(bad > 0)
