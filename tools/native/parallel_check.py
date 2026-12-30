#!/usr/bin/env python3
"""Tasks on several threads at once (tools/native/twinkle_loop.c). Programs whose output does not depend on who is first have to print the
same as with Wasm, which has one thread:

- parallel/meet.tw, whose tasks need each other all the time,
- parallel/outside.tw, where many wait for files, programs, connections and time, and others make objects,
- system/many_tasks.tw, with far more of them than there is memory for,
- random programs with tasks (tools/program_fuzz/turns.py).

The builds are for tests: with -DTW_THREADS=N, also more than there are processors, and with -DTW_CHECK_STOPS. Such a program looks at
its threads all the time, and ends with a message when somebody was forgotten, where another one would wait for ever. One build has the thread
sanitizer. It finds what two threads do to the same memory without an order between them, also if it went well this time.

Then mistakes in the runtime. Each of them has to be noticed for the right reason.

    tools/native/parallel_check.py [--seeds N] [--programs N]

Needs about two minutes of processor time.
"""
import argparse
import itertools
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

from check import HERE, ROOT, RUNTIME, builder, copy_of_runtime, jobs, limited, natively, not_killed, often, outcome, read_c, write_c

sys.path.insert(0, f'{ROOT}/tools/program_fuzz')
import turns as random_programs

MEET = ['without room', 'little room', 'much room', 'tree', 'circle', 'cells', 'values', 'ends', 'closing', 'one for all', 'work']
OUTSIDE = ['files', 'programs', 'sleepers', 'two sleepers', 'connections', 'names', 'everything']
# What the last of these print depends on who is first: some tasks may not have had a turn when the program ends.
MANY = ['one by one', 'started at once', 'waiting at once', 'in groups', 'channels', 'values', 'results', 'open channels', 'circles', 'failures']
# How often each task of outside.tw does its work, and with the sanitizer.
ROUNDS = [4, 1]
COUNTS = re.compile(r'^threads: .*\n', re.M)
LOOKS = ['-DTW_CHECK_STOPS', '-DTW_CHECK_WAITS']
BUILDS = {
    'one thread': ['-O2', '-DTW_THREADS=1', *LOOKS],
    '3 threads': ['-O0', '-DTW_THREADS=3', *LOOKS],
    '8 threads': ['-O2', '-DTW_THREADS=8', '-DTW_COUNT_TURNS', *LOOKS],
    'as many as a program has': ['-O2'],
}
# Which of them each program has. A random one is there for what nobody thought of, and needs little.
HAS = {'meet': [*BUILDS, 'thread sanitizer'], 'outside': ['8 threads', 'as many as a program has', 'thread sanitizer'],
       'many': ['8 threads', 'thread sanitizer'], 'random': ['3 threads', 'thread sanitizer']}
