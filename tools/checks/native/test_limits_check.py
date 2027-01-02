#!/usr/bin/env python3
"""The limits of a test block, and what a test that reaches one says about where it hangs (twinkle_test_limits.c, twinkle_where.c).

    tools/checks/native/test_limits_check.py [--twk TWK]

The tests in the folder `hanging` never end. Here the runtime is built with limits that are soon reached, so nobody waits for 60 s. Each test has to say exactly what it does, with the
lines of its calls, and the others go on.

- works.tw uses the processor: loops and calls in the test and in a task, and other programs. The limit is that of processor time, so it does not matter what else the machine does.
- waits.tw waits: for a time, other tasks, and for what is outside. Once more with so few stacks that they are copied aside, and with the checks for threads.
- stuck.tw hangs with a lock of the runtime, or stands still. It says what it can, and ends in any case. Only through the C compiler, since it takes the locks in C.

From memory, where machine_code/start_tests.tw stands for `twk`, and through the C compiler. Then mistakes in the runtime, each of which has to be noticed for the right reason. None of them makes a test
wait for ever.
"""
import argparse
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile

from check import C_RUNTIME, HERE, ROOT, change_file, copy_of_runtime, limited, runs_images, not_killed

LIMIT = 120
NEVER = 1000000000
OF_C = '\nextern "c" unused from "math.h" {\n  fn cos(x: Float) Float\n}\nof_c := if 1 > 2 { unused.cos(0.0) } else { 0.0 }\n'

WORKS = {'WORK_MS': 1000, 'CLOCK_MS': NEVER}
# Far more than a test needs to get to where it waits.
WAITS = {'WORK_MS': NEVER, 'CLOCK_MS': 3000}
STUCK = {'WORK_MS': 1000, 'CLOCK_MS': 8000, 'SAYS_S': 3}

# What each test says behind its first line, with N for seconds that depend on when it is asked.
SAYS = {
    'a loop': ['the test works', '  at spin (works.tw:7:7)', '  at test "a loop" (works.tw:23:11)'],
    'calls': ['the test works', '  at turns (works.tw:14:6)', '  at test "calls" (works.tw:27:11)'],
    'a loop in a task, while another one waits for it': [
        'the test waits for task 1', '  at test "a loop in a task, while another one waits for it" (works.tw:32:11)', '',
        'task 1 works', '  at spin (works.tw:7:7)', '  at <closure> (works.tw:31:29)'],
    'only for a time': ['the test sleeps for N s more', '  at test "only for a time" (waits.tw:21:3)'],
    'for each other': [
        'the test waits for task 1', '  at test "for each other" (waits.tw:38:8)', '',
        '100 tasks wait to receive from a channel', '  at <closure> (waits.tw:29:14)', '',
        'task 101 waits to send into a channel', '  at <closure> (waits.tw:34:10)', '',
        'task 102 sleeps for N s more', '  at deep (waits.tw:12:5)', '  at <closure> (waits.tw:37:26)'],
    'for what is outside': [
        'the test waits for a program that it has started', '  at test "for what is outside" (waits.tw:61:8)', '',
        'task 2 is in a call of C or of the system', '  at <closure> (waits.tw:58:10)', '',
        'task 1 waits for a connection', '  at <closure> (waits.tw:54:10)'],
    'with the lock of the heap': [
        'the test works', '  at test "with the lock of the heap" (stuck.tw:20:3)', '', 'The program collects memory, and does not end that.'],
    'with the lock of the scheduler': [
        'the test works', '  at test "with the lock of the scheduler" (stuck.tw:24:3)', '',
        'The tasks that wait are not known: the scheduler does something, and does not end that.'],
    'with the lock of the output': ['the test works', '  at test "with the lock of the output" (stuck.tw:29:3)'],
    'with the lock of malloc': ['the test works', '  at test "with the lock of malloc" (stuck.tw:33:3)'],
    'in a loop that nobody can ask': ['the test works', '', 'The program collects memory, and does not end that.'],
    'stands still as a whole': ['It did not say where it was.'],
}
# What is the same each time of the tests that are somewhere else each time, or have much to say.
PARTS = {
    # Mostly it waits for one, and sometimes it is about to start the next.
    'other programs': r'the test .*\n  at test "other programs" \(works\.tw:38:10\)$',
    'a full memory again and again': r'the test works\n(  at .*\n)*  at test "a full memory again and again" \(works\.tw:\d+:\d+\)$',
    'in many places': r'the test sleeps for N s more\n(.+\n)+\ntask 1 sleeps for N s more\n(.*\n)*task 19 sleeps for N s more\n(.+\n)+\nAnd 11 more tasks in other places\.$',
}
WORKED = r'error: stopped after 1 s of work'
WAITED = r'error: stopped after 3 s\. It worked for \d+ ms, and waited the rest of the time'
FIRST = {'works.tw': WORKED, 'waits.tw': WAITED, 'stuck.tw': f'(?:{WORKED}|error: stopped after 8 s.*)'}

