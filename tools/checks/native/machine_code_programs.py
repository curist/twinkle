#!/usr/bin/env python3
"""Runs whole programs as our own machine code from memory, and compares them with the same on V8: what they print, the error that ends them,
and the exit code.

    tools/checks/native/machine_code_programs.py                         the programs of check.py, and all of the following
    tools/checks/native/machine_code_programs.py FILE_OR_FOLDER ...      others
    tools/checks/native/machine_code_programs.py --benchmarks            examples/performance/native with few rounds, whose checksums have to be right
    tools/checks/native/machine_code_programs.py --compiler              the compiler, which checks and compiles itself: with the same output as on V8
    tools/checks/native/machine_code_programs.py --tools FOLDER          only builds what tools/checks/native/machine_code/twk needs

src/tests/make_whole_program.tw makes the code, as a native program itself, and tools/checks/native/machine_code/start_image.tw starts it in its own runtime, as
`twk run` will. Only what also does what is left out needs the loader for tests (machine_code/program.c). Each one also runs with a collection at each allocation, and with objects that move then, see check.py, and once more with everything that
is left out because it is known, which has to give the same values. Traces are for
machine_code_traces.py. A program that the code generator refuses is counted on its own. Only on macOS with arm64.
"""
import argparse
import collections
import filecmp
import os
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

from benchmark_check import benchmarks, checksums, with_few_rounds
from check import C_RUNTIME, HERE, IN_ORDER, NOT_RUN, ON_NODE, PROGRAMS, ROOT, WITH_FOLDER, difference, every, jobs, moving, no_machine_code, often, outcome

sys.path.insert(0, f'{HERE}/machine_code')
from loader import build_loader  # noqa: E402

# The exit codes of make_whole_program.tw.
REFUSED = 4


def build(twk, source, out, *options):
    subprocess.run([f'{C_RUNTIME}/build.sh', source, '-o', out, *options], check=True, env={**os.environ, 'TWK': twk})


def build_make(twk, folder):
    build(twk, f'{ROOT}/src/tests/make_whole_program.tw', f'{folder}/make')


def build_tools(twk, folder):
    """Two that start images: in one of them tasks take turns in the order of Wasm, see IN_ORDER, and in the other one they run on several threads."""
    build_make(twk, folder)
    for name, options in {'start': [IN_ORDER], 'parallel': []}.items():
        build(twk, f'{HERE}/machine_code/start_image.tw', f'{folder}/{name}', *options)
    os.makedirs(f'{folder}/loader_files', exist_ok=True)
    os.replace(build_loader(twk, f'{folder}/loader_files', IN_ORDER), f'{folder}/loader')


def differences(mode, got, want):
    return [f'{mode}: {difference(name, a, b)}' for name, a, b in zip(('prints', 'error', 'exit code'), got, want) if a != b]


def known(tools, source, base):
    """The code that also does what was left out because it is known, and stops if it was not."""
    subprocess.run([f'{tools}/make', source, base, 'known'], check=True)
    return ['run', f'{base}.image']


def judge(path, tools, folder):
    """What is wrong with the program, and why the code generator refuses it, or nothing."""
    base = f'{folder}/{abs(hash(path))}'
    p = subprocess.run([f'{tools}/make', path, base], capture_output=True, text=True, env={**os.environ, 'NO_COLOR': '1'})
    if p.returncode == REFUSED:
        return [], p.stderr.strip().splitlines()
    if p.returncode:
        return [f'there is no code: {p.stderr.strip()[:3000]}'], []
    want = outcome([*WITH_FOLDER, ON_NODE, 'run', path, '--'])
    problems = []
    for mode, environment in {'as usual': {}, 'with collections': often(every(path)), 'with objects that move': moving(every(path))}.items():
        got = outcome([*WITH_FOLDER, f'{tools}/start', f'{base}.image', path], environment)
        problems += differences(mode, got, want)
    got = outcome([*WITH_FOLDER, f'{tools}/loader', *known(tools, path, f'{base}_known')])
    problems += differences('with what is known', got, want)
    return problems, []


