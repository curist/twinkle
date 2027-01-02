#!/usr/bin/env python3
"""Run programs natively and compare them with the same on V8: what they print, the error that ends
them, and the exit code.

    tools/checks/native/check.py                      the programs of tools/checks/native/programs, and those of
                                               the boot tests that show where types matter
    tools/checks/native/check.py FILE_OR_FOLDER ...   others
    tools/checks/native/check.py --core-programs  use native twk for Wasm and core collection intervals
    tools/checks/native/check.py --builds O0,O2,types,check
                                               with these builds (default: all four)

`check` has the sanitizers of clang, and no collector. The others run a second time with a collection
at every allocation, where memory is filled after it was freed and all objects are checked, and a third time
where all objects that can also move each time (src/runtime/c/twinkle_heap.c). A program that takes too long that way says how often is enough, with a
line `// collect every N`. A separate `// core collect every N` changes only the core CI run.

`JOBS` is the most programs at a time. Linux runs these checks in GitHub Actions, on each processor.

A program that needs a host function without a version in C has failed, like any other that cannot be built.
"""
import argparse
import hashlib
import os
import platform
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
PROGRAMS = [f'{HERE}/programs', f'{ROOT}/src/tests/fixtures/one_field', f'{ROOT}/src/tests/fixtures/syntax',
            f'{ROOT}/src/tests/fixtures/language/exponents.tw', f'{ROOT}/src/tests/fixtures/language/named_arguments.tw',
            f'{ROOT}/src/tests/fixtures/language/field_defaults.tw', f'{ROOT}/src/tests/fixtures/language/wrapping_ints.tw',
            f'{ROOT}/src/tests/fixtures/language/number_rules.tw', f'{ROOT}/src/tests/fixtures/language/int_overflow.tw']
# Tasks take turns in the order of Wasm, and no turn ends by the clock. turn_check.py is about such turns.
IN_ORDER = '-DTW_TASK_SEED'
# Seconds of processor time after which a program is ended, for a check that does not need less. No program that works comes
# near it, however busy the machine is, and reaching it is always an error.
LIMIT = 300
# The exit code of a check that needs something which this machine does not have.
NOT_RUN = 77
BUILDS = {
    'O0': ['-O0', IN_ORDER],
    'O2': ['-O2', IN_ORDER],
    # With the collector, and a check of the type of each object at each access.
    'types': ['-O1', IN_ORDER, '-DTW_DEBUG', '-fsanitize=undefined', '-fno-sanitize-recover=all'],
    # Without traces, for which the clang of a Linux system can be too old. trace_check.py has them with sanitizers.
    'check': ['--check', '--strip-debug', IN_ORDER],
}
# Options so that threads mark together in small heaps too (twinkle_marking.c), and hand over work again and again.
SHARE_SOON = ['-DTW_MARKED_ALONE=2', '-DTW_MARKED_AT_ONCE=3', '-DTW_LEAST_TO_SHARE=18']
# What build.sh needs beside the program. The runtime is all files with this name.
C_RUNTIME = f'{ROOT}/src/runtime/c'
RUNTIME = ['build.sh', *sorted(f for f in os.listdir(C_RUNTIME) if re.fullmatch(r'twinkle\w*\.[ch]', f))]
# Copies of build.sh are not beside the compiler.
os.environ.setdefault('TWK', f'{ROOT}/target/twk')
# The same compiler on V8, where programs run as Wasm. What a program has to print comes from there.
ON_NODE = f'{ROOT}/tools/build/twk_on_node.sh'


def included(name):
    """Options to put the header `name` of the folder `system` into each file of a program. The store of what was compiled knows the options and
    not what is in such a file, so they also say that."""
    with open(f'{HERE}/system/{name}', 'rb') as f:
        return [f'-include{HERE}/system/{name}', f'-DTW_INCLUDED={int(hashlib.sha256(f.read()).hexdigest()[:12], 16)}']


def runs_images():
    """Systems where the CLI can start a program without the C compiler."""
    return (platform.system(), platform.machine()) in {('Darwin', 'arm64'), ('Linux', 'x86_64'), ('Linux', 'aarch64')}


def no_machine_code():
    """Whether to skip the ARM64-specific machine code checks."""
    here = (platform.system(), platform.machine()) == ('Darwin', 'arm64')
    if not here:
        print('NOT RUN: this check needs macOS on arm64')
    return not here


def jobs(most):
    """How many programs may run at a time, for a check that wants `most`."""
    return min(most, int(os.environ.get('JOBS', most)))


