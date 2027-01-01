#!/usr/bin/env python3
"""Tasks on several threads at once (tools/native/twinkle_loop.c). Programs whose output does not depend on who is first have to print the
same as with Wasm, which has one thread:

- parallel/meet.tw, whose tasks need each other all the time,
- parallel/ends.tw, which ends in all kinds of ways while its tasks run on other threads. Only here the output depends on who is first, but
  each line is whole, those of one task are in order, and there is one error,
- parallel/outside.tw, where many wait for files, programs, connections and time, and others make objects,
- parallel/asks.tw, which asks how many tasks can run at once. That alone starts no thread,
- system/many_tasks.tw, with far more of them than there is memory for,
- parallel/web.tw and examples/web, which are tests of the web server, several times,
- random programs with tasks (tools/program_fuzz/turns.py).

The builds are for tests: with -DTW_THREADS=N, also more than there are processors, and with -DTW_CHECK_STOPS. Such a program looks at
its threads all the time, and ends with a message when somebody was forgotten, where another one would wait for ever. One build knows who has
each number of a file (system/numbers.h). One has the thread
sanitizer. It finds what two threads do to the same memory without an order between them, also if it went well this time.

Then mistakes in the runtime. Each of them has to be noticed for the right reason.

    tools/native/parallel_check.py [--seeds N] [--programs N]

Needs about two minutes of processor time.
"""
import argparse
import functools
import itertools
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

from check import HERE, ROOT, RUNTIME, SHARE_SOON, builder, copy_of_runtime, included, jobs, limited, natively, moving, not_killed, often, outcome, read_c, without_long_tests, write_c

sys.path.insert(0, f'{ROOT}/tools/program_fuzz')
import turns as random_programs

MEET = ['without room', 'little room', 'much room', 'tree', 'circle', 'cells', 'values', 'ends', 'closing', 'one for all', 'work']
ASKS = ['asks alone', 'asks in tasks']
OUTSIDE = ['files', 'programs', 'sleepers', 'two sleepers', 'connections', 'names', 'closed by others', 'closed while used', 'among short turns', 'everything']
MANY = ['one by one', 'started at once', 'waiting at once', 'in groups', 'channels', 'values', 'results', 'results that nobody wants', 'open channels',
        'circles', 'failures', 'failures that nobody wants']
# How each case of ends.tw ends: its code, the first line of what it writes for errors, a function in the trace, and what it prints
# apart from lines of the tasks.
ENDS = {
    'error': (1, 'error: at the top', 'fails_here', ''),
    'exit': (3, '', '', ''),
    'exit in a task': (4, '', '', ''),
    'error in a task': (1, 'error: in a task', 'fails_here', ''),
    'overflow': (1, 'error: stack overflow', 'too_deep', ''),
    'overflows': (0, '', '', 'stack overflow\n' * 12),
    'memory': (1, 'error: out of memory', '', ''),
    'deadlock': (1, 'error: task deadlock: remaining tasks are all blocked on channels/awaits', '<closure>', 'the end of the top level\n'),
    'nobody asked': (1, 'error: the first one', 'fails_here', ''),
    'the top level ends': (0, '', '', ''),
}
SMALL = {'TW_HEAP_MB': '64'}
# How often each task of outside.tw does its work, and with the sanitizer.
ROUNDS = [4, 1]
COUNTS = re.compile(r'^threads: .*\n', re.M)
LOOKS = ['-DTW_CHECK_STOPS', '-DTW_CHECK_WAITS', *SHARE_SOON]
# An overflow takes a whole stack, and each collection until then looks at all of it.
SMALL_STACKS = '-DTW_STACK_SIZE=67108864'
BUILDS = {
    'one thread': ['-O2', '-DTW_THREADS=1', SMALL_STACKS, *LOOKS],
    '3 threads': ['-O0', '-DTW_THREADS=3', *LOOKS],
    '8 threads': ['-O2', '-DTW_THREADS=8', '-DTW_COUNT_TURNS', SMALL_STACKS, *LOOKS],
    # Nearly each turn moves a stack, and who waits is often in the line of a range (twinkle_ranges.c).
    'shared stacks': ['-O2', '-DTW_THREADS=8', '-DTW_RANGES=3', '-DTW_COUNT_TURNS', SMALL_STACKS, *LOOKS],
    # Each call of the system or of C takes long, so another thread runs tasks in the meantime (docs/design/long-calls.md).
    'long calls': ['-O2', '-DTW_THREADS=8', '-DTW_LONG_CALLS', SMALL_STACKS, *LOOKS],
    'as many as a program has': ['-O2'],
    'owners of numbers': ['-O2', '-DTW_THREADS=8', *LOOKS, *included('numbers.h')],
}
# Which of them each program has. A random one is there for what nobody thought of, and needs little.
HAS = {'meet': ['one thread', '3 threads', '8 threads', 'shared stacks', 'as many as a program has', 'thread sanitizer'],
       'outside': ['8 threads', 'shared stacks', 'long calls', 'as many as a program has', 'owners of numbers', 'thread sanitizer'],
       'many': ['8 threads', 'shared stacks', 'long calls', 'thread sanitizer'],
       'asks': ['one thread', '3 threads', '8 threads', 'as many as a program has', 'thread sanitizer'],
       'web': ['owners of numbers', 'long calls', 'as many as a program has', 'thread sanitizer'], 'example': ['8 threads', 'thread sanitizer'],
       'ends': ['8 threads', 'shared stacks', 'long calls', 'thread sanitizer'], 'random': ['3 threads', 'shared stacks', 'long calls', 'thread sanitizer']}
