#!/usr/bin/env python3
"""Whether other tasks go on while one is in a long call (docs/design/long-calls.md).

  tools/native/long_call_check.py

system/long_calls.c has the cases. It is built with one place and with three, and in two ways: each call is long at once, or it becomes long because the watcher has seen it
twice, which the program does itself. So no test depends on a clock: a call that waits for another task sees at once if no thread could run that one, and says so.
Then come deliberate mistakes in the runtime, each of which has to be noticed.
"""
import os
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

from check import ROOT, SHARE_SOON, jobs, limited, natively, not_killed, often
from shared_heap_check import program_for

OPTIONS = ['-O2', '-DTW_CHECK_STOPS', '-DTW_CHECK_WAITS', *SHARE_SOON]
CASES = ['pipe', 'as_many', 'calculate', 'many', 'collects', 'marks']
ENVIRONMENTS = {'collects': often(1), 'marks': often('range')}
AT_ONCE = '-DTW_LONG_CALLS'
BUILDS = {f'{places} place{"s" * (places > 1)}, {name}': [f'-DTW_THREADS={places}', *how] for places in [1, 3] for name, how in [('long at once', [AT_ONCE]), ('seen twice', [])]}
LIMITED = {f'at most 3 threads, {name}': ['-DTW_THREADS=1', '-DTW_MOST_THREADS=3', *how] for name, how in [('long at once', [AT_ONCE])]}
NOTE = 'note: tasks are ready, but the program has 3 threads'

LOOP, TURNS, THREADS, MARKING = 'twinkle_loop.c', 'twinkle_turns.c', 'twinkle_threads.c', 'twinkle_marking.c'
# A name, the build, the case, the file, what is changed in it, and what the program has to say.
MISTAKES = [
    ('the place is not given on', '1 place, long at once', 'as_many', LOOP, r'\n  tw_tasks\.busy--;\n  tw_tasks\.away\+\+;', '\n  tw_tasks.away++;',
     'a task is ready, and all threads are in calls'),
    ('the watcher does not give the place on', '1 place, seen twice', 'as_many', TURNS, r'\n      tw_tasks\.busy--;\n      tw_tasks\.away\+\+;', '\n      tw_tasks.away++;',
     'a task is ready, and all threads are in calls'),
    ('nobody takes the place away', '3 places, seen twice', 'as_many', TURNS, r'&& tw_take_place\(t\)', '&& false', 'a task is ready, and all threads are in calls'),
    ('a thread comes back and takes a place that is not free', '1 place, long at once', 'many', LOOP, r'if \(tw_tasks\.busy < most_places\) (tw_tasks\.busy\+\+;)\n  else rest\(\);', r'\1',
     'more threads run tasks than there are places'),
    ('a thread comes back and forgets that it has no place', '1 place, long at once', 'many', LOOP, r'if \(TW_UNLIKELY\(ME->lost_place\)\) find_place\(\);', '',
     'has no place'),
    ('a task goes on without a place after its call', '1 place, long at once', 'many', THREADS, r'\n    tw_come_back\(\);', '',
     'a task runs, and its thread has no place'),
    ('the task is lost after its call', '1 place, long at once', 'alone', LOOP, r'(void tw_come_back\(void\) \{\n  tw_lock_tasks\(\);\n)  wake\(current\);', r'\1', 'deadlock'),
    ('the task is ready twice', '1 place, long at once', 'many', LOOP, r'(void tw_come_back\(void\) \{\n  tw_lock_tasks\(\);\n)', r'\1  wake(current);\n',
     'a task gets a turn before it has stopped'),
    ('nobody asks whether somebody is in a call at the end', '1 place, long at once', 'alone', LOOP, r'busy == 1 && !tw_tasks\.away', 'busy == 1', 'deadlock'),
    ('one that comes back from a call helps to mark', '3 places, long at once', 'marks', MARKING, r'if \(t->doing == TW_STANDS\) return t;', 'if (t->lost_place) return t;',
     'a thread that has no place marks'),
    ('one that comes back from a call does not wait for the others', '3 places, seen twice', 'marks', THREADS, r'while \(tw_stopper\) \{', 'while (tw_stopper && me->doing == TW_STANDS) {',
     'error: internal: a thread '),
    ('threads are started without an end', 'at most 3 threads, long at once', 'limit', LOOP, r'tw_tasks\.worker_count < most_threads', 'true', 'there are more threads than there may be'),
]


def main():
    failed = 0

    def report(name, problem):
        nonlocal failed
        failed += bool(problem)
        print(f'{"FAILED" if problem else "ok":7}{name}' + (f': {problem}' if problem else ''), flush=True)

    with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(jobs(3)) as pool:
        program = program_for(os.environ.get('TWK', f'{ROOT}/target/twk'), folder, 'long_calls.c')
        builds = {**BUILDS, **LIMITED}

        def run(exe, case):
            command = natively([exe, case])
            got = subprocess.run(limited(command, 60), capture_output=True, text=True, errors='replace', timeout=600,
                                 env={'TW_HEAP_MB': '200', **os.environ, 'NO_COLOR': '1', **ENVIRONMENTS.get(case, {})})
            not_killed(got.returncode, command)
            return got.stdout, got.stderr, got.returncode

        def check(name):
            exe, problem = program(re.sub(r'\W+', '_', name), [*OPTIONS, *builds[name]])
            if problem:
                return [(name, problem)]
            results = []
            # Nobody takes a place away while no one else could use it.
            for case in ['limit'] if name in LIMITED else [*CASES, 'alone'] if AT_ONCE in builds[name] else CASES:
                out, err, code = run(exe, case)
                good = (out, code) == ('ok\n', 0) and (err.count(NOTE) == 1 == err.count('note: ') if name in LIMITED else not err)
                results.append((f'{name}, {case}', None if good else f'{code} {out}{err.strip()[:300]}'))
            return results

        def notices(numbered):
            n, (name, build, case, file, pattern, replacement, wanted) = numbered
            exe, problem = program(f"mistake_{n}", [*OPTIONS, *builds[build]], (file, pattern, replacement))
            if problem:
                return name, problem
            out, err, code = run(exe, case)
            return name, None if code and wanted in err else f'not noticed: {code} {out}{err.strip()[:300]}'

        for results in pool.map(check, builds):
            for name, problem in results:
                report(name, problem)
        for name, problem in pool.map(notices, enumerate(MISTAKES)):
            report(f'mistake noticed: {name}', problem)
    print(f'{failed} failed')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