# Not for build.sh. A stack of a task has more memory of the sanitizer beside it than a program can have for some thousand of them.
SANITIZER = 'thread sanitizer'
RACE = 'ThreadSanitizer: '
LOOP, TASKS, SHARED = 'twinkle_loop.c', 'twinkle_tasks.c', 'twinkle_scheduler.h'
# A name, the build, the case of meet.tw, the file, what is changed in it, and what the program has to say. Some need a second change.
MISTAKES = [
    # The lock.
    ('a task starts another one without the lock', '8 threads', 'tree', TASKS,
     r'  tw_lock_tasks\(\);\n(  t->started = [^}]*?)  tw_unlock_tasks\(\);', r'\1', 'used without its lock'),
    # The only one here that no check can see: what is there afterwards is mostly right.
    ('an ended task changes something of the scheduler before it has the lock', SANITIZER, 'work', LOOP,
     r'  tw_lock_tasks\(\);\n  tw_turn_ends\(\);\n  tw_tasks\.latest = 0;', '  tw_tasks.latest = 0;\n  tw_lock_tasks();\n  tw_turn_ends();', RACE),
    ('a channel is closed without the lock', '8 threads', 'closing', TASKS,
     r'(void tw_channel_close(?s:.*?))  tw_lock_tasks\(\);', r'\1', 'used without its lock'),
    ('an object is made with the lock', '8 threads', 'little room', TASKS,
     r'\n    tw_unlock_tasks\(\);\n    make_room', '\n    make_room', 'has the lock of the scheduler'),
    ('an ended task becomes an error in the middle of the queues', '8 threads', 'ends', LOOP,
     r'  if \(t->error\) tw_make_failure\(t\);\n  tw_lock_tasks\(\);', '  tw_lock_tasks();\n  if (t->error) tw_make_failure(t);',
     'has the lock of the scheduler'),
    # Switches.
    # With several threads another one could notice it first, in another way.
    ('the lock does not go along when a task waits', 'one thread', 'without room', SHARED,
     r'(static void end_turn\(void\) \{\n  struct task \*me = current;)', r'\1\n  if (me->state != ENDED) tw_unlock_tasks();', 'gives back the lock of the scheduler before it has stopped'),
    ('a task that waits does not say so', '8 threads', 'without room', TASKS, r'(add\(&c->senders, current\);)', r'\1\n  add(&tw_tasks.ready, current);',
     'a task gets a turn before it has stopped'),
    ('a thread keeps the room for objects of another one', '8 threads', 'values', 'twinkle_threads.h',
     r'\n  to->room = from->room;', '\n  if (!to->room.thread) to->room = from->room;', 'used without what belongs to its thread'),
    # Waking.
    ('a thread is called and not woken', '8 threads', 'sleepers', LOOP,
     r'#ifdef TW_CHECK_STOPS\n  idle->was_woken = true;\n#endif\n  pthread_cond_signal\(&idle->called_up\);', '', 'a thread was called, and nobody woke it'),
    ('who calls a thread does not count it', '8 threads', 'little room', LOOP, r'\n      tw_tasks\.busy\+\+;', '',
     'the number of threads that have something to do is wrong'),
    ('an idle thread still counts', '8 threads', 'little room', LOOP, r'\n  tw_tasks\.busy--;', '', 'the number of threads that have something to do is wrong'),
    ('everybody is called for the same task', '8 threads', 'little room', LOOP, r'!tw_tasks\.somebody_comes && ', '', 'two threads were called at once'),
    ('a woken task is in no queue', '8 threads', 'little room', SHARED, r'(t->state = READY;\n)  add\(&tw_tasks\.ready, t\);', r'\1', 'deadlock'),
    ('nobody starts another thread', '8 threads', 'work', LOOP, r'most_workers = [^;]*;', 'most_workers = 1;', 'there was only one thread'),
    # Outside. The program is outside.tw.
    ('reading a file holds up all others', '8 threads', 'files', 'twinkle_host.h', r'TW_OUTSIDE\(tw_read_file\(path, bytes, length\)\)', 'tw_read_file(path, bytes, length)',
     'has not said that it is outside'),
    ('a program starts, and all others wait', '8 threads', 'programs', 'twinkle_process.c', r'  tw_outside_begin\(\);\n(  int error = start\(.*\n)  tw_outside_end\(\);',
     r'\1', 'has not said that it is outside'),
    ('a new pipe is made with the lock of the scheduler', '8 threads', 'sleepers', 'twinkle_wait.c', r'(asker\.was_told = true;\n)  tw_unlock_tasks\(\);', r'\1',
     'has the lock of the scheduler'),
    ('nobody tells the thread that waits about a new sleeper', '8 threads', 'two sleepers', 'twinkle_wait.c', r'if \(w->until < asker\.until\) asker\.asks_too_little = true;', '',
     'nobody comes back in time'),
    ('nobody tells the thread that waits about a new connection', '8 threads', 'connections', 'twinkle_wait.c', r'(return;\n)  asker\.asks_too_little = true;(\n  if \(events\))', r'\1\2',
     'nobody asks the system'),
    # Ending.
    ('a stack is kept before its task has left it', 'one thread', 'one for all', LOOP,
     r'(\n  tw_tasks\.latest = t;)', r'\1\n  if (tw_tasks.kept_count < KEPT_STACKS) tw_tasks.kept_stacks[tw_tasks.kept_count++] = t->stack;',
     'gets the stack of another one'),
    ('who asks does not learn about the end', '8 threads', 'one for all', LOOP, r'\n    seen_as->runs = 0;', '', 'deadlock'),
]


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
                           '-fsigned-char', '-DTW_THREADS=6', '-DTW_STACK_SIZE=67108864', *LOOKS, f'-I{here}',
                           *(f'{here}/c/{f}' for f in written[program] if f.endswith('.c')), *(f'{here}/{f}' for f in RUNTIME if f.endswith('.c')),
                           '-lm', '-o', exe]
            built = subprocess.run(command, capture_output=True, text=True, env={**os.environ, 'TWK': args.twk})
            return (None, built.stderr[:2000]) if built.returncode else (exe, None)

        def run(command, environment={}):
            # Without a limit of time: a program that waits for ever is a mistake in here, and the timeout says so.
            got = subprocess.run(limited(natively(command), 300), capture_output=True, text=True, errors='replace', timeout=600,
                                 env={**os.environ, 'TW_HEAP_MB': '2000', 'NO_COLOR': '1', 'TSAN_OPTIONS': 'halt_on_error=1:exitcode=66', **environment})
            not_killed(got.returncode, command)
            # How many threads there were, from the build that counts them.
            threads = re.search(r'^threads: (\d+),.*\n', got.stderr, re.M)
            if threads and int(threads[1]) < 2 and 'many' not in command[0]:
                return got.stdout, 'there was only one thread', 1
            return got.stdout, COUNTS.sub('', got.stderr)[:3000], got.returncode

        to_c('meet', f'{HERE}/parallel/meet.tw')
        to_c('outside', f'{HERE}/parallel/outside.tw')
        to_c('many', f'{HERE}/system/many_tasks.tw')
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

        made = [(p, how) for p in written for how in HAS[p.rstrip('0123456789')] if how in builds]
        exes = dict(zip(made, pool.map(lambda x: build(f'{x[1]} {x[0]}', x[0], x[1]), made)))
        runs = []
        for (program, how), (exe, problem) in exes.items():
            if problem:
                report(f'{how}, {program} is built', problem)
                continue
            if program == 'meet':
                # A checked collection at every range, or at some allocations of a thread.
                for mode, environment in {'': {}, ', often checked': often('range')}.items():
                    if mode and how == 'as many as a program has':
                        continue
                    for case in MEET:
                        count = counts[how] // (10 if mode and how != SANITIZER else 1)
                        want = (wants.get((case, count)) or wants.setdefault((case, count), on_wasm(case, count)))[0]
                        runs.append((f'{how}{mode}, {case}', [exe, case, str(count)], environment, want))
            elif program == 'outside':
                count = ROUNDS[how == SANITIZER]
                for mode, environment in {'': {}, ', often checked': often('range')}.items():
                    for case in OUTSIDE:
                        runs.append((f'{how}{mode}, {case}', [exe, case, str(count), new_place()], environment, wants[case, count][0]))
            elif program == 'many':
                count = counts[how] // 2
                for case in MANY:
                    total = sum(range(count)) if case != 'in groups' else count // 10 * 45
                    runs.append((f'{how}, {count} tasks, {case}', [exe, case, str(count)], {}, f'{total}\n'))
            else:
                want = random_programs.generate(int(program[6:]))[0].want.printed
                for seed in range(args.seeds):
                    runs.append((f'{how}, random program {program[6:]}, {seed}', [exe], often('range') if seed % 3 == 1 else {}, want))
        for (name, _, _, want), got in zip(runs, pool.map(lambda r: run(r[1], r[2]), runs)):
            report(name, None if (got[0].strip(), *got[1:]) == (want.strip(), '', 0) else f'{got}, wanted {want}')

        def noticed(number, mistake):
            name, how, case, file, pattern, replacement, says, *second = mistake
            exe, problem = build(f'mistake_{number}', 'outside' if case in OUTSIDE else 'meet', how, (file, pattern, replacement), *second)
            if problem:
                return problem, ''
            out, err, code = run([exe, case, str(ROUNDS[0] if case in OUTSIDE else counts[how]), new_place()])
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
