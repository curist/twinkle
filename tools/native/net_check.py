#!/usr/bin/env python3
"""Connections (tools/native/twinkle_net.c, twinkle_wait.c, and tools/js_runtime/node_net.mjs for Wasm): the tests of
`@std.net` and of examples/web in all builds and with collections, what only shows with few or many files or with slow names, and mistakes in all
three files, which the tests have to notice. Everything connects only to itself.

    tools/native/net_check.py [--builds O0,O2,types,check]
"""
import argparse
import contextlib
import glob
import hashlib
import os
import re
import resource
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor

from check import BUILDS, EMULATED, HERE, IN_ORDER, ROOT, WITH_FOLDER, copy_of_runtime, jobs, natively, often, outcome, read_c, write_c

SUITE = f'{HERE}/system/net.tw'
CASES = f'{HERE}/system/net_cases.tw'
EXAMPLE = f'{ROOT}/examples/web/tests/main.tw'
# Waits for other programs, for mistakes in the same file. check.py runs it in all builds.
PROCESSES = f'{HERE}/programs/processes.tw'


def with_checks():
    """The options for net_checks.h, and for twinkle_wait_check.h, with which a program ends as soon as what it has written
    down about those that wait is wrong. build.sh does not look into the first file, so its hash says when it is another one."""
    path = f'{HERE}/system/net_checks.h'
    with open(path, 'rb') as f:
        return [f'-include{path}', f'-DTW_CHECKS_HASH=0x{hashlib.sha256(f.read()).hexdigest()[:8]}', '-DTW_CHECK_WAITS', IN_ORDER]


CHECKS = with_checks()
LINUX = 'linux' in os.environ.get('NATIVE_TARGET', sys.platform)
SYSTEM = 'linux' if LINUX else 'macos'
# Seconds of processor time, and 20 times as many on the clock. This is only for what nobody thought of: a program that
# gets there has failed the test, with a mistake in it as well, because nothing noticed the mistake.
LIMIT = 30
NAMES = b'timeout\nothers go on 0\nothers go on 1\nothers go on 2\n40\n'