def benchmark_problems(tools, folder):
    """The benchmarks whose checksums are not those on V8, also with many collections."""
    source_of = with_few_rounds(folder)
    failed = 0
    for program in benchmarks.PROGRAMS:
        want = checksums(outcome([ON_NODE, 'run', source_of(program)]))
        subprocess.run([f'{tools}/make', source_of(program), f'{folder}/{program}'], check=True)
        run = [f'{tools}/start', f'{folder}/{program}.image', program]
        wrong = [got for got in (checksums(outcome(run, environment, 600)) for environment in ({}, moving(20011))) if got != want or not isinstance(want, dict)]
        failed += bool(wrong)
        print(f'{"FAILED" if wrong else "ok":7}{program}' + ''.join(f'\n  {got}, wanted {want}' for got in wrong), flush=True)
    return failed


def compiler_problems(tools, folder):
    """The compiler on several threads, which has to write the same bytes as the usual one."""
    main = f'{ROOT}/src/main.tw'
    subprocess.run([f'{tools}/make', main, f'{folder}/twk'], check=True)
    ours = [f'{tools}/parallel', f'{folder}/twk.image', 'twk']
    failed = 0
    for name, environment in {'as usual': {}, 'with collections': moving(1000003)}.items():
        if outcome([*ours, 'check', main], environment, 600) != outcome([ON_NODE, 'check', main]):
            failed += 1
            print(f'FAILED the compiler checks itself, {name}')
    subprocess.run([ON_NODE, 'build', main, '-o', f'{folder}/wanted.wasm'], check=True, stdout=subprocess.DEVNULL)
    checked = [f'{tools}/loader', *known(tools, main, f'{folder}/known')]
    for name, command in {'': ours, ', with what is known': checked}.items():
        got = f'{folder}/got{len(name)}.wasm'
        said = outcome([*command, 'build', main, '-o', got], {}, 600)
        if not os.path.exists(got) or not filecmp.cmp(got, f'{folder}/wanted.wasm', shallow=False):
            failed += 1
            print(f'FAILED the compiler compiles itself{name}: other bytes. {said}')
    print(f'the compiler: {failed} failed', flush=True)
    return failed


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('paths', nargs='*')
    p.add_argument('--benchmarks', action='store_true')
    p.add_argument('--compiler', action='store_true')
    p.add_argument('--twk', default=os.path.abspath(os.environ.get('TWK', f'{ROOT}/target/twk')))
    p.add_argument('--tools', help='a folder for what runs programs, which is kept')
    p.add_argument('--jobs', type=int, default=jobs(os.cpu_count()))
    args = p.parse_args()
    if no_machine_code():
        return NOT_RUN
    if args.tools:
        os.makedirs(args.tools, exist_ok=True)
        build_tools(args.twk, args.tools)
        return 0
    everything = not (args.paths or args.benchmarks or args.compiler)
    files = []
    for path in PROGRAMS if everything else args.paths:
        if os.path.isdir(path):
            files += sorted(os.path.join(d, f) for d, _, fs in os.walk(path) for f in fs if f.endswith('.tw'))
        else:
            files.append(os.path.abspath(path))
    failed, refused = 0, collections.Counter()
    with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(args.jobs) as pool:
        tools = os.environ.get('MACHINE_CODE') or folder
        if tools == folder:
            build_tools(args.twk, folder)
        if args.benchmarks or everything:
            failed += benchmark_problems(tools, folder)
        if args.compiler or everything:
            failed += compiler_problems(tools, folder)
        for path, (problems, reasons) in zip(files, pool.map(lambda f: judge(f, tools, folder), files)):
            name = os.path.relpath(path, ROOT)
            if problems:
                failed += 1
                print(f'FAILED   {name}\n  ' + '\n  '.join(problems), flush=True)
            if reasons:
                refused[name] = len(reasons)
                print(f'refused  {name}\n  ' + '\n  '.join(reasons[:5]), flush=True)
    print(f'\n{len(files)} programs, {failed} failed, {len(refused)} refused')
    return 1 if failed or refused else 0


if __name__ == '__main__':
    sys.exit(main())