# An error while a task is in a call of C. Its calls are found in the same way as those of a test that hangs there. The runtime is changed to make one.
IN_CALL = '''use @std.fs

fn read() {
  println(fs.read_text("twinkle.toml"))
}

test "an error in a call" {
  read()
  println("never")
}
'''
DIES_IN_CALL = 'twinkle_host.h', r'(static int tw_read_file\(.*\{\n)', r'\1  if (!tw_report.message) tw_die("no more of this"); // Only while no error is shown: who shows one reads the source too.\n'
CALLS_BELOW = ['at read (in_call.tw:4:11)', 'at test "an error in a call" (in_call.tw:8:3)']

WHERE, LIMITS, TESTS, OUTPUT, TRACE = 'twinkle_where.c', 'twinkle_test_limits.c', 'twinkle_tests.c', 'twinkle_output.c', 'twinkle_trace.c'
SILENT = r'It did not say where it was'
# A name, the file of tests, the file of the runtime, what is changed in it, and what is noticed. Those with stuck.tw go through the C compiler.
MISTAKES = [
    ('nobody asks the threads to stand still', 'works.tw', WHERE, r'->asked, TW_STAND_STILL, ', '->asked, 0, ', r'(a loop.*|calls): (?!.*at (spin|turns) )'),
    ('each task is listed alone', 'waits.tw', WHERE, r'if \(!p->number \|\| !is_same\(p, new\)\) continue;', 'continue;', 'for each other: .*task 2 waits to receive'),
    ('nobody says how many are left out', 'waits.tw', WHERE, r'  else places->left_out\+\+;\n', '', 'in many places: '),
    ('a task that waits for a time seems to wait for a connection', 'waits.tw', 'twinkle_wait.c', r'if \(!w->source \|\| w->rests\) return TW_A_TIME;', 'if (!w->source) return TW_A_CONNECTION;',
     'only for a time: .*waits for a connection'),
    ('the function that stopped is left out', 'with C', TRACE, r'  if \(trace->count < MOST\) trace->at\[trace->count\+\+\] = .*\n', '', r'for what is outside: .*of the system\n\n'),
    ('the same for an error in a call', 'in a call', TRACE, r'  if \(trace->count < MOST\) trace->at\[trace->count\+\+\] = .*\n', '', 'an error in a call: '),
    ('a stack that was copied aside is read where it was', 'few stacks', WHERE, r'copy \? copy - \(char \*\)t->place : 0', '0', 'for each other: '),
    ('what other programs work does not count', 'works.tw', LIMITS, r' \+ worked_by\(RUSAGE_CHILDREN\)', '', r'other programs: .*stopped after 20 s'),
    ('the programs of a test stay', 'waits.tw', TESTS, r'(    // Nobody waits for what it has started\.\n)    kill\(-r->process, SIGKILL\);\n', r'\1', 'a program is left behind$'),
    ('no signal interrupts a thread', 'stuck.tw', WHERE, r'    pthread_kill\(t->system, SIGURG\);\n', '', r'with the lock of malloc: error: stopped after 1 s of work\n\nthe test works(\n\w|$)'),
    ('who asks waits for the lock of the heap', 'stuck.tw', WHERE, r'pthread_mutex_trylock\(&tw_heap_lock\)', 'pthread_mutex_lock(&tw_heap_lock)', f'with the lock of the heap: .*{SILENT}'),
    ('who asks waits for the lock of the scheduler', 'stuck.tw', WHERE, r'pthread_mutex_trylock\(&tw_tasks\.lock\)', 'pthread_mutex_lock(&tw_tasks.lock)', f'with the lock of the scheduler: .*{SILENT}'),
    ('who ends the test waits for the lock of the output', 'stuck.tw', OUTPUT, r'for \(; ftrylockfile\(stdout\); ms--\)', 'for (; flockfile(stdout), false; ms--)', f'with the lock of the output: .*{SILENT}'),
]


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--twk', default=os.path.abspath(os.environ.get('TWK', f'{ROOT}/target/twk')))
    p.add_argument('--from-memory', action='store_true', help='nothing that goes through the C compiler')
    args = p.parse_args()
    failed = 0

    def report(name, problem):
        nonlocal failed
        failed += bool(problem)
        print(f'{"FAILED" if problem else "ok":7}{name}' + (f'\n    {problem}' if problem else ''), flush=True)

    with tempfile.TemporaryDirectory() as work:
        work = os.path.realpath(work)
        store = os.environ.get('NATIVE_STORE', f'{work}/store')
        environment = {**os.environ, 'NO_COLOR': '1', 'TWK_TEST_FILTER': '', 'TWK_TEST_REPORT': '', 'TWINKLE_STORE': store}
        # So that a program which a test has left behind can be found, and is one of ours.
        long = random.randrange(10 ** 8, 10 ** 9)

        def project(name, with_c):
            folder = f'{work}/{name}'
            shutil.copytree(f'{HERE}/hanging', folder)
            for file in ('works.tw', 'waits.tw'):
                with open(f'{folder}/{file}') as f:
                    text = f.read().replace('long := 1000000000', f'long := {long}')
                with open(f'{folder}/{file}', 'w') as f:
                    f.write(text + (OF_C if with_c else ''))
            if with_c:
                with open(f'{folder}/twinkle.toml', 'a') as f:
                    f.write('\n[c]\nfiles = ["native/stuck.c"]\n')
            os.mkfifo(f'{folder}/pipe')
            return folder

        def left_behind():
            """Programs that the tests have started and that still run. They are ended here."""
            ps = subprocess.run(['ps', '-axo', 'pid=,command='], capture_output=True, text=True, check=True).stdout
            found = [int(line.split()[0]) for line in ps.splitlines() if line.split()[1:] == ['sleep', str(long)]]
            for process in found:
                os.kill(process, 9)
            return bool(found)

        def wrong(file, tests, names):
            """What is wrong in the reports of the tests, from their names, whether they passed, and the reports."""
            if sorted(tests) != sorted(names):
                return f'the tests are {sorted(tests)}'
            problems = []
            for name, (is_right, text) in tests.items():
                text = re.sub(r'\d+ s more', 'N s more', text.strip('\n'))
                if name == 'right':
                    if not is_right:
                        problems.append(f'right: {text}')
                    continue
                first, _, rest = text.partition('\n\n')
                says = '\n'.join(SAYS[name]) == rest if name in SAYS else re.match(PARTS[name], rest)
                if is_right or not says or not re.fullmatch(FIRST[file], first):
                    problems.append(f'{name}: {text}')
            if left_behind():
                problems.append('a program is left behind')
            return '\n'.join(problems)

        def names_in(file):
            with open(f'{HERE}/hanging/{file}') as f:
                return re.findall(r'^test "(.*)"', f.read(), re.M)

        # ── From memory ──

        def start(runtime, limits, *options):
            exe = f'{work}/start'
            flags = [f'-DTW_TEST_{name}={value}' for name, value in limits.items()]
            built = subprocess.run([f'{runtime}/build.sh', f'{work}/start_c', '-o', exe, *flags, *options], capture_output=True, text=True,
                                   env={**os.environ, 'TWK': args.twk, 'NATIVE_STORE': store})
            if built.returncode:
                raise RuntimeError(f'does not build: {built.stderr[:3000]}')
            return exe

        def from_memory(exe, file, folder):
            p = subprocess.run(limited([exe, f'{work}/{file}.image'], LIMIT), cwd=folder, capture_output=True, text=True, stdin=subprocess.DEVNULL, env=environment)
            not_killed(p.returncode, [exe, file])
            names = names_in(file)
            parts = re.split(r'^── (\d+) (\d+)\n', p.stdout, flags=re.M)
            tests = {names[int(number)]: (code == '0', re.sub(r'^before\n', '', text).split('\nend: ')[0]) for number, code, text in zip(parts[1::3], parts[2::3], parts[3::3])}
            return wrong(file, tests, names) or (p.stderr and f'writes to stderr: {p.stderr}')

        # ── Through the C compiler ──

        def through_c(runtime, file, limits, folder):
            for name, value in limits.items():
                if problem := change_file(runtime, 'twinkle_test_limits.h', rf'(#define TW_TEST_{name}) \d+', rf'\1 {value}'):
                    return problem
            p = subprocess.run(limited([native, 'test', file, '--verbose'], LIMIT), cwd=folder, capture_output=True, text=True, stdin=subprocess.DEVNULL,
                               env={**environment, 'TWINKLE_C_RUNTIME': runtime})
            not_killed(p.returncode, ['twk', 'test', file])
            parts = re.split(r'^  ([✓✗]) (.*)\n', re.sub(r'^(Took long:\n( .*\n)*)?Ran .*\n\Z', '', p.stdout, flags=re.M), flags=re.M)
            tests = {name: (mark == '✓', re.sub('^    ', '', text, flags=re.M).split('\nprinted:\n')[0]) for mark, name, text in zip(parts[1::3], parts[2::3], parts[3::3])}
            listed = re.search(r'^Took long:\n(?: .*\n)*', p.stdout, re.M)
            if listed and re.search(r'test "(?!right)', listed[0]):
                return f'the limit counts as the time of a test: {listed[0]}'
            return wrong(file, tests, names_in(file)) or ('' if p.returncode == 1 else f'ends with {p.returncode}: {p.stderr}')

        def error_in_call(runtime, folder):
            if problem := change_file(runtime, *DIES_IN_CALL):
                return problem
            with open(f'{folder}/in_call.tw', 'w') as f:
                f.write(IN_CALL + OF_C)
            p = subprocess.run(limited([args.twk, 'test', 'in_call.tw'], LIMIT), cwd=folder, capture_output=True, text=True, stdin=subprocess.DEVNULL,
                               env={**environment, 'TWINKLE_C_RUNTIME': runtime})
            calls = [line.strip() for line in p.stdout.split('\n') if line.startswith('      at ')]
            return '' if 'error: no more of this\n' in p.stdout and calls == CALLS_BELOW else f'an error in a call: {p.stdout}{p.stderr}'

        folder = project('memory', False)
        by_hand = runs_images()
        if by_hand:
            print('── from memory')
            # Only the runtime and its limits change between these builds.
            subprocess.run([args.twk, 'build', f'{HERE}/machine_code/start_tests.tw', '--c-files', f'{work}/start_c'],
                           check=True, stdout=subprocess.DEVNULL)
            for file in ('works.tw', 'waits.tw'):
                made = subprocess.run([args.twk, 'run', f'{ROOT}/src/tests/make_whole_program.tw', '--', file, f'{work}/{file}', 'tests'], cwd=folder, capture_output=True, text=True)
                if made.returncode:
                    raise RuntimeError(made.stdout + made.stderr)
            report('tests that work', from_memory(start(C_RUNTIME, WORKS), 'works.tw', folder))
            report('tests that wait', from_memory(start(C_RUNTIME, WAITS), 'waits.tw', folder))
            report('few stacks, with checks', from_memory(start(C_RUNTIME, WAITS, '-DTW_RANGES=1', '-DTW_CHECK_STOPS', '-DTW_CHECK_WAITS'), 'waits.tw', folder))
        native = None
        if not args.from_memory:
            print('── through the C compiler')
            native = args.twk
            with_c = project('with_c', True)
            for file, limits in {'works.tw': WORKS, 'waits.tw': WAITS, 'stuck.tw': STUCK}.items():
                runtime = f'{work}/runtime_{file}'
                copy_of_runtime(runtime)
                report(file, through_c(runtime, file, limits, with_c))
            runtime = f'{work}/runtime_in_call'
            copy_of_runtime(runtime)
            report('an error in a call', error_in_call(runtime, with_c))

        for i, (name, which, file, pattern, replacement, notices) in enumerate(MISTAKES):
            if not (native if which in ('stuck.tw', 'with C', 'in a call') else by_hand):
                continue
            runtime = f'{work}/mistake_{i}'
            found = copy_of_runtime(runtime, file, pattern, replacement)
            if found:
                report(f'noticed: {name}', found)
                continue
            if which == 'stuck.tw':
                found = through_c(runtime, which, STUCK, with_c)
            elif which == 'in a call':
                found = error_in_call(runtime, with_c)
            elif which == 'with C':
                found = through_c(runtime, 'waits.tw', WAITS, with_c)
            else:
                limits = WORKS if which == 'works.tw' else WAITS
                # So that this one has an end as well.
                limits = {**limits, 'CLOCK_MS': 20000} if 'other programs' in notices else limits
                options = ['-DTW_RANGES=1'] if which == 'few stacks' else []
                found = from_memory(start(runtime, limits, *options), 'waits.tw' if which == 'few stacks' else which, folder)
            report(f'noticed: {name}', '' if re.search(notices, found, re.S) else f'nobody notices it: {found}')
    print(f'{failed} failed')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