# How often the tests of the web server run. One of them checks collections, and has no long strings.
WEB_RUNS = 5
# Not for build.sh. A stack of a task has more memory of the sanitizer beside it than a program can have for some thousand of them.
SANITIZER = 'thread sanitizer'
# system/fiber_signals.c looks at each change of a fiber whether a signal could come during it.
CHANGES_A_FIBER = ['create_fiber', 'destroy_fiber', 'switch_to_fiber']
SANITIZED = [*(f'-D__tsan_{f}=twt_{f}' for f in CHANGES_A_FIBER), '-DTW_THREADS=6', '-DTW_RANGES=3', '-DTW_LONG_CALLS', SMALL_STACKS, *LOOKS]
RACE = 'ThreadSanitizer: '
ONLY_ONE = 'there was only one thread'
LOOP, TASKS, SHARED = 'twinkle_loop.c', 'twinkle_tasks.c', 'twinkle_scheduler.h'
# A name, the build, the case of meet.tw, the file, what is changed in it, and what the program has to say. Some need a second change.
MISTAKES = [
    # The lock.
    # The only one here that no check can see: what is there afterwards is mostly right.
    ('a signal can come while the sanitizer changes a fiber', SANITIZER, 'work', SHARED, r'sigset_t before_ = tw_hold_back_signals\(\);',
     'sigset_t before_; pthread_sigmask(SIG_SETMASK, 0, &before_);', 'a signal can come while the sanitizer changes a fiber'),
    ('a fault is inside of the sanitizer', SANITIZER, 'work', LOOP, r'(?<=\n)( *)(WITHOUT_SIGNALS\(t->fiber = .*)',
     r'\1\2\n  extern void __tsan_func_exit(void);\n  for (long i = 0; i < 1L << 28; i++) __tsan_func_exit();', 'error: the program touched memory that it does not have'),
    ('an ended task changes something of the scheduler before it has the lock', SANITIZER, 'work', LOOP,
     r'(  tw_lock_tasks\(\);\n  tw_turn_ends\(\);\n)', r'  tw_tasks.stops++;\n\1', RACE),
    # Switches.
    ('a task that waits does not say so', '8 threads', 'without room', TASKS, r'(add\(&c->senders, current\);)', r'\1\n  add(&tw_tasks.ready, current);',
     'a task gets a turn before it has stopped'),
    ('a thread keeps the room for objects of another one', '8 threads', 'values', 'twinkle_threads.h',
     r'\n  to->room = from->room;', '\n  if (!to->room.thread) to->room = from->room;', 'used without what belongs to its thread'),
    # Waking.
    ('a thread is called and not woken', '8 threads', 'sleepers', LOOP,
     r'#ifdef TW_CHECK_STOPS\n  idle->was_woken = true;\n#endif\n  pthread_cond_signal\(&idle->called_up\);', '', 'a thread was called, and nobody woke it'),
    ('who calls a thread does not count it', '8 threads', 'little room', LOOP, r'\n      tw_tasks\.busy\+\+;', '',
     'the number of threads that have something to do is wrong'),
    ('an idle thread still counts', '8 threads', 'little room', LOOP, r'(check_threads\(\);)\n  tw_tasks\.busy--;', r'\1', 'the number of threads that have something to do is wrong'),
    ('everybody is called for the same task', '8 threads', 'little room', LOOP, r'!tw_tasks\.somebody_comes && (tw_tasks\.busy < )', r'\1', 'two threads were called at once'),
    ('a woken task is in no queue', '8 threads', 'little room', SHARED, r'(t->state = READY;\n)  add\(&tw_tasks\.ready, t\);', r'\1', 'deadlock'),
    ('nobody starts another thread', '8 threads', 'work', LOOP, r'most_places = [^;]*;', 'most_places = 1;', ONLY_ONE),
    # The number. A program that divides its work by it needs the one of the scheduler.
    ('asking gives another number than there are threads', '3 threads', 'asks alone', 'twinkle_turns.c', r': tw_most_threads\(\);', ': 1;', '1 tasks at once in place of 3'),
    # Outside. The program is outside.tw.
    ('reading a file holds up all others', '8 threads', 'files', 'twinkle_host.h', r'tw_call\(tw_read_outside, &f\);', 'tw_read_outside(&f);',
     'has not said that it is outside'),
    ('a program starts, and all others wait', '8 threads', 'programs', 'twinkle_process.c', r'tw_call\(start_outside, &s\);',
     'start_outside(&s);', 'has not said that it is outside'),
    ('a new pipe is made with the lock of the scheduler', '8 threads', 'sleepers', 'twinkle_wait.c', r'(asker\.was_told = true;\n)  tw_unlock_tasks\(\);', r'\1',
     'has the lock of the scheduler'),
    ('nobody tells the thread that waits about a new sleeper', '8 threads', 'two sleepers', 'twinkle_wait.c', r'if \(w->until < asker\.until\) asker\.asks_too_little = true;', '',
     'nobody comes back in time'),
    ('nobody tells the thread that waits about a new connection', '8 threads', 'closed by others', 'twinkle_wait.c', r'(return;\n)  asker\.asks_too_little = true;(\n  if \(events\))', r'\1\2',
     'nobody asks the system|nobody comes back to close'),
    # What others need while a task waits.
    ('who waits for a program is on the stack', 'shared stacks', 'programs', 'twinkle_wait.c', r'struct child \*c = resized\(0, sizeof \*c\);', 'struct child here, *c = &here;',
     'something that is on its stack', ('twinkle_wait.c', r'\n  free\(c\);', '')),
    ('who waits for a name is on the stack', 'shared stacks', 'names', 'twinkle_net.c', r'struct tw_source \*answer = memory\(sizeof \*answer\);', 'struct tw_source here, *answer = &here;',
     'something that is on its stack', ('twinkle_net.c', r'\n  free\(answer\);', '')),
    # A fault in a thread that runs nothing of the program. It must not wait there, or run into it for ever.
    ('the thread that looks at turns touches what it does not have', '8 threads', 'two sleepers', 'twinkle_turns.c', r'\n  static uint64_t looks_seen;', r'\g<0>\n  *(volatile int *)8 = 1;',
     'touched memory that it does not have'),
    ('the thread that looks at turns touches what it does not have, and stacks are shared', 'shared stacks', 'two sleepers', 'twinkle_turns.c',
     r'\n  static uint64_t looks_seen;', r'\g<0>\n  *(volatile int *)8 = 1;', 'touched memory that it does not have'),
    ('a thread that looks up names touches what it does not have', '8 threads', 'names', 'twinkle_net.c', r'\nstatic void \*look_up_names\(void \*nothing\) \{', r'\g<0>\n  *(volatile int *)8 = 1;',
     'touched memory that it does not have'),
    # Numbers of files.
    ('a pipe is closed twice', 'owners of numbers', 'names', 'twinkle_net.c', r'\n  tw_close\(ends\[0\], 0\);\n', '\n  tw_close(ends[0], 0);\n  tw_close(ends[0], 0);\n', 'is closed, but nobody has it|is closed while another thread uses it'),
    # Then it uses the memory of a task that is gone, whatever is there by then.
    ('who asks does not learn about the end', '8 threads', 'one for all', LOOP, r'\n    seen_as->runs = 0;', '', 'deadlock|a task gets a turn before it has stopped|touched memory that it does not have'),
]


