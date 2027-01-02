#!/usr/bin/env python3
"""`proc.exit` ends the whole program, whichever task calls it.

- system/exit.tw is the same on both backends. What each case of it prints is in system/exit.json. tools/checks/js/exit.test.mjs is
  about Wasm, and twk_test.test.mjs and twk_blocks.test.mjs there about `twk test`, for which `proc.exit(0)` is a failure.
  long_tests.test.mjs there is about the times of tests, which come the same way as how they ended.
- A `try` at the top level ends a program in the same way: top_level_try.test.mjs there, and trace_check.py for the native programs.
- parallel/leave.tw and on several threads: tasks that never end by themselves, and several calls at the same time. For
  these the build has -DTW_CHECK_ENDS, so that no call goes on before all are there.

Then mistakes in both runtimes. Each of them has to be noticed for the right reason.

    tools/checks/native/exit_check.py

Needs about one minute of processor time.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

from check import BUILDS, C_RUNTIME, HERE, ROOT, change_file, copy_of_runtime, jobs, limited, not_killed, often

LIMIT = 60
CASES, LEAVE = f'{HERE}/system/exit.tw', f'{HERE}/parallel/leave.tw'
with open(f'{HERE}/system/exit.json') as f:
    WANTED = {case: (want['output'], want['code']) for case, want in json.load(f).items()}
WANTED['all output'] = (''.join(f'{i} {9 * "0123456789"}\n' + (f'error {i}\n' if i % 1000 == 999 else '') for i in range(3000)) + 'no line break', 3)
THREADS = ['-O2', '-DTW_THREADS=8', '-DTW_CHECK_STOPS', '-DTW_CHECK_WAITS']
# How many tasks end the program at the same time, by the case.
MEETING = {'at the same time': 8, 'others print meanwhile': 4}
OTHERS = ['others compute', 'others make objects', 'others print']

# A name, the program and its case, the file, what is changed in it, and what the program then prints.
MISTAKES = [
    ('an exit is an error of the task', CASES, 'try_await', 'twinkle_host.h', r'  tw_exit\(\(int\)\(code & 255\)\);', '  tw_trap("an error");', r'^never: Err\("an error"\)$'),
    ('the exit code is that of any other end', CASES, 'try_await', 'twinkle_host.h', r'tw_exit\(\(int\)\(code & 255\)\)', 'tw_exit(0)', None),
    ('what was printed is lost', CASES, 'all output', 'twinkle.c', r'(tw_check_ends\(\);\n)  tw_flush_output\(\);\n', r'\1', None),
    ('every thread ends the program', LEAVE, 'at the same time', 'twinkle.c', r'if \(__atomic_compare_exchange_n\(&tw_ends, &nobody, me, [^;{]*\) \{', 'if ((tw_ends = me)) {',
     r'^internal: several threads end the program$'),
]
# The same for Wasm: a name, the test, the file, what is changed in it, and what the test then says.
MISTAKES_IN_JS = [
    ('an exit is an error of the task', 'exit: try_await', 'runtime.mjs', r'\n      runtime\.end\.reach\(exit\);', '', r'never: Err\("host\.exit\(3\)"\)'),
    ('a task still gets a turn', 'exit: a library that ended', 'runtime.mjs', r'\n    if \(end\.reached\) return;\n    const entry', '\n    const entry', r"never: it started\\nnever: it waited"),
    ('timers go on', 'exit: others wait outside', 'runtime.mjs', r'end\.onEnd\(\(\) => clearTimeout\(timer\)\)', '() => {}', 'still open: Timeout'),
    ('input goes on', 'exit: others wait outside', 'node_host.mjs', r'process\.stdin\.pause\(\);', '{}', 'still open: input'),
    ('connections stay open', 'exit: others wait outside', 'runtime.mjs', r'\n      runtime\.end\.onEnd\(\(\) => opened\.end\(\)\);', '', 'still open: .*TCP'),
    ('calls to other servers stay open', 'exit: a call to another server', 'runtime.mjs', r'\n        runtime\.end\.onEnd\(\(\) => opened\.end\(\)\);', '', 'still open: .*TCP'),
    ('the end of another program is awaited', 'exit: another program', 'node_host.mjs', r'child\.unref\(\);', '', 'still open: ProcessWrap'),
    ('the output of another program is awaited', 'exit: another program', 'node_host.mjs', r'\n      child\.stdout\?\.destroy\(\);', '', 'still open: PipeWrap'),
    ('a Wasm program goes on without the one that runs it', 'exit: a Wasm program', 'runtime.mjs', r', runBy: end \}\)', ' })', 'still open: .*TCP'),
    ('a library goes on after its end', 'exit: a library without tasks', 'runtime.mjs', r'\n        end\.check\(\);\n        // The host calls', '\n        // The host calls',
     'Missing expected exception'),
    ('a callback of the host hides it', 'exit: in a library', 'runtime.mjs', r'(const result = jsFn\(\.\.\.jsArgs\);)\n        end\.check\(\);', r'\1', 'Missing expected exception'),
    ('a function of the host hides it', 'exit: in a library', 'runtime.mjs', r'\n        library\.end\.check\(\);', '', 'Missing expected exception'),
    ('nobody is told that a library ended', 'exit: a task of a library', 'runtime.mjs', r'\n      if \(s\.loaded && err === end\.exit\) Promise\.reject\(err\);', '', r"output: ''"),
    ('an exit is a success of the tests', 'twk test: exit 0', 'runtime.mjs', r' \|\| isSuccess\)', ')', '1 test: 1 passed'),
    ('only 0 is a success', 'twk test: exit 256', 'runtime.mjs', r'BigInt\.asUintN\(8, code\)', 'code', "did not match .*Input:\\s+''"),
    ('every exit of a test is wrong', 'twk test: any other code', 'runtime.mjs', r'\(test !== WHOLE_PROGRAM \|\| isSuccess\)', 'true', r'proc\.exit\(3\) ended the test program'),
    ('an exit is an error of the test that calls it', 'twk test: in a task', 'runtime.mjs', r'\n      runtime\.end\.reach\(exit\);', '', 'goes on with'),
    ('every program is a test', 'twk run: exit 0', 'runtime.mjs', r'testRun = null', 'testRun = { test: -1 }', r'proc\.exit\(0\) ended the test program'),
    ('what a test starts is a test', 'twk test: a program that a test runs', 'runtime.mjs', r'(rendererWasm: runtime\.rendererWasm,)', r'\1 testRun: runtime.testRun,',
     r'proc\.exit\(0\) ended the test program'),
    ('the host is older', 'twk test: all tests right', 'runtime.mjs', r'\n    test_program: ', '\n    older_program: ', 'twinkle_runtime\\.test_program'),
    ('the programs report their numbers themselves', 'twk test: all tests right', 'runtime.mjs', r'(counts = `.*;)\n      return 1;', r'\1\n      return 0;', 'Ran 3 tests'),
    ('an exit from a test block can go unnoticed', 'twk test: each way to fail', 'runtime.mjs', r'test !== WHOLE_PROGRAM \|\| isSuccess', 'isSuccess', r'proc\.exit\(3\)'),
    ('a failed `try` does not count', 'twk test: each way to fail', 'runtime.mjs', r'if \(!failure\) return;', 'return;', r'\.\.\.xxxxxxxx\.\.'),
    ('a program goes on after a failed `try`', 'top-level try: a value', 'runtime.mjs', r'if \(!failure\) return;', 'return;', r"actual: ''"),
    ('an exit in a `defer` hides a failed `try`', 'top-level try: in a host that runs the program, an exit', 'runtime.mjs', r'\n      endAfterTry\(runtime\);', '', r"actual: ''"),
    ('an error in a `defer` hides a failed `try`', 'top-level try: an error in a defer', 'runtime.mjs', r'return this\.failedTry \?\? ', 'return ', 'an error in a defer'),
    ('a library is loaded after a failed `try`', 'top-level try: a library', 'runtime.mjs', r'if \(!failure\) return;', 'return;', 'Missing expected rejection'),
    ('what a test printed is lost', 'twk test: each way to fail', 'runtime.mjs', r'else printed\.push\(bytes\);', '', 'cleaned up'),
    ('a full memory is no reason', 'twk test: each way to fail', 'test_process.mjs', r'/out of memory/i\.test\(said\)', 'false', 'the process of the test ended with'),
    ('nobody knows how long a test took', 'twk test: a test block that waits', 'test_process.mjs', r'\(performance\.now\(\) - started\)', '0', r'passed\\n.,\n.*undefined'),
    ('a test that waits seems to work', 'twk test: a test block that waits', 'test_process.mjs', r'user \+ system', '1e9', 'worked'),
    ('what a program says about times is lost', 'twk test: the failures come first', 'runtime.mjs', r'(testRun\.times = ).*;', r'\1"";', 'the test is not in the list'),
    ('nobody says which test was interrupted', 'twk test: who interrupts', 'test_process.mjs', r'finish\(resolve, \{ interrupted: .* \}\);', 'process.exit(signal === "SIGINT" ? 130 : 143);', r"actual: 'x'"),
]


def meeting(case):
    """The options for a case of leave.tw in which several tasks end the program."""
    return [*THREADS, f'-DTW_CHECK_ENDS={MEETING[case]}']


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--twk', default=os.environ.get('TWK', f'{ROOT}/target/twk'))
    p.add_argument('--times', type=int, default=20, help='runs of each case on several threads')
    args = p.parse_args()
    failed = 0

    def report(name, problem):
        nonlocal failed
        failed += bool(problem)
        print(f'{"FAILED" if problem else "ok":7}{name}' + (f'\n    {problem}' if problem else ''), flush=True)

    with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(jobs(4)) as pool:
        def build(name, source, options, runtime=C_RUNTIME):
            exe = f'{folder}/{name}'
            subprocess.run([f'{runtime}/build.sh', source, '-o', exe, *options], check=True, env={**os.environ, 'TWK': args.twk})
            return exe

        def run(command, environment={}):
            """What it prints, to both places in order, and its exit code. Its input stays open, and nobody writes to it."""
            # Both places are one before the program runs, so their order is kept.
            whole = limited(['/bin/sh', '-c', 'exec "$0" "$@" 2>&1', *command], LIMIT)
            reads, stays_open = os.pipe()
            try:
                done = subprocess.run(whole, stdin=reads, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors='replace',
                                      timeout=10 * LIMIT, env={**os.environ, 'NO_COLOR': '1', 'TW_HEAP_MB': '1000', **environment})
            finally:
                os.close(reads)
                os.close(stays_open)
            not_killed(done.returncode, command)
            return done.stdout, done.returncode

        def differs(got, want):
            return None if got == want else f'{got[0][-500:]!r} and {got[1]}, wanted {want[0][-500:]!r} and {want[1]}'

        def problem_of(case, got):
            """For leave.tw, where some of the output depends on who is faster."""
            output, code = got
            lines = output.splitlines()
            if case in MEETING:
                ends = {f'task {i}': 10 + i for i in range(MEETING[case])}
                printed = [line for line in lines if not re.fullmatch('line of [0-3]', line)]
                right = code in ends.values() and sorted(printed) == sorted(ends) and output.endswith('\n') and (case == 'others print meanwhile' or printed == lines)
            elif case == 'others print':
                right = code == 3 and lines.count('before') == 1 and all(re.fullmatch('before|line of [0-4]', line) for line in lines) and output.endswith('\n')
            else:
                right = got == ('before\n', 3)
            return None if right else f'{output[-500:]!r} and {code}'

        builds = {**{how: [*BUILDS[how]] for how in ('O2', 'check') if how in BUILDS}, 'as many threads as a program has': ['-O2'], '8 threads': THREADS}
        programs = dict(zip(builds, pool.map(lambda how: build(how.replace(' ', '_'), CASES, builds[how]), builds)))
        runs = [(how, case) for how in builds for case in WANTED]
        for (how, case), got in zip(runs, pool.map(lambda r: run([programs[r[0]], r[1]]), runs)):
            report(f'{how}, {case}', differs(got, WANTED[case]))

        leave = build('leave', LEAVE, THREADS)
        runs = [(case, leave, environment) for case in OTHERS for environment in ({}, often('range'))]
        runs += [(case, build(f'meet_{count}', LEAVE, meeting(case)), {}) for case, count in MEETING.items()]
        for case, exe, environment in runs:
            found = pool.map(lambda _: problem_of(case, run([exe, case], environment)), range(args.times))
            report(f'8 threads{", often checked" if environment else ""}, {case}', next(filter(None, found), None))

        def noticed(numbered):
            n, (name, source, case, file, pattern, replacement, says) = numbered
            here = f'{folder}/mistake_{n}'
            if problem := copy_of_runtime(here, file, pattern, replacement):
                return problem
            got = run([build(f'mistake_{n}_program', source, meeting(case) if source == LEAVE else BUILDS['O0'], here), case])
            if says:
                return None if re.search(says, got[0], re.M) else f'nobody notices it: {got}'
            return None if differs(got, WANTED[case]) else 'nobody notices it'
        for (name, *_), problem in zip(MISTAKES, pool.map(noticed, enumerate(MISTAKES))):
            report(f'mistake noticed: {name}', problem)

        def noticed_in_js(numbered):
            n, (name, test, file, pattern, replacement, says) = numbered
            root = f'{folder}/js_{n}'
            runtime = f'{root}/src/runtime/js'
            checks = f'{root}/tools/checks/js'
            os.makedirs(f'{root}/tools/checks', exist_ok=True)
            shutil.copytree(f'{ROOT}/src/runtime/js', runtime)
            shutil.copytree(f'{ROOT}/tools/checks/js', checks)
            os.symlink(HERE, f'{root}/tools/checks/native')
            if problem := change_file(runtime, file, pattern, replacement):
                return problem
            done = subprocess.run(limited(['node', '--test', '--test-name-pattern', test, f'{checks}/exit.test.mjs', f'{checks}/twk_test.test.mjs',
                                          f'{checks}/twk_blocks.test.mjs', f'{checks}/top_level_try.test.mjs', f'{checks}/long_tests.test.mjs'], LIMIT), capture_output=True,
                                  text=True, env={**os.environ, **{name: os.path.realpath(f'{ROOT}/target/{file}') for name, file in (('BOOT_WASM', 'boot.wasm'), ('RENDERER_WASM', 'renderer.wasm'))}},
                                  timeout=10 * LIMIT)
            not_killed(done.returncode, ['node', test])
            if 'did not end' in done.stdout:
                return f'it reaches a limit of time:\n{done.stdout}'
            return None if done.returncode and re.search(says, done.stdout) else f'nobody notices it:\n{done.stdout}{done.stderr}'
        if shutil.which('node'):
            for (name, *_), problem in zip(MISTAKES_IN_JS, pool.map(noticed_in_js, enumerate(MISTAKES_IN_JS))):
                report(f'mistake noticed on Wasm: {name}', problem)
        else:
            print('there is no node, so nobody looks at mistakes on Wasm')
    print(f'{failed} failed')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
