#!/usr/bin/env python3
"""The tests of the compiler as native programs: the suites of src/tests/main.tw, and the test blocks of src with the native `twk test`.

    tools/checks/native/suite_check.py [--write]

A test that runs a program does so from memory, by our own machine code. A few are about Wasm itself, or call functions of JavaScript, which a native
program cannot do. Each of them is named in tests_that_run_wasm.txt, and has to stop at exactly that. So no other test can be left out without anybody
noticing, and none stays in the list that does not have to. --write writes the list anew, for a look at what changed.
On a system that cannot run programs from memory, the tests that need it stop with a message that only such a system gives.

Once on one thread and once on all processors, where many tests run at the same time. And both again where each collection
fills the memory that it freed and checks all objects (src/runtime/c/twinkle_heap.c). `twk test` decides itself how many blocks run at the same time,
so they run once without and once with that check.

Files, programs and connections are open beside each other here as nowhere else, so these programs know who has each number of a file
(system/numbers.h). They also write down why connections broke, which a failure then shows.

With one thread a turn never ends because of the time, and each step of a test can wait for a long step of all others. macOS forgets a
connection 60 s after one side has closed it, and the other side gets an error in place of the end. A server of `@std.http` closes one whose client
says nothing for 30 s. So whoever has connections runs alone.
"""
import argparse
import contextlib
import glob
import io
import os
import re
import subprocess
import sys
import tempfile
import uuid
from concurrent.futures import ThreadPoolExecutor

from check import C_RUNTIME, HERE, IN_ORDER, ROOT, included, limited, runs_images, not_killed

LIST = f'{HERE}/tests_that_run_wasm.txt'
HEAD = '# Tests of the compiler that are about Wasm or JavaScript, and so cannot pass in a native program. See suite_check.py.\n'
BUILDS = {'one thread': [IN_ORDER, *included('numbers.h')], 'all processors': included('numbers.h')}
CONNECTS = re.compile(r'\b(?:net\.(?:listen|connect)|http\.start)\(')
# Without and with a check of all objects in each collection.
CHECKED = {'': {}, ', each collection checked': {'TW_GC_CHECK': '1'}}
# How a test starts to say that it needs Wasm or JavaScript.
DOES_NOT = 'a native program does not run Wasm', 'no host function `'
NOT_HERE = 'this system does not run programs from memory'


def files_with_blocks(folder):
    """Those that `twk test` finds there. It would also run src/tests/main.tw if it were asked for the folder."""
    for at, folders, files in os.walk(folder):
        folders[:] = sorted(f for f in folders if not os.path.exists(f'{at}/{f}/twinkle.toml'))
        for file in sorted(f for f in files if f.endswith('.tw')):
            with open(f'{at}/{file}', encoding='utf-8') as f:
                if re.search(r'^test "', f.read(), re.M):
                    yield os.path.relpath(f'{at}/{file}', ROOT)


def blocks_that_failed(twk, environment):
    """How many test blocks there are, and the name of each that failed, `FILE: NAME`, with the first line of its report."""
    done = subprocess.run(limited([twk, 'test', '--verbose', *files_with_blocks(f'{ROOT}/src')], 1200), capture_output=True, text=True, errors='replace', cwd=ROOT,
                          stdin=subprocess.DEVNULL, env={**environment, 'NO_COLOR': '1'})
    not_killed(done.returncode)
    total = re.search(r'^Ran (\d+) tests?: \d+ passed(?:, (\d+) failed)?$', done.stdout, re.M)
    if not total:
        raise RuntimeError(f'the test blocks do not come to their end: {done.stdout[-2000:]}{done.stderr[-2000:]}')
    failed, file = [], ''
    for heading, name, message in re.findall(r'^── (.*) ──$|^  ✗ (.*)\n    (?:error: )?(.*)', done.stdout, re.M):
        if heading:
            file = heading
        else:
            failed.append((f'{file}: {name}', message))
    if len(failed) != int(total[2] or 0):
        raise RuntimeError(f'not all failures are found in what the test blocks print: {done.stdout[-2000:]}')
    return int(total[1]), failed


def listed():
    with open(LIST, encoding='utf-8') as f:
        return [line for line in f.read().split('\n') if line and not line.startswith('#')]


def is_block(name):
    return re.match(r'\S+\.tw: ', name)


def needs_wasm(message):
    return message.removeprefix('trap: ').startswith(DOES_NOT)


def judge(what, total, failures, listed, runs_images):
    """Prints what is wrong with these failures, and gives how many that are."""
    list_name = os.path.relpath(LIST, ROOT)
    wasm = [name for name, message in failures if needs_wasm(message)]
    not_here = [name for name, message in failures if not runs_images and message.removeprefix('trap: ') == NOT_HERE]
    # On such a system a test can stop there before it comes to Wasm.
    listed = [name for name in listed if name not in not_here]
    problems = [f'{name}\n    {message}' for name, message in failures if name not in wasm and name not in not_here]
    problems += [f'{name}\n    runs Wasm, but is not in {list_name}' for name in wasm if name not in listed]
    problems += [f'{name}\n    is in {list_name}, but does not run Wasm' for name in listed if name not in wasm]
    if len(set(wasm)) != len(wasm):
        problems.append('two tests have the same name')
    for problem in problems:
        print(f'FAILED {problem}')
    print(f'{total} tests{what}: {total - len(failures)} passed, {len(wasm)} need Wasm, '
          + (f'{len(not_here)} cannot run their programs on this system, ' if not_here else '') + f'{len(problems)} problems', flush=True)
    return len(problems)


