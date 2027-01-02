#!/usr/bin/env python3
"""Compare every function of docs/API.md with a model in Python. See README.md."""
import argparse
import collections
import json
import os
import random
import re
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, HERE)
sys.path.insert(1, f'{ROOT}/tools/checks/native')
import models
import outside
import regexps
from values import HELPERS, TRAP, Int, Trap, int_data, same, wrap
from check import LIMIT, limited, not_killed

regexps.rules(models.F)
NOT_FUNCTIONS = {'RegexError', 'CompileOptions', 'Match'}
STRING_PARTS = {'Core (builtin)', 'Prelude (auto-imported, no import needed)', 'Unicode helpers (prelude)'}
OUTSIDE = ('I/O.', '@std.fs.', '@std.io', '@std.net.', '@std.proc.', '@std.time.', '@std.timestamp.timestamp.now',
           *(f'@std.http.{name}' for name in ('http.on_port', 'http.serve', 'http.start', 'port', 'stop', 'wait', 'to_string', 'client.send', 'client.open')))     # sections of outside.py, and functions
# Only a native program can call them. tools/checks/native/calls_check.py does.
OF_C = '@std.cffi.'
# Few, since each has to compile the parts of the library that it uses. As many as `--jobs`, so that they run side by side.
PROGRAMS = 4
TYPES = {'queue': 'Queue', 'heap': 'Heap', 'buffer': 'Buffer'}


def key_of(section, name):
    return name if name.startswith(section + '.') else f'{section}.{name}'


def documented():
    """The functions in the tables of docs/API.md, in their order."""
    section, out = '', []
    for line in open(f'{ROOT}/docs/API.md', encoding='utf-8'):
        if line.startswith('#'):
            title = re.sub(r'\\?<.*|[`\\]', '', line.strip('# \n'))
            section = 'String' if title in STRING_PARTS else '@std.io' if title.startswith('@std.io') else title
        elif m := re.fullmatch(r'`(@std\.io[.\w]*)`:\n', line):
            section = m[1]
        elif section not in ('Primitive Types', 'Built-in Types', 'Tuples') and (m := re.match(r'\| (`[^|]+`(?: / `[^|]+`)*) \| ', line)):
            names = [re.sub(r'\(.*|^(\.|buf\.|v\.)', '', re.sub(r'\(.*', '', n)) for n in re.findall('`([^`]+)`', m[1])]
            for n in names:
                n = n if '.' in n or '.' not in names[0] else names[0].rsplit('.', 1)[0] + '.' + n
                if n not in NOT_FUNCTIONS and not key_of(section, n).startswith(OF_C) and key_of(section, n) not in out:
                    out.append(key_of(section, n))
    return out


def cases_of(entry, r, count):
    out = []
    for _ in range(count if entry.args else 1):
        args = []
        for t in entry.args:
            args.append(t.make(r, args))
        try:
            want = entry.result.printed(entry.model(*args))
        except Trap:
            want = TRAP
        out.append((args, want))
    return out


def program(entries):
    """One function for each entry, and one that calls it for each of its cases, which it reads from a file: they
    would be most of what has to be compiled. The program is the same for all seeds. A case runs in a task, which
    survives a trap."""
    uses = sorted({u for _, e, _ in entries for u in e.uses} | {'fs', 'proc', 'queue'})
    head = [f'use @std.{u}' for u in uses] + [f'use @std.{u}.{{{TYPES[u]}}}' for u in uses if u in TYPES and u != 'buffer']
    body, calls = [], []
    for n, e, _ in entries:
        names = 'abcd'[:len(e.args)]
        params = ', '.join(f'{x}: {t.name}' for x, t in zip(names, e.args))
        body.append(f'fn f{n}({params}) String {{\n r := {e.code}\n {e.result.show("r")}\n}}')
        read = ''.join(f'  {x}: {t.name} = {t.read}\n' for x, t in zip(names, e.args))
        body.append(f'fn g{n}(d: Inputs) {{\n for i in 0..d.int() {{\n{read}  guarded("{n} ${{i}}", fn() {{ f{n}({", ".join(names)}) }})\n }}\n}}')
        calls.append(f'from_first({n}, g{n})')
    return '\n'.join(head + [HELPERS] + body + calls) + '\n'


def write_inputs(entries, folder):
    """A file with the cases of each entry, for `program`."""
    os.makedirs(folder)
    for n, e, cases in entries:
        with open(f'{folder}/{n}', 'wb') as f:
            f.write((int_data(len(cases)) + ''.join(t.data(v) for args, _ in cases for t, v in zip(e.args, args))).encode())


def answers(command, entries, folder):
    """What a program prints for each case. It says on stderr which one it begins. If it ends early, it goes on after the
    function that ended it."""
    write_inputs(entries, folder)
    got, rest = {}, entries
    while rest:
        p = subprocess.run(limited([*command, folder, str(rest[0][0])], LIMIT), capture_output=True, text=True, errors='replace',
                           stdin=subprocess.DEVNULL, timeout=20 * LIMIT, env={**os.environ, 'NO_COLOR': '1'})
        got |= {(case[0], case[1]): case[2] for line in p.stdout.split('\n') if len(case := line.split(' ', 2)) == 3}
        if p.returncode == 0:
            break
        *_, said = re.split(r'^(?=case \d+ \d+$)', p.stderr, flags=re.M)
        at = re.match(r'case (\d+) (\d+)\n', said)
        if not at:
            raise SystemExit(f'a program ends with code {p.returncode} before its first case:\n{p.stderr.strip()[:3000]}')
        code = next(e.code for n, e, _ in rest if str(n) == at[1])
        not_killed(p.returncode, [*command, f'in case {at[2]} of {code}'])
        got[at[1], at[2]] = f'STOPPED {p.returncode} {said[at.end():].strip()[:600]}'
        rest = [e for e in rest if e[0] > int(at[1])]
    return got


