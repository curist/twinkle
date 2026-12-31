#!/usr/bin/env python3
"""Parts of the runtime that are looked at directly, right where a mistake happens, with small drivers in C. The runtime is the real one.

- system/scheduler.c: who can go on and in which order, what is in a channel, and what the collector gets to know about tasks, after
  each step (twinkle_tasks.c, twinkle_loop.c)
- system/memory.c: that new arrays are empty in memory that was used before, and that a host function hides no reference
- system/broken_renderer.c: that an error is shown once, also if showing it fails

Then mistakes in the runtime, each of which has to give the message that is about it. What programs do with all of this, with references
in real registers and on real stacks, is in connection_check.py, and in tools/native/programs.

    tools/native/direct_check.py [--builds O0,O2,sanitizers]

Takes about twenty seconds of processor time.
"""
import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

from check import BUILDS, HERE, IN_ORDER, ROOT, builder, copy_of_runtime, jobs, natively, often, outcome, read_c, write_c

# Of clang, for the lists of the scheduler. The others are about memory of the collector and the end of a stack, which these know nothing of.
SANITIZERS = 'sanitizers'
BUILDS = {**{b: BUILDS[b] for b in ('O0', 'O2')},
          **({SANITIZERS: ['-O1', '-g', IN_ORDER, '-fsanitize=address,undefined', '-fno-sanitize-recover=all']} if 'check' in BUILDS else {})}
# Nothing takes a part of this. A program that gets there has failed, with a mistake in it as well.
LIMIT = 10
SCHEDULER = ['roots', 'roots_of_top', 'waking', 'waiting_to_send', 'awaiting', 'failures', 'lost_failures', 'ring', 'only_one_prints']
MEMORY = {'new_arrays': {}, 'results': often(1), 'strings': often(1)}
RENDERER = ['error', 'end', 'stack', 'memory']
OPTIONS = {
    'scheduler.c': ['-DTW_NEVER_FREE', '-DTW_CHECK_STOPS'],
    'memory.c': [],
    # Only the tables and the program that shows errors are made up.
    'broken_renderer.c': ['-DTW_NEVER_FREE', '-DTW_TRACES'],
}
FINE = (b'ok\n', None, 0)
# The first error of the program, in place of the one that showing it gives.
SHOWN = (b'', 'the first one', 1)

