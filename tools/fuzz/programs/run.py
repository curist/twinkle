#!/usr/bin/env python3
"""Compile and run random programs whose outcome is known. See README.md."""
import argparse
import glob
import importlib
import itertools
import math
import os
import re
import shutil
import signal
import subprocess
import sys
import time
import traceback
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, HERE)
from case import Broken, Program, Ran, Rejected, agrees

sys.path.insert(1, f'{ROOT}/tools/checks/native')
from check import limited

GENERATORS = ['values', 'closures', 'order', 'exits', 'inference', 'modules', 'equality', 'keys', 'tasks', 'turns',
              'vectors', 'vector_flows', 'large_vectors', 'vector_versions', 'index_writes', 'captures', 'function_values',
              'options', 'iterators', 'patterns', 'records',
              'dicts', 'small_helpers', 'decided', 'dropped', 'one_field']
# Errors of the compiler itself, or of the engine, that no program should see.
INTERNAL = re.compile(r"compiler bug|internal|CompileError|WebAssembly|illegal cast|null pointer|unreachable"
                      r"|unresolved|call stack|stack exhausted|verifier")
# Warnings and runtime errors: a headline, lines that point into the source, and a trace.
EXPECTED = re.compile(r'^(warning|error): .*\n?(( *-->| *\d* *\|| *=).*\n?)*(\n?(  (at |\(no |\.\.\. ).*\n?)+)?', re.M)
PHASES = ('parse:', 'resolve:', 'import:', 'check:', 'lower:')


def indented(text):
    """Indents a program by its braces, to make a saved one readable."""
    out, depth = [], 0
    for line in text.split('\n'):
        line = line.strip()
        closing = len(line) - len(line.lstrip('})]'))
        out.append('  ' * max(depth - closing, 0) + line)
        depth += sum(map(line.count, '{([')) - sum(map(line.count, '})]'))
    return '\n'.join(out).strip('\n') + '\n'


def write(program, folder):
    os.makedirs(folder, exist_ok=True)
    with open(f'{folder}/twinkle.toml', 'w') as f:
        f.write('name = "fuzz"\n')
    for name, text in program.files.items():
        os.makedirs(os.path.dirname(f'{folder}/{name}'), exist_ok=True)
        with open(f'{folder}/{name}.tw', 'w') as f:
            f.write(indented(text))


def outcome(compiler, path, limit):
    # The other limit is for programs that wait for something, and far away.
    p = subprocess.Popen(limited([compiler, 'run', path], math.ceil(limit)), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         text=True, errors='replace', start_new_session=True)
    try:
        out, err = p.communicate(timeout=20 * limit)
    except subprocess.TimeoutExpired:
        os.killpg(p.pid, signal.SIGKILL)
        p.communicate()
        return Broken(f'no end after {20 * limit} s')
    # A shell in between gives 128 and the signal.
    if p.returncode in (-signal.SIGXCPU, 128 + signal.SIGXCPU):
        return Broken(f'no end after {limit} s of processor time')
    err = re.sub(r'\x1b\[[0-9;]*m', '', err)
    errors = tuple(re.findall(r'^error: (.*)$', err, re.M))
    rest = EXPECTED.sub('', err).strip()
    if p.returncode == 0:
        unexpected = rest or '; '.join(errors)
        return Broken(f'exit code 0, but this error output: {unexpected[:1500]}') if unexpected else Ran(out)
    if INTERNAL.search(err) or not errors:
        return Broken(err.strip()[:1500] or f'exit code {p.returncode} without an error')
    if any(line in PHASES for line in err.split('\n')):
        return Rejected(errors)
    if rest or len(errors) > 1:
        return Broken(f'ended with an error, but also this error output: {err.strip()[:1500]}')
    return Ran(out, errors[0])


def formatting(compiler, folder, entry, limit, before):
    """What `twk fmt` breaks in the program of a folder, or None. The formatted program has to do the same
    as `before`, and formatting it again must not change it."""
    texts = lambda: {name: open(name).read() for name in glob.glob(f'{folder}/**/*.tw', recursive=True)}

    def run(*command):
        p = subprocess.run(limited([compiler, *command], math.ceil(limit)), capture_output=True, text=True, errors='replace',
                           timeout=20 * limit)
        return p.stdout + p.stderr if p.returncode else None

    if said := run('fmt', *texts()):
        return f'twk fmt failed: {said[:1500]}'
    after, once = outcome(compiler, f'{folder}/{entry}.tw', limit), texts()
    if after != before:
        return difference(after, before)
    if said := run('fmt', *once):
        return f'the second twk fmt failed: {said[:1500]}'
    return None if texts() == once else 'formatting the formatted program changes it'