def run(compiler, entries, folder):
    path = f'{folder}/p{entries[0][0]}.tw'
    with open(path, 'w', encoding='utf-8') as f:
        f.write(program(entries))
    return answers([compiler, 'run', path, '--'], entries, f'{path}.inputs')


def differences(prepared, got):
    """Yields (entry, arguments, result, the right result or None if it has that)."""
    for n, e, cases in prepared:
        for i, (values, want) in enumerate(cases):
            have = got.get((str(n), str(i)), 'NOTHING')
            yield e, values, have, None if have == want or e.close and same(have, want) else want


def check_this_check(compiler, folder):
    """A wrong answer and a function that ends the program have to be seen, and nothing else."""
    codes = {'right': 'a + 1', 'wrong': 'a + 2', 'after': 'a + 1',
             'ends': '{ _ := proc.command(["sh", "-c", "kill -TERM $PPID"]).run()\n a + 1 }'}
    entries = [models.Entry(key, codes[key], [Int], Int, lambda a: wrap(a + 1)) for key in ('right', 'wrong', 'ends', 'after')]
    prepared = [(n, e, cases_of(e, random.Random(n), 3)) for n, e in enumerate(entries)]
    seen = [(e.key, have.split(' ')[0]) for e, _, have, want in differences(prepared, run(compiler, prepared, folder)) if want is not None]
    wrong = [('wrong', str(wrap(a + 2))) for (a,), _ in prepared[1][2]]
    if seen != wrong + [('ends', 'STOPPED'), ('ends', 'NOTHING'), ('ends', 'NOTHING')]:
        raise SystemExit(f'mistakes on purpose were not noticed as they should: {seen}')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--compiler', default=f'{ROOT}/tools/build/twk_on_node.sh')
    p.add_argument('--cases', type=int, default=40, help='cases for each entry')
    p.add_argument('--seed', type=int, default=None)
    p.add_argument('--only', default='', help='a part of the name of the functions to compare')
    p.add_argument('--jobs', type=int, default=4)
    p.add_argument('--show', type=int, default=3, help='differences to print for each function')
    p.add_argument('--json', help='write the state of each function to this file')
    p.add_argument('--inside', action='store_true', help='leave out files, streams and processes')
    args = p.parse_args()
    seed = args.seed if args.seed is not None else random.randrange(10**6)
    print(f'seed {seed}')
    start = time.time()

    functions = documented()
    keys = {e.key for e in models.ENTRIES}
    chosen = [(n, e) for n, e in enumerate(models.ENTRIES) if args.only in e.key]
    prepared = [(n, e, cases_of(e, random.Random(f'{seed} {n}'), args.cases)) for n, e in chosen]
    groups = [g for g in (prepared[i::PROGRAMS] for i in range(PROGRAMS)) if g]
    compared, differing = collections.Counter(), collections.defaultdict(list)
    with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(args.jobs) as pool:
        os.mkdir(f'{folder}/itself')
        itself = pool.submit(check_this_check, args.compiler, f'{folder}/itself')
        for group, got in zip(groups, pool.map(lambda g: run(args.compiler, g, folder), groups)):
            for e, values, have, want in differences(group, got):
                compared[e.key] += 1
                if want is not None:
                    differing[e.key].append((e.code, values, have, want))
        itself.result()
    if args.only in outside.KEYS and not args.inside:
        for key, right in outside.check(args.compiler):
            keys.add(key)
            compared[key] += 1
            if not right:
                differing[key].append(('tools/checks/library/outside.py', [], 'something else', 'as described there'))

    for key, found in differing.items():
        print(f'\n{key}: {len(found)} of {compared[key]} differ')
        for code, values, have, want in found[:args.show]:
            print(f'  {code}   with {str(values)[1:-1][:300]}\n    gives  {have[:300]}\n    not    {want[:300]}')
    if args.inside:
        functions = [f for f in functions if f in keys or not f.startswith(OUTSIDE)]
    missing = [f for f in functions if f not in keys] if not args.only else []
    unknown = [k for k in keys if k not in functions and k.split('.')[0] not in ('Operators', 'Tuples')] if not args.only else []
    for f in missing:
        print(f'{f} is in docs/API.md but has no model')
    for k in unknown:
        print(f'{k} has a model but is not in docs/API.md')
    if args.json:
        with open(args.json, 'w', encoding='utf-8') as f:
            json.dump({k: {'cases': compared[k], 'differ': len(differing.get(k, []))} for k in functions + sorted(keys - set(functions))}, f, indent=1, ensure_ascii=False)
    print(f'\n{len(compared)} functions and operators compared, {len(differing)} differ, {len(missing)} without a model, {time.time() - start:.0f} s')
    sys.exit(bool(differing or missing or unknown))


if __name__ == '__main__':
    main()
