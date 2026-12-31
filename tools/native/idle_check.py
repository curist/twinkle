#!/usr/bin/env python3
"""A program that waits for a while collects, moves its objects together and gives memory back (twinkle_idle.c, docs/design/idle-memory.md). The
cases are in system/idle.c, where the clock and `poll` are made up: so nothing here waits, and work comes at every possible step, one after the other.
Then mistakes, each of which one of the cases has to notice.

One more case has threads and no scheduler: `idle` in system/shared_heap.c, where a thread comes back from outside meanwhile.

    tools/native/idle_check.py [--jobs N]
"""
import argparse
import os
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

from check import HERE, IN_ORDER, jobs, limited, natively, not_killed
from shared_heap_check import SMALL_STEPS, program_for

CALLS = '''#include <poll.h>
#include <time.h>
#include <unistd.h>
int test_clock_gettime(clockid_t clock, struct timespec *now);
int test_poll(struct pollfd *asked, nfds_t count, int ms);
ssize_t test_read(int fd, void *to, size_t most);
#define clock_gettime test_clock_gettime
#define poll test_poll
#define read test_read
'''
# The heap is small, so the steps and what makes it worth it are too.
SMALL = ['-DTW_CHECK_STOPS', '-DTW_CHECK_WAITS', '-DTW_IDLE_GROWTH=((size_t)2<<20)', '-DTW_LEAST_ALLOWANCE=((int64_t)4<<20)', *SMALL_STEPS]
BUILDS = {'one thread': ['-O2', *SMALL, IN_ORDER], 'two threads': ['-O2', *SMALL, '-DTW_THREADS=2']}
CASES = {'once': 'one thread', 'sleeping': 'one thread', 'stopping': 'one thread', 'time_comes': 'one thread', 'another_works': 'two threads'}
HEAP, WAIT, IDLE = 'twinkle_heap.c', 'twinkle_wait.c', 'twinkle_idle.c'

