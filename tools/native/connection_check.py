#!/usr/bin/env python3
"""Make mistakes in what connects programs with the collector, one at a time, and see that a run with
collections at every allocation notices each of them (see tools/native/twinkle_heap.c). Without this,
nobody knows whether check.py would find anything.

    tools/native/connection_check.py [--builds O0,O2]

The programs without a mistake have to pass in the same runs. Prints for each mistake
the runs that notice it. `often` only collects often, and prints something else or crashes. `fill` also writes over memory that was freed, and `check` checks all objects.
"""
import argparse
import os
import platform
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

from check import BUILDS, HERE, ROOT, builder, copy_of_runtime, ended, every, jobs, natively, outcome, read_c, write_c

# Some mistakes let a program run forever, without any allocation that could be counted. The limit is for
# the time of the processor, so it does not depend on what else the machine does.
# Programs without a mistake need at most a third of it.
CPU_SECONDS = 20
MODES = {
    'often': {},
    'fill': {'TW_GC_FILL': '1'},
    'check': {'TW_GC_CHECK': '1'},
}

# A name, the program that shows it, the file (`c` for the C of the program), and a pattern with what
# comes in its place. It has to be there exactly once. Without optimization nothing stays in registers
# only, and clang leaves copies of references everywhere, so `O2` is for mistakes that cannot show there.
# On x86-64 the few registers that a function has to leave as they were are all written to the stack by the
# collector's own functions, because these need them. system_check.py looks at the registers directly.
MISTAKES = [
    ('registers are not searched', 'registers', 'twinkle_heap.c',
     r'\n    add_words\(\(char \*\)t->registers, [^;]*;', '', 'O2', 'aarch64'),
    ('the stack is not searched', 'registers', 'twinkle_heap.c',
     r'\n    add_words\(t->place, \(char \*\)t->stack\);', ''),
    ('the stack is searched from the wrong end', 'collections', 'twinkle_heap.c',
     r'add_words\(t->place, \(char \*\)t->stack\)', 'add_words(t->place - ((char *)t->stack - t->place), t->place)'),
    ('the search ends too early in the stack', 'registers', 'twinkle_heap.c',
     r'add_words\(t->place, \(char \*\)t->stack\)', 'add_words(t->place, (char *)t->stack - 450)', 'O2'),
    ('a global is left out', 'collections', 'c',
     r'(tw_globals\[\] = \{\n)  &\w+,', r'\1'),
    ('a global of the program is left out', 'globals', 'c',
     r'(tw_globals\[\] = \{[^}]*?)  &global_user___tools_native_programs_globals__first_\w+,', r'\1'),
    ('an offset in the table of types is wrong', 'collections', 'c',
     r'TW_REFERENCE\(rt_types__PVec, f_tail\)', 'TW_REFERENCE(rt_types__PVec, f_root)'),
    ('an offset leads to a number', 'collections', 'c',
     r'TW_REFERENCE\(rt_types__String, f_bytes\)', 'TW_REFERENCE(rt_types__String, f_len)'),
    ('a type has one reference too few', 'collections', 'c',
     r' TW_REFERENCE\(rt_types__PVec, f_tail\)', ''),
    ('arrays have no references', 'collections', 'twinkle_types.h', r'tw_ref: 1', 'tw_ref: 0'),
    ('the size of a type is wrong', 'collections', 'twinkle_types.h', r'\{sizeof\(struct T\), 0,', '{sizeof(struct T) - 8, 0,'),
    ('a new array is not cleared by a host function', 'host_objects', 'twinkle_host.h',
     r'return TW_ARRAY_ZERO\(rt_types__Array, length\)', 'return TW_NEW_ARRAY(rt_types__Array, length)'),
    ('a new array is not cleared by the program', 'collections', 'twinkle.h',
     r'\n    memset\(\(\(struct T \*\)a_\)->at, 0, [^;]*;', '\n    (void)0;'),
    ('a string is made before its bytes', 'host_objects', 'twinkle_host.h',
     r'(tw_ref bytes = tw_new_bytes\(text, length\);)\n  (tw_ref r = TW_NEW\(rt_types__String\);)', r'\2\n  \1'),
    ('the last field comes too late', 'host_objects', 'twinkle_host.h',
     r'\n  (tw_ref payload = tw_new_array\(1\);\n  tw_put\(payload, 0, value\);)\n  (tw_ref r = TW_NEW\(rt_types__Variant\);)',
     r'\n  \2\n  \1'),
    ('the last elements of an array are not counted', 'collections', 'twinkle.h',
     r'\(uint32_t\)\(n\) \* sizeof\(\(\(struct T \*\)0\)->at\[0\]\) \+ 7\)', '(uint32_t)(n) * sizeof(((struct T *)0)->at[0]))'),
    ('a reference is hidden', 'host_objects', 'twinkle_host.h',
     r'(static tw_ref tw_new_result\(int32_t variant, tw_ref value\) \{\n)(  tw_ref payload = tw_new_array\(1\);\n)',
     r'\1  uintptr_t hidden = ~(uintptr_t)value;\n  __asm__ volatile("" : "+r"(hidden));\n  value = 0;\n'
     r'\2  value = (tw_ref)~hidden;\n', 'O2'),
    # What the scheduler holds.
    ('the stack of a waiting task is not searched', 'tasks', 'twinkle_tasks.c',
     r'words\(t->place, \(char \*\)t->stack\);', '{}'),
    ('the stack of a waiting task is searched from the wrong end', 'tasks', 'twinkle_tasks.c',
     r'words\(t->place, \(char \*\)t->stack\);', 'words((char *)t->place - 4096, t->place);'),
    ('the registers of a waiting task are left out', 'tasks', 'twinkle_tasks.c',
     r'words\(t->place, \(char \*\)t->stack', 'words((char *)t->place + TW_PLACE_SIZE, (char *)t->stack', 'O2'),
    ('the stack of the top level is not searched while it waits', 'tasks', 'twinkle_tasks.c',
     r'(static void look_at\([^{]*\{\n)  add_stack_of', r'\1  if (t != &tw_tasks.top) add_stack_of'),
    ('a function that has not started is no root', 'tasks', 'twinkle_tasks.c',
     r'\n  reference\(t->value\);', r'\n  if (t->state != NOT_STARTED) reference(t->value);'),
    ('a value with a waiting sender is no root', 'channels', 'twinkle_tasks.c',
     r'\n  reference\(t->value\);', r'\n  if (t->state != IN_CHANNEL) reference(t->value);', 'O2'),
    ('a value for a task that was woken is no root', 'channels', 'twinkle_tasks.c',
     r'\n  reference\(t->value\);', r'\n  if (t->state != READY) reference(t->value);'),
    ('a value for the top level is no root', 'channels', 'twinkle_tasks.c',
     r'\n  reference\(t->value\);', r'\n  if (t != &tw_tasks.top) reference(t->value);'),
    ('what the program has of a task that runs is no root', 'tasks_as_values', 'twinkle_tasks.c',
     r'\n  reference\(\(tw_ref\)t->seen_as\);', ''),
    ('an error that nobody asked for is no root', 'tasks/failures_of_lost_tasks', 'twinkle_tasks.c',
     r'reference\(\(tw_ref\)tw_tasks\.unasked\[i\]\.failure\);', '{}', 'O2'),
    ('a result is no reference', 'tasks_as_values', 'twinkle.h',
     r'TW_REFERENCE\(tw_task, result\)', ''),
    ('an error is no reference', 'tasks_as_values', 'twinkle.h',
     r'TW_REFERENCE\(tw_task, failure\)', ''),
    ('the text of an error is no reference', 'tasks_as_values', 'twinkle.h',
     r'TW_REFERENCE\(tw_failure, message\)', ''),
    ('the values of a channel are no reference', 'channels', 'twinkle.h',
     r'TW_REFERENCE\(tw_channel, values\)', ''),
    ('values in a channel are no references', 'channels', 'twinkle_types.h', r'tw_ref: 1', 'tw_ref: 0'),
    ('a new ring is not cleared', 'channels', 'twinkle_tasks.c',
     r'\n  memset\(values->at, 0, [^;]*;', ''),
    ('a larger ring forgets where the values start', 'channels', 'twinkle_tasks.c',
     r'c->values->at\[\(c->from \+ i\) & \(before - 1\)\]', 'c->values->at[i]'),
    # Which error the program ends with.
    ('the last one of the lost errors is kept', 'tasks/failures_of_lost_tasks', 'twinkle_tasks.c',
     r'u->failure->started < first->started', 'u->failure->started > first->started', 'O2'),
    ('an error counts although somebody asked for it', 'tasks/failures_of_lost_tasks', 'twinkle_tasks.c',
     r'\n    seen_as->failure->asked = true;', ''),
    # Where new objects go belongs to the thread, and is in the state at the end of each stack.
    ('a task goes on with the room for objects that it had', 'tasks', 'twinkle_loop.c',
     r'\n  (tw_take_along\(TW_STATE, t->stack\);)',
     r'\n  struct tw_room before = t->stack->room;\n  \1\n  if (before.next) t->stack->room = before;'),
    ('the loop keeps the room for objects that a task has used', 'tasks', 'twinkle_loop.c',
     r'\n  (tw_take_along\(t->stack, TW_STATE\);)',
     r'\n  struct tw_room before = TW_STATE->room;\n  \1\n  TW_STATE->room = before;'),
    ('the collector closes the room for objects of another stack', 'tasks', 'twinkle_heap.c',
     r'struct tw_room \*room = &thread->stack->room;',
     r'static struct tw_room *room;\n  if (!room) room = &thread->stack->room;'),
    # The order of turns, and who has which stack.
    ('a stack is used again while its task waits', 'tasks', 'twinkle_loop.c',
     r'(\n  if \(t->state == ENDED\) finish\(t\);)', r'\1\n  else if (t != &tw_tasks.top) tw_give_back_stack(t->stack);'),
    ('a task that is woken goes to the front', 'tasks', 'twinkle_scheduler.h',
     r'(t->state = READY;\n)  add\(&tw_tasks.ready, t\);',
     r'\1  t->next = tw_tasks.ready.first;\n  tw_tasks.ready.first = t;\n  if (!tw_tasks.ready.last) tw_tasks.ready.last = t;'),
    ('the last one that waits is woken first', 'channels', 'twinkle_tasks.c',
     r'add\(&c->receivers, current\);',
     'current->next = c->receivers.first;\n  c->receivers.first = current;\n  if (!c->receivers.last) c->receivers.last = current;'),
    ('an await that has its answer gives up the turn', 'tasks', 'twinkle_tasks.c',
     r'(\n  return seen_as->result;)', r'\n  wake(current);\n  end_turn();\1'),
    ('a send into free room gives up the turn', 'channels', 'twinkle_tasks.c',
     r'(\n      add_value\(c, v\);)', r'\1\n      wake(current);\n      end_turn();'),
    ('an error is kept for the next wait', 'task_errors', 'twinkle_tasks.c',
     r'\n    current->failure = 0;', ''),
]


