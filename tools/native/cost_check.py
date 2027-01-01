#!/usr/bin/env python3
"""That programs, and building them, do not get more expensive without anybody noticing.

    tools/native/cost_check.py              compares with the limits in costs.txt
    tools/native/cost_check.py --write      writes what it finds as the new limits

It is about speed and memory. It counts work in place of time: instructions of programs and of clang, and files that clang
compiles. Of memory it counts what the objects of the language server need after a collection. A change that makes
something more expensive has to change costs.txt too, so that it is seen, and its commit says why it is worth it.
Something that got cheaper is reported, and `--write` keeps the gain.

Instructions are counted by macOS (`/usr/bin/time -l`). The limits are for arm64 there.
"""
import argparse
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

from check import HERE, ROOT, jobs

sys.path.insert(0, f'{ROOT}/examples/performance/native')
import run as benchmarks

LIMITS = f'{HERE}/costs.txt'
# How much more is still the same, in percent.
SAME = {'instructions': 3, 'files': 0, 'bytes': 2}
# Starting a process takes about this many more or fewer each time, however little it does.
NOISE = {'instructions': 1_500_000, 'files': 0, 'bytes': 0}
# What the system does for a process counts as well. That is more on a busy machine and never less than needed, so the least
# of several runs is the cost. A few runs find it most of the time. What looks too expensive gets this many more:
# if it really is, none of them helps.
MORE_RUNS = 20
# Fewer rounds than to measure time, but enough that the noise is small beside the work.
ROUNDS = {'warmup_rounds := 30': 'warmup_rounds := 0', 'measured_rounds := 20': 'measured_rounds := 14'}

SHORT_CALLS = '''extern "c" stdlib from "stdlib.h" {
  fn abs(n: CInt) Int
}
sum := Task.spawn(fn() Int { 0 }).await()
for i in 0..1000000 {
  sum = sum + stdlib.abs(0 - i)
}
println(sum)
'''

# Stands for `zig cc`, and counts for each file of C with functions of the program. What `time` counts does not include the processes that zig
# starts. So zig says what they are, and each runs once more alone. It writes to the same places, and nobody needs these any more.
COUNTING_COMPILER = f'''#!{sys.executable}
import os, re, subprocess, sys
words = sys.argv[1:]
p = subprocess.run(['zig', 'cc', '-mcpu=baseline', '-fno-sanitize=undefined', *words], stderr=subprocess.PIPE, text=True,
                   env={{**os.environ, 'ZIG_VERBOSE_CC': '1'}})
started = re.findall(r'^\\S*zig clang .*\\n', p.stderr, re.M)
sys.stderr.write(re.sub(r'^\\S*zig clang .*\\n', '', p.stderr, flags=re.M).lstrip('\\n'))
if any(w.startswith('traced/') for w in words):
    for command in started:
        q = subprocess.run(['/usr/bin/time', '-l', *command.split()], capture_output=True, text=True)
        count = re.search(r'(\\d+)\\s+instructions retired', q.stderr)
        with open(__file__ + '.counts', 'a') as f:
            f.write(('failed' if q.returncode else count[1]) + '\\n')
sys.exit(p.returncode)
'''


def instructions(command, environment=None, runs=3):
    """The least of a few runs, for the process itself without those it starts."""
    found = []
    for _ in range(runs):
        p = subprocess.run(['/usr/bin/time', '-l', *command], capture_output=True, text=True, errors='replace',
                           env={**os.environ, **(environment or {})})
        count = re.search(r'(\d+)\s+instructions retired', p.stderr)
        if p.returncode or not count:
            raise RuntimeError(f'{" ".join(command)}: exit code {p.returncode}\n{p.stderr[:2000]}')
        found.append(int(count[1]))
    return min(found), p


def most(limit, unit):
    return limit + limit * SAME[unit] // 100 + NOISE[unit]


