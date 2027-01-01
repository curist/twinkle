#!/usr/bin/env python3
"""Functions of C on the stack of the thread, and their task somewhere else (tools/native/twinkle_on_thread.h).

  tools/native/call_stack_check.py

The program is calls/stack/main.tw: C runs out of stack, touches memory that it does not have, ends the program, or gives back long texts. It is built as programs are, so
that a call keeps its task, and so that each call is long at once: then the stack of the task is somewhere else during the call, and what others find there is a pattern. Both have
to print the same, with the same traces. long_call_check.py has what other threads do meanwhile. Then come deliberate mistakes, in the runtime and in the C of the program.
Needs about 30 s of processor time.
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

from check import HERE, ROOT, builder, copy_of_runtime, jobs, limited, natively, not_killed, often

STACK = f'{HERE}/calls/stack'
# An overflow takes a whole stack.
SMALL_STACKS = '-DTW_STACK_SIZE=16777216'
LONG = ['-O2', '-DTW_LONG_CALLS', '-DTW_CHECK_STOPS', '-DTW_THREADS=3', '-DTW_RANGES=2', SMALL_STACKS]
BUILDS = {'O2': ['-O2', SMALL_STACKS], 'O0': ['-O0', SMALL_STACKS], 'long calls': LONG, 'long calls, O0': ['-O0', *LONG[1:]]}
# What is printed, and the error with the functions in its trace.
BELOW = ['<closure>', 'call_below', 'call_below', 'call_below']
CASES = {
    'overflow in tasks': ('stack overflow\n' * 12 + '101\n' * 12, None, []),
    'overflow': ('', 'stack overflow', [*BELOW, '<script>']),
    'overflow in a task': ('', 'stack overflow', [*BELOW, '<closure>']),
    'end': ('', 'something is wrong in the middle of a call', [*BELOW, '<closure>']),
    'fault': (None, 'the program touched memory that it does not have', []),
    'parts': ('true\n' * 10, None, []),
}
# With a collection at every allocation.
COLLECTED = ['overflow in tasks', 'overflow in a task', 'end', 'parts']

THREAD, STACKS, CALLS = 'twinkle_on_thread.c', 'twinkle_stacks.c', 'calls'
# A name, the build, the case, the file (`calls` for the C around the calls), and changes there: a pattern with what comes in its place. Then what the program has to say or
# None if it only has to print something else.
MISTAKES = [
    ('what a call gives is on the stack of its task', 'long calls', 'parts', CALLS,
     [(r'TW_CALL_C\((in_\w+), &all\);', r'void *far = &all; TW_CALL_C(\1, &far);'), (r'static void (in_\w+)\(void \*at\) \{', r'static void \1(void *at) { at = *(void **)at;')], None),
    ('an overflow of the thread is that of nobody', 'O2', 'overflow', STACKS, [(r'if \(ran_out && thread->call\.of [^{]*\{', 'if (false) {')],
     'the program touched memory that it does not have'),
    ('after an overflow the thread is still outside', 'long calls', 'overflow in tasks', THREAD, [(r'if \(!back_to_task\(me, false\)\) go_to_loop\(me\);', '')], None),
    ('an overflow is no error', 'O2', 'overflow', THREAD, [(r'if \(!t->results\) tw_trap\("stack overflow"\);', 'if (!t->results) return;')], None),
    ('a trace ends at the call', 'O2', 'end', 'twinkle.c', [(r'\n  tw_trace_task_of_call\(&trace\);', '')], None),
    ('a trace looks for a stack where it was before', 'long calls', 'end', THREAD, [(r'copy \? copy - place : 0', '0')], None),
]


def main():
    failed = 0

    def report(name, problem):
        nonlocal failed
        failed += bool(problem)
        print(f'{"FAILED" if problem else "ok":7}{name}' + (f': {problem}' if problem else ''), flush=True)

    twk = os.environ.get('TWK', f'{ROOT}/target/twk')
    with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(jobs(3)) as pool:
        shutil.copytree(STACK, f'{folder}/stack')
        subprocess.run([builder(twk), 'build', f'{folder}/stack/main.tw', '--c-files', f'{folder}/c'], check=True, stdout=subprocess.DEVNULL)

        def build(name, options, source=f'{folder}/c', runtime=HERE):
            exe = f'{folder}/{re.sub(r"[^a-zA-Z0-9]", "_", name)}'
            built = subprocess.run([f'{runtime}/build.sh', source, '-o', exe, *options], capture_output=True, text=True, env={**os.environ, 'TWK': twk})
            if built.returncode:
                raise RuntimeError(f'{name}: {built.stderr}')
            return exe

        def problem_of(exe, case, environment={}):
            """What is wrong with the way it ends, and all that it said."""
            command = natively([exe, case])
            got = subprocess.run(limited(command, 60), capture_output=True, text=True, errors='replace', timeout=600,
                                 env={'TW_HEAP_MB': '300', **os.environ, 'NO_COLOR': '1', **environment})
            not_killed(got.returncode, command)
            printed, error, calls = CASES[case]
            said = f'{got.returncode} {got.stdout[-200:]}{got.stderr[:600]}'
            if printed is not None and got.stdout != f'before {case}\n{printed}':
                return 'it prints something else', said
            if not error:
                return ('it ends with an error' if got.returncode or got.stderr else None), said
            if not got.returncode or not got.stderr.startswith(f'error: {error}\n'):
                return f'it does not end with `{error}`', said
            found = re.findall(r'^  at (\S+) \(main\.tw:\d+:\d+\)$', got.stderr, re.M)
            return (None if found == calls else f'the trace has {found}'), said

        exes = dict(zip(BUILDS, pool.map(lambda b: build(b, BUILDS[b]), BUILDS)))
        runs = [(f'{b}, {case}', exes[b], case, {}) for b in BUILDS for case in CASES]
        runs += [(f'{b}, {case}, collected at every allocation', exes[b], case, often(1)) for b in ('O2', 'long calls') for case in COLLECTED]
        for (name, *_), (problem, said) in zip(runs, pool.map(lambda r: problem_of(*r[1:]), runs)):
            report(name, problem and f'{problem}: {said}')

        def noticed(numbered):
            n, (name, which, case, file, changes, says) = numbered
            here, source = f'{folder}/runtime_{n}', f'{folder}/c'
            if file == CALLS:
                copy_of_runtime(here)
                source = f'{folder}/c_{n}'
                shutil.copytree(f'{folder}/c', source)
                files = [f for f in os.listdir(source) if f.startswith('calls_')]
                for f in files:
                    with open(f'{source}/{f}') as c:
                        text = c.read()
                    for pattern, replacement in changes:
                        text, count = re.subn(pattern, replacement, text)
                        if not count:
                            return f'the text to change is not there: {pattern}'
                    with open(f'{source}/{f}', 'w') as c:
                        c.write(text)
            else:
                [(pattern, replacement)] = changes
                if problem := copy_of_runtime(here, file, pattern, replacement):
                    return problem
            problem, said = problem_of(build(f'mistake {n}', BUILDS[which], source, here), case)
            return None if problem and (not says or says in said) else f'nobody notices it: {said}'
        for (name, *_), problem in zip(MISTAKES, pool.map(noticed, enumerate(MISTAKES))):
            report(f'mistake noticed: {name}', problem)
    print(f'{failed} failed')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
