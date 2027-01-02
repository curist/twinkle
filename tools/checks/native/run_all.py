#!/usr/bin/env python3
"""All tests of native programs, for `make test TEST=native`. Parts that do not depend on each other run at
the same time.

    tools/checks/native/run_all.py [--jobs N] [PART ...]

The output of a part comes when it has ended. Most parts look for mistakes with the collector as well,
by collecting far more often than usual (src/runtime/c/twinkle_heap.c). Longer versions:

    tools/checks/native/benchmark_check.py --every 1009
    tools/checks/native/self_build.py --every 500000
    tools/checks/native/collector_check.py --seeds 5000
    TW_GC_EVERY=1 TW_GC_CHECK=1 NATIVE_BUILD=-O0 \\
        tools/fuzz/programs/run.py --compiler tools/checks/native/twk --seconds 1000 --limit 100
"""
import argparse
import json
import os
import resource
import shlex
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

from check import BUILDS, HERE, IN_ORDER, NOT_RUN, ROOT, jobs, often

# The longest first, so that none of them is left alone at the end. The same random programs each time,
# and limits of processor time, so that the outcome does not depend on luck or on what else is running.
# `make test TEST=fuzz` and the nightly tests are there for new programs.
# Seconds after the line before. Only shown, nothing depends on it.
LATE = 5
TOGETHER = {
    'programs': ([f'{HERE}/check.py'], {}),
    'library': ([f'{HERE}/library_check.py', '--compiler', os.environ['TWK'],
                 *shlex.split(os.environ.get('LIBRARY_CHECK_FLAGS', '--cases 15 --seed 1')),
                 '--jobs', str(jobs(4))], {}),
    'random': ([f'{ROOT}/tools/fuzz/programs/run.py', '--compiler', f'{HERE}/twk', '--count', '6',
                '--seed', '1000000', '--limit', '100', '--jobs', str(jobs(4))],
               {**often(7), 'NATIVE_BUILD': IN_ORDER}),
    'int_overflow': ([f'{HERE}/int_overflow_check.py'], {}),
    'collector': ([f'{HERE}/collector_check.py'], {}),
    'stop_in_collector': ([f'{HERE}/stop_in_collector_check.py'], {}),
    'benchmarks': ([f'{HERE}/benchmark_check.py'], {}),
    'tasks': ([f'{HERE}/task_check.py'], {}),
    'turns': ([f'{HERE}/turn_check.py'], {}),
    'stacks': ([f'{HERE}/stack_check.py'], {}),
    'long_calls': ([f'{HERE}/long_call_check.py'], {}),
    'parallel': ([f'{HERE}/parallel_check.py'], {}),
    'shared': ([f'{HERE}/shared_check.py'], {}),
    'parts': ([f'{HERE}/parts_check.py', '--mistakes'], {}),
    'language_server': ([f'{HERE}/lsp_check.py'], {}),
    'forms': ([f'{HERE}/forms_check.py'], {}),
    'shared_heap': ([f'{HERE}/shared_heap_check.py'], {}),
    'idle': ([f'{HERE}/idle_check.py'], {}),
    'connection': ([f'{HERE}/connection_check.py'], {}),
    'allocations': ([f'{HERE}/allocation_check.py'], {}),
    'one_field': ([f'{HERE}/one_field_check.py'], {}),
    'traces': ([f'{HERE}/trace_check.py'], {}),
    'text': ([f'{HERE}/text_check.py'], {}),
    'agree': ([f'{HERE}/agree_check.py'], {}),
    'systems': ([f'{HERE}/systems_check.py'], {}),
    'files': ([f'{HERE}/files_check.py'], {}),
    'system': ([f'{HERE}/system_check.py'], {}),
    'temporary': ([f'{HERE}/temporary_check.py'], {}),
    'output': ([f'{HERE}/output_check.py'], {}),
    'exit': ([f'{HERE}/exit_check.py'], {}),
    'run': ([f'{HERE}/run_check.py'], {}),
    'tests': ([f'{HERE}/tests_check.py'], {}),
    'test_limits': ([f'{HERE}/test_limits_check.py'], {}),
    'net': ([f'{HERE}/net_check.py'], {}),
    'waits': ([f'{HERE}/wait_check.py'], {}),
    'wake_model': ([f'{HERE}/wake_model.py'], {}),
    'outside_model': ([f'{HERE}/outside_model.py'], {}),
    'places': ([f'{HERE}/places_check.py'], {}),
    'moving': ([f'{HERE}/moving_check.py'], {}),
    'no_threads': ([f'{HERE}/no_threads_check.py'], {}),
    'direct': ([f'{HERE}/direct_check.py'], {}),
    'limits': ([f'{HERE}/limit_check.py'], {}),
    'calls': ([f'{HERE}/calls_check.py'], {}),
    'sqlite': ([f'{HERE}/sqlite_check.py'], {}),
    'call_stack': ([f'{HERE}/call_stack_check.py'], {}),
    'costs': ([f'{HERE}/cost_check.py'], {}),
    # Without C, only on macOS with arm64 so far.
    'machine_code': ([f'{HERE}/machine_code_check.py'], {}),
    'machine_code_image': ([f'{HERE}/machine_code_image.py'], {}),
    'code_after_fork': ([f'{HERE}/code_after_fork.py'], {}),
    'run_from_memory': ([f'{HERE}/run_from_memory_check.py'], {}),
    'machine_code_mistakes': ([f'{HERE}/machine_code_check.py', '--mistakes'], {}),
    'machine_code_programs': ([f'{HERE}/machine_code_programs.py'], {}),
    'machine_code_tasks': ([f'{HERE}/machine_code_tasks.py'], {}),
    'machine_code_tasks_mistakes': ([f'{HERE}/machine_code_tasks.py', '--mistakes'], {}),
    'machine_code_traces': ([f'{HERE}/machine_code_traces.py'], {}),
    'machine_code_traces_mistakes': ([f'{HERE}/machine_code_traces.py', '--mistakes'], {}),
    'machine_code_cost': ([f'{HERE}/machine_code_cost.py', '--only-growth'], {}),
}
# On their own: they need much memory, and the first one prints times that should mean something.
ALONE = {'self_build': ([f'{HERE}/self_build.py', *shlex.split(os.environ.get('SELF_BUILD_FLAGS', ''))], {}),
         'commands': ([f'{HERE}/twk_check.py'], {}),
         'suite': ([f'{HERE}/suite_check.py'], {})}