def without_main(texts):
    """The C of a program as a part of another one, which starts with its tables."""
    texts = {name: text.replace('int main(', 'int main_of_program(') for name, text in texts.items()}
    texts['program.c'] += """
struct tw_program with_tables(void (*run)(void), tw_ref (*run_task)(tw_ref));
struct tw_program with_tables(void (*run)(void), tw_ref (*run_task)(tw_ref)) { return (struct tw_program){.run = run, .run_task = run_task, TW_TABLES}; }
"""
    return texts


def copy_of_runtime(folder, file=None, pattern='', replacement=''):
    """Copies the runtime, to find out who notices a mistake: `pattern` in `file` becomes `replacement`. Gives
    a reason if that is not possible."""
    os.makedirs(folder, exist_ok=True)
    for f in RUNTIME:
        shutil.copy(f'{C_RUNTIME}/{f}', folder)
    return change_file(folder, file, pattern, replacement) if file else None


def change_file(folder, file, pattern, replacement):
    """`pattern` in `file`, where it is once, becomes `replacement`. Gives a reason if that is not possible."""
    with open(f'{folder}/{file}') as f:
        text, count = re.subn(pattern, replacement, f.read())
    if count != 1:
        return f'the text to change is there {count} times'
    with open(f'{folder}/{file}', 'w') as f:
        f.write(text)
    return None


def read_c(folder):
    """The text of each file that belongs to a program in C, by its name. `twk build --c-files` wrote them."""
    with open(f'{folder}/files.txt') as f:
        names = f.read().split()
    texts = {}
    # Which compiler wrote it, and whether the program has traces. That is no C, but belongs to it.
    for name in ['version.txt', 'traces.txt', *names]:
        with open(f'{folder}/{name}') as f:
            texts[name] = f.read()
    return texts


def write_c(folder, texts):
    """Writes them as the compiler does."""
    os.makedirs(folder)
    for name, text in {**texts, 'files.txt': ''.join(f'{name}\n' for name in texts if name.endswith('.c'))}.items():
        with open(f'{folder}/{name}', 'w') as f:
            f.write(text)


def often(every):
    """The environment for a program that has to find mistakes with the collector."""
    return {'TW_GC_EVERY': str(every), 'TW_GC_CHECK': '1'}


def moving(every):
    """The same, and after each collection all objects move that can."""
    return {**often(every), 'TW_GC_MOVE': '1'}


def limited(command, seconds):
    """The command with a limit of processor time, so that it makes no difference what else is running. Linux
    ends a program at the hard limit in another way, so there is only the soft one."""
    return ['/bin/sh', '-c', f'ulimit -S -t {seconds}; exec "$0" "$@"', *command]


def not_killed(code, command=()):
    """Ends the check with an error if the system ended the program, because it reached its limit of processor time, or
    because there is not enough memory for all that run. Neither is ever an error that somebody noticed: a program with
    a mistake has to say what is wrong, and right away."""
    name = shlex.join(command) or 'a program'
    if code in (-signal.SIGXCPU, 128 + signal.SIGXCPU):
        raise RuntimeError(f'no end within the limit of processor time: {name}')
    if code in (-signal.SIGKILL, 128 + signal.SIGKILL):
        raise RuntimeError(f'the system killed it, probably for lack of memory (try a smaller JOBS or TW_HEAP_MB): {name}')


def outcome(command, environment={}, limit=300):
    """Prints, message of the error, exit code. If the program has no end, that is an error of the check."""
    # The timeout is for programs that wait for something that never comes, which uses no processor time. None of them takes a minute.
    p = subprocess.run(limited(command, limit), capture_output=True, stdin=subprocess.DEVNULL, timeout=max(600, 2 * limit),
                       env={'TW_HEAP_MB': '6000', **os.environ, 'NO_COLOR': '1', **environment})
    not_killed(p.returncode, command)
    err = re.sub(r'\x1b\[[0-9;]*m', '', p.stderr.decode(errors='replace'))
    error = re.search(r'^error: (.*)$', err, re.M)
    return p.stdout, error[1] if error else None, p.returncode


def without_long_tests(printed):
    """What a program with `testing.run_all` prints, without the tests that took long. Which these are depends on the machine."""
    pattern = r'^Took long:\n(?: +[\d.]+ m?s +(?:\d+%)? +.*\n)+(?=Ran \d)'
    if isinstance(printed, bytes):
        return re.sub(pattern.encode(), b'', printed, flags=re.M)
    return re.sub(pattern, '', printed, flags=re.M)


def difference(name, got, want):
    if name != 'prints':
        return f'{name}\n    native {got}\n    wanted {want}'
    got, want = got.split(b'\n'), want.split(b'\n')
    line = next((i for i, (a, b) in enumerate(zip(got, want)) if a != b), min(len(got), len(want)))
    a, b = (str(x[line])[1:600] if line < len(x) else 'the end' for x in (got, want))
    return f'line {line + 1} that it prints\n    native {a}\n    wanted {b}'


