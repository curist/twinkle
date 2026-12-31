#!/usr/bin/env python3
"""The collector while several threads make objects (twinkle_threads.c, twinkle_heap.c), without the scheduler. The threads
are in system/shared_heap.c, with random work and with cases that have a certain order. Then each mistake below is made,
and has to be noticed at once, with its message: the program looks who waits for what, and nobody waits for a limit of time.

Clang's thread sanitizer also looks for reads and writes that nothing puts in order, where the system has it. It finds these whatever
the threads happen to do at the same time.

    tools/native/shared_heap_check.py [--seeds N] [--first SEED] [--builds O0,O2,threads]

Takes about a minute of processor time.
"""
import argparse
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

from check import HERE, RUNTIME, SHARE_SOON, BUILDS, builder, copy_of_runtime, jobs, limited, natively, not_killed, read_c, write_c

# The build with the thread sanitizer, which is not for build.sh.
THREADS = 'threads'
CASES = ['runs', 'each', 'outside', 'registers', 'reads', 'back', 'leaves', 'leaves_alone', 'stack', 'turn', 'ends', 'marks', 'short', 'idle', 'blocks', 'bits']
# Those that end with an error of the program.
LAST = {'foreign': 'error: the program touched memory that it does not have', 'two_errors': 'error: the first error'}
# What is done at once while a program waits (twinkle_idle.h). The heaps here are small, so there are few steps otherwise.
SMALL_STEPS = ['-DTW_IN_ONE_STEP=1000', '-DTW_LOOKED_AT_AT_ONCE=20', '-DTW_MOVED_AT_ONCE=((int64_t)40<<10)', '-DTW_GIVEN_BACK_AT_ONCE=((int64_t)1<<20)']
RANGE = {'TW_GC_EVERY': 'range', 'TW_GC_CHECK': '1', 'TW_HEAP_MB': '64'}
RACE = 'ThreadSanitizer: '

# Whoever got objects to mark is not ready before the thread that collects sleeps. Without that, this one can be the last by chance, and then nobody
# has to wake it, and it has nothing to wait for.
READY = r'  lock\(\);\n  me->has_objects = false;\n'
READY_LATE = '  while (me != tw_stopper && !__atomic_load_n(&tw_stopper->sleeps, __ATOMIC_RELAXED)) {}\n  lock();\n  me->has_objects = false;\n'

# Said by a thread that goes on, or by the one that has stopped all when it looks at them.
NOT_ASKED = 'nobody asked it to stand still|nobody asked the stack that one of them uses'