# Each full CI run covers all parts on each architecture. Keep memory-heavy
# parts on their own and separate the two ways the suite runs tests.
GROUPS = {
    'programs': ['programs'],
    'generated': ['library', 'random'],
    'tasks': ['tasks', 'turns', 'stacks', 'long_calls', 'parallel', 'shared', 'parts', 'forms'],
    'cli': ['files', 'temporary', 'output', 'exit', 'run', 'tests', 'test_limits', 'net'],
    'compiler': [name for name in ALONE if name != 'suite'],
    'blocks': ['suite'],
    'checked-blocks': ['suite'],
    'suites': ['suite'],
}
# Pick up new checks automatically.
GROUPS['runtime'] = [name for name in TOGETHER if not any(name in group for group in GROUPS.values())]


def run(command, environment):
    """The code, the output and the seconds of a part: on the clock, which depends on what else runs, and of the processors, which hardly does. A line that
    came late says so: that is where the time went."""
    start = last = time.time()
    lines = []
    with subprocess.Popen([sys.executable, *command], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                          errors='replace', cwd=ROOT, env={**os.environ, **environment}) as p:
        for line in p.stdout:
            now = time.time()
            lines.append(line.rstrip('\n') + (f'  [{now - last:.0f} s]' if now - last >= LATE else ''))
            last = now
        # With all that the part has started and waited for.
        _, status, used = os.wait4(p.pid, 0)
        p.returncode = os.waitstatus_to_exitcode(status)
    return p.returncode, '\n'.join(lines), time.time() - start, used.ru_utime + used.ru_stime


class Memory(threading.Thread):
    """The least memory that was free, where Linux says it. It says at once when there is little left: a machine that ends for lack of it
    tells nobody why."""

    def __init__(self):
        super().__init__(daemon=True)
        self.least = self.free()

    def free(self):
        try:
            with open('/proc/meminfo', encoding='utf-8') as f:
                return next(int(line.split()[1]) >> 10 for line in f if line.startswith('MemAvailable'))
        except (OSError, StopIteration):
            return None

    def run(self):
        said = 4096
        while self.least is not None:
            self.least = min(self.least, self.free() or self.least)
            if self.least < said:
                said = self.least // 2
                print(f'only {self.least} MB of memory are free', flush=True)
            time.sleep(1)

    def text(self):
        return '' if self.least is None else f', at least {self.least} MB free so far'


# A part with so much of the work of the whole run stands out, and one that took so many times longer than it worked, if it took such a part of the time.
SHARE = 0.05
WAITS = 4


def standing_out(times, total):
    """What to look at if the run takes too long, the most work first. Nothing if all parts are alike."""
    work = sum(used for _, used, *_ in times)
    found = []
    for seconds, used, name, _ in sorted(times, key=lambda t: -t[1]):
        waits = seconds > WAITS * used and seconds >= SHARE * total
        if used >= SHARE * work or waits:
            found.append(f'{used:7.0f} s of processors, {100 * used / max(work, 1e-9):3.0f}%, {seconds:5.0f} s on the clock  {name}'
                         + (', which waits for something' if waits else ''))
    return ['What stands out:', *found] if 0 < len(found) < len(times) else []


