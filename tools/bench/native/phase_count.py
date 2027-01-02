#!/usr/bin/env python3
"""How many instructions each phase of the compiler's own build needs, and what several tasks would give.

    tools/bench/native/phase_count.py [--kind wasm,c] [--keep FOLDER]

A copy of the tree gets some changes and is built as a native program, which then compiles the compiler with one thread.

**What it counts:** the retired instructions of the process, which hardly depend on what else runs on the machine. The
clock of the program gives those instead of the time, so the times that `TWINKLE_TIMINGS` prints are millions of instructions.
Collections are counted apart, as one can fall into any run and would make it look large. For each piece of work that
`src/compiler/parts.tw` divides, each run is counted, and then it is computed how long 4 and 8 tasks would take, with the runs in the order
in which they are started and with those that wait for others.

**What it does not count:** time. Instructions that wait for memory take longer than others, several threads share the memory and
its caches, not all cores of a machine are equally fast, and locks, waking a thread and stopping all of them are missing. So what 4
and 8 tasks give is the most that is possible, and not what a clock would say.

Only on macOS, which tells a process how many instructions it has retired.
"""
import argparse
import heapq
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections import namedtuple

ROOT = os.path.normpath(f'{os.path.dirname(os.path.abspath(__file__))}/../../..')
sys.path.insert(0, f'{ROOT}/tools/checks/native')
from check import ROOT

# Those that are a part of the next one, which counts them too.
INSIDE = {'share_locals'}

COUNTER = '''#include <libproc.h>
#include <sys/resource.h>
static uint64_t tw_retired(void) {
  struct rusage_info_v4 u;
  proc_pid_rusage(getpid(), RUSAGE_INFO_V4, (rusage_info_t *)&u);
  return u.ri_instructions;
}
'''

# A file, a text that is there once, and what it becomes.
CHANGES = [
    ('src/runtime/c/twinkle_host.h', 'static double host_twinkle_runtime_now(void) {\n  return (double)(tw_nanoseconds() - tw_start_time) / 1e6;',
     COUNTER + 'extern uint64_t tw_collecting;\nstatic double host_twinkle_runtime_now(void) {\n  return (double)(tw_retired() - tw_collecting) / 1e6;'),
    ('src/runtime/c/twinkle_heap.c', 'static __attribute__((noinline)) bool collect(bool (*goes_on)(void)) {\n',
     COUNTER + 'uint64_t tw_collecting;\nstatic __attribute__((noinline)) bool collect(bool (*goes_on)(void)) {\n  uint64_t retired = tw_retired();\n'),
    ('src/runtime/c/twinkle_heap.c', '  if (used > stats.most_used) stats.most_used = used;\n',
     '  if (used > stats.most_used) stats.most_used = used;\n  tw_collecting += tw_retired() - retired;\n'
     '  fprintf(stderr, "[collecting] %f\\n", (double)tw_collecting / 1e6);\n'),
    # Divided as for 8 tasks, but one does everything.
    ('src/compiler/parts.tw', 'Setting.{ tasks: Task.parallelism(),', 'Setting.{ tasks: 8,'),
    ('src/compiler/parts.tw', 'type Setting = ', 'use @std.time\n\ntype Setting = '),
    ('src/compiler/parts.tw', '  s := setting.get()\n  users:',
     '  s := setting.get()\n  division_from := time.now()\n  log: Cell<Vector<String>> = Cell.new([])\n  users:'),
    ('src/compiler/parts.tw', '    rest := work(thing)\n',
     '    from := time.now()\n    rest := work(thing)\n    found := time.now()\n'),
    ('src/compiler/parts.tw', '    rest()\n',
     '    rest()\n    to := time.now()\n'
     '    log.update(fn(l) { l.append("${from},${found},${to},${needs[thing].map(fn(x) { "${x}" }).join("/")}") })\n'),
    ('src/compiler/parts.tw', '  others: Vector<Task<Void>> = collect _ in 1..s.tasks.min(needs.len()) {\n    Task.spawn(do_some)\n  }\n', ''),
    ('src/compiler/parts.tw', '  for other in others {\n    other.await()\n  }\n}',
     '  eprintln("[division] ${division_from} ${time.now()} ${log.get().join(" ")}")\n}'),
    ('src/compiler/codegen/codegen.tw', '  eprintln("[time] ${label}: ${ms.to_string()}ms")\n',
     '  eprintln("[time] ${label}: ${ms.to_string()}ms")\n  eprintln("[at] ${time.now()}")\n'),
]

# From `found` on, those that need it can start, while its task does the rest.
Run = namedtuple('Run', 'start found end needs')
Division = namedtuple('Division', 'start end runs')
Phase = namedtuple('Phase', 'name count divisions')
Row = namedtuple('Row', 'name count undivided with_4 with_8')


def build(folder):
    """The changed compiler, below `folder`."""
    for part in ('src', 'tools/checks/native'):
        shutil.copytree(f'{ROOT}/{part}', f'{folder}/{part}', symlinks=True)
    shutil.copy(f'{ROOT}/twinkle.toml', folder)
    for file, old, new in CHANGES:
        with open(f'{folder}/{file}') as f:
            text = f.read()
        if text.count(old) != 1:
            sys.exit(f'{file} has this {text.count(old)} times and not once:\n{old}')
        with open(f'{folder}/{file}', 'w') as f:
            f.write(text.replace(old, new))
    subprocess.run([f'{folder}/src/runtime/c/build.sh', f'{folder}/src/main.tw', '-o', f'{folder}/twk'], cwd=folder, check=True,
                   env={'NATIVE_STORE': f'{ROOT}/target/native-store', **os.environ})
    return f'{folder}/twk'


