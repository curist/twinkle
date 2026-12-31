#!/usr/bin/env python3
"""The order in which tasks go on that wait for time, input, connections and other programs (tools/native/twinkle_wait.c and
twinkle_net.c), with a system that is made up: system/waits.c says what the runtime has to ask, and answers from a list. So nothing here
waits, and the outcome is the same on every machine. Then mistakes in these files, each of which one of the lists has to notice.

The lists that are only about time hold for Wasm as well: system/times.tw does the same there, with timers that are made up.

What the real system does is in net_check.py, task_check.py and tools/native/programs.

    tools/native/wait_check.py [CASE ...]
"""
import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

from check import BUILDS, HERE, IN_ORDER, ROOT, copy_of_runtime, jobs, natively, outcome

# Nothing takes a part of this. A program that gets there has failed, with a mistake in it as well.
LIMIT = 10
# Only the order of one thread can be in a list.
OPTIONS = ['-O2', '-DTW_NEVER_FREE', '-DTW_THREADS=1']
# With and without twinkle_wait_check.h, which has to find nothing here, and must not be needed either. Turns by the clock are those of a
# program that somebody uses, and with a seed they are counted.
WITHOUT_MISTAKES = {
    'the program': OPTIONS,
    'it looks at itself': [*OPTIONS, '-DTW_CHECK_WAITS'],
    'several threads': ['-O2', '-DTW_NEVER_FREE', '-DTW_CHECK_WAITS', '-DTW_THREADS=2'],
    'in the order of tests': [*OPTIONS, '-DTW_CHECK_WAITS', IN_ORDER],
}
if 'check' in BUILDS:
    WITHOUT_MISTAKES['with sanitizers'] = ['-O1', '-g', '-DTW_NEVER_FREE', '-DTW_THREADS=1', '-DTW_CHECK_WAITS', '-fsanitize=address,undefined', '-fno-sanitize-recover=all']
FINE = (b'ok\n', None, 0)
# Cases that end with an error of the program.
ERRORS = {'very_long': 'the system cannot wait for so many connections at once'}

# Cases in the build with several threads.
SEVERAL = ['first_wait', 'last_wait', 'closed_in_poll']

# Cases that times.tw has for Wasm.
ABOUT_TIME = ['in_order', 'same_time', 'one_at_a_time']