def judge(generator, seed, args):
    """Runs the programs of one seed. Returns the first failure, or whether they were rejected."""
    try:
        programs = importlib.import_module(generator).generate(seed)
    except Exception:
        return 'the generator itself failed\n' + traceback.format_exc(limit=-3)
    home = f'{args.out}/{generator}/{seed}'
    shutil.rmtree(home, ignore_errors=True)
    first = None
    for n, program in enumerate(programs):
        folder = f'{home}/{n}'
        write(program, folder)
        got = outcome(args.compiler, f'{folder}/{program.entry}.tw', args.limit)
        first = first or got
        if n == 0:
            assert program.want, 'the first program needs a wanted outcome'
        want = program.want or first
        if not agrees(got, want):
            with open(f'{folder}/failure.txt', 'w') as f:
                f.write(f'got: {got}\n\nwanted: {want}\n')
            return f'{folder}/{program.entry}.tw\n{difference(got, want)}'
        if args.formatted and not isinstance(got, Rejected):
            broken = formatting(args.compiler, folder, program.entry, args.limit, got)
            if broken:
                return f'{folder}/{program.entry}.tw, now formatted\n  {broken}'
    shutil.rmtree(home, ignore_errors=True)
    return isinstance(first, Rejected)


def difference(got, want):
    if isinstance(got, Ran) and isinstance(want, Ran):
        a, b = (x.printed.split('\n') + [f'error: {x.error}'] for x in (got, want))
        for n, (x, y) in enumerate(itertools.zip_longest(a, b)):
            if x != y:
                return f'  line {n + 1} of the output\n  got    {str(x)[:300]}\n  wanted {str(y)[:300]}'
    return f'  got    {str(got)[:500]}\n  wanted {str(want)[:300]}'


def parse():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('generators', nargs='*', metavar='GENERATOR', help=f'default: all of {" ".join(GENERATORS)}')
    p.add_argument('--seed', type=int, help='first seed (default: from the clock)')
    p.add_argument('--count', type=int, help='seeds per generator (default: until the time is up)')
    p.add_argument('--seconds', type=float, help='time for all generators together (default: 60 without --count)')
    p.add_argument('--jobs', type=int, default=4, help='programs at a time (default: 4)')
    p.add_argument('--limit', type=float, default=20, help='seconds of processor time that one program may take (default: 20)')
    p.add_argument('--compiler', default=f'{ROOT}/tools/build/twk_on_node.sh', help='default: tools/build/twk_on_node.sh, which runs programs as Wasm')
    p.add_argument('--out', default=f'{ROOT}/target/program_fuzz', help='where failing programs are kept')
    p.add_argument('--formatted', action='store_true',
                   help='also format each program, which must not change what it does')
    p.add_argument('--write', action='store_true', help='only write the programs of the seeds, do not run them')
    args = p.parse_args()
    for name in args.generators:
        if name not in GENERATORS:
            p.error(f'no generator {name}')
    if args.write and not args.count:
        args.count = 1
    if args.count is None and args.seconds is None:
        args.seconds = 60
    if args.seed is None:
        args.seed = int(time.time()) % 10**8 * 10
    if not args.write and not os.access(args.compiler, os.X_OK):
        p.error(f'{args.compiler} is not a program')
    return args


def main():
    args = parse()
    names = args.generators or GENERATORS
    seeds = range(args.seed, args.seed + args.count) if args.count else itertools.count(args.seed)
    print(f'first seed {args.seed}, compiler {args.compiler}', flush=True)
    if args.write:
        for seed, name in itertools.product(seeds, names):
            for n, program in enumerate(importlib.import_module(name).generate(seed)):
                folder = f'{args.out}/{name}/{seed}/{n}'
                write(program, folder)
                print(f'{folder}/{program.entry}.tw')
        return 0
    end = time.monotonic() + args.seconds if args.seconds else float('inf')
    done, failed, rejected = (dict.fromkeys(names, 0) for _ in range(3))
    work = ((name, seed) for seed in seeds for name in names)
    with ThreadPoolExecutor(args.jobs) as pool:
        running = {}
        while True:
            while len(running) < args.jobs and time.monotonic() < end and (job := next(work, None)):
                running[pool.submit(judge, *job, args)] = job
            if not running:
                break
            for future in wait(running, return_when=FIRST_COMPLETED).done:
                name, seed = running.pop(future)
                done[name] += 1
                result = future.result()
                if isinstance(result, str):
                    failed[name] += 1
                    print(f'\nFAILED {name}, seed {seed}: {result}', flush=True)
                rejected[name] += result is True
    print()
    for name in names:
        print(f'{name:15} {done[name]:5} seeds, {rejected[name]} of them rejected as they should be, '
              f'{failed[name]} failed')
    return 1 if any(failed.values()) else 0


if __name__ == '__main__':
    sys.exit(main())