def compile_itself(exe, kind, folder):
    out = ['-o', f'{folder}/x.wasm'] if kind == 'wasm' else ['--c-files', f'{folder}/x']
    got = subprocess.run(['/usr/bin/time', '-l', exe, 'build', 'src/main.tw', *out], cwd=ROOT, capture_output=True, text=True,
                         env={**os.environ, 'TWINKLE_TIMINGS': '1'})
    if got.returncode:
        sys.exit(got.stderr[-3000:])
    return got.stderr


def with_tasks(runs, tasks):
    """How much passes until all are done. The first one that can start does so."""
    users, missing = [[] for _ in runs], [len(set(r.needs)) for r in runs]
    for i, run in enumerate(runs):
        for other in set(run.needs):
            users[other].append(i)
    ready = [i for i, count in enumerate(missing) if not count]
    now, idle = 0, tasks
    # What happens next: something is found, or a task has done its run.
    ahead = []
    while ready or ahead:
        while ready and idle:
            i = heapq.heappop(ready)
            heapq.heappush(ahead, (now + runs[i].found - runs[i].start, False, i))
            heapq.heappush(ahead, (now + runs[i].end - runs[i].start, True, i))
            idle -= 1
        now, is_done, i = heapq.heappop(ahead)
        if is_done:
            idle += 1
            continue
        for user in users[i]:
            missing[user] -= 1
            if not missing[user]:
                heapq.heappush(ready, user)
    return now


def read_division(line):
    _, start, end, *runs = line.split()
    parts = [run.split(',') for run in runs]
    return Division(float(start), float(end), [Run(float(a), float(b), float(c), [int(n) for n in needs.split('/') if n]) for a, b, c, needs in parts])


def is_inside(inner, outer):
    return inner is not outer and outer.start <= inner.start and inner.end <= outer.end and outer.end - outer.start > inner.end - inner.start


def phases_of(lines):
    """Each phase with the divisions that ended in it, without those that are inside of others."""
    phases, divisions = [], []
    for line in lines:
        if line.startswith('[division]'):
            divisions.append(read_division(line))
        elif found := re.match(r'\[time\] (.*?)(?: \(.*\))?: (\S+)ms', line):
            if found[1] in INSIDE:
                continue
            outer = [d for d in divisions if not any(is_inside(d, other) for other in divisions)]
            phases.append(Phase(found[1], float(found[2]), outer))
            divisions = []
    return phases


def with_writing_c(lines):
    """No phase says how long it takes to write C. It follows the checks of the program, up to where the small programs begin that
    are compiled beside it."""
    first = next(i for i, line in enumerate(lines) if line.startswith('[time] stack_check'))
    start = float(lines[first + 1].split()[1])
    last = next(i for i in range(first + 2, len(lines)) if lines[i].startswith('[time] '))
    divisions = [line for line in lines[first + 2:last] if line.startswith('[division]')]
    end = max(float(line.split()[2]) for line in divisions)
    return [*lines[:first + 2], *divisions, f'[time] write_c: {end - start}ms']


def report(kind, text):
    whole = int(re.search(r'(\d+)  instructions retired', text)[1]) / 1e6
    collecting = float(re.findall(r'\[collecting\] (\S+)', text)[-1])
    lines = text.splitlines()
    rows = []
    for name, count, divisions in phases_of(with_writing_c(lines) if kind == 'c' else lines):
        undivided = count - sum(run.end - run.start for d in divisions for run in d.runs)
        rows.append(Row(name, count, undivided, *(undivided + sum(with_tasks(d.runs, n) for d in divisions) for n in (4, 8))))
    rest = whole - collecting - sum(row.count for row in rows)
    rows.append(Row('everything else', rest, rest, rest, rest))
    total, at_4, at_8 = (sum(getattr(row, part) for row in rows) for part in ('count', 'with_4', 'with_8'))

    print(f'\n{kind}: {whole:.0f} million instructions, {collecting:.0f} of them in collections, which are not in here:\n')
    print('| | Million | Share | Undivided | 4 tasks | 8 tasks | Left with 8 |')
    print('| --- | --- | --- | --- | --- | --- | --- |')
    for row in rows:
        print(f'| {row.name} | {row.count:.0f} | {row.count / total:.1%} | {row.undivided:.0f} | {row.count / row.with_4:.1f}x '
              f'| {row.count / row.with_8:.1f}x | {row.with_8:.0f} |')
    print(f'\nAll of it: {total / at_4:.2f}x with 4 tasks, {total / at_8:.2f}x with 8. '
          f'With collections by one thread: {whole / (at_4 + collecting):.2f}x and {whole / (at_8 + collecting):.2f}x. '
          f'By as many threads as there are tasks, at best: {whole / (at_4 + collecting / 4):.2f}x and {whole / (at_8 + collecting / 8):.2f}x.')


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--kind', default='wasm,c')
    p.add_argument('--keep', help='an empty or new folder for the changed tree and what the compiler printed')
    args = p.parse_args()
    # Two that need the first: they start when it has found what they need, not when it has done its rest.
    chain = [Run(0, 1, 5, []), Run(0, 2, 2, [0]), Run(0, 2, 2, [0])]
    assert [with_tasks(chain, n) for n in (1, 2, 3)] == [9, 5, 5]
    if sys.platform != 'darwin':
        sys.exit('only macOS tells a process how many instructions it has retired')
    with tempfile.TemporaryDirectory() as temporary:
        folder = os.path.abspath(args.keep or temporary)
        exe = build(folder)
        for kind in args.kind.split(','):
            text = compile_itself(exe, kind, folder)
            with open(f'{folder}/printed-{kind}', 'w') as f:
                f.write(text)
            report(kind, text)


if __name__ == '__main__':
    main()