# Gives the command that follows an empty folder as its last argument. It is made where the program runs, since
# a folder from elsewhere can have errors of its own.
WITH_FOLDER = ['sh', '-c', 'folder=$(mktemp -d) && "$@" "$folder"; code=$?; rm -rf "$folder"; exit $code', 'sh']

# The processor that programs are built for.
PROCESSOR = platform.machine().replace('arm64', 'aarch64')


def every(path, core_programs=False):
    with open(path, encoding='utf-8') as f:
        source = f.read()
    if core_programs:
        core = re.search(r'^// core collect every (\d+)$', source, re.M)
        if core:
            return int(core[1])
    found = re.search(r'^// collect every (\d+)$', source, re.M)
    return int(found[1]) if found else 1


def reference(path, twk, base):
    """Use V8 for execution either way. Full runs also exercise the compiler on V8."""
    if not twk:
        return outcome([*WITH_FOLDER, ON_NODE, 'run', path, '--'])
    wasm = f'{base}.wasm'
    p = subprocess.run([twk, 'build', path, '-o', wasm], capture_output=True, text=True,
                       env={**os.environ, 'NO_COLOR': '1'})
    if p.returncode:
        raise RuntimeError(f'cannot build the Wasm reference for {path}\n{p.stderr[:3000]}')
    return outcome([*WITH_FOLDER, 'node', f'{HERE}/reference.mjs', wasm, path])


def judge(path, args, folder, times=None, core_programs=False):
    """What is wrong with the native programs."""
    def timed(phase, run, *args, **kwargs):
        start = time.monotonic()
        result = run(*args, **kwargs)
        if times is not None:
            times[phase] += time.monotonic() - start
        return result

    base = os.path.join(folder, re.sub(r'\W', '_', os.path.relpath(path, ROOT)))
    p = timed('emit C', subprocess.run, [args.twk, 'build', path, '--c-files', f'{base}_c'],
              capture_output=True, text=True, env={**os.environ, 'NO_COLOR': '1'})
    if p.returncode:
        return [f'does not compile\n{p.stderr.strip()[:3000]}']
    want = timed('Wasm reference', reference, path, args.twk if core_programs else None, base)
    interval = every(path, core_programs)
    problems = []
    for build in args.builds:
        exe = f'{base}_{build}'
        p = timed(f'build {build}', subprocess.run, [f'{C_RUNTIME}/build.sh', f'{base}_c', '-o', exe, *BUILDS[build]],
                  capture_output=True, text=True)
        if p.returncode:
            problems.append(f'{build}: clang fails\n{p.stderr[:3000]}')
            continue
        modes = {'': {}}
        if build != 'check':
            modes[' with collections'] = often(interval)
            modes[' with objects that move'] = moving(interval)
        for mode, environment in modes.items():
            got = timed(f'run {build}', outcome, [*WITH_FOLDER, exe], environment)
            for name, a, b in zip(('prints', 'error', 'exit code'), got, want):
                if a != b:
                    problems.append(f'{build}{mode}: {difference(name, a, b)}')
        os.remove(exe)
    return problems


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('paths', nargs='*', default=PROGRAMS)
    p.add_argument('--twk', default=os.environ.get('TWK', f'{ROOT}/target/twk'))
    p.add_argument('--core-programs', action='store_true', help='use native twk for Wasm and core collection intervals')
    p.add_argument('--builds', default=','.join(BUILDS))
    p.add_argument('--jobs', type=int, default=jobs(os.cpu_count()))
    args = p.parse_args()
    args.builds = args.builds.split(',')
    files = []
    for path in args.paths:
        if os.path.isdir(path):
            files += sorted(os.path.join(d, f) for d, _, fs in os.walk(path) for f in fs if f.endswith('.tw'))
        else:
            files.append(path)
    failed = 0
    with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(args.jobs) as pool:
        def measure(path):
            times = Counter()
            return path, judge(path, args, folder, times, args.core_programs), times

        total = Counter()
        for path, problems, times in pool.map(measure, files):
            total.update(times)
            if problems:
                failed += 1
                print(f'FAILED   {os.path.relpath(path, ROOT)}\n  ' + '\n  '.join(problems), flush=True)
    print('Elapsed time summed over programs (workers overlap):')
    for phase, seconds in total.most_common():
        print(f'  {seconds:7.2f} s  {phase}')
    print(f'\n{len(files)} programs, {failed} failed')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