def wrong_end(case, has_traces, out, err, code):
    """What is wrong with the end of a program with tasks that print lines of their own, or None."""
    wanted, error, function, rest = ENDS[case]
    if code != wanted:
        return f'exit code {code} in place of {wanted}'
    if (err.split('\n')[0][:len(error)] if error else err, len(re.findall('^error', err, re.M))) != (error, 1 if error else 0):
        return 'another error'
    # The build with the sanitizer has no table of the functions.
    if function and has_traces and f'\n  at {function} (' not in err:
        return f'the trace does not have {function}'
    lines = {}
    for line in re.findall(r'.*\n|.+', out):
        found = re.fullmatch(r'(\d+) (\d+)\n', line)
        if not found:
            if not rest.startswith(line):
                return f'a line that nobody printed: {line!r}'
            rest = rest[len(line):]
        elif int(found[2]) != lines.setdefault(found[1], 0):
            return f'task {found[1]} printed {found[2]} after {lines[found[1]] - 1}'
        else:
            lines[found[1]] += 1
    if rest:
        return f'what is missing: {rest!r}'
    if case == 'the top level ends' and lines != {str(k): 100 for k in range(8)}:
        return f'not all lines: {lines}'


def threads_of(how):
    """How many threads the build has, or 0 if the system says it."""
    return int((re.search(r'-DTW_THREADS=(\d+)', ' '.join(BUILDS.get(how, SANITIZED))) or [0, 0])[1])


