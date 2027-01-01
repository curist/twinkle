#!/usr/bin/env python3
"""Tasks where they depend on the system and its processor (tools/native/twinkle_scheduler.h, twinkle_processor.h): switching
between stacks, the state at the end of each, stacks that run out, far more tasks and channels than fit into memory, and
waiting for input. What tasks do in any program is in tools/native/programs, and is compared with Wasm there.

    tools/native/task_check.py [--builds O0,O2]
"""
import argparse
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading

from check import (BUILDS, EMULATED, HERE, IN_ORDER, ON_NODE, OTHER_START, PROCESSOR, ROOT, ROSETTA, ROSETTA_ENDS_IT, change_file, copy_of_runtime,
                   natively, often, outcome)

# Seconds on the clock, so long that only a program that waits for something that never comes reaches it. As in check.py, that is an
# error of the check, whatever it is about.
FAR_AWAY = 1200
# So many tasks or channels, and how many stacks come from the system for them.
COUNT = 60000
RANGES = 1024 # TW_RANGES in twinkle_scheduler.h
MANY = [
    ('one by one', COUNT, 2),
    ('deep', 100, 2),
    ('started at once', COUNT, 2),
    ('in groups', COUNT, 11),
    ('waiting at once', 2000, RANGES),
    ('channels', COUNT, 1),
    ('values', COUNT, 1),
    ('results', COUNT, 2),
    ('results that nobody wants', COUNT, 2),
    ('open channels', COUNT, 1),
    ('circles', COUNT, 1),
    ('one after the other', 2800, 1),
    ('failures', COUNT, 2),
    ('failures that nobody wants', COUNT, 2),
]
# Large values in those that the program cannot reach any more: they need several times this heap together.
SMALL_HEAP_MB = 48
OVERFLOWS = ['plain', 'numbers', 'objects', 'printing', 'files', 'channels', 'turns', 'tasks']
SMALL_STACKS = ['-DTW_STACK_SIZE=1048576', IN_ORDER]
# What a program says that touches the guard in a place where only code of the program may do that, or where nobody knows whose stack it is.
TOUCHES = 'the program touched memory that it does not have'
# A name, the program that shows it, options, the processor that it is for, its error, and the change. connection_check.py has
# the mistakes that any program with tasks shows, and direct_check.py those that need no program.
SWITCHING, STACKS, OVERFLOW = [('switching.c', ['-O2', '-DTW_NEVER_FREE']), ('stacks.c', ['-O2', '-DTW_NEVER_FREE', IN_ORDER]), ('overflows.tw', ['-O2', *SMALL_STACKS])]
MISTAKES = [
    ('a switch forgets a register', *SWITCHING, 'aarch64', 'a switch does not keep x19 x20', 'twinkle_processor.h',
     r'"ldp x19, x20, \[sp\]\\n ', '"ldp x20, x19, [sp]\\\\n '),
    ('a switch forgets a register', *SWITCHING, 'x86_64', 'a switch does not keep r12 r13', 'twinkle_processor.h',
     r'popq %r13\\n popq %r12', 'popq %r12\\\\n popq %r13'),
    ('a switch forgets a register for numbers with a point', *SWITCHING, 'aarch64', 'a switch does not keep d8 d9', 'twinkle_processor.h',
     r'ldp d8, d9, \[sp, #96\]', 'ldp d9, d8, [sp, #96]'),
    # In a function of the system, whose locks and buffers nobody can put in order again.
    ('C code runs out of stack in the middle', *OVERFLOW, None, 'internal: code of the runtime ran out of stack while it had a lock', 'twinkle.h', r'#define TW_ROOM .*', '#define TW_ROOM (size_t)0'),
    ('the handler of an overflow does not return', *OVERFLOW, None, 'internal: the handler of an overflow has not returned', 'twinkle_stacks.c',
     r'continue_with\(context, TW_EMPTY_STACK\(stack\), overflowed\);',
     'static void *here;\n    tw_switch(&here, tw_new_place((char *)stack, overflowed));'),
    # So it finds no task there whose overflow it could be.
    ('the handler of an overflow looks for the state on its own stack', *OVERFLOW, None, TOUCHES, 'twinkle_stacks.c',
     r'\(uintptr_t\)STACK_POINTER\(\(ucontext_t \*\)context\)', '(uintptr_t)__builtin_frame_address(0)'),
    # Only in the driver. If the scheduler does so, no task ever starts.
    ('the address of a state is kept when another task runs', *STACKS, None, 'the state is not at the end of the stack', 'twinkle.h',
     r'#define TW_STATE \((.*)\)\n',
     r'static struct tw_state *tw_kept;\n#define TW_STATE (__INCLUDE_LEVEL__ || strstr(__BASE_FILE__, "twinkle_") ? (\1) : tw_kept ? tw_kept : (tw_kept = \1))\n'),
    ('a range is given out twice', STACKS[0], [*STACKS[1], '-DTW_CHECK_STOPS'], None, 'internal: a range is given out twice', 'twinkle_stacks.c', r'\? unused \+ TW_SPAN - 1 : 0', '? unused - 1 : 0'),
    ('a task goes on with the room for objects that it had', *STACKS, None, 'two tasks have the same room for objects', 'twinkle_threads.h',
     r'\n  to->room = from->room;', '\n  if (!to->room.next) to->room = from->room;'),
]
if 'linux' in os.environ.get('NATIVE_TARGET', sys.platform):
    MISTAKES += [
        ('what is reserved is in dumps', *STACKS, None, 'what is reserved is written when the program crashes', 'twinkle.c',
         r'  tw_leave_out_of_dumps\(p, size\);\n', ''),
        ('memory that was given back is in dumps', *STACKS, None, 'memory that was given back is written when the program crashes', 'twinkle.c',
         r'  tw_leave_out_of_dumps\(\(void \*\)first, .*\n', ''),
        ('stacks are in dumps', *STACKS, None, 'a stack is written when the program crashes', 'twinkle_stacks.c',
         r'    tw_leave_out_of_dumps\(from, most\);\n', ''),
        ('stacks that were emptied are in dumps', *STACKS, None, 'a stack that was emptied is written when the program crashes', 'twinkle_stacks.c',
         r'  tw_leave_out_of_dumps\(from, \(size_t\)\(to - from\)\);\n', ''),
    ]
