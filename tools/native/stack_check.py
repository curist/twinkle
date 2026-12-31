#!/usr/bin/env python3
"""Tasks whose stacks share addresses (tools/native/twinkle_ranges.c). What one leaves there while it waits is copied aside, and has to be
back when it goes on. That happens only with more than 1024 tasks, so most builds here have one range for all, or a few:

- system/shared_stacks.tw, by itself, with collections at every allocation, and with the sanitizer that knows each address of a stack,
- system/ranges.c, which stops a thread in the middle of a copy, or in a long turn, until another one wants the same range,
- the programs with tasks in tools/native/programs, against Wasm,
- 100000 tasks that wait at the same time, in a build like any other.

Then mistakes in the runtime, each of which one of these has to notice. parallel_check.py has a build with few ranges as well, for many
threads and for what waits for the outside.

    tools/native/stack_check.py

Needs about 60 s of processor time.
"""
import argparse
import glob
import os
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

import check
from check import HERE, IN_ORDER, ROOT, SHARE_SOON, builder, copy_of_runtime, jobs, limited, natively, not_killed, often

LOOKS = ['-DTW_CHECK_STOPS', '-DTW_CHECK_WAITS', *SHARE_SOON]
# An overflow takes a whole stack, and each collection until then looks at all of it.
SMALL = '-DTW_STACK_SIZE=67108864'
ONE = '-DTW_RANGES=1'
BUILDS = {
    'one range': ['-O2', '-DTW_THREADS=1', ONE, SMALL, *LOOKS],
    'one range, -O0': ['-O0', '-DTW_THREADS=1', ONE, SMALL, *LOOKS],
    'two ranges, 8 threads': ['-O2', '-DTW_THREADS=8', '-DTW_RANGES=2', SMALL, *LOOKS],
    # Each call of the system takes long, and another thread runs tasks in the meantime.
    'two ranges, 3 threads, long calls': ['-O2', '-DTW_THREADS=3', '-DTW_RANGES=2', '-DTW_LONG_CALLS', SMALL, *LOOKS],
}
if 'check' in check.BUILDS:
    BUILDS['sanitizers'] = ['--check', '--strip-debug', '-DTW_THREADS=1', ONE]
    BUILDS['sanitizers, 6 threads'] = ['--check', '--strip-debug', '-DTW_THREADS=6', ONE]
OVERFLOWS = 'stack overflow\nfailed\n' * 3 + 'true\n'
DEADLOCK = 'task deadlock: remaining tasks are all blocked on channels/awaits'
# A case, how many tasks it has, how many with a collection at every allocation (0: not at all), and what it prints.
CASES = [
    ('waiting', 3000, 40, 'true\n'), ('deep', 300, 10, 'all right\n'), ('very deep', 20, 0, 'true\n'), ('any order', 300, 15, 'true\n' * 4),
    ('overflows', 50, 5, OVERFLOWS), ('deadlock', 10, 4, None),
]
WITH_TASKS = [f'{HERE}/programs/{name}.tw' for name in ('channels', 'tasks', 'tasks_as_values', 'task_errors')] + sorted(glob.glob(f'{HERE}/programs/tasks/*.tw'))
RANGES, LOOP = 'twinkle_ranges.c', 'twinkle_loop.c'
# A name, the file, a pattern that is there once, what comes in its place, and the case and its count. Whatever else than what it should print shows
# that somebody noticed it, unless there is a text that it has to say.
MISTAKES = [
    ('a copy is a word too short', RANGES, r'\(char \*\)&t->stack->asked; \}', '(char *)&t->stack->asked - 8; }', 'waiting', 100),
    ('a copy starts a word too late', RANGES, r'\{ memcpy\(copy, stack, size\); \}', '{ memcpy(copy + 8, stack + 8, size - 8); memset(copy, 0, 8); }', 'deep', 300),
    ('the stack that is there is not copied', RANGES, r'if \(r->in && r->in != t\) put_aside\(r->in\);', '', 'waiting', 100),
    ('a copy goes back to another place', RANGES, r'copy_back\(t->place, ', 'copy_back((char *)t->place - 16, ', 'waiting', 100),
    ('a deep stack is emptied before it is copied', RANGES, r'(  copy_aside\(copy, t->place, size\);)', r'  if (size > TW_KEPT_DEPTH) tw_empty_stack(t->stack);\n\1', 'very deep', 20),
    ('the error of all that wait looks at a stack that is aside', LOOP, r'\n  tw_move_in\(last\);', '', 'deadlock', 10, 'no trace'),
]
# The same with collections at every allocation.
WITH_THE_COLLECTOR = [
    ('the collector looks for a copy on the stack', RANGES, r'char \*from = t->copy \? t->copy : t->place;', 'char *from = t->place;', 'deep', 10),
    ('the end of a copy is not searched', RANGES, r'words\(from, from \+ [^;]*;', 'words(from, from + ((char *)t->stack - (char *)t->place) / 2);', 'deep', 10),
]