WAIT, NET, FILES = 'twinkle_wait.c', 'twinkle_net.c', 'twinkle_files.c'
# Name, the case that notices it, the file, a pattern that is there once, and what comes in its place. The list of the case notices it, or the
# program when it looks at itself. The last one is the error of the program where that is the right one.
MISTAKES = [
    # The order of those that wait.
    ('whoever is due last is first', 'in_order', WAIT, r'a->until < b->until', 'a->until > b->until'),
    ('whoever came last is first', 'same_time', WAIT, r'a->number < b->number', 'a->number > b->number'),
    ('zero is no time', 'same_time', WAIT, r'ms < 1 \? 1 : ms', 'ms'),
    ('all that are due wake at once', 'one_at_a_time', WAIT, r'while \(all && is_due\(\)\);', 'while (is_due());'),
    ('only one that is due goes on while others have short turns', 'short_turns', WAIT, r'while \(all && is_due\(\)\);', 'while (false);'),
    ('one that went on hides that others are late', 'short_turns', WAIT, r'if \(!others_are_ready\) look_count', 'look_count'),
    ('nobody looks for those who are late', 'short_turns', 'twinkle_turns.c', r'if \(forgets && tw_outside->looks[^\n]*', ''),
    ('the system is asked although nobody waits any more', 'last_wait', WAIT, r' && somebody_waits\(\)\);', ');'),
    ('a number is closed while another thread asks about it', 'closed_in_poll', WAIT, r'is_asked = asker\.asked\[i\]\.fd == fd;', 'is_asked = false;'),
    ('a thread waits although the only wait has ended', 'first_wait', WAIT, r'\n    if \(!somebody_waits\(\)\) return;', ''),
    ('a wait is a little shorter', 'whole_time', WAIT, r'\+ MS - 1\) / MS', ') / MS'),
    ('an interrupted wait is over', 'whole_time', WAIT, r'if \(found < 0 && error != EINTR && error != EAGAIN\)', 'if (found < 0)', ERRORS['very_long']),
    ('a long time is another one', 'very_long', WAIT, r'left > INT32_MAX \? INT32_MAX : \(int\)left', '(int)left'),
    ('others never get past those that yield', 'yielding', WAIT, r'>= 4 \* MS', '>= 4000 * MS'),
    ('one that yields waits until nobody reads any more', 'yield_beside_input', WAIT, r'new_wait\(now \+ MS\)', 'new_wait(now + 4000 * MS)'),
    ('the end of a time that nobody can reach', 'very_long', WAIT, r'\(uint64_t\)ms > \(TW_NEVER - now\) / MS \? TW_NEVER : ', ''),
    # What is written down about them. A walk through a line that has no end has to end all the same.
    ('a line leads into itself', 'late_reader', WAIT, r'if \(side->last\) side->last->next = w;', 'w->next = side->first;\n    if (side->last) side->last->next = w;'),
    ('a line loses the others', 'late_reader', WAIT, r'before->next = w->next;', 'before->next = 0;'),
    ('the list of all that wait leads into itself', 'late_reader', 'twinkle_wait_check.h', r'w->other = all_waits;', 'w->other = w;'),
    ('one that has its answer waits as long as before', 'answer_first', WAIT, r'\n  w->until = w->since;', ''),
    ('a time that is over counts more than what came', 'busy_program', WAIT, r'if \(all \|\| !ready_count\) ask_the_system',
     'if (!ready_count && (!heap_count || heap[0]->until > tw_nanoseconds())) ask_the_system'),
    ('closing wakes nobody who waits', 'closing', WAIT, r'(TW_STOPPED;\n)    tw_wake\(w->who\);', r'\1'),
    ('a timeout stays in the line', 'late_reader', WAIT, r'(else if \(w->source\) \{\n)    leave_line\(w\);', r'\1'),
    ('one whose time is over uses a connection that is closed', 'closed_after_the_time', WAIT, r'\n    w->source = 0; // Another[^\n]*', ''),
    ('two readers get the same input', 'two_readers', WAIT, r'side->first && !side->served', 'side->first'),
    ('a source does not know its new place', 'several_connections', WAIT, r'\n    sources\[i\]->place = i \+ 1;', ''),
    ('nobody asks when writing is possible', 'writers', WAIT, r'wants\(&s->out\) \? POLLOUT : 0', '0'),
    ('of two sides that are ready only one is seen', 'both_ways', WAIT, r'\n      if \(events & ~POLLIN && wants', '\n      else if (events & ~POLLIN && wants'),
    ('one that rests is asked about', 'resting', WAIT, r' && !side->first->rests', ''),
    # Input.
    ('a repeated read gets its whole time again', 'stolen_input', WAIT, r'&input\.in, until, again', '&input.in, ms < 0 ? TW_NEVER : tw_in_ms(ms), again'),
    ('a repeated read goes behind the others', 'stolen_input', WAIT, r'&input\.in, until, again', '&input.in, until, false'),
    ('input that another program took is the end', 'stolen_input', WAIT, r' && r\.error != EAGAIN\) \{\n      // An error', ') {\n      // An error'),
    # Other programs.
    ('of several programs that have ended only one is seen', 'programs', WAIT, r'(if \(side->answers\(w->what\)\)) go_on\(w\);',
     r'\1 { go_on(w); return; }'),
    ('who waits for a program goes on when another one ends', 'programs', WAIT, r'if \(!side->answers\) \{', '{'),
    ('a question about a program is interrupted', 'programs', 'twinkle_process.c', r'WNOHANG\)\) < 0 && tw_errno\(\) == EINTR', 'WNOHANG)) < -1'),
    # Connections.
    ('closing tells nobody', 'closing', NET, r'\n  tw_stop_waiting\(&o->source\);', ''),
    ('a connection is closed while another thread uses it', 'closed_in_a_call', NET, r'return o->users \|\| end\(o, closer\);', 'return end(o, closer);'),
    ('numbers are given out twice', 'closing', NET, r'slots\[n - 1\]\.used_before \+ 1', 'slots[n - 1].used_before'),
    ('a write that is too late leaves the connection open', 'late_write', NET, r'\n      close_open\(id, 0\);', ''),
    ('a connection that broke looks like one that ended', 'given_up', NET, r'(bytes = 0;\n      if \(has_ended\) \{\n        )\*failure = name_of\(error\);', r'\1*length = 0;'),
    ('writers do not wait for their turn', 'writers', NET, r'tw_try_use\(out, false\)', '(out->in_use = true)'),
    ('a writer goes behind the others', 'writers', NET, r'out, until, has_turn', 'out, until, (tw_end_use(&o->source, out), false)'),
    ('a reader goes behind the others', 'repeated_read', NET, r'in, until, has_turn', 'in, until, (tw_end_use(&o->source, in), false)'),
    ('a repeated read of a connection gets its whole time again', 'repeated_read', NET, r'in, until, has_turn', 'in, tw_in_ms(ms), has_turn'),
    ('sockets block', 'writers', NET, r'\n  fcntl\(fd, F_SETFL, O_NONBLOCK\);', ''),
    ('other programs get the sockets', 'several_connections', FILES, r'\n  if \(fd >= 0\) fcntl\(fd, F_SETFD, FD_CLOEXEC\);', ''),
    ('other programs get the pipe of a name', 'names', FILES, r'made && i < 2; i\+\+\) marked', 'made && i < 1; i++) marked'),
    ('a program can start before a socket is marked', 'several_connections', FILES,
     r'(f->fd = )marked\((socket\(.*?\)), &f->error\);\n  tw_unlock_new_files\(\);', r'\1\2;\n  tw_unlock_new_files();\n  marked(f->fd, &f->error);'),
    ('a program starts while somebody makes a file', 'programs', 'twinkle_process.c', r'\n    tw_lock_new_files\(\);', ''),
    ('a slow name stops all tasks', 'names', NET, r'\n  numeric\.ai_flags \|= AI_NUMERICHOST;', ''),
    ('a name that nobody waits for any more stays in memory', 'name_comes_too_late', NET, r'\n      if \(!l->error\) freeaddrinfo\(l->found\);', ''),
    ('a name that was found at the last moment is lost', 'name_in_time', NET, r'bool done = l->done;', 'bool done = false;'),
    ('a listener does not rest', 'resting', NET, r'tw_rest\([^;]*;', ''),
    ('a client that is gone makes the listener rest', 'resting', NET, r'case ECONNABORTED: case EPROTO:', 'case EPROTO:'),
    ('one address uses the time of all', 'addresses', NET, r'\(until - now\) / \(uint64_t\)left', '(until - now)'),
    ('an address that says no is taken', 'addresses', NET, r'!error \? 0 : error == ETIMEDOUT', '1 ? 0 : error == ETIMEDOUT'),
]


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('cases', nargs='*', metavar='CASE')
    p.add_argument('--twk', default=os.environ.get('TWK', f'{ROOT}/target/twk'))
    p.add_argument('--jobs', type=int, default=jobs(6))
    args = p.parse_args()
    failed = 0

    def expect(name, got, want):
        nonlocal failed
        failed += got != want
        print(f'{"ok" if got == want else "FAILED":7}{name}' + ('' if got == want else f': {got}, wanted {want}'), flush=True)

    with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(args.jobs) as pool:
        def build(name, options, *change):
            """The driver with this change of the runtime, or why there is none."""
            here = f'{folder}/{name}'
            problem = copy_of_runtime(here, *change)
            if problem:
                return None, problem
            with open(f'{HERE}/system/waits.h') as f:
                calls = f.read()
            with open(f'{here}/twinkle_system.h') as f:
                system = f.read()
            with open(f'{here}/twinkle_system.h', 'w') as f:
                f.write(calls + system)
            os.makedirs(f'{here}/system')
            shutil.copy(f'{HERE}/system/waits.c', f'{here}/system')
            subprocess.run([f'{here}/build.sh', f'{here}/system/waits.c', '-o', f'{here}/waits', *options], check=True, env={**os.environ, 'TWK': args.twk})
            return f'{here}/waits', None

        def run(program, case):
            return outcome(natively([program, case]), limit=LIMIT)

        def fine(numbered):
            n, (name, options) = numbered
            program, problem = build(f'fine_{n}', options)
            names = outcome(natively([program]), limit=LIMIT)[0].decode().split()
            return [(f'{name}: {case}', run(program, case), (b'', ERRORS[case], 1) if case in ERRORS else FINE)
                    for case in names if not args.cases or case in args.cases] or [(name, names, 'cases')]

        for results in pool.map(fine, enumerate(WITHOUT_MISTAKES.items())):
            for result in results:
                expect(*result)

        # Wasm in Node. The lists are the same ones, and the driver prints them.
        def on_wasm(case, change=None):
            runtime = f'{ROOT}/tools/js_runtime'
            if change:
                copy = f'{folder}/js'
                shutil.copytree(runtime, copy)
                with open(f'{copy}/runtime.mjs') as f:
                    text, count = re.subn(*change, f.read())
                expect('the place of the mistake in runtime.mjs', count, 1)
                with open(f'{copy}/runtime.mjs', 'w') as f:
                    f.write(text)
                runtime = copy
            return outcome(['node', f'{HERE}/system/waits.mjs', runtime, f'{folder}/times.wasm', case], limit=LIMIT)

        cases = [c for c in ABOUT_TIME if not args.cases or c in args.cases]
        if cases:
            subprocess.run([args.twk, 'build', f'{HERE}/system/times.tw', '-o', f'{folder}/times.wasm'], check=True, stdout=subprocess.DEVNULL)
            for case in cases:
                expect(f'on Wasm: {case}', on_wasm(case), outcome(natively([f'{folder}/fine_0/waits', case, 'list']), limit=LIMIT))
        if 'in_order' in cases:
            got = on_wasm('in_order', (r'Number\(ms\) > 0 \? Number\(ms\) : 0', '0'))[0]
            expect('noticed on Wasm: a sleep takes no time', got, b'top\nwait 1 ms\nlong\nshort\n')

        def notices(numbered):
            n, (name, case, file, pattern, replacement, *known) = numbered
            program, problem = build(f'mistake_{n}', WITHOUT_MISTAKES['several threads' if case in SEVERAL else 'it looks at itself'], file, pattern, replacement)
            if problem:
                return name, None, problem
            printed, error, code = run(program, case)
            is_right = error == known[0] if known else error and error.startswith((f'{case}, line ', 'internal: '))
            return name, error if is_right else None, (printed, error, code)

        chosen = [m for m in MISTAKES if not args.cases or m[1] in args.cases]
        for name, found, reason in pool.map(notices, enumerate(chosen)):
            expect(f'noticed: {name}' + (f' ({found})' if found else ''), found or reason, found or 'an error of the list')
    print(f'{failed} failed')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