# The same for memory that is never freed, with the case of many_tasks.tw that needs too much then.
KEPT = [
    ('a task that has ended is kept', 'results', 'twinkle_loop.c', r'\n    forget\(t\);\n    free\(t\);', ''),
    ('errors of lost tasks are kept', 'failures that nobody wants', 'twinkle_tasks.c', r'if \(u->of && !is_alive', 'if (false && !is_alive'),
    ('values that were taken stay in the channel', 'one after the other', 'twinkle_tasks.c', r'\n  c->values->at\[c->from\] = 0;', ''),
]
# One conversation of each kind over a real pipe. All else about input, and the mistakes there, is in wait_check.py.
# What the program gets: what it has to print first, and the line that it is sent then. None ends its input.
CONVERSATIONS = [
    ('others go on', [('tick 2\n', 'one\n'), ('got one\n', 'two\n'), ('got two\n', None)],
     'start tick 0 tick 1 tick 2 got one got two ended'),
    ('two readers', [('both wait\n', 'one\n'), ('first got one\n', 'two\n')], 'both wait first got one second got two'),
    ('times', [('both waited\n', 'one\n')], '0 0 false 0 false both waited late reader got one'),
]


def converse(command, steps):
    """What the program prints, on one line, if it is sent each line when it has printed the text before it."""
    p = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    at_the_limit = []
    timer = threading.Timer(FAR_AWAY, lambda: (at_the_limit.append(True), p.kill()))
    timer.start()
    printed = b''
    try:
        for awaited, line in steps:
            while not printed.endswith(awaited.encode()):
                byte = p.stdout.read(1)
                if not byte and at_the_limit:
                    raise RuntimeError(f'no end after {FAR_AWAY} s: {command}')
                if not byte:
                    return f'ended early: {printed}'
                printed += byte
            if line is None:
                p.stdin.close()
            else:
                p.stdin.write(line.encode())
                p.stdin.flush()
        printed += p.stdout.read()
        p.wait()
    finally:
        timer.cancel()
        p.kill()
    if at_the_limit:
        raise RuntimeError(f'no end after {FAR_AWAY} s: {command}')
    return printed.decode().replace('\n', ' ').strip() + (f' (exit code {p.returncode})' if p.returncode else '')


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--twk', default=os.environ.get('TWK', f'{ROOT}/target/twk'))
    p.add_argument('--builds', default='O0,O2')
    args = p.parse_args()
    failed = 0

    def expect(name, got, want):
        nonlocal failed
        failed += got != want
        print(f'{"ok" if got == want else "FAILED":7}{name}' + ('' if got == want else f': {got}, wanted {want}'), flush=True)


    with tempfile.TemporaryDirectory() as folder:
        def build(source, name, options, runtime=HERE):
            source = f'{runtime}/{source}' if os.path.exists(f'{runtime}/{source}') else f'{HERE}/system/{source}'
            subprocess.run([f'{runtime}/build.sh', source, '-o', f'{folder}/{name}', *options],
                           check=True, env={**os.environ, 'TWK': args.twk})
            return f'{folder}/{name}'

        for which in args.builds.split(','):
            options = BUILDS[which]
            switching = build('switching.c', f'switching_{which}', [*options, '-DTW_NEVER_FREE'])
            expect(f'{which} registers after switches', outcome(natively([switching])), (b'1620 switches, 0 wrong\n', None, 0))

            stacks = build('stacks.c', f'stacks_{which}', [*options, '-DTW_NEVER_FREE'])
            expect(f'{which} the state at the end of each stack', outcome(natively([stacks]), {'TW_HEAP_MB': '100'}), (b'end\n', None, 0))

            # Small stacks run out after less work. The room that C code asks for is a part of them.
            overflows = build('overflows.tw', f'overflows_{which}', [*options, *SMALL_STACKS])
            # Which start works there follows from the build, so it is the same one each time. Any other outcome is a failure of ours.
            if ROSETTA and outcome(natively([overflows])) == ROSETTA_ENDS_IT:
                here = f'{folder}/other_start_{which}'
                problem = copy_of_runtime(here, 'twinkle_processor.h', *OTHER_START)
                expect(f'{which} another start of the stack', problem, None)
                overflows = build('overflows.tw', f'overflows_{which}', [*options, *SMALL_STACKS], here)
            want = ''.join(f'{name}: stack overflow\n' for name in OVERFLOWS * 3)
            want += 'together: stack overflow\n' * len(OVERFLOWS) + ','.join(f'held {i}' for i in range(10)) + '\nend\n'
            for mode, environment in {'': {}, ' with collections': often(1009)}.items():
                printed, error, code = outcome(natively([overflows]), environment)
                printed, dots = re.subn(rb'^\.\n', b'', printed, flags=re.M)
                expect(f'{which} overflows of small stacks{mode}', (printed.decode(), error, code), (want, 'stack overflow', 1))
                expect(f'{which} calls on them{mode}', dots > 4 * 1000, True)

            many = build('many_tasks.tw', f'many_{which}', options)
            for case, count, stacks in MANY:
                got = subprocess.run(natively([many, case, str(count)]), capture_output=True, text=True,
                                     env={**os.environ, 'TW_TASK_STATS': '1', 'TW_HEAP_MB': str(SMALL_HEAP_MB),
                                          'NO_COLOR': '1'})
                found = re.search(r'system: (\d+), kept: (\d+); tasks: (\d+), failures: (\d+)', got.stderr)
                held = [int(x) for x in found.groups()] if found else got.stderr
                total = sum(range(count)) if case != 'in groups' else count // 10 * 45
                lost = case == 'failures that nobody wants'
                expect(f'{which} {count} tasks or channels, {case}', (got.stdout, held[:-1], got.returncode, 'error: 0 xxx' in got.stderr),
                       (f'{total}\n', [stacks, stacks, 0], int(lost), lost))
                # How many are left depends on the last collection, and on what the stack still has.
                if found and 'failures' in case:
                    expect(f'{which} few errors are left, {case}', held[-1] < count // 2, True)

            # Where the system has addresses for only a few stacks, tasks share these. Linux has this limit for address space.
            if 'linux' in os.environ.get('NATIVE_TARGET', sys.platform):
                little = ['sh', '-c', 'ulimit -v 9000000; exec "$0" "waiting at once" 100', many]
                expect(f'{which} few stacks', outcome(natively(little), {'TW_HEAP_MB': '100'}), (b'4950\n', None, 0))
                none = ['sh', '-c', 'ulimit -v 3500000; exec "$0" "waiting at once" 100', many]
                expect(f'{which} no stack', outcome(natively(none), {'TW_HEAP_MB': '100'}), (b'', 'no address space for the first task', 1))

            reads = build('reads.tw', f'reads_{which}', options)
            for case, steps, want in CONVERSATIONS:
                expect(f'{which} input, {case}', converse(natively([reads, case]), steps), want)
            given = f'{folder}/given'
            with open(given, 'w') as f:
                f.write('some text\n' * 100)
            for name, redirect, case, want in [
                    ('a file', f'< {given}', 'small pieces', '1000'), ('nothing', '< /dev/null', 'any', 'end end end'),
                    ('no input at all', '<&-', 'any', 'end end end'), ('a folder', f'< {folder}', 'any', 'end end end')]:
                if name == 'no input at all' and EMULATED:
                    continue
                printed = outcome(natively(['sh', '-c', f'exec "$0" "$1" {redirect}', reads, case]))
                expect(f'{which} input from {name}', printed, (f'{want}\n'.encode(), None, 0))

        for n, (name, source, options, processor, wanted, *change) in enumerate(MISTAKES):
            if processor not in (None, PROCESSOR):
                continue
            here = f'{folder}/mistake_{n}'
            problem = copy_of_runtime(here, *change)
            if problem:
                expect(name, problem, 'a change')
                continue
            if source.endswith('.c'):
                # It finds the changed files where it finds the others.
                os.makedirs(f'{here}/system')
                shutil.copy(f'{HERE}/system/{source}', f'{here}/system')
                source = f'system/{source}'
            _, error, code = outcome(natively([build(source, f'mistake_{n}_program', options, here)]), limit=20)
            # As above: the emulator has ended it, and it says nothing.
            if ROSETTA and (error, code) == (None, 128 + signal.SIGSEGV):
                # Which starts are right depends on the frames of all functions on the way, so on any change in the runtime.
                before, (_, there) = OTHER_START[0], OTHER_START
                for start in (there, there.replace('40', '56'), there.replace('40', '72')):
                    expect(f'another start of the stack: {name}', change_file(here, 'twinkle_processor.h', before, start), None)
                    before = re.escape(start)
                    _, error, code = outcome(natively([build(source, f'mistake_{n}_other', options, here)]), limit=20)
                    if (error, code) != (None, 128 + signal.SIGSEGV):
                        break
                # C code has other frames, and another start does not help there. This is the emulator's way to say the same.
                if (error, code) == (None, 128 + signal.SIGSEGV):
                    error = TOUCHES
            expect(f'noticed: {name}', error or code, wanted)

        for n, (name, case, *change) in enumerate(KEPT):
            here = f'{folder}/kept_{n}'
            problem = copy_of_runtime(here, *change)
            if problem:
                expect(name, problem, 'a change')
                continue
            program = build('many_tasks.tw', f'kept_{n}_program', ['-O2', IN_ORDER], here)
            count = next(count for c, count, _ in MANY if c == case)
            _, error, code = outcome(natively([program, case, str(count)]), {'TW_HEAP_MB': str(SMALL_HEAP_MB)})
            expect(f'noticed: {name}', ('out of memory' in str(error), code), (True, 1))

        # The program and the check itself, on the side that everything is compared with.
        for case, steps, want in CONVERSATIONS:
            expect(f'Wasm input, {case}', converse([ON_NODE, 'run', f'{HERE}/system/reads.tw', '--', case], steps), want)
    print(f'{failed} failed')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
