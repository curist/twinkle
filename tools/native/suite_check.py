#!/usr/bin/env python3
"""The tests of the compiler (boot/tests/main.tw) as a native program.

    tools/native/suite_check.py [--write]

Some tests run Wasm themselves, which a native program cannot do. Each of them is named in tests_that_run_wasm.txt, and
has to stop at exactly that. So no other test can be left out without anybody noticing, and none stays in the
list that does not have to. --write writes the list anew, for a look at what changed.

Once on one thread and once on all processors, where many tests run at the same time. And both again where each collection
fills the memory that it freed and checks all objects (tools/native/twinkle_heap.c).
"""
import argparse
import os
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

from check import HERE, IN_ORDER, ROOT, builder, limited, natively, not_killed

LIST = f'{HERE}/tests_that_run_wasm.txt'
HEAD = '# Tests of the compiler that run Wasm, and so cannot pass in a native program. See suite_check.py.\n'
IN_OWN_FOLDER = ['sh', '-c', 'export TWK_TEST_FOLDER=$(mktemp -d) && "$@"; code=$?; rm -rf "$TWK_TEST_FOLDER"; exit $code', 'sh']
BUILDS = {'one thread': [IN_ORDER], 'all processors': []}
RUNS_WASM = 'trap: a native program does not run Wasm'


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--twk', default=os.environ.get('TWK', f'{ROOT}/target/twk'))
    p.add_argument('--write', action='store_true')
    args = p.parse_args()
    # The tests read some variables themselves.
    clean = {k: v for k, v in os.environ.items() if not k.startswith('TWK_TEST')}
    failed = 0
    with tempfile.TemporaryDirectory() as folder:
        environment = {**clean, 'TWK': args.twk}
        subprocess.run([builder(args.twk), 'build', f'{ROOT}/boot/tests/main.tw', '--c-files', f'{folder}/c'], check=True, cwd=ROOT,
                       stdout=subprocess.DEVNULL, env=environment)
        for name, options in BUILDS.items():
            subprocess.run([f'{HERE}/build.sh', f'{folder}/c', '-o', f'{folder}/{name}', *options], check=True, cwd=ROOT, env=environment)

        def run_with(name, environment):
            # Not a variable of the environment, because a container gets only some of them.
            command = ['env', 'TWK_TEST_IN_TASKS=1', 'NO_COLOR=1', *IN_OWN_FOLDER, f'{folder}/{name}', '--verbose']
            done = subprocess.run(limited(natively(command), 1200), capture_output=True, text=True, errors='replace', cwd=ROOT,
                                  stdin=subprocess.DEVNULL, env={**clean, **environment})
            not_killed(done.returncode)
            return done

        # The tests make billions of objects, so there are thousands of collections without asking for more.
        modes = {f' on {name}{checked}': (name, environment) for checked, environment in (('', {}), (', each collection checked', {'TW_GC_CHECK': '1'}))
                 for name in BUILDS}
        # Two at a time, one of which has a single thread.
        with ThreadPoolExecutor(2) as pool:
            runs = list(pool.map(lambda x: run_with(*x), modes.values()))
        for mode, run in zip(modes, runs):
            total = re.search(r'^Ran (\d+) tests: (\d+) passed(?:, (\d+) failed)?$', run.stdout, re.M)
            if not total or run.returncode != 1 or run.stderr:
                print(f'FAILED the tests do not come to their end{mode}: exit code {run.returncode}\n{run.stdout[-2000:]}\n{run.stderr[-2000:]}')
                return 1
            failures = re.findall(r'^  x (.+)\n    -> (.*)', run.stdout, re.M)
            wasm = [name for name, message in failures if message == RUNS_WASM]
            if args.write:
                with open(LIST, 'w', encoding='utf-8') as f:
                    f.write(HEAD + ''.join(f'{name}\n' for name in wasm))
                args.write = False
            with open(LIST, encoding='utf-8') as f:
                listed = [line for line in f.read().split('\n') if line and not line.startswith('#')]
            problems = [f'{name}\n    {message}' for name, message in failures if message != RUNS_WASM]
            problems += [f'{name}\n    runs Wasm, but is not in {os.path.relpath(LIST, ROOT)}' for name in wasm if name not in listed]
            problems += [f'{name}\n    is in {os.path.relpath(LIST, ROOT)}, but does not run Wasm' for name in listed if name not in wasm]
            if len(failures) != int(total[3] or 0) or len(set(wasm)) != len(wasm):
                problems.append('not all failures are found in what the tests print, or two have the same name')
            for problem in problems:
                print(f'FAILED {problem}')
            print(f'{total[1]} tests{mode}: {total[2]} passed, {len(wasm)} need Wasm, {len(problems)} problems', flush=True)
            failed += len(problems)
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
