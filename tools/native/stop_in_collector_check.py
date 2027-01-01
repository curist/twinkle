#!/usr/bin/env python3
"""The collector stops when something is wrong in it, and that ends the program: with the message, with what was printed before, and with the code 1.

    tools/native/stop_in_collector_check.py

The thread that collects has a lock that the others wait for, and they stand still. So whatever it needs for the message must not wait for any of
them, or for that lock. parallel/stops.tw collects without an end, and system/stops_in_collector.h lets it stop at each place and in each
way: on one thread and on eight, in a task and without one, also in a thread that only helps. A thread that waits for itself says so
(system/never_waits.h), so no case needs a clock. Then mistakes in the runtime, each of which has to be noticed for that reason.

Needs about half a minute of processor time.
"""
import argparse
import os
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

from check import HERE, ROOT, SHARE_SOON, builder, change_file, copy_of_runtime, included, jobs, limited, natively, not_killed, often

WAYS = {
    'reason': 'the collector stopped, reason 7',
    'object': 'internal: the collector found something that is no object',
    'number': 'internal: the collector calculated -9223372036854775808 - 1, which does not fit 64 bits',
    'trap': 'unreachable',
}
# The places, and which of the cases of stops.tw come there.
PLACES = {'collect': ('top', 'task', 'others', 'all'), 'move': ('top', 'task', 'others'), 'help': ('others', 'all')}
STOPS = [
    ('twinkle_heap.c', r'(  tw_collector_begin\(heap\);\n)', r'\1  stop_in_test("collect");\n'),
    ('twinkle_heap.c', r'(  tw_check_stopped\(\);\n)', r'\1  stop_in_test("move");\n'),
    ('twinkle_marking.c', r'(void tw_help_to_mark\(struct tw_thread \*me\) \{\n  int64_t heap = marking\.heap;\n  tw_unlock_heap\(\);\n)', r'\1  if (me != tw_stopper) stop_in_test("help");\n'),
]
OPTIONS = ['-O1', *SHARE_SOON, *included('stops_in_collector.h')]
BUILDS = {'1 thread': ['-DTW_THREADS=1'], '8 threads': ['-DTW_THREADS=8'], '8 threads, checked': ['-DTW_THREADS=8', '-DTW_CHECK_STOPS']}
ITSELF = 'a thread waits for a lock that it has itself'
# collector_check.py builds its programs like this.
ALONE = ['-DTW_THREADS=1', '-DTW_IS_ALONE']
# A name, the options, the file, what is changed in it, the way and the case, and what the program says then.
MISTAKES = [
    ('a number that does not fit is shown like any output', BUILDS['8 threads'], 'twinkle.c', r'    (snprintf\(message, sizeof message, "internal: the collector calculated )', r'    tw_flush_output(); \\\n    \1', 'number', 'task', ITSELF),
    ('an unknown reason is shown like any output', BUILDS['8 threads'], 'twinkle.c', r'(  char message\[80\];\n)(  snprintf)', r'\1  tw_flush_output();\n\2', 'reason', 'top', ITSELF),
    ('the same in a program with one thread', ALONE, 'twinkle.c', r'(  char message\[80\];\n)(  snprintf)', r'\1  tw_flush_output();\n\2', 'reason', 'top', 'the only thread waits for a lock that it has itself'),
    ('an error in the collector is one of the task', BUILDS['8 threads'], 'twinkle_tasks.c', r' && !tw_stands\(TW_STATE->room\.thread\)', '', 'trap', 'task', ITSELF),
]


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--twk', default=os.environ.get('TWK', f'{ROOT}/target/twk'))
    args = p.parse_args()
    failed = 0

    def report(name, problem):
        nonlocal failed
        failed += bool(problem)
        print(f'{"FAILED" if problem else "ok":7}{name}' + (f'\n    {problem}' if problem else ''), flush=True)

    with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(jobs(4)) as pool:
        subprocess.run([builder(args.twk), 'build', f'{HERE}/parallel/stops.tw', '--c-files', f'{folder}/c'], check=True, stdout=subprocess.DEVNULL)

        def build(name, options, change=None):
            """The program, and a reason if it cannot be built."""
            runtime = f'{folder}/{re.sub(r"[^a-z0-9]+", "_", name)}'
            copy_of_runtime(runtime)
            for file, pattern, replacement in [*([change] if change else []), *STOPS]:
                reason = change_file(runtime, file, pattern, replacement)
                if reason:
                    return None, f'{file}: {reason}'
            built = subprocess.run([f'{runtime}/build.sh', f'{folder}/c', '-o', f'{runtime}/program', *OPTIONS, *options], capture_output=True, text=True)
            return f'{runtime}/program', built.stderr[:3000] if built.returncode else None

        def run(exe, place, way, case):
            """What it prints, the first line of the error, and the exit code."""
            command = natively([exe, case])
            # No case comes near the timeout. It is for a wait that never_waits.h does not know.
            got = subprocess.run(limited(command, 60), capture_output=True, text=True, errors='replace', stdin=subprocess.DEVNULL, timeout=600,
                                 env={'TW_HEAP_MB': '200', **os.environ, **often(1000), 'TW_GC_MOVE': '1', 'NO_COLOR': '1', 'TEST_STOP': f'{place} {way}'})
            not_killed(got.returncode, command)
            return got.stdout, got.stderr.split('\n')[0], got.returncode

        def problems(item):
            name, options = item
            exe, problem = build(name, options)
            if problem:
                return [(name, problem)]
            found = []
            for place, cases in PLACES.items():
                for case in cases if place != 'help' or name != '1 thread' else ():
                    for way, message in WAYS.items():
                        got, want = run(exe, place, way, case), ('before\n', f'error: {message}', 1)
                        found.append((f'{name}: {place} {way}, {case}', None if got == want else f'{got}, wanted {want}'))
            return found

        def notices(mistake):
            name, options, file, pattern, replacement, way, case, wanted = mistake
            exe, problem = build(name, options, (file, pattern, replacement))
            if not problem:
                got = run(exe, 'collect', way, case)
                problem = None if got[1:] == (f'error: {wanted}', 73) else f'nobody noticed: {got}'
            return name, problem

        for results in pool.map(problems, BUILDS.items()):
            for result in results:
                report(*result)
        for name, problem in pool.map(notices, MISTAKES):
            report(f'mistake: {name}', problem)
    print(f'{failed} failed')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