def standing_out_is_right():
    """One that works, one that waits and one that is neither, and nothing where all are alike."""
    alike = [(10, 10, f'part {i}', 0) for i in range(40)]
    found = standing_out([*alike, (100, 90, 'works', 0), (90, 2, 'waits', 0), (3, 0.1, 'short', 0)], 400)
    assert [line.split('  ')[-1] for line in found[1:]] == ['works', 'waits, which waits for something'], found
    assert standing_out(alike, 400) == [] and standing_out(alike[:2], 20) == []


def show_on_github(times, total):
    """A table on the page of the run, if this is one."""
    page = os.environ.get('GITHUB_STEP_SUMMARY')
    if not page:
        return
    with open(page, 'a', encoding='utf-8') as f:
        print('| Part | Seconds | Of processors | |\n| --- | ---: | ---: | --- |', file=f)
        for seconds, used, name, code in sorted(times, reverse=True):
            print(f'| {name} | {seconds:.0f} | {used:.0f} | {"not run" if code == NOT_RUN else "**failed**" if code else "ok"} |', file=f)
        print(f'| all, some at the same time | {total:.0f} | {sum(t[1] for t in times):.0f} | |\n', file=f)


def main():
    parts = {**TOGETHER, **ALONE}
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('parts', nargs='*', metavar='PART', help=f'default: all of {" ".join(parts)}')
    p.add_argument('--jobs', type=int, default=jobs(max(1, min(3, (os.cpu_count() or 1) // 2))),
                   help='parts at a time. Each uses several cores and starts several compilers, so a machine with 4 cores gets two')
    p.add_argument('--core-programs', action='store_true', help='use native twk for Wasm and core collection intervals in programs')
    p.add_argument('--program-builds', nargs='+', choices=BUILDS,
                   help='builds for programs only (default: all). Put this option after the parts.')
    p.add_argument('--list-groups', action='store_true', help='print the full CI matrix as JSON')
    p.add_argument('--group', choices=GROUPS, help='run one part of the full CI matrix')
    args = p.parse_args()
    if args.list_groups:
        print(json.dumps(["runtime", *(name for name in GROUPS if name != "runtime")]))
        return 0
    if args.group:
        if args.parts:
            p.error('choose either a group or individual parts')
        args.parts = GROUPS[args.group]
        if args.parts == ['suite']:
            command, env = parts['suite']
            parts['suite'] = ([*command, '--only', args.group], env)
    command, env = parts['programs']
    if args.core_programs:
        command = [*command, '--core-programs']
    if args.program_builds:
        command = [*command, '--builds', ','.join(args.program_builds)]
    parts['programs'] = (command, env)
    standing_out_is_right()
    for name in args.parts:
        if name not in parts:
            p.error(f'no part {name}')
    chosen = args.parts or list(parts)
    failed, not_run, times, start = [], [], [], time.time()
    memory = Memory()
    memory.start()

    def report(name, result):
        code, output, seconds, used = result
        print(f'── {name}: {"ok" if code == 0 else "NOT RUN" if code == NOT_RUN else "FAILED"}, {seconds:.0f} s, {used:.0f} s of processors{memory.text()}\n{output.rstrip()}\n', flush=True)
        times.append((seconds, used, name, code))
        if code:
            (not_run if code == NOT_RUN else failed).append(name)

    # Also for the copies of build.sh that some parts make elsewhere.
    os.environ.setdefault('ZIG_GLOBAL_CACHE_DIR', f'{ROOT}/target/zig-cache')
    os.environ.setdefault('NATIVE_STORE', f'{ROOT}/target/native-store')
    for file in os.environ['TWK'], f'{ROOT}/target/boot.wasm':
        if not os.path.exists(file):
            p.error(f'there is no {file}. `make build` builds target/twk, and target/boot.wasm, which says what programs have to print')
    with ThreadPoolExecutor(args.jobs) as pool:
        running = {pool.submit(run, *parts[name]): name for name in TOGETHER if name in chosen}
        for done in as_completed(running):
            report(running[done], done.result())
    for name in ALONE:
        if name in chosen:
            print(f'Starting {name}', flush=True)
            report(name, run(*parts[name]))
    print(''.join(f'{line}\n' for line in standing_out(times, time.time() - start)), end='')
    show_on_github(times, time.time() - start)
    print(f'{time.time() - start:.0f} s, ' + (f'FAILED: {" ".join(failed)}' if failed else 'no part failed' if not_run else 'all parts ok')
          + (f', NOT RUN: {" ".join(not_run)}' if not_run else ''))
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