NO_MISTAKE = 'no mistake'
PROCESSOR = os.environ.get('NATIVE_TARGET', platform.machine()).split('-')[0].replace('arm64', 'aarch64')


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--twk', default=os.environ.get('TWK', f'{ROOT}/target/twk'))
    p.add_argument('--builds', default='O0,O2')
    p.add_argument('--jobs', type=int, default=jobs(6))
    args = p.parse_args()

    with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(args.jobs) as pool:
        programs = {}
        for program in sorted({m[1] for m in MISTAKES}):
            path = f'{HERE}/programs/{program}.tw'
            subprocess.run([builder(args.twk), 'build', path, '--c-files', f'{folder}/{program}'], check=True, stdout=subprocess.DEVNULL)
            programs[program] = (read_c(f'{folder}/{program}'), outcome([args.twk, 'run', path]), every(path))

        def noticed(mistake, number, build):
            """The runs that notice the mistake with their messages, or a reason why there are none."""
            name, program, file, pattern, replacement, *_ = mistake
            c, want, n = programs[program]
            here = f'{folder}/{number}_{build}'.replace('/tasks/', '/tasks_')
            os.makedirs(here)
            problem = copy_of_runtime(here, *(() if file == 'c' else (file, pattern, replacement)))
            if file == 'c' and name != NO_MISTAKE:
                changed = {f: re.subn(pattern, replacement, text) for f, text in c.items()}
                count = sum(n for _, n in changed.values())
                c = {f: text for f, (text, _) in changed.items()}
                problem = None if count == 1 else f'the text to change is there {count} times'
            if problem:
                return {}, problem
            write_c(f'{here}/c', c)
            built = subprocess.run([f'{here}/build.sh', f'{here}/c', '-o', f'{here}/program', *BUILDS[build]],
                                   capture_output=True, text=True)
            if built.returncode:
                return {}, built.stderr[:1000]

            def run(mode):
                # The check ends the program at the first mistake, so it has time for every allocation.
                # Some mistakes last only until the next one.
                often = 1 if mode == 'check' and name != NO_MISTAKE else n
                return outcome(natively([f'{here}/program']), {'TW_GC_EVERY': str(often), **MODES[mode]}, CPU_SECONDS)

            with ThreadPoolExecutor(len(MODES)) as modes:
                outcomes = dict(zip(MODES, modes.map(run, MODES)))
            # A run that takes too long says nothing about a mistake.
            return {mode: got[1] or ('other output' if got[2] == 0 else f'exit code {got[2]}')
                    for mode, got in outcomes.items()
                    if got != want and (ended(got[2]) or name == NO_MISTAKE)}, 'nobody notices it'

        failed = 0
        runs = [(m, i, build) for build in args.builds.split(',') for i, m in enumerate(MISTAKES)
                if (len(m) == 5 or m[5] == build) and (len(m) < 7 or m[6] == PROCESSOR)]
        runs += [((NO_MISTAKE, program, 'c', '', ''), program, build) for build in args.builds.split(',') for program in programs]
        for (mistake, _, build), (found, reason) in zip(runs, pool.map(lambda r: noticed(*r), runs)):
            if mistake[0] == NO_MISTAKE:
                fine, note = not found, f' in {mistake[1]}'
            else:
                fine, note = bool(found), '' if found else f': {reason}'
            failed += not fine
            print(f'{"ok" if fine else "FAILED":7}{build} {mistake[0]}{note}')
            for mode, message in found.items():
                print(f'         {mode:6} {message}', flush=True)
    print(f'{failed} failed')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