# Name, case, file, pattern, what comes in its place, and what the case says.
MISTAKES = [
    ('it goes on although work has come', 'stopping', HEAP, r'bool goes_on = !somebody_waits && !work_has_come\(\);', 'bool goes_on = !somebody_waits || work_has_come();',
     'it goes on although work has come'),
    ('it does not look for a time that comes', 'time_comes', WAIT, r' \|\| asker\.until <= tw_nanoseconds\(\)', '', 'it goes on although work has come'),
    ('it goes on after a part of a move', 'stopping', HEAP, r'if \(!looks\(TW_MOVES\)\) return false;', 'looks(TW_MOVES);', 'it goes on although work has come'),
    ('it goes on after a part of the marking', 'stopping', 'twinkle_marking.c', r'if \(goes_on\(\)\) continue;', 'goes_on(); continue;', 'it goes on although work has come'),
    ('it does not tidy up after a part of the marking', 'stopping', 'twinkle_marking.c', r'\n    tw_collector_give_up\(heap\);', '', '.'),
    ('it collects again and again', 'once', IDLE, r'left_behind = tw_heap_size\(\)\.memory', '(void)0', 'it collects again, and nothing has changed'),
    ('it collects only once', 'once', IDLE, r'left_behind = tw_heap_size\(\)\.memory', 'left_behind = SIZE_MAX / 2', 'it does not collect a second time'),
    ('what was not finished counts as done', 'stopping', IDLE, r'if \((tw_empty_unused_stacks\(work_has_come\)) && (tw_tidy_heap\(work_has_come\))\)', r'if (\1) \2;\n ',
     'work never comes during step'),
    ('it keeps what is empty', 'once', HEAP, r'(?s)  // Last, because.*?\n  \}\n', '', 'are kept'),
    ('it does not move', 'once', HEAP, r'won = INT64_MAX;', 'won = 0;', 'are kept'),
    ('it marks all at once', 'once', 'twinkle_marking.c', r'marker, TW_IN_ONE_STEP\)', 'marker, INT64_MAX)', 'it marks for too long'),
    ('it looks at all blocks at once', 'once', HEAP, r'tw_collector_look_at_blocks\(heap, TW_LOOKED_AT_AT_ONCE\)', 'tw_collector_look_at_blocks(heap, INT32_MAX)', 'it chooses for too long'),
    ('it finds all places at once', 'once', HEAP, r'tw_collector_find_places\(heap, TW_IN_ONE_STEP\)', 'tw_collector_find_places(heap, INT64_MAX)', 'it finds places for too long'),
    ('it moves all at once', 'once', HEAP, r'tw_collector_choose\(heap, TW_MOVED_AT_ONCE\)', 'tw_collector_choose(heap, INT64_MAX)', 'it moves for too long'),
    ('it gives all back at once', 'once', HEAP, r'tw_collector_give_back_some\(heap, TW_GIVEN_BACK_AT_ONCE\)', 'tw_collector_give_back_some(heap, INT64_MAX)', 'it gives back for too long'),
    ('it does not wait before', 'sleeping', WAIT, r'idle_after < ms\)', 'true)', 'it collects after a short time'),
    ('it waits as long again as at first', 'sleeping', WAIT, r'\n    ms = ms_until\(until\);', '', 'two sleeps of'),
    ('it does not wait again', 'sleeping', WAIT, r'(tw_use_idle_time\(work_has_come\);\n      tw_lock_tasks\(\);)', r'\1\n      break;', '.'),
    ('it collects although another thread works', 'another_works', WAIT, r'if \(!others_work && !tw_others_work\(\)\)', 'if (true)', 'it collects although another thread works'),
    ('it does not matter that another thread has just worked', 'another_works', WAIT, r'!others_work && !tw_others_work\(\)', '!tw_others_work()', 'it waits 3 times'),
    ('it waits for ever while another thread works', 'another_works', IDLE, r'!others_work && ', '', '.'),
    ('a place that the program has is forgotten', 'stopping', HEAP, r'\n  each_place\(change_place, change_place, no_words\);', '', '.'),
]


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--twk', default=os.path.abspath(os.environ.get('TWK', f'{HERE}/../../target/twk')))
    p.add_argument('--jobs', type=int, default=jobs(4))
    args = p.parse_args()
    failed = 0

    def report(name, problem):
        nonlocal failed
        failed += bool(problem)
        print(f'{"FAILED" if problem else "ok":7}{name}' + (f'\n{problem}' if problem else ''), flush=True)

    with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(args.jobs) as pool:
        made = program_for(args.twk, folder, 'idle.c', CALLS)

        def run(exe, case):
            got = subprocess.run(limited(natively([exe, case]), 100), capture_output=True, text=True, errors='replace', timeout=600, stdin=subprocess.DEVNULL,
                                 env={**os.environ, 'NO_COLOR': '1', 'TW_GC_CHECK': '1', 'TW_HEAP_MB': '64'})
            not_killed(got.returncode, [exe, case])
            return got.stdout, got.stderr

        programs = {}
        for build, (exe, problem) in zip(BUILDS, pool.map(lambda b: made(b.replace(' ', '_'), BUILDS[b]), BUILDS)):
            report(f'{build} is built', problem)
            programs[build] = exe
        for (case, build), got in [((c, b), pool.submit(run, programs[b], c)) for c, b in CASES.items() if programs[b]]:
            out, err = got.result()
            report(case, None if (out, err) == ('right\n', '') else f'{out}{err[:3000]}')

        def noticed(numbered):
            n, (name, case, file, pattern, replacement, message) = numbered
            exe, problem = made(f'mistake_{n}', BUILDS[CASES[case]], (file, pattern, replacement))
            if problem:
                return problem, ''
            out, err = run(exe, case)
            first = err.split('\n')[0]
            return (None if first.startswith(('error: ', 'internal: ')) and re.search(message, first) else f'nobody notices it: {out}{err[:1000]}'), first

        for (name, *_), (problem, message) in zip(MISTAKES, pool.map(noticed, enumerate(MISTAKES))):
            report(f'mistake noticed: {name} ({message})', problem)
    print(f'{failed} failed')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