# A name, the build, what the program does, the file, what is changed in it, and what it has to say. The first message of several
# that are possible depends on who is first, and each of them is right. **That there is one must not depend on the order in which threads run**,
# also with one processor. So the case has to make that order, and `random` is not for this.
MISTAKES = [
    ('nobody is asked to stop', 'O2', 'runs', 'twinkle_threads.c',
     r'if \(t != me\) __atomic_fetch_or', 'if (false) __atomic_fetch_or', NOT_ASKED),
    ('one thread is not asked', 'O2', 'each', 'twinkle_threads.c',
     r'if \(t != me\) __atomic_fetch_or', 'if (t != me && t->next) __atomic_fetch_or', NOT_ASKED),
    ('nobody waits until the others stand', 'O2', 'runs', 'twinkle_threads.c',
     r'while \(somebody_runs\(\)\) tw_fall_asleep\(me\);', '', 'a thread runs while another one has stopped all'),
    ('the last one that stands does not say so', 'O2', 'runs', 'twinkle_threads.c',
     r'if \(tw_stopper && !somebody_runs\(\)\) tw_wake_up\(tw_stopper\);', '', 'nobody told it that they do'),
    ('the last one begins a call and does not say so', 'O2', 'leaves_alone', 'twinkle_threads.c',
     r'if \(tw_stopper && !somebody_runs\(\)\) tw_wake_up\(tw_stopper\);', '', 'nobody told it that they do'),
    ('the last ones stand, one of them after a call, and do not say so', 'O2', 'back', 'twinkle_threads.c',
     r'if \(tw_stopper && !somebody_runs\(\)\) tw_wake_up\(tw_stopper\);', '', 'nobody told it that they do'),
    ('nobody says that the others go on', 'O2', 'runs', 'twinkle_threads.c',
     r'\n  while \(tw_asleep\) tw_wake_up\(tw_asleep\);', '', 'nobody told it that the others go on'),
    ('a thread that waits does not say that it is outside', 'O2', 'outside', 'twinkle_threads.h',
     r'__atomic_store_n\(&me->doing, TW_IS_OUTSIDE, __ATOMIC_SEQ_CST\);', '', 'has not said that it is outside'),
    ('a thread comes back from outside during a stop', 'O2', 'back', 'twinkle_threads.h',
     r'if \([^\n]*\) tw_stand_after_call\(me\);', '', 'a thread comes back from a call during a stop, and goes on'),
    ('a call begins during a stop, and nobody hears of it', 'O2', 'leaves', 'twinkle_threads.h',
     r'if \([^\n]*\) tw_tell_stopper\(\);', '', 'nobody told it that they do'),
    ('a stop is forgotten when a thread changes its stack', 'O2', 'stack', 'twinkle_threads.h',
     r'if \(TW_UNLIKELY\(__atomic_load_n\(&tw_stopper, __ATOMIC_SEQ_CST\) != 0\)\)( __atomic)', r'if (false)\1', NOT_ASKED),
    ('a turn begins and forgets the stop', 'O2', 'turn', 'twinkle_turns.c',
     r'__atomic_fetch_and\(&stack->asked, ~TW_END_TURN, __ATOMIC_RELAXED\)', '__atomic_store_n(&stack->asked, 0, __ATOMIC_RELAXED)',
     NOT_ASKED),
    ('only the room of the thread that collects is closed', 'O2', 'runs', 'twinkle_heap.c',
     r'(t = t->next\)) tw_close_room\(t\);', r'\1 if (t == tw_stopper) tw_close_room(t);', 'could go on in the room that it had before'),
    ('a thread ends and leaves its room open', 'O2', 'ends', 'twinkle_threads.c',
     r'\n  tw_close_room\(me\);', '', 'found a mistake|found something that is no object'),
    ('only the stack of the thread that collects is searched', 'O2', 'runs', 'twinkle_heap.c',
     r'\n    (\(tw_is_outside\(t\) \? add_words_outside : add_words\)\(t->place, )', r'\n    if (t == tw_stopper) \1', 'is lost'),
    ('the stack of one that is outside is not searched', 'O2', 'outside', 'twinkle_heap.c',
     r'\n    (\(tw_is_outside\(t\) \? add_words_outside : add_words\)\(t->place, )', r'\n    if (!tw_is_outside(t)) \1', 'is lost'),
    ('the registers of the others are not searched', 'O2', 'registers', 'twinkle_heap.c',
     r'\n    if \(!t->call\.of\) add_words\(\(char \*\)t->registers,', '\n    if (t == tw_stopper) add_words((char *)t->registers,', 'is lost'),
    ('what a call reads outside is not looked at', 'O2', 'reads', 'twinkle_heap.c', r'\n    add_words\(\(char \*\)&t->reads[^\n]*', '', 'is lost'),
    ('the handler of faults takes every thread for one of ours', 'O2', 'foreign', 'twinkle_stacks.c',
     r'if \(here - \(uintptr_t\)t->fault_stack >= FAULT_STACK\) continue;', '', 'the handler of faults touched memory'),
    ('two threads end the program', 'O2', 'two_errors', 'twinkle.c', r'(?s)  tw_give_output\(\);\n#ifdef.*?pause\(\);\n', '', 'another thread ends the program already'),
    ('one that ends too late keeps the lock of the output', 'O2', 'two_errors', 'twinkle.c', r'\n  tw_give_output\(\);', '', 'never goes on has the lock of the output'),
    ('a thread gets objects to mark, and nobody wakes it', 'O2', 'marks', 'twinkle_marking.c', r'\n    tw_wake_up\(other\);', '', 'has objects to mark, and nobody told it'),
    ('nobody says that all is marked', 'O2', 'marks', 'twinkle_marking.c',
     READY + r'  if \(!--marking.have_objects\) tw_wake_up\(tw_stopper\);', READY_LATE + '  --marking.have_objects;', 'waits until all is marked, and nobody told it'),
    ('marking ends while others have objects', 'O2', 'marks', 'twinkle_marking.c',
     '(?s)' + READY + r'(.*?)while \(marking.have_objects\) \{', READY_LATE + r'\1while (me->has_objects) {', 'ends while threads have objects'),
    ('a thread sleeps although it has objects', 'O2', 'marks', 'twinkle_marking.c',
     r'TW_MARKED_AT_ONCE\)\);\)', 'TW_MARKED_AT_ONCE)) > 20;)', 'an object was found, and nobody looked at it'),
    ('two threads set bits in a word, and one is lost', THREADS, 'bits', 'twinkle.h',
     r'return __atomic_fetch_or\(\(int64_t \*\)at, bits, __ATOMIC_RELAXED\);', 'int64_t n = *(int64_t *)at; *(int64_t *)at = n | bits; return n;', RACE),
    ('the idle work goes on although a thread wants to come back', 'O2', 'idle', 'twinkle_heap.c', r'!somebody_waits && ', '', 'although a thread wants to come back'),
    ('blocks are taken without the lock', THREADS, 'blocks', 'twinkle_heap.c',
     r'pthread_mutex_lock\(&tw_heap_lock\);\n  tw_check_asked\(\);(\n  void \*at = allocate_locked\(size\);\n)  pthread_mutex_unlock\(&tw_heap_lock\);', r'\1', RACE),
    ('a thread finds its next block by itself', THREADS, 'blocks', 'twinkle_heap.c',
     r'allocate_own\(heap,', 'allocate(heap,', RACE),
]