def measure_server(folder, limits):
    """What server_costs.tw finds, with the source of the compiler as the project that is open."""
    source = f'{HERE}/server_costs'
    shutil.copytree(f'{ROOT}/boot', f'{folder}/boot')
    shutil.copy(f'{ROOT}/twinkle.toml', folder)
    for name in ('server_costs.tw', 'server_costs.h'):
        shutil.copy(f'{source}/{name}', f'{folder}/boot')
    with open(f'{folder}/boot/twinkle.toml', 'a') as f:
        f.write('\n[c]\n')
    shutil.copytree(HERE, f'{folder}/runtime')
    with open(f'{source}/in_use.c') as more, open(f'{folder}/runtime/twinkle_heap.c', 'a') as f:
        f.write(more.read())
    exe = f'{folder}/server'
    subprocess.run([os.environ['TWK'], 'build', f'{folder}/boot/server_costs.tw', '--native', '-o', exe], check=True,
                   capture_output=True, env={**os.environ, 'TWINKLE_STORE': f'{folder}/store', 'TWINKLE_C_RUNTIME': f'{folder}/runtime'})
    least = {}
    # The program does the same in the same order each time. Collections still fall into other steps.
    for run in range(MORE_RUNS):
        p = subprocess.run([exe, f'{folder}/boot'], check=True, capture_output=True, text=True)
        for line in p.stdout.splitlines():
            unit, number, name = line.split('\t')
            least[name, unit] = min(int(number), least.get((name, unit), 1 << 62))
        if run >= 2 and all(number <= most(limits.get(key, number), key[1]) for key, number in least.items()):
            break
    for (name, unit), number in least.items():
        yield name, unit, number


def measure(folder, limits):
    """Gives a name, a unit and a number for each thing that has a limit."""
    twk = os.environ['TWK']
    shutil.copytree(f'{ROOT}/examples/performance', f'{folder}/examples/performance')
    shutil.copy(f'{ROOT}/twinkle.toml', folder)
    harness = f'{folder}/examples/performance/native/harness.tw'
    with open(harness) as f:
        text = f.read()
    for old, new in ROUNDS.items():
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    with open(harness, 'w') as f:
        f.write(text)
    with open(f'{folder}/hello.tw', 'w') as f:
        f.write('println("hello")\n')
    with open(f'{folder}/other.tw', 'w') as f:
        f.write('println([3, 1, 2].sort())\n')

    os.makedirs(f'{folder}/with_c')
    with open(f'{folder}/with_c/twinkle.toml', 'w') as f:
        f.write('[c]\n')
    with open(f'{folder}/with_c/short_calls.tw', 'w') as f:
        f.write(SHORT_CALLS)

    # ── What a build costs, with a store of its own ──
    # And with the runtime that `twk` has in itself, as people use it.
    store = {'TWINKLE_STORE': f'{folder}/store', 'TWINKLE_C_RUNTIME': ''}

    def build(name, source):
        count, p = instructions([twk, 'build', source, '--native', '-o', f'{folder}/{name}', '--verbose'], store, runs=1)
        compiled = re.search(r'compiled (\d+) of', p.stderr)
        return count, int(compiled[1])

    first, files = build('hello', f'{folder}/hello.tw')
    yield 'first build of hello, files that clang compiles', 'files', files
    yield 'first build of hello, twk alone', 'instructions', first
    yield 'then another program, files that clang compiles', 'files', build('other', f'{folder}/other.tw')[1]
    count, files = build('again', f'{folder}/hello.tw')
    yield 'the same program again, files that clang compiles', 'files', files
    yield 'the same program again, twk alone', 'instructions', count

    # ── What clang does for the code of a program, without the runtime ──
    compiler = f'{folder}/counting_compiler'
    with open(compiler, 'w') as f:
        f.write(COUNTING_COMPILER)
    os.chmod(compiler, 0o755)
    subprocess.run([twk, 'build', f'{folder}/examples/performance/native/parser.tw', '--native', '-o', f'{folder}/parser'], check=True,
                   capture_output=True, env={**os.environ, **store, 'CC': compiler})
    with open(f'{compiler}.counts') as f:
        counts = [int(x) for x in f]
    # Each file goes through clang twice, for the assembly and for the object.
    assert counts and len(counts) % 2 == 0, counts
    yield 'clang for the code of the benchmark parser', 'instructions', sum(counts)

    # ── Small programs, and the compiler ──
    yield 'hello', 'instructions', instructions([f'{folder}/hello'])[0]
    build('short_calls', f'{folder}/with_c/short_calls.tw')
    # Nearly all of it is what a program with tasks does around a call that may wait.
    yield 'a million short calls of C', 'instructions', instructions([f'{folder}/short_calls'])[0]
    main = f'{ROOT}/boot/main.tw'
    yield 'the compiler checks itself', 'instructions', instructions([twk, 'check', main], runs=1)[0]
    yield 'the compiler builds itself for Wasm', 'instructions', instructions(
        [twk, 'build', main, '-o', f'{folder}/boot.wasm'], runs=1)[0]

    os.mkdir(f'{folder}/with_server')
    yield from measure_server(f'{folder}/with_server', limits)

    # ── Benchmarks, each case alone ──
    def cases(program):
        source, exe = f'{folder}/examples/performance/native/{program}.tw', f'{folder}/{program}'
        subprocess.run([twk, 'build', source, '--native', '-o', exe, '--c-options', '-DTW_COUNTING'], check=True, capture_output=True,
                       env={**os.environ, **store})
        rest = instructions([exe, 'no such case'])[0]
        names = benchmarks.parse_cases(subprocess.run([exe], check=True, capture_output=True, text=True).stdout)
        found = []
        for name in names:
            key = f'{program} {name}'
            count = instructions([exe, name])[0] - rest
            limit = limits.get((key, 'instructions'))
            if limit and count > most(limit, 'instructions'):
                count = min(count, instructions([exe, name], runs=MORE_RUNS)[0] - rest)
            found.append((key, count))
        return found

    with ThreadPoolExecutor(jobs(4)) as pool:
        for found in pool.map(cases, benchmarks.PROGRAMS):
            for name, count in found:
                if count >= 5 * NOISE['instructions']:
                    yield name, 'instructions', count
                else:
                    print(f'left out, too little work: {name}, {count:,} instructions')