def stays_alone(how, out, err, code):
    """Only the build that counts them says so, as an error."""
    wanted = (ONLY_ONE, 1) if '-DTW_COUNT_TURNS' in BUILDS.get(how, []) else ('', 0)
    return None if out == 'asked\n' and (err, code) == wanted else 'another end, or a thread for nothing'


def first_failure(printed, out, err, code):
    """All fail, and the program ends with the error of the one that was started first."""
    return None if out == printed and code == 1 and err.startswith('error: 0 xxx') and err.count('error: ') == 1 else 'another end'


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--twk', default=os.environ.get('TWK', f'{ROOT}/target/twk'))
    p.add_argument('--seeds', type=int, default=3, help='runs of each random program')
    p.add_argument('--programs', type=int, default=4)
    p.add_argument('--count', type=int, default=1000)
    args = p.parse_args()
    failed = 0

    def report(name, problem):
        nonlocal failed
        failed += bool(problem)
        print(f'{"FAILED" if problem else "ok":7}{name}' + (f'\n{problem}' if problem else ''), flush=True)

    # Only the clang of macOS is sure to have a thread sanitizer that works.
    has_clang = shutil.which('clang') if platform.system() == 'Darwin' and not os.environ.get('NATIVE_TARGET') else None
    if not has_clang:
        print('left out: the thread sanitizer, for which there is no clang')
    builds = [*BUILDS, *([SANITIZER] if has_clang else [])]

    with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(jobs(3)) as pool:
        written = {}

        def to_c(name, source):
            subprocess.run([builder(args.twk), 'build', source, '--c-files', f'{folder}/{name}.c'], check=True, stdout=subprocess.DEVNULL)
            written[name] = read_c(f'{folder}/{name}.c')

        def build(name, program, how, change=(), second=None):
            here = f'{folder}/{name}'.replace(' ', '_')
            if problem := copy_of_runtime(here, *change):
                return None, problem
            if second:
                file, pattern, replacement = second
                with open(f'{here}/{file}') as f:
                    text, count = re.subn(pattern, replacement, f.read())
                if count != 1:
                    return None, f'the second text to change is there {count} times'
                with open(f'{here}/{file}', 'w') as f:
                    f.write(text)
            write_c(f'{here}/c', written[program])
            exe = f'{here}/program'
            command = [f'{here}/build.sh', f'{here}/c', '-o', exe, *BUILDS.get(how, [])]
            if how == SANITIZER:
                command = ['clang', '-std=gnu23', '-O1', '-g', '-w', '-fsanitize=thread', '-ffp-contract=off', '-fno-strict-aliasing',
                           '-fsigned-char', *SANITIZED, f'-I{here}',
                           *(f'{here}/c/{f}' for f in written[program] if f.endswith('.c')), *(f'{here}/{f}' for f in RUNTIME if f.endswith('.c')),
                           f'{HERE}/system/fiber_signals.c', '-lm', '-o', exe]
            built = subprocess.run(command, capture_output=True, text=True, env={**os.environ, 'TWK': args.twk})
            return (None, built.stderr[:2000]) if built.returncode else (exe, None)

        def run(command, environment={}, on_wasm=False):
            # Without a limit of time: a program that waits for ever is a mistake in here, and the timeout says so.
            got = subprocess.run(limited(command if on_wasm else natively(command), 300), capture_output=True, text=True, errors='replace', timeout=600,
                                 env={**os.environ, 'TW_HEAP_MB': '2000', 'NO_COLOR': '1', 'TSAN_OPTIONS': 'halt_on_error=1:exitcode=66', **environment})
            not_killed(got.returncode, command)
            # How many threads there were, from the build that counts them.
            threads = re.search(r'^threads: (\d+),.*\n', got.stderr, re.M)
            if threads and int(threads[1]) < 2 and 'many' not in command[0]:
                return got.stdout, ONLY_ONE, 1
            return without_long_tests(got.stdout), COUNTS.sub('', got.stderr)[:3000], got.returncode

        to_c('meet', f'{HERE}/parallel/meet.tw')
        to_c('outside', f'{HERE}/parallel/outside.tw')
        to_c('ends', f'{HERE}/parallel/ends.tw')
        to_c('asks', f'{HERE}/parallel/asks.tw')
        to_c('many', f'{HERE}/system/many_tasks.tw')
        web = {'web': f'{HERE}/parallel/web.tw', 'example': f'{ROOT}/examples/web/tests/main.tw'}
        for name, source in web.items():
            to_c(name, source)
        for k in range(args.programs):
            wanted = random_programs.generate(k)[0]
            with open(f'{folder}/random{k}.tw', 'w') as f:
                f.write(wanted.files['main'])
            to_c(f'random{k}', f'{folder}/random{k}.tw')

        def on_wasm(case, count):
            program = 'outside' if case in OUTSIDE else 'meet'
            printed, error, code = outcome([args.twk, 'run', f'{HERE}/parallel/{program}.tw', '--', case, str(count), new_place()])
            return printed.decode(), error, code
        places = itertools.count()

        def new_place():
            return f'{folder}/place{next(places)}'
        counts = {how: args.count // 10 if how == SANITIZER else args.count for how in builds}
        asked = [(case, count) for count in sorted(set(counts.values())) for case in MEET] + [(case, count) for count in ROUNDS for case in OUTSIDE]
        wants = dict(zip(asked, pool.map(lambda a: on_wasm(*a), asked)))
        for a, (printed, error, code) in wants.items():
            if error or code or not printed:
                report(f'Wasm {a}', f'{printed}{error}')

        web_wants = {}
        for name, source in web.items():
            for how in [], ['little']:
                # What they write about their own errors is a part of it.
                printed, errors, code = web_wants[name, bool(how)] = run([args.twk, 'run', source, '--', *how], on_wasm=True)
                if code or ' passed' not in printed:
                    report(f'Wasm {name}', f'{printed}{errors}')

        made = [(p, how) for p in written for how in HAS[p.rstrip('0123456789')] if how in builds]
        exes = dict(zip(made, pool.map(lambda x: build(f'{x[1]} {x[0]}', x[0], x[1]), made)))
        runs = []
        for (program, how), (exe, problem) in exes.items():
            if problem:
                report(f'{how}, {program} is built', problem)
                continue
            if program == 'meet':
                # A checked collection at every range, or at some allocations of a thread.
                for mode, environment in {'': {}, ', often checked': moving('range')}.items():
                    if mode and how == 'as many as a program has':
                        continue
                    for case in MEET:
                        count = counts[how] // (10 if mode and how != SANITIZER else 1)
                        want = (wants.get((case, count)) or wants.setdefault((case, count), on_wasm(case, count)))[0]
                        runs.append((f'{how}{mode}, {case}', [exe, case, str(count)], environment, want))
            elif program == 'outside':
                count = ROUNDS[how == SANITIZER]
                for mode, environment in {'': {}, ', often checked': moving('range')}.items():
                    if mode and how == 'as many as a program has':
                        continue
                    for case in OUTSIDE:
                        runs.append((f'{how}{mode}, {case}', [exe, case, str(count), new_place()], environment, wants[case, count][0]))
            elif program in web:
                for n in range(WEB_RUNS):
                    little = n == 1
                    runs.append((f'{how}, {program}, {n}', [exe, *(['little'] if little else [])], often(101) if little else {}, web_wants[program, little]))
            elif program == 'ends':
                for mode, environment in {'': {}, **({', often checked': moving('range')} if how != SANITIZER else {})}.items():
                    for case in ENDS:
                        # They fill a stack or the memory, which collections make long. And the sanitizer notes all calls in a small stack.
                        if (mode or how == SANITIZER) and case in ('overflow', 'overflows', 'memory'):
                            continue
                        runs.append((f'{how}{mode}, {case}', [exe, case, new_place()], {**environment, **(SMALL if case == 'memory' else {})}, functools.partial(wrong_end, case, how != SANITIZER)))
            elif program == 'asks':
                for case in ASKS:
                    runs.append((f'{how}, {case}', [exe, case, str(threads_of(how))], {}, functools.partial(stays_alone, how) if case == 'asks alone' else 'asked\n'))
            elif program == 'many':
                count = counts[how] // 2
                for case in MANY:
                    total = sum(range(count)) if case != 'in groups' else count // 10 * 45
                    want = f'{total}\n'
                    if case == 'failures that nobody wants':
                        want = functools.partial(first_failure, want)
                    runs.append((f'{how}, {count} tasks, {case}', [exe, case, str(count)], {}, want))
            else:
                want = random_programs.generate(int(program[6:]))[0].want.printed
                for seed in range(args.seeds):
                    runs.append((f'{how}, random program {program[6:]}, {seed}', [exe], moving('range') if seed % 3 == 1 else {}, want))
        for (name, _, _, want), got in zip(runs, pool.map(lambda r: run(r[1], r[2]), runs)):
            if callable(want):
                wrong = want(*got)
                report(name, wrong and f'{wrong}\n{got[0][-300:]}\n{got[1]}')
                continue
            printed, *rest = want if isinstance(want, tuple) else (want, '', 0)
            report(name, None if (got[0].strip(), *got[1:]) == (printed.strip(), *rest) else f'{got}, wanted {want}')

        def noticed(number, mistake):
            name, how, case, file, pattern, replacement, says, *second = mistake
            exe, problem = build(f'mistake_{number}', 'outside' if case in OUTSIDE else 'ends' if case in ENDS else 'asks' if case in ASKS else 'meet', how, (file, pattern, replacement), *second)
            if problem:
                return problem, ''
            count = [] if case in ENDS else [str(ROUNDS[0] if case in OUTSIDE else threads_of(how) if case in ASKS else counts[how])]
            out, err, code = run([exe, case, *count, new_place()])
            if code and (found := re.search(f'.*(?:{says}).*', err)):
                return None, found[0].strip()[:120]
            return f'nobody notices it: {out}{err}', ''
        mistakes = [(i, m) for i, m in enumerate(MISTAKES) if m[1] in builds]
        for (_, m), (problem, said) in zip(mistakes, pool.map(lambda x: noticed(*x), mistakes)):
            report(f'mistake noticed: {m[0]} ({said})', problem)
    print(f'{failed} failed')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