def judge_is_right():
    """Each kind of problem counts once, and nothing else does."""
    wasm, host, other = f'trap: {DOES_NOT[0]}', f'{DOES_NOT[1]}Math.f`', 'expected true, got false'
    for failures, listed, runs_images, problems in [
        ([('a', wasm), ('b', host)], ['a', 'b'], True, 0),
        ([('a', other)], [], True, 1),
        ([('a', wasm)], [], True, 1),
        ([('a', host)], [], True, 1),
        ([], ['a'], True, 1),
        ([('a', wasm), ('a', wasm)], ['a'], True, 1),
        ([('a', f'trap: {NOT_HERE}')], [], False, 0),
        ([('a', f'trap: {NOT_HERE}')], ['a'], False, 0),
        ([('a', f'trap: {NOT_HERE}')], [], True, 1),
    ]:
        with contextlib.redirect_stdout(io.StringIO()) as out:
            found = judge('', 9, failures, listed, runs_images)
        assert found == problems, (failures, listed, runs_images, out.getvalue())


def connected_beside_others(main):
    """The suites with connections that do not run alone, by the text of src/tests/main.tw."""
    with_connections = {os.path.basename(path)[:-3] for path in glob.glob(f'{ROOT}/src/tests/suites/*.tw') if CONNECTS.search(read(path))}
    alone = re.search(r'^alone := \[(.*?)^\]', main, re.M | re.S)
    return sorted(with_connections - set(re.findall(r'(\w+)\.suite\(\)', alone[1])))


def read(path):
    with open(path, encoding='utf-8') as f:
        return f.read()


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--twk', default=os.environ.get('TWK', f'{ROOT}/target/twk'))
    mode = p.add_mutually_exclusive_group()
    mode.add_argument('--write', action='store_true')
    mode.add_argument('--only', choices=['blocks', 'checked-blocks', 'suites'])
    args = p.parse_args()
    judge_is_right()
    # The tests read some variables themselves.
    clean = {k: v for k, v in os.environ.items() if not k.startswith('TWK_TEST')}
    tests = read(f'{ROOT}/src/tests/main.tw')
    if beside := connected_beside_others(tests):
        print(f'FAILED these have connections and do not run alone: {", ".join(beside)}')
        return 1
    if connected_beside_others(tests.replace('  stdlib_net_suite.suite(),\n', '')) != ['stdlib_net_suite']:
        print('FAILED nobody notices a suite with connections that does not run alone')
        return 1
    failed = 0
    images = runs_images()
    blocks = {}
    for checked, more in CHECKED.items():
        group = 'checked-blocks' if more else 'blocks'
        if args.only and args.only != group:
            continue
        mode = f' in blocks{checked}'
        found = blocks_that_failed(args.twk, {**clean, **more})
        if args.only:
            return int(bool(judge(mode, *found, [name for name in listed() if is_block(name)], images)))
        blocks[mode] = found
    with tempfile.TemporaryDirectory() as folder:
        environment = {**clean, 'TWK': args.twk}
        subprocess.run([args.twk, 'build', f'{ROOT}/src/tests/main.tw', '--c-files', f'{folder}/c'], check=True, cwd=ROOT,
                       stdout=subprocess.DEVNULL, env=environment)
        for name, options in BUILDS.items():
            subprocess.run([f'{C_RUNTIME}/build.sh', f'{folder}/c', '-o', f'{folder}/{name}', *options], check=True, cwd=ROOT, env=environment)

        def run_with(name, environment):
            broken = f'{folder}/{uuid.uuid4()}'
            command = ['env', f'TW_SHOW_BROKEN={broken}', 'NO_COLOR=1', f'{folder}/{name}', '--verbose']
            done = subprocess.run(limited(command, 1200), capture_output=True, text=True, errors='replace', cwd=ROOT,
                                  stdin=subprocess.DEVNULL, env={**clean, **environment})
            not_killed(done.returncode)
            return done, read(broken) if os.path.exists(broken) else ''

        # The tests make billions of objects, so there are thousands of collections without asking for more.
        modes = {f' on {name}{checked}': (name, environment) for checked, environment in CHECKED.items()
                 for name in BUILDS}
        # Two at a time, one of which has a single thread.
        with ThreadPoolExecutor(2) as pool:
            runs = list(pool.map(lambda x: run_with(*x), modes.values()))
        for mode, (run, broken) in zip(modes, runs):
            total = re.search(r'^Ran (\d+) tests: (\d+) passed(?:, (\d+) failed)?$', run.stdout, re.M)
            if not total or run.returncode != 1 or run.stderr:
                print(f'FAILED the tests do not come to their end{mode}: exit code {run.returncode}\n{run.stdout[-2000:]}\n{run.stderr[-2000:]}')
                return 1
            failures = re.findall(r'^  x (.+)\n    -> (.*)', run.stdout, re.M)
            if len(failures) != int(total[3] or 0):
                print(f'FAILED not all failures are found in what the tests print{mode}')
                failed += 1
            if args.write:
                names = [name for name, message in [*failures, *(found for _, failed_blocks in list(blocks.values())[:1] for found in failed_blocks)] if needs_wasm(message)]
                with open(LIST, 'w', encoding='utf-8') as f:
                    f.write(HEAD + ''.join(f'{name}\n' for name in names))
                args.write = False
            problems = judge(mode, int(total[1]), failures, [name for name in listed() if not is_block(name)], images)
            if problems and broken:
                print(f'Connections that broke meanwhile, also those that a test breaks:\n{broken}', end='')
            failed += problems
        for mode, found in blocks.items():
            failed += judge(mode, *found, [name for name in listed() if is_block(name)], images)
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
