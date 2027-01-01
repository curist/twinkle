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
CASES = ['pipe', 'as_many', 'calculate', 'many', 'collects', 'registers', 'rooms', 'marks']
ENVIRONMENTS = {'collects': often(1), 'registers': often(1), 'marks': often('range'), 'taken_in_a_stop': often(1)}
AT_ONCE = '-DTW_LONG_CALLS'
BUILDS = {f'{places} place{"s" * (places > 1)}, {name}': [f'-DTW_THREADS={places}', *how] for places in [1, 3] for name, how in [('long at once', [AT_ONCE]), ('seen twice', [])]}
# All tasks and the top level share one range, so each one that goes on needs that of the one in a call.
BUILDS['3 places, one range, seen twice'] = ['-DTW_THREADS=3', '-DTW_RANGES=1']
# An error in a call, and what is printed before that.
DIES = ('printed before\n', 'error: a call ends the program\n', 1)
LIMITED = {f'at most 3 threads, {name}': ['-DTW_THREADS=1', '-DTW_MOST_THREADS=3', *how] for name, how in [('long at once', [AT_ONCE])]}
NOTE = 'note: tasks are ready, but the program has 3 threads'

LOOP, TURNS, THREAD, MARKING = 'twinkle_loop.c', 'twinkle_turns.c', 'twinkle_on_thread.c', 'twinkle_marking.c'
RANGES, HEAP = 'twinkle_ranges.c', 'twinkle_heap.c'
# A name, the build, the case, the file, what is changed in it, and what the program has to say.
MISTAKES = [
    ('the place is not given on', '1 place, long at once', 'as_many', LOOP, r'\n  tw_tasks\.busy--;\n  tw_tasks\.away\+\+;', '\n  tw_tasks.away++;',
     'a task is ready, and all threads are in calls'),
    ('calls are looked at as seldom as turns', '1 place, seen twice', 'pauses', TURNS, r'return calls_hold_up\(\) \? TW_SHORTEST_PAUSE : TW_TURN;', 'return TW_TURN;',
     'a task waits for a call, and nobody looks at it soon'),
    ('it looks often although no call holds a place', '1 place, seen twice', 'pauses', TURNS, r'_ATOMIC_RELAXED\) && tw_is_outside\(t\)', '_ATOMIC_RELAXED)',
     'somebody looks often at calls, and there is none'),
    ('it goes on to look often at short calls', '1 place, seen twice', 'pauses', TURNS, r'pause \* 2 < TW_TURN \? pause \* 2 : TW_TURN', 'pause',
     'somebody looks at short calls all the time'),
    ('nobody takes the place away', '3 places, seen twice', 'as_many', TURNS, r'takes \|= tw_take_out_of_call\(t\);', '{}', 'a task is ready, and all threads are in calls'),
    ('a thread comes back and takes a place that is not free', '1 place, long at once', 'many', LOOP, r'if \(tw_tasks\.busy < most_places\) (tw_tasks\.busy\+\+;)\n  else rest\(\);', r'\1',
     'more threads run tasks than there are places'),
    ('a thread comes back and forgets that it has no place', '1 place, long at once', 'many', LOOP, r'if \(TW_UNLIKELY\(ME->lost_place\)\) find_place\(\);', '',
     'has no place'),
    ('the task is lost after its call', '1 place, long at once', 'alone', THREAD, r'(t->results = results;\n)  wake\(t\);', r'\1', 'deadlock'),
    ('the task is ready twice', '1 place, long at once', 'many', THREAD, r'(t->results = results;\n)', r'\1  wake(t);\n', 'a task gets a turn before it has stopped'),
    ('what the call gave stays on the stack of the thread', '1 place, long at once', 'many', THREAD, r'memcpy\(resized\(0, me->call\.size \+ 1\), [^:]*:', 'resized(0, me->call.size + 1) :',
     'a task has not got what its call gave'),
    ('the room for objects stays behind', '3 places, long at once', 'rooms', THREAD, r'\n  loop->room = t->stack->room;', '', 'has something else in it'),
    ('the registers of a task that is out of its call are not searched', '3 places, long at once', 'registers', RANGES, r'words\(from, ', 'words(from + TW_PLACE_SIZE, ',
     'that a task in a call has in a register'),
    ('the registers of a task in a call are not searched', '3 places, seen twice', 'registers', HEAP, r'add_words\)\(t->place, ', 'add_words)(t->place + (t->call.of ? TW_PLACE_SIZE : 0), ',
     'that a task in a call has in a register'),
    ('the stack of a task in a call is not searched', '3 places, seen twice', 'collects', HEAP, r'\n    (\(tw_is_outside\(t\) \? )', r'\n    if (!t->call.of) \1',
     'that a task in a call has on its stack'),
    ('a thread goes on before whoever took its task is done', '3 places, seen twice', 'between', 'twinkle_threads.c',
     r'\n  tw_now_awaits_taker\(me\);\n  tw_lock_tasks\(\), tw_unlock_tasks\(\);', '', 'a thread goes on before its task is out of the call'),
    ('a stop does not ask the stack that a thread uses since its task was taken', '3 places, seen twice', 'taken_in_a_stop', THREAD,
     r'if \(__atomic_load_n\(&tw_stopper, __ATOMIC_SEQ_CST\)\) __atomic_fetch_or\(&loop->asked[^\n]*', '', 'nobody asked the stack that one of them uses'),
    ('a thread keeps the memory of a deep call', '3 places, seen twice', 'deep', LOOP, r'if \(tw_was_deep\(TW_STATE\)\) tw_empty_stack\(TW_STATE\);', '', 'keeps the memory of a deep call'),
    ('nobody asks whether somebody is in a call at the end', '1 place, long at once', 'alone', LOOP, r'busy == 1 && !tw_tasks\.away', 'busy == 1', 'deadlock'),
    ('one that comes back from a call helps to mark', '3 places, long at once', 'marks', MARKING, r'if \(tw_stands\(t\)\) return t;', 'if (t->doing == TW_HAS_LOST_PLACE) return t;',
     'a thread that has no place marks'),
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
            # Nobody takes a place away while no one else could use it. And `pauses` is about one place and calls that become long.
            for case in ['limit'] if name in LIMITED else [*CASES, 'alone'] if AT_ONCE in builds[name] else [*CASES, *(['pauses'] if '1 place' in name else [])] + (['dies', 'deep', 'between'] if name in BUILDS else []) + (['taken_in_a_stop'] if name == '3 places, seen twice' else []):
                out, err, code = run(exe, case)
                good = (out, err.split('  (no')[0], code) == DIES if case == 'dies' else (out, code) == ('ok\n', 0) and (err.count(NOTE) == 1 == err.count('note: ') if name in LIMITED else not err)
                results.append((f'{name}, {case}', None if good else f'{code} {out}{err.strip()[:300]}'))
            return results

        def notices(numbered):
            n, (name, build, case, file, pattern, replacement, wanted) = numbered
            exe, problem = program(f"mistake_{n}", [*OPTIONS, *builds[build]], (file, pattern, replacement))
            if problem:
                return name, problem
            # The watcher runs beside all this, and on a busy machine it can take a task out of a call that should keep it.
            for _ in range(5):
                out, err, code = run(exe, case)
                if code and wanted in err:
                    return name, None
            return name, f'not noticed: {code} {out}{err.strip()[:300]}'

        for results in pool.map(check, builds):
            for name, problem in results:
                report(name, problem)
        for name, problem in pool.map(notices, enumerate(MISTAKES)):
            report(f'mistake noticed: {name}', problem)
    print(f'{failed} failed')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