def program_for(twk, folder, source='shared_heap.c', calls=''):
    """Gives a function that builds `source`, of the folder `system`, with the runtime, for these options or THREADS, and with a change in the runtime.
    `calls` comes before twinkle_system.h, so that calls of the system can go to `source`. That one gives the program, or a reason why there is none."""
    # The runtime wants the tables of some program.
    with open(f'{folder}/empty.tw', 'w') as f:
        f.write('println("never")\n')
    subprocess.run([builder(twk), 'build', f'{folder}/empty.tw', '--c-files', f'{folder}/written', '--strip-debug'], check=True,
                   stdout=subprocess.DEVNULL)
    written = {name: text.replace('int main(', 'int main_of_program(') for name, text in read_c(f'{folder}/written').items()}
    with open(f'{HERE}/system/{source}') as f:
        written[source] = f.read()

    def made(name, options, change=()):
        here = f'{folder}/{name}'
        if problem := copy_of_runtime(here, *change):
            return None, problem
        if calls:
            with open(f'{here}/twinkle_system.h') as f:
                system = f.read()
            with open(f'{here}/twinkle_system.h', 'w') as f:
                f.write(calls + system)
        write_c(f'{here}/c', written)
        exe = f'{here}/program'
        if options == THREADS:
            command = ['clang', '-std=gnu23', '-O1', '-g', '-w', '-fsanitize=thread', '-ffp-contract=off', '-fno-strict-aliasing', '-fsigned-char',
                       '-DTW_CHECK_STOPS', *SHARE_SOON, *SMALL_STEPS, '-DTW_STACK_SIZE=67108864', f'-I{here}',
                       *(f'{here}/c/{f}' for f in written if f.endswith('.c')), *(f'{here}/{f}' for f in RUNTIME if f.endswith('.c')),
                       '-lm', '-o', exe]
        else:
            command = [f'{here}/build.sh', f'{here}/c', '-o', exe, *options]
        built = subprocess.run(command, capture_output=True, text=True, env={**os.environ, 'TWK': twk})
        return (None, built.stderr[:2000]) if built.returncode else (exe, None)

    return made


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--twk', default=os.path.abspath(os.environ.get('TWK', f'{HERE}/../../target/twk')))
    p.add_argument('--builds', default='O0,O2,threads')
    p.add_argument('--first', type=int, default=1)
    p.add_argument('--seeds', type=int, default=4)
    p.add_argument('--jobs', type=int, default=jobs(3))
    args = p.parse_args()

    # Only the clang of macOS is sure to have a thread sanitizer that works. The one of zig accepts it, and checks nothing.
    has_clang = shutil.which('clang') if platform.system() == 'Darwin' and not os.environ.get('NATIVE_TARGET') else None
    builds = [b for b in args.builds.split(',') if b != THREADS or has_clang]
    if len(builds) < len(args.builds.split(',')):
        print('left out: the thread sanitizer, for which there is no clang')

    with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(args.jobs) as pool:
        program = program_for(args.twk, folder)

        def made(name, build, change=()):
            return program(name, THREADS if build == THREADS else [*BUILDS[build], '-DTW_CHECK_STOPS', *SHARE_SOON, *SMALL_STEPS], change)

        def run(exe, case, environment={}):
            """What it printed, and its message."""
            got = subprocess.run(limited(natively([exe, *case.split()]), 300), capture_output=True, text=True, errors='replace', timeout=1200,
                                 env={**os.environ, 'NO_COLOR': '1', **RANGE, 'TSAN_OPTIONS': 'halt_on_error=1:exitcode=66', **environment})
            not_killed(got.returncode, [exe, case])
            return got.stdout, got.stderr

        failed = 0

        def report(name, problem):
            nonlocal failed
            failed += bool(problem)
            print(f'{"FAILED" if problem else "ok":7}{name}' + (f'\n{problem}' if problem else ''), flush=True)

        runs = []
        for build in builds:
            exe, problem = made(build, build)
            report(f'{build} is built', problem)
            if problem:
                continue
            for case in CASES:
                runs.append((f'{build} {case}', pool.submit(run, exe, case)))
                runs.append((f'{build} with moves {case}', pool.submit(run, exe, case, {'TW_GC_MOVE': '1'})))
            for seed in range(args.first, args.first + args.seeds):
                threads, steps = (2, 3, 6, 12)[seed % 4], 400 if build == THREADS else 1500
                # Seldom enough that a thread fills several blocks between two collections, or at every range.
                for every, moves in ('range', '0'), ('range', '1'), ('997', '1'):
                    runs.append((f'{build} seed {seed}, {threads} threads, collections: {every}{" with moves" if moves == "1" else ""}',
                                 pool.submit(run, exe, f'random {seed} {threads} {steps}', {'TW_GC_EVERY': every, 'TW_GC_MOVE': moves})))
            runs.append((f'{build} two_errors', pool.submit(run, exe, 'two_errors')))
            if build != THREADS:
                runs.append((f'{build} foreign', pool.submit(run, exe, 'foreign')))
        # No mistake, only the order that two of them need.
        if 'O2' in builds:
            exe, problem = made('ready_late', 'O2', ('twinkle_marking.c', READY, READY_LATE))
            report('ready late is built', problem)
            if not problem:
                runs.append(('O2 ready late, marks', pool.submit(run, exe, 'marks')))
        for name, got in runs:
            out, err = got.result()
            fine = err.split('\n')[0] == LAST[name.split()[-1]] if name.split()[-1] in LAST else (out, err) == ('right\n', '')
            report(name, None if fine else f'{out}{err[:3000]}')

        def noticed(number, mistake):
            name, build, case, *change, message = mistake
            exe, problem = made(f'mistake_{number}', build, change)
            if problem:
                return problem
            out, err = run(exe, case)
            return None if re.search(message, err) else f'nobody notices it: {out}{err[:1000]}'

        mistakes = [(i, m) for i, m in enumerate(MISTAKES) if m[1] in builds]
        for (_, m), problem in zip(mistakes, pool.map(lambda x: noticed(*x), mistakes)):
            report(f'mistake noticed: {m[0]}', problem)
    print(f'{failed} failed')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