def temporary_folder():
    """The folder of the project to measure, at a fixed path length.

    The server measures work over the absolute paths of the project, so a TMPDIR of another length changes its numbers.
    A name of fixed length directly under /tmp keeps them the same on every machine; the random part keeps concurrent runs apart.
    """
    return tempfile.TemporaryDirectory(prefix='tw-costs-', dir='/tmp')


def read_limits():
    with open(LIMITS) as f:
        lines = [x.rstrip('\n').split('\t') for x in f if x.strip() and not x.startswith('#')]
    return {(name, unit): int(number.replace(',', '')) for number, unit, name in lines}


def compare(found, limits):
    """What is wrong, and what got cheaper."""
    wrong, cheaper = [], []
    for key, number in found.items():
        name = f'{key[0]}, {key[1]}'
        if key not in limits:
            wrong.append(f'{name}: {number:,}, and costs.txt has no limit for it')
            continue
        limit = limits[key]
        more = f'{name}: {number:,}, was {limit:,}' + (f' ({number / limit - 1:+.1%})' if limit else '')
        if number > most(limit, key[1]):
            wrong.append(more)
        elif number < 2 * limit - most(limit, key[1]):
            cheaper.append(more)
    wrong += [f'{name}, {unit}: has a limit, but was not measured' for name, unit in limits.keys() - found.keys()]
    return wrong, cheaper


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--write', action='store_true', help='write what is found as the new limits')
    args = p.parse_args()
    if (platform.system(), platform.machine()) != ('Darwin', 'arm64') or os.environ.get('NATIVE_TARGET'):
        print('The limits are for macOS on arm64. Nothing was checked here.')
        return 0
    # The check itself: each of these has to be seen.
    a, b, m = ('a', 'instructions'), ('b', 'files'), 1_000_000
    assert compare({a: 105 * m, b: 2}, {a: 100 * m, b: 2})[0] and compare({a: 100 * m, b: 3}, {a: 100 * m, b: 2})[0]
    assert compare({a: 100 * m}, {a: 100 * m, b: 2})[0] and compare({a: 100 * m, b: 2}, {a: 100 * m})[0]
    assert compare({a: 102 * m, b: 2}, {a: 100 * m, b: 2}) == ([], []) and compare({a: 90 * m}, {a: 100 * m})[1]

    with temporary_folder() as folder:
        found = {(name, unit): number for name, unit, number in measure(folder, read_limits())}
    if args.write:
        with open(LIMITS, 'w') as f:
            f.write('# What things may cost, see cost_check.py. A commit that raises a number says why.\n')
            f.writelines(f'{number:,}\t{unit}\t{name}\n' for (name, unit), number in found.items())
        print(f'wrote {LIMITS}')
        return 0
    wrong, cheaper = compare(found, read_limits())
    for x in wrong:
        print(f'FAILED {x}')
    for x in cheaper:
        print(f'cheaper {x}')
    print(f'{len(found)} costs, {len(wrong)} failed' + (', --write keeps what is cheaper' if cheaper else ''))
    return 1 if wrong else 0


if __name__ == '__main__':
    sys.exit(main())