TASKS, LOOP, SCHEDULE = 'twinkle_tasks.c', 'twinkle_loop.c', 'twinkle_scheduler.h'
# Name, the driver and its case, the file, a pattern that is there once, what comes in its place, and what the error has to say.
MISTAKES = [
    # What the collector gets to know about tasks.
    ('the value of a waiting task is no root', 'scheduler.c', 'roots', TASKS, r'reference\(t->value\);', '{}',
     'what is sent by the task of sender is no root'),
    ('a task does not keep what the program sees of it', 'scheduler.c', 'roots', TASKS, r'reference\(\(tw_ref\)t->seen_as\);', '{}',
     'what the program has of sender is no root'),
    ('an error that nobody asked for is no root', 'scheduler.c', 'roots', TASKS, r'reference\(\(tw_ref\)tw_tasks\.unasked\[i\]\.failure\);', '{}',
     'the error that nobody asked for of failed is no root'),
    ('the stack of a waiting task is not searched', 'scheduler.c', 'roots', TASKS, r'words\(t->place, \(char \*\)t->stack\);', '{}',
     'the stack of sender is not searched'),
    ('the stack of a waiting task is searched from the wrong end', 'scheduler.c', 'roots', TASKS, r'words\(t->place, \(char \*\)t->stack\);',
     'words((char *)t->place - 4096, t->place);', 'the wrong part of the stack of sender is searched'),
    ('the registers of a waiting task are left out', 'scheduler.c', 'roots', TASKS, r'words\(t->place, \(char \*\)t->stack',
     'words((char *)t->place + TW_PLACE_SIZE, (char *)t->stack', 'the registers of sender are not searched'),
    # Who can go on.
    ('a task that is woken goes to the front', 'scheduler.c', 'waking', SCHEDULE, r'(t->state = READY;\n)  add\(&tw_tasks.ready, t\);',
     r'\1  t->next = tw_tasks.ready.first;\n  tw_tasks.ready.first = t;\n  if (!tw_tasks.ready.last) tw_tasks.ready.last = t;',
     'who can go on: `first second third` in place of ``'),
    ('the last one that waits is woken first', 'scheduler.c', 'waking', TASKS, r'add\(&c->receivers, current\);',
     'current->next = c->receivers.first;\n  c->receivers.first = current;\n  if (!c->receivers.last) c->receivers.last = current;',
     'who waits for a value: `third second first` in place of `first second third`'),
    ('an await that has its answer gives up the turn', 'scheduler.c', 'awaiting', TASKS, r'(\n  tw_unlock_tasks\(\);)(\n  // From here on nothing in it changes)',
     r'\n  wake(current);\n  end_turn();\2', 'an await that has its answer gives up the turn'),
    ('a send into free room gives up the turn', 'scheduler.c', 'ring', TASKS, r'(else if \(open && c->count < c->capacity\)) add_value\(c, v\);',
     r'\1 {\n    add_value(c, v);\n    wake(current);\n    end_turn();\n    return true;\n  }',
     'a send into free room gives up the turn'),
    # Errors of tasks.
    ('an error is kept for the next wait', 'scheduler.c', 'failures', TASKS, r'\n    current->failure = 0;', '', 'an error is kept for the next wait'),
    ('a value is kept for the next wait', 'scheduler.c', 'awaiting', TASKS, r'(current->failure = 0;)\n    current->value = 0;', r'\1', 'a value is kept for the next wait'),
    ('an error counts although somebody asked for it', 'scheduler.c', 'failures', TASKS, r'\n  if \(seen_as->failure\) seen_as->failure->asked = true;', '',
     'the error does not know that somebody asked for it'),
    ('the last one of the lost errors is kept', 'scheduler.c', 'lost_failures', TASKS, r'u->failure->started < first->started',
     'u->failure->started > first->started', 'the first one of the lost errors is gone'),
    # The lock. Who has it, and who does not.
    ('a task starts another one without the lock', 'scheduler.c', 'waking', TASKS,
     r'  tw_lock_tasks\(\);\n(  t->started = [^}]*?)  tw_unlock_tasks\(\);', r'\1', 'used without its lock'),
    ('a channel is closed without the lock', 'scheduler.c', 'waking', TASKS, r'(void tw_channel_close(?s:.*?))  tw_lock_tasks\(\);', r'\1', 'used without its lock'),
    ('an object is made with the lock', 'scheduler.c', 'ring', TASKS, r'\n    tw_unlock_tasks\(\);\n    make_room', '\n    make_room', 'has the lock of the scheduler'),
    ('an ended task becomes an error in the middle of the queues', 'scheduler.c', 'failures', LOOP,
     r'  if \(t->error\) tw_make_failure\(t\);\n  tw_lock_tasks\(\);', '  tw_lock_tasks();\n  if (t->error) tw_make_failure(t);', 'has the lock of the scheduler'),
    ('the lock does not go along when a task waits', 'scheduler.c', 'waking', SCHEDULE,
     r'(static void end_turn\(void\) \{\n  struct task \*me = current;)', r'\1\n  if (me->state != ENDED) tw_unlock_tasks();', 'gives back the lock of the scheduler before it has stopped'),
    ('a stack is kept before its task has left it', 'scheduler.c', 'awaiting', LOOP,
     r'(\n  t->stopped = \+\+tw_tasks\.stops;)', r'\1\n  if (tw_tasks.kept_count < KEPT_STACKS) tw_tasks.kept_stacks[tw_tasks.kept_count++] = t->stack;', 'gets the stack of another one'),
    ('others print while one ends the program', 'scheduler.c', 'only_one_prints', 'twinkle_output.c', r'(void tw_keep_output\(void\) \{\n)  flockfile\(stdout\);', r'\1',
     'others can print while one ends the program'),
    # The values in a channel.
    ('a new ring is not cleared', 'scheduler.c', 'ring', TASKS, r'\n  memset\(values->at, 0, [^;]*;', '', 'a place of the ring is not empty'),
    ('a larger ring forgets where the values start', 'scheduler.c', 'ring', TASKS, r'c->values->at\[\(c->from \+ i\) & \(before - 1\)\]', 'c->values->at[i]',
     'another value is at this place of the ring'),
    ('values that were taken stay in the channel', 'scheduler.c', 'ring', TASKS, r'\n  c->values->at\[c->from\] = 0;', '', 'a place of the ring is not empty'),
    ('a ring does not go around its end', 'scheduler.c', 'ring', TASKS, r'c->from = \(c->from \+ 1\) & [^;]*;', 'c->from++;', 'the channel gives another value'),
    # New arrays.
    ('a new array is not cleared', 'memory.c', 'new_arrays', 'twinkle.h', r'\n    memset\(\(\(struct T \*\)a_\)->at, 0, [^\n]*', r'\n    \\',
     'an array of the program with 1 elements is not empty at 0'),
    ('a new array is not cleared by a host function', 'memory.c', 'new_arrays', 'twinkle_host.h', r'TW_ARRAY_ZERO\(rt_types__Array, length\)',
     'TW_NEW_ARRAY(rt_types__Array, length)', 'an array of a host function with 1 elements is not empty at 0'),
    ('the last elements of an array are not counted', 'memory.c', 'new_arrays', 'twinkle.h',
     r'\(uint32_t\)\(n\) \* sizeof\(\(\(struct T \*\)0\)->at\[0\]\) \+ 7\)', '(uint32_t)(n) * sizeof(((struct T *)0)->at[0]))',
     'the end of an array of bytes with 1 elements belongs to the next object'),
    # A reference that the collector cannot see. A string is made of bytes that only `tw_new_string` has.
    ('a reference is hidden', 'memory.c', 'results', 'twinkle_host.h',
     r'(static tw_ref tw_new_result\(int32_t variant, tw_ref value\) \{\n)(  tw_ref payload = tw_new_array\(1\);\n)',
     r'\1  uintptr_t hidden = ~(uintptr_t)value;\n  __asm__ volatile("" : "+r"(hidden));\n  value = 0;\n\2  value = (tw_ref)~hidden;\n',
     'an object is not complete, or refers to one that was freed'),
    ('the bytes of a string are hidden', 'memory.c', 'strings', 'twinkle_host.h',
     r'(  tw_ref bytes = tw_new_bytes\(text, length\);\n)(  tw_ref r = TW_NEW\(rt_types__String\);\n)',
     r'\1  uintptr_t hidden = ~(uintptr_t)bytes;\n  __asm__ volatile("" : "+r"(hidden));\n  bytes = 0;\n\2  bytes = (tw_ref)~hidden;\n',
     'a string has lost its value'),
    # Errors while an error is shown.
    ('an error while an error is shown is shown as well', 'broken_renderer.c', 'error', 'twinkle_trace.c', r'if \(again \|\| !tw_program_runs\)', 'if (!tw_program_runs)',
     'what shows errors is tried again'),
    ('an overflow while an error is shown is shown as well', 'broken_renderer.c', 'stack', 'twinkle_stacks.c', r'if \(tw_ends_program\(thread\)\) \{\n(.*\n)    continue_with\([^\n]*',
     r'if (tw_ends_program(thread)) {\n\1    continue_with(context, TW_EMPTY_STACK(stack), tw_report_with_trace);', 'what shows errors is tried again'),
]


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--twk', default=os.environ.get('TWK', f'{ROOT}/target/twk'))
    p.add_argument('--builds', default=','.join(BUILDS))
    p.add_argument('--jobs', type=int, default=jobs(6))
    args = p.parse_args()
    failed = 0

    def expect(name, got, want):
        nonlocal failed
        failed += got != want
        print(f'{"ok" if got == want else "FAILED":7}{name}' + ('' if got == want else f': {got}, wanted {want}'), flush=True)

    with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(args.jobs) as pool:
        # The types of arrays and results belong to a program.
        with open(f'{folder}/empty.tw', 'w') as f:
            f.write('println("never")\n')
        subprocess.run([builder(args.twk), 'build', f'{folder}/empty.tw', '--c-files', f'{folder}/empty', '--strip-debug'], check=True, stdout=subprocess.DEVNULL)
        empty = read_c(f'{folder}/empty')
        with open(f'{HERE}/system/memory.c') as f:
            empty['program.c'] = empty['program.c'].replace('int main(', 'int main_of_program(') + f.read()

        def build(name, driver, options, *change):
            """The driver with this change of the runtime, or why there is none."""
            here = f'{folder}/{name}'
            if problem := copy_of_runtime(here, *change):
                return None, problem
            if driver == 'memory.c':
                source = f'{here}/c'
                write_c(source, empty)
            else:
                os.makedirs(f'{here}/system')
                source = shutil.copy(f'{HERE}/system/{driver}', f'{here}/system')
            built = subprocess.run([f'{here}/build.sh', source, '-o', f'{here}/driver', *options, *OPTIONS[driver]], capture_output=True, text=True,
                                   env={**os.environ, 'TWK': args.twk})
            return (None, built.stderr[:2000]) if built.returncode else (f'{here}/driver', None)

        def run(program, case, collects=True):
            return outcome(natively([program, case]), MEMORY.get(case, {}) if collects else {}, LIMIT)

        def fine(what):
            which, driver, cases, want = what
            program, problem = build(f'{which}_{driver[:-2]}', driver, BUILDS[which])
            # Without the collector, memory is never used again. Everything else is the same.
            return [(f'{which} {driver}, {case}', run(program, case) if program else problem, want) for case in cases]

        def notices(numbered):
            n, (name, driver, case, *change, message) = numbered
            program, problem = build(f'mistake_{n}', driver, BUILDS['O2'], *change)
            return name, run(program, case) if program else problem, message

        correct = [(which, *x) for which in args.builds.split(',') for x in [
            ('scheduler.c', SCHEDULER, FINE), ('memory.c', MEMORY, FINE), ('broken_renderer.c', RENDERER, SHOWN)] if which != SANITIZERS or x[0] == 'scheduler.c']
        for results in pool.map(fine, correct):
            for result in results:
                expect(*result)
        for name, got, message in pool.map(notices, enumerate(MISTAKES)):
            is_right = isinstance(got, tuple) and got[1] and message in got[1]
            expect(f'noticed: {name}', got if not is_right else message, message)
    print(f'{failed} failed')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
