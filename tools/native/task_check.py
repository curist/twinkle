#!/usr/bin/env python3
"""Tasks where they depend on the system and its processor (tools/native/twinkle_tasks.c, twinkle_processor.h): switching
between stacks, the state at the end of each, stacks that run out, far more tasks and channels than fit into memory, and
waiting for input. What tasks do in any program is in tools/native/programs, and is compared with Wasm there.

    tools/native/task_check.py [--builds O0,O2]
"""
import argparse
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import threading

from check import BUILDS, HERE, IN_ORDER, ROOT, copy_of_runtime, ended, natively, often, outcome

# So long that only a program that waits for something that never comes reaches it.
FAR_AWAY = 1200
NO_END = 'no end'
# So many tasks or channels, and how many stacks come from the system for them.
COUNT = 60000
MANY = [
    ('one by one', COUNT, 2),
    ('deep', 100, 101),
    ('started at once', COUNT, 2),
    ('in groups', COUNT, 11),
    ('waiting at once', 2000, 2001),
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
# A name, the program that shows it, options, the processor that it is for, and the change. connection_check.py has
# the mistakes that any program with tasks shows.
MISTAKES = [
    ('a switch forgets a register', 'switching.c', ['-O2', '-DTW_NEVER_FREE'], 'aarch64', 'twinkle_processor.h',
     r'"ldp x19, x20, \[sp\]\\n ', '"ldp x20, x19, [sp]\\\\n '),
    ('a switch forgets a register', 'switching.c', ['-O2', '-DTW_NEVER_FREE'], 'x86_64', 'twinkle_processor.h',
     r'popq %r13\\n popq %r12', 'popq %r12\\\\n popq %r13'),
    ('a switch forgets a register for numbers with a point', 'switching.c', ['-O2', '-DTW_NEVER_FREE'], 'aarch64',
     'twinkle_processor.h', r'ldp d8, d9, \[sp, #96\]', 'ldp d9, d8, [sp, #96]'),
    ('C code runs out of stack in the middle', 'overflows.tw', ['-O2', *SMALL_STACKS], None, 'twinkle.h',
     r'#define TW_ROOM .*', '#define TW_ROOM (size_t)0'),
    ('the handler of an overflow does not return', 'overflows.tw', ['-O2', *SMALL_STACKS], None, 'twinkle_tasks.c',
     r'continue_with\(context, TW_EMPTY_STACK\(stack\), overflowed\);',
     'static void *here;\n    tw_switch(&here, tw_new_place((char *)stack, overflowed));'),
    ('the handler of an overflow looks for the state on its own stack', 'overflows.tw', ['-O2', *SMALL_STACKS], None, 'twinkle_tasks.c',
     r'\(uintptr_t\)STACK_POINTER\(\(ucontext_t \*\)context\)', '(uintptr_t)__builtin_frame_address(0)'),
    # What clang may do with a variable of the thread, if a task goes on in another one.
    ('the address of a state is kept when another task runs', 'stacks.c', ['-O2', '-DTW_NEVER_FREE'], None, 'twinkle.h',
     r'#define TW_STATE \((.*)\)\n', r'static struct tw_state *tw_kept;\n#define TW_STATE (tw_kept ? tw_kept : (tw_kept = \1))\n'),
    ('a task goes on with the room for objects that it had', 'stacks.c', ['-O2', '-DTW_NEVER_FREE'], None, 'twinkle_tasks.c',
     r'\n  t->stack->ranges = TW_STATE->ranges;', '\n  if (!t->stack->ranges.next) t->stack->ranges = TW_STATE->ranges;'),
]
# The same for memory that is never freed, with the case of many_tasks.tw that needs too much then.
KEPT = [
    ('a task that has ended is kept', 'results', r'\n  forget\(t\);\n  free\(t\);', ''),
    ('errors of lost tasks are kept', 'failures that nobody wants', r'if \(u->of && !is_alive', 'if (false && !is_alive'),
    ('values that were taken stay in the channel', 'one after the other', r'\n  c->values->at\[c->from\] = 0;', ''),
]
PROCESSOR = os.environ.get('NATIVE_TARGET', platform.machine()).split('-')[0].replace('arm64', 'aarch64')
# An emulator has the file of the program open in place of an input that is not there.
EMULATED = PROCESSOR != platform.machine().replace('arm64', 'aarch64')
# Rosetta, which also runs containers for the other processor on a Mac, ends a program when the guard of a stack is
# between two pushes at the start of a function. A few lines of C are enough for that, and a real processor
# goes on. So another start of the stack is tried there. A mistake of ours would show with both.
ROSETTA = EMULATED and PROCESSOR == 'x86_64'
OTHER_START = (r'\(uintptr_t\)\(end\) - 24\)', '(uintptr_t)(end) - 40)')
# What the program gets: what it has to print first, and the line that it is sent then. None ends its input.
CONVERSATIONS = [
    ('others go on', [('tick 2\n', 'one\n'), ('got one\n', 'two\n'), ('got two\n', None)],
     'start tick 0 tick 1 tick 2 got one got two ended'),
    ('two readers', [('both wait\n', 'one\n'), ('first got one\n', 'two\n')], 'both wait first got one second got two'),
    ('two readers while others work', [('both wait\n', 'one\n'), ('still going on\n', 'two\n')],
     'both wait first got one still going on second got two'),
    ('times', [('both waited\n', 'one\n')], '0 0 false 0 false both waited late reader got one'),
]


def converse(command, steps, limit=FAR_AWAY):
    """What the program prints, on one line, if it is sent each line when it has printed the text before it."""
    p = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    at_the_limit = []
    timer = threading.Timer(limit, lambda: (at_the_limit.append(True), p.kill()))
    timer.start()
    printed = b''
    try:
        for awaited, line in steps:
            while not printed.endswith(awaited.encode()):
                byte = p.stdout.read(1)
                if not byte and at_the_limit:
                    return NO_END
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
        return NO_END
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
            if ROSETTA and outcome(natively([overflows]))[2] != 1:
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
                # The error is shown on one of the stacks that were kept.
                kept = 1 if case == 'deep' else min(stacks, 16) - lost
                expect(f'{which} {count} tasks or channels, {case}', (got.stdout, held[:-1], got.returncode, 'error: 0 xxx' in got.stderr),
                       (f'{total}\n', [stacks, kept, 0], int(lost), lost))
                # How many are left depends on the last collection, and on what the stack still has.
                if found and 'failures' in case:
                    expect(f'{which} few errors are left, {case}', held[-1] < count // 2, True)

            # A system that gives no more stacks ends the program, whoever asked. Linux has this limit for address space.
            if 'linux' in os.environ.get('NATIVE_TARGET', sys.platform):
                little = ['sh', '-c', 'ulimit -v 9000000; exec "$0" "waiting at once" 100', many]
                expect(f'{which} no more stacks', outcome(natively(little), {'TW_HEAP_MB': '100'}),
                       (b'', 'the system gives no address space for the stack of another task (100 wait)', 1))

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

        for n, (name, source, options, processor, *change) in enumerate(MISTAKES):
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
            printed, error, code = outcome(natively([build(source, f'mistake_{n}_program', options, here)]), limit=20)
            fine = b' 0 wrong' not in printed if 'switching' in source else printed != b'end\n' if 'stacks' in source else \
                printed.count(b'stack overflow') < len(OVERFLOWS) * 4 or code != 1
            expect(f'noticed: {name}', fine and ended(code) or (code, error), True)

        for n, (name, case, *change) in enumerate(KEPT):
            here = f'{folder}/kept_{n}'
            problem = copy_of_runtime(here, 'twinkle_tasks.c', *change)
            if problem:
                expect(name, problem, 'a change')
                continue
            program = build('many_tasks.tw', f'kept_{n}_program', ['-O2', IN_ORDER], here)
            count = next(count for c, count, _ in MANY if c == case)
            _, error, code = outcome(natively([program, case, str(count)]), {'TW_HEAP_MB': str(SMALL_HEAP_MB)})
            expect(f'noticed: {name}', ('out of memory' in str(error), code), (True, 1))

        case, steps, want = next(c for c in CONVERSATIONS if c[0] == 'two readers while others work')
        problem = copy_of_runtime(f'{folder}/two_readers', 'twinkle_wait.c', r'side->first && !side->served', 'side->first')
        expect('the text to change is there', problem, None)
        printed = converse(natively([build('reads.tw', 'two_readers_program', ['-O2', IN_ORDER, '-DTW_CHECK_WAITS'], f'{folder}/two_readers'), case]), steps, 60)
        expect('noticed: two readers get the same input', printed not in (want, NO_END) or printed, True)

        # The program and the check itself, on the side that everything is compared with.
        for case, steps, want in CONVERSATIONS:
            expect(f'Wasm input, {case}', converse([args.twk, 'run', f'{HERE}/system/reads.tw', '--', case], steps), want)
    print(f'{failed} failed')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