# The same for system/ranges.c. These say what is wrong.
DRIVER = ['-O2', '-DTW_NEVER_FREE', '-DTW_THREADS=4', '-DTW_RANGES=2', '-DTW_LONG_CALL=5', *LOOKS]
# In this one a call holds up a task that is ready, and the program has to say so.
HELD_UP = """note: a task is ready, but it has waited for about 10 s for another one, which has been in the same call since then, in `call_waits`.
  Two tasks can be tied like this when more than 2 have started and not ended. The call may only be slow. But if it waits for
  something that the other task does, neither will ever go on. Then let fewer tasks run at once, or use a call with a time limit.
"""
MOMENTS = ['out', 'in', 'fair', 'asks', 'both_wait', 'call', 'long_turn']
MISTAKES_AT_MOMENTS = [
    ('two tasks run in the same range', r'\} else if \(r->in_use\) \{', '} else if (false) {', 'asks', 'a stack is copied aside while its task runs'),
    ('who is in the line of a range is forgotten', r'struct task \*next = take\(&r->line\);', 'struct task *next = 0;', 'asks', 'a turn does not end although'),
    ('nobody is asked to end a turn', r'if \(!t->was_stopped\) __atomic_fetch_or[^;]*;', '{}', 'asks', 'a turn does not end although'),
    ('nobody says that a call holds up a task', r'waits \? t->holds_up \+ 1 : 0', '0', 'call', 'says nothing'),
    ('a range is free while a stack is copied aside', r'\n  r->in_use = true;', '', 'out', 'a task runs while its range is used for a copy'),
    ('a range is free while a stack is copied back', r'\n  r->in_use = true;', '', 'in', 'a task runs while its range is used for a copy'),
    ('who comes last to the line of a range is first', r'    add\(&r->line, t\);', '    t->next = r->line.first;\n    r->line.first = t;\n    if (!t->next) r->line.last = t;',
     'fair', 'a task had to wait although others got several turns'),
]


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--twk', default=os.environ.get('TWK', f'{ROOT}/target/twk'))
    args = p.parse_args()
    failed = 0
    wants = {case: want for case, _, _, want in CASES}

    def report(name, problem):
        nonlocal failed
        failed += bool(problem)
        print(f'{"FAILED" if problem else "ok":7}{name}' + (f': {problem}' if problem else ''), flush=True)

    with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(jobs(4)) as pool:
        subprocess.run([builder(args.twk), 'build', f'{HERE}/system/shared_stacks.tw', '--c-files', f'{folder}/c'], check=True, stdout=subprocess.DEVNULL)

        def build(name, options, runtime=HERE):
            exe = f'{folder}/{re.sub(r"[^a-z0-9]", "_", name)}'
            subprocess.run([f'{runtime}/build.sh', f'{folder}/c', '-o', exe, *options], check=True, env={**os.environ, 'TWK': args.twk})
            return exe

        def problem_of(exe, case, count, environment={}, has_traces=True):
            """What is wrong with the way it ends, or None."""
            command = natively([exe, case, str(count)])
            got = subprocess.run(limited(command, 60), capture_output=True, text=True, errors='replace', timeout=600,
                                 env={'TW_HEAP_MB': '500', **os.environ, 'NO_COLOR': '1', **environment})
            not_killed(got.returncode, command)
            if wants[case] is not None:
                return None if (got.stdout, got.stderr, got.returncode) == (wants[case], '', 0) else f'{got.returncode} {got.stdout[-100:]}{got.stderr[:200]}'
            if got.stdout or got.returncode != 1 or not got.stderr.startswith(f'error: {DEADLOCK}\n'):
                return f'{got.returncode} {got.stdout[-100:]}{got.stderr[:200]}'
            return f'no trace: {got.stderr}' if has_traces and 'at waits_for_ever (' not in got.stderr else None

        exes = dict(zip(BUILDS, pool.map(lambda b: build(b, BUILDS[b]), BUILDS)))
        runs = []
        for name, exe in exes.items():
            sanitized = name.startswith('sanitizers')
            for case, count, few, _ in CASES:
                # The handler of overflows is not in a build with the sanitizer, and there is no collector.
                if not (sanitized and case == 'overflows'):
                    runs.append((f'{name}, {case}', exe, case, count, {}, not sanitized))
                if few and not sanitized:
                    runs.append((f'{name}, {case}, collected at every allocation', exe, case, few, often(1), True))
        runs.append(('100000 tasks wait', build('as usual', ['-O2']), 'waiting', 100000, {}, True))
        for (name, *_), problem in zip(runs, pool.map(lambda r: problem_of(*r[1:]), runs)):
            report(name, problem)

        def build_driver(name, runtime=HERE):
            exe = f'{folder}/{name}'
            subprocess.run([f'{runtime}/build.sh', f'{runtime}/system/ranges.c', '-o', exe, *DRIVER], check=True, env={**os.environ, 'TWK': args.twk})
            return exe

        def at_moment(exe, case):
            got = subprocess.run(limited(natively([exe, case]), 60), capture_output=True, text=True, errors='replace', timeout=600)
            not_killed(got.returncode, [exe, case])
            return None if (got.stdout, got.stderr, got.returncode) == ('ok\n', HELD_UP if case == 'call' else '', 0) else f'{got.returncode} {got.stdout}{got.stderr[:200] or 'says nothing'}'
        driver = build_driver('ranges')
        for case in MOMENTS:
            report(f'two ranges, 4 threads, {case}', at_moment(driver, case))
        for n, (name, pattern, replacement, case, says) in enumerate(MISTAKES_AT_MOMENTS):
            here = f'{folder}/moment_{n}'
            problem = copy_of_runtime(here, RANGES, pattern, replacement)
            if not problem:
                os.makedirs(f'{here}/system')
                shutil.copy(f'{HERE}/system/ranges.c', f'{here}/system')
                # The watcher asks for the end of a turn too, but only after 10 ms. On a busy machine that can come first.
                exe = build_driver(f'ranges_{n}', here)
                found = next(filter(None, (at_moment(exe, case) for _ in range(10))), None)
                problem = None if found and says in found else f'nobody notices it: {found}'
            report(f'mistake noticed: {name}', problem)

        # In the order of Wasm.
        check.BUILDS = {'O2': ['-O2', IN_ORDER, ONE], **({'check': [*check.BUILDS['check'], ONE]} if 'check' in check.BUILDS else {})}
        judged = argparse.Namespace(twk=args.twk, builds=list(check.BUILDS))
        for path, problems in zip(WITH_TASKS, pool.map(lambda f: check.judge(f, judged, folder), WITH_TASKS)):
            report(f'one range, {os.path.relpath(path, HERE)}', '\n  '.join(problems))

        def noticed(numbered):
            n, (environment, (_, file, pattern, replacement, case, count, *says)) = numbered
            here = f'{folder}/mistake_{n}'
            if problem := copy_of_runtime(here, file, pattern, replacement):
                return problem, ''
            exe = build(f'program {n}', BUILDS['one range'], here)
            found = problem_of(exe, case, count, environment)
            return (None if found and all(s in found for s in says) else f'nobody notices it: {found}'), found
        mistakes = [({}, m) for m in MISTAKES] + [(often(1), m) for m in WITH_THE_COLLECTOR]
        for (_, m), (problem, found) in zip(mistakes, pool.map(noticed, enumerate(mistakes))):
            report(f'mistake noticed: {m[0]} ({" ".join(str(found).split())[:90]})', problem)
    print(f'{failed} failed')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