# Name, what notices it (`suite` or a case), the file, a pattern that is there once, what comes in its place, and the
# only system where it is one.
MISTAKES = [
    ('whoever is due last is first', 'suite', 'twinkle_wait.c', r'a->until < b->until', 'a->until > b->until'),
    ('one that has its answer waits as long as before', 'suite', 'twinkle_wait.c', r'\n  w->until = w->since;', ''),
    ('a time that is over counts more than what came', 'busy', 'twinkle_wait.c', r'if \(!ready_count\) ask_the_system',
     'if (!ready_count && (!heap_count || heap[0]->until > tw_nanoseconds())) ask_the_system'),
    ('one that has its answer is still in the line', 'suite', 'twinkle_wait.c', r'(TW_STOPPED;\n)    tw_wake\(w->who\);', r'\1'),
    ('a timeout stays in the line', 'suite', 'twinkle_wait.c', r'(else if \(w->source\) \{\n)    leave_line\(w\);', r'\1'),
    ('one whose time is over uses a connection that is closed', 'closed after the time', 'twinkle_wait.c', r'\n    w->source = 0; // Another[^\n]*', ''),
    ('of several programs that have ended only one is seen', 'processes', 'twinkle_wait.c', r'(if \(side->answers\(w->what\)\)) go_on\(w\);',
     r'\1 { go_on(w); return; }'),
    ('who waits for a program goes on when another one ends', 'processes', 'twinkle_wait.c', r'if \(!side->answers\) \{', '{'),
    ('nobody asks when writing is possible', 'suite', 'twinkle_wait.c', r'wants\(&s->out\) \? POLLOUT : 0', '0'),
    ('a source does not know its new place', 'suite', 'twinkle_wait.c', r'\n    sources\[i\]->place = i \+ 1;', ''),
    ('closing wakes nobody', 'suite', 'twinkle_net.c', r'\n  tw_stop_waiting\(&o->source\);', ''),
    ('numbers are given out twice', 'suite', 'twinkle_net.c', r'slots\[n - 1\]\.used_before \+ 1', 'slots[n - 1].used_before'),
    ('a write that is too late leaves the connection open', 'suite', 'twinkle_net.c', r'\n      tw_net_close\(id\);', ''),
    ('writers do not wait for their turn', 'suite', 'twinkle_net.c', r'in_turn \|\| !tw_is_awaited\(&o->source\.out\)', '1'),
    ('a writer goes behind the others', 'suite', 'twinkle_net.c', r'&o->source\.out, until, in_turn', '&o->source.out, until, false'),
    ('a write to nobody is a signal', 'suite', 'twinkle_output.c', r'\n  sigaction\(SIGPIPE, &action, 0\);', ''),
    ('sockets block', 'suite', 'twinkle_net.c', r'\n  fcntl\(fd, F_SETFL, O_NONBLOCK\);', ''),
    ('other programs get the sockets', 'names', 'twinkle_net.c', r'\n  fcntl\(fd, F_SETFD, FD_CLOEXEC\);', ''),
    ('other programs get the pipe of a name', 'names that nobody finds', 'twinkle_net.c', r'\n  fcntl\(ends\[1\], F_SETFD, FD_CLOEXEC\);', ''),
    ('a slow name stops all tasks', 'names', 'twinkle_net.c', r'\n  numeric\.ai_flags \|= AI_NUMERICHOST;', ''),
    ('a listener does not rest', 'too many files', 'twinkle_net.c', r'tw_rest\([^;]*;', '', 'linux'),
    ('a socket takes the place of the output', 'no output', 'twinkle_output.c', r'open\("/dev/null", O_RDWR\) != fd', 'false'),
]
# The same for Wasm: name, pattern and replacement in node_net.mjs.
MISTAKES_IN_JS = [
    ('the last reader is first', r'this\.waiting\.push\(call\);', 'this.waiting[more?.max ? "unshift" : "push"](call);'),
    ('closing gives a writer the error of Node', r'\n    this\.writers\.settleAll\("closed"\);', ''),
    ('stopping wakes nobody', r'\n    this\.acceptors\.settleAll\(undefined\);', ''),
    ('numbers are given out twice', r'\+\+this\.last', '(this.last = this.open.size + 1)'),
    ('a write that is too late leaves the connection open', r'\n      close\(\);', ''),
    ('a read gives all that is there', r'Math\.min\(max, socket\.readableLength\)', 'socket.readableLength'),
]


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--twk', default=os.environ.get('TWK', f'{ROOT}/target/twk'))
    p.add_argument('--builds', default=','.join(BUILDS))
    p.add_argument('--jobs', type=int, default=jobs(6))
    args = p.parse_args()
    failed = 0
    began = time.monotonic()
    clock = []

    @contextlib.contextmanager
    def timed(name):
        start = time.monotonic()
        yield
        clock.append((time.monotonic() - start, name))

    def run(name, *how, **options):
        with timed(name):
            return outcome(*how, **options)

    def expect(name, got, want):
        nonlocal failed
        failed += got != want
        print(f'{"ok" if got == want else "FAILED":7}{name}' + ('' if got == want else f': {got}, wanted {want}'), flush=True)

    with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(args.jobs) as pool:
        in_c = {}
        for n, path in enumerate([SUITE, CASES, EXAMPLE, PROCESSES]):
            to = f'{folder}/c_{n}'
            subprocess.run([args.twk, 'build', path, '--c-files', to], check=True, stdout=subprocess.DEVNULL)
            in_c[path] = to

        def build(path, name, options, runtime=HERE):
            with timed(f'building {name}'):
                subprocess.run([f'{runtime}/build.sh', in_c[path], '-o', f'{folder}/{name}', *options], check=True)
            return f'{folder}/{name}'

        def run_case(program, case):
            """The outcome of a case, on the system where the program runs."""
            script = 'ulimit -n 60; ' if case == 'too many files' else ''
            script += 'TW_SHOW_OPEN=1 TW_NAMES_FROM="$2/names" "$0" "$1" "$2/names"' if case.startswith('names') else '"$0" "$1"'
            if case == 'no output':
                script += ' <&- >&- 2>&-'
            return [*WITH_FOLDER, 'sh', '-c', script, program, case]

        want_of_cases = {
            'names': (NAMES, None, 0),
            'names that nobody finds': (b'timeout\n', None, 0),
            'too many files': (b'too many open files\ntrue\ngoes on\n', None, 0),
            'no output': (b'', None, 7),
            'busy': (b'ok\n', None, 0),
            'closed after the time': (b'timeout\n', None, 0),
        }
        if EMULATED:
            del want_of_cases['no output']
        want = run('the tests on Wasm', [args.twk, 'run', SUITE])
        expect('the tests on Wasm', want[1:], (None, 0))
        expect('they are more than none', b' passed' in want[0], True)
        little = run('the tests with little data on Wasm', [args.twk, 'run', SUITE, '--', 'little'])
        expect('the tests with little data on Wasm', (b' passed' in little[0], *little[1:]), (True, None, 0))

        example = run('the small web server on Wasm', [args.twk, 'run', EXAMPLE])
        expect('the small web server on Wasm', (b' passed' in example[0], *example[1:]), (True, None, 0))

        def in_build(which):
            suite, cases = build(SUITE, f'suite_{which}', BUILDS[which]), build(CASES, f'cases_{which}', [*BUILDS[which], *CHECKS])
            results = [(n := f'{which} the tests', run(n, natively([suite])), want)]
            if which != 'check':
                # At -O0 the collector takes many times as long.
                for every in (7, 101) if which == 'O0' else (1, 7):
                    results.append((n := f'{which} the tests with little data, a collection every {every}',
                                    run(n, natively([suite, 'little']), often(every)), little))
                # The others make millions of objects, and keep many of them.
                if which == 'O2':
                    results.append((n := f'{which} the tests, a collection every 20011', run(n, natively([suite]), often(20011)), want))
            server = build(EXAMPLE, f'example_{which}', BUILDS[which])
            results.append((n := f'{which} the small web server', run(n, natively([server])), example))
            if which != 'check':
                results.append((n := f'{which} the small web server, a collection every 101', run(n, natively([server]), often(101)), example))
            for case, wanted in want_of_cases.items():
                results.append((n := f'{which} {case}', run(n, natively(run_case(cases, case))), wanted))
            # Each connection is two files and two tasks that wait.
            results.append((n := f'{which} many connections', run(n, natively([cases, 'many', '1000', '1000'])), (b'1000 connections, 124716\n', None, 0)))
            return results

        for results in pool.map(in_build, args.builds.split(',')):
            for result in results:
                expect(*result)

        want_of_processes = outcome([*WITH_FOLDER, args.twk, 'run', PROCESSES, '--'])

        # The same programs as with the mistakes: without one, nothing complains.
        for path, wanted in (SUITE, want), (PROCESSES, want_of_processes):
            name = f'{os.path.basename(path)} looks at itself'
            command = natively([*(WITH_FOLDER if path == PROCESSES else []), build(path, 'looks_at_itself', ['-O2', *CHECKS])])
            expect(name, run(name, command), wanted)

        def with_a_mistake(name, command, wanted):
            """What shows that there is a mistake, or None, and why that is wrong."""
            printed, error, code = run(name, command, {'TW_GC_FILL': '1', 'BOOT_WASM': os.path.realpath(f'{ROOT}/target/boot.wasm')}, limit=LIMIT)
            if code in (None, -signal.SIGXCPU):
                return None, f'{error}, and nothing noticed the mistake before'
            if (code, error) != (wanted[2], wanted[1]):
                return error or f'exit code {code}', None
            return ('other output', None) if printed != wanted[0] else (None, 'nobody notices it')

        def notices(numbered):
            n, (name, case, file, pattern, replacement, *system) = numbered
            here = f'{folder}/mistake_{n}'
            problem = copy_of_runtime(here, file, pattern, replacement)
            if problem:
                return name, None, problem
            if case == 'suite':
                command, wanted = [build(SUITE, f'suite_{n}', ['-O2', *CHECKS], here)], want
            elif case == 'processes':
                command, wanted = [*WITH_FOLDER, build(PROCESSES, f'processes_{n}', ['-O2', *CHECKS], here)], want_of_processes
            else:
                command, wanted = run_case(build(CASES, f'cases_{n}', ['-O2', *CHECKS], here), case), want_of_cases[case]
            return name, *with_a_mistake(name, natively(command), wanted)

        chosen = [m for m in MISTAKES if (len(m) == 5 or m[5] == SYSTEM) and (m[1] in want_of_cases or m[1] in ('suite', 'processes'))]
        for name, found, reason in pool.map(notices, enumerate(chosen)):
            expect(f'noticed: {name}' + (f' ({found})' if found else ''), found or reason, found or 'something')

        # Node, since `twk` has these files inside.
        def notices_in_js(numbered):
            n, (name, pattern, replacement) = numbered
            here = f'{folder}/js_{n}'
            os.makedirs(here)
            for f in glob.glob(f'{ROOT}/tools/js_runtime/*.mjs'):
                shutil.copy(f, here)
            with open(f'{here}/node_net.mjs') as f:
                text, count = re.subn(pattern, replacement, f.read())
            if count != 1:
                return name, None, f'the text to change is there {count} times'
            with open(f'{here}/node_net.mjs', 'w') as f:
                f.write(text)
            return name, *with_a_mistake(f'{name} on Wasm', ['node', f'{here}/node_main.mjs', 'run', SUITE], want)

        if shutil.which('node'):
            expect('the tests on Node', with_a_mistake('the tests on Node', ['node', f'{ROOT}/tools/js_runtime/node_main.mjs', 'run', SUITE], want)[0], None)
            for name, found, reason in pool.map(notices_in_js, enumerate(MISTAKES_IN_JS)):
                expect(f'noticed on Wasm: {name}' + (f' ({found})' if found else ''), found or reason, found or 'something')
        else:
            print('there is no node, so nobody looks at mistakes in node_net.mjs')
    used = [sum(resource.getrusage(who)[:2]) for who in (resource.RUSAGE_SELF, resource.RUSAGE_CHILDREN)]
    print(f'{time.monotonic() - began:.0f} s on the clock, {sum(used):.0f} s of processor time here. The slowest on the clock:')
    for seconds, name in sorted(clock, reverse=True)[:8]:
        print(f'  {seconds:5.1f} s  {name}')
    print(f'{failed} failed')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
