#!/usr/bin/env python3
"""Counts the objects that programs make when they run, compiled by two compilers.

    python3 tools/program_fuzz/object_counts.py OLD NEW records --seed 1 --count 100
    python3 tools/program_fuzz/object_counts.py OLD NEW --files a.tw b.tw

OLD and NEW are the `boot.wasm` of two compilers. The programs are random ones of a generator, or
the given files. The counts are exact and do not depend on how busy the machine is, so they show
what a time hides: an optimization that makes a record on a way that did without it, or that keeps
a vector from being updated in place. The check fails if a program prints something else, or if
one kind of object is made more often. Needs `deno` and `wasm-tools`.
"""
import argparse
import importlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

sys.dont_write_bytecode = True
import run

RUNTIME = f'{run.ROOT}/tools/js_runtime'
MAKES = re.compile(r'^( +)((?:struct|array)\.new\w* \$(\S+).*)$', re.M)


def deno(*args, **options):
    with open(f'{run.ROOT}/tools/deno_v8_flags') as f:
        flags = f.read().strip()
    return subprocess.run(['deno', 'run', f'--v8-flags={flags}', '-A', *args],
                          capture_output=True, text=True, errors='replace', **options)


def counted(path, compiler, folder):
    """What the program prints, and how many objects of each type it makes."""
    wat, wasm, out = (f'{folder}/main.{end}' for end in ('wat', 'wasm', 'json'))
    built = deno(f'{RUNTIME}/deno_main.mjs', 'build', os.path.abspath(path), '-o', wat,
                 env=dict(os.environ, BOOT_WASM=os.path.abspath(compiler)))
    if built.returncode != 0:
        return None
    kinds = {}

    def add(match):
        kind = kinds.setdefault(match[3], len(kinds))
        return f'{match[0]}\n{match[1]}i32.const {kind}\n{match[1]}call $count_made'
    with open(wat) as f:
        text = MAKES.sub(add, f.read())
    text = text.replace('  (import ', '  (import "count" "made" (func $count_made (param i32)))\n  (import ', 1)
    with open(wat, 'w') as f:
        f.write(text)
    subprocess.run(['wasm-tools', 'parse', wat, '-o', wasm], check=True)
    ran = deno(f'{run.HERE}/count_objects.mjs', wasm, out)
    with open(out) as f:
        numbers = json.load(f)
    made = {kind: numbers[i] or 0 for kind, i in kinds.items() if i < len(numbers)}
    return (ran.returncode, ran.stdout), made


def compare(path, old, new):
    folder = tempfile.mkdtemp()
    try:
        a, b = counted(path, old, folder), counted(path, new, folder)
    finally:
        shutil.rmtree(folder)
    if a is None or b is None:
        return path, '' if a is b else 'only one of them compiles it', {}, {}
    said = [f'{kind} {a[1].get(kind, 0)} -> {n}' for kind, n in b[1].items() if n > a[1].get(kind, 0)]
    if a[0] != b[0]:
        said.insert(0, 'does something else')
    return path, ', '.join(said), a[1], b[1]


def main():
    p = argparse.ArgumentParser(description='Count the objects that programs make. See the start of this file.')
    p.add_argument('old')
    p.add_argument('new')
    p.add_argument('generators', nargs='*')
    p.add_argument('--files', nargs='+', default=[])
    p.add_argument('--seed', type=int, default=1)
    p.add_argument('--count', type=int, default=50)
    p.add_argument('--jobs', type=int, default=4)
    p.add_argument('--verbose', action='store_true', help='the numbers of every program')
    args = p.parse_args()

    files, folder = list(args.files), tempfile.mkdtemp()
    for name in args.generators:
        generator = importlib.import_module(name)
        for seed in range(args.seed, args.seed + args.count):
            for i, program in enumerate(generator.generate(seed)):
                run.write(program, f'{folder}/{name}/{seed}/{i}')
                files.append(f'{folder}/{name}/{seed}/{i}/main.tw')
    before, after, bad = {}, {}, 0
    with ThreadPoolExecutor(args.jobs) as pool:
        for path, said, a, b in pool.map(lambda f: compare(f, args.old, args.new), files):
            for total, numbers in ((before, a), (after, b)):
                for kind, n in numbers.items():
                    total[kind] = total.get(kind, 0) + n
            if said or args.verbose:
                name = path.replace(folder + '/', '')
                print(f'{name}: {sum(a.values())} -> {sum(b.values())} {said}', flush=True)
            bad += bool(said)
    shutil.rmtree(folder)
    for kind in sorted(before.keys() | after.keys(), key=lambda k: after.get(k, 0) - before.get(k, 0)):
        if before.get(kind, 0) != after.get(kind, 0) and (args.files or kind.startswith('rt_')):
            print(f'  {kind:40} {before.get(kind, 0):12} -> {after.get(kind, 0):12}')
    print(f'{len(files)} programs, {sum(before.values())} -> {sum(after.values())} objects, {bad} not as expected')
    return bad > 0


if __name__ == '__main__':
    sys.exit(main())
