#!/usr/bin/env python3
"""Random edits in one language server, compared after each step with a new server.

    python3 tools/fuzz/edits/run.py --seconds 120
    python3 tools/fuzz/edits/run.py --seed 7 --count 1 --keep
    python3 tools/fuzz/edits/run.py --real src/lib/lsp/range.tw     # edits in a copy of the compiler

It compiles src/tests/replay_edits.tw with --compiler, so it tests the sources of this checkout."""
import argparse
import itertools
import json
import os
import random
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, HERE)
import projects
import real


def as_steps(states, r):
    """What a client sends to go from each state to the next one. `states` has the name of each
    edit and the files, with whether they are on disk. Files that are not are always open."""
    steps, opened, shown, disk = [], set(), {}, {}
    for name, files in states:
        ops = []

        def add(kind, file, text=''):
            ops.append({'kind': kind, 'file': file, 'text': text})

        for file in [f for f in opened if f not in files]:
            opened.discard(file)
            add('close', file)
        for file, (text, on_disk) in files.items():
            wanted = not on_disk or (r.random() < .9 if file in opened else r.random() < (.05 if steps else .5))
            if on_disk and file not in disk:
                add('write', file, text)
                disk[file] = text
            if wanted and file not in opened:
                add('open', file, text)
                opened.add(file)
            elif not wanted and file in opened:
                add('close', file)
                opened.discard(file)
            elif wanted and shown.get(file) != text:
                add('change', file, text)
            if not wanted and disk[file] != text:
                add('write', file, text)
                disk[file] = text
            shown[file] = text
        steps.append({'name': name, 'ops': ops})
    return steps


def with_main(states):
    for name, files in states:
        yield name, {'main.tw': (''.join(f'use {file[:-3]}\n' for file in files), True), **files}


def judge(seed, args):
    folder = f'{args.out}/{"real" if args.real else "projects"}/{seed}'
    shutil.rmtree(folder, ignore_errors=True)
    os.makedirs(folder)
    # With entries in twinkle.toml the server analyzes from there, else from each open file.
    entry = args.real and args.real.removeprefix('src/') or 'main.tw'
    with open(f'{folder}/twinkle.toml', 'w') as f:
        f.write('[project]\nname = "edits"\n' + (f'entries = ["{entry}"]\n' if seed % 2 else ''))
    states = real.steps(ROOT, args.real, seed, args.steps, folder) if args.real else projects.steps(seed, args.steps)
    if seed % 2 and not args.real:
        states = with_main(states)
    with open(f'{folder}/steps.json', 'w') as f:
        json.dump(as_steps(states, random.Random(seed)), f)
    run = subprocess.run([args.compiler, folder, f'{folder}/steps.json', str(seed), str(args.positions)],
                         env={**os.environ, 'BOOT_WASM': args.program}, capture_output=True, text=True, errors='replace')
    lines = run.stdout.strip().split('\n')
    if run.returncode:
        with open(f'{folder}/failure.txt', 'w') as f:
            f.write(run.stdout + run.stderr)
        return f'{folder}/failure.txt\n' + '\n'.join(x[:1500] for x in lines[:-1][:6] + run.stderr.split('\n')[:12]), lines[-1]
    if not args.keep:
        shutil.rmtree(folder)
    return None, lines[-1]


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--seed', type=int, default=int(time.time()) % 10**6 * 100)
    p.add_argument('--count', type=int)
    p.add_argument('--seconds', type=float)
    p.add_argument('--steps', type=int, default=30, help='edits per project (default: 30)')
    p.add_argument('--positions', type=int, default=6, help='requests per file and step (default: 6)')
    p.add_argument('--jobs', type=int, default=4)
    p.add_argument('--real', metavar='FILE', help='edit this module of the compiler and those it imports')
    p.add_argument('--keep', action='store_true', help='keep the steps that pass too')
    p.add_argument('--compiler', default=f'{ROOT}/tools/build/twk_on_node.sh')
    p.add_argument('--program', help='the compiled replay_edits.tw (default: compile it)')
    p.add_argument('--out', default=f'{ROOT}/target/edit_fuzz')
    args = p.parse_args()
    if args.count is None and args.seconds is None:
        args.seconds = 60
    os.makedirs(args.out, exist_ok=True)
    if not args.program:
        args.program = f'{args.out}/replay_edits.wasm'
        subprocess.run([args.compiler, 'build', f'{ROOT}/src/tests/replay_edits.tw', '-o', args.program], check=True,
                       stdout=subprocess.DEVNULL)
    end = time.monotonic() + args.seconds if args.seconds else float('inf')
    seeds = range(args.seed, args.seed + args.count) if args.count else itertools.count(args.seed)
    done = failed = answers = skipped = last = 0
    with ThreadPoolExecutor(args.jobs) as pool:
        def work():
            for seed in own:
                if time.monotonic() > end:
                    return
                yield pool.submit(judge, seed, args), seed
        own, running = iter(seeds), []
        source = work()
        while True:
            running += itertools.islice(source, args.jobs - len(running))
            if not running:
                break
            future, seed = running.pop(0)
            problem, summary = future.result()
            done += 1
            words = summary.split()
            if len(words) > 8 and words[0].isdigit():
                answers, skipped, last = answers + int(words[0]), skipped + int(words[3]), last + int(words[8])
            if problem:
                failed += 1
                print(f'seed {seed}: {problem}\n', flush=True)
    print(f'{done} projects from seed {args.seed}, {answers} answers compared, {skipped} files without a result, {last} answers from the last check, {failed} failed')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
