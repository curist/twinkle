#!/usr/bin/env python3
"""Run programs natively and compare them with `twk run`: what they print, the error that ends
them, and the exit code.

    tools/native/check.py                      the programs of tools/native/programs, and those of
                                               the boot tests that show where types matter
    tools/native/check.py FILE_OR_FOLDER ...   others
    tools/native/check.py --builds O0,O2,types,check
                                               with these builds (default: all four)

`check` has the sanitizers of clang, and no collector. The others run a second time with a collection
at every allocation, where memory is filled after it was freed and all objects are checked, and a third time
where all objects that can also move each time (tools/native/twinkle_heap.c). A program that takes too long that way says how often is enough, with a
line `// collect every N`.

For another system than the one here, for example with tools/native/linux_check.sh, NATIVE_TARGET has its name for
zig, and NATIVE_RUN a command that comes before each native program and runs it there. All checks in this
folder know both, and JOBS, the most programs at a time. There is no `check` then, because zig has no
sanitizer for addresses.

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
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
PROGRAMS = [f'{HERE}/programs', f'{ROOT}/boot/tests/fixtures/one_field', f'{ROOT}/boot/tests/fixtures/syntax',
            f'{ROOT}/tests/run/exponents.tw', f'{ROOT}/tests/run/named_arguments.tw',
            f'{ROOT}/tests/run/field_defaults.tw']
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
if os.environ.get('NATIVE_TARGET'):
    del BUILDS['check']
# Options so that threads mark together in small heaps too (twinkle_marking.c), and hand over work again and again.
SHARE_SOON = ['-DTW_MARKED_ALONE=2', '-DTW_MARKED_AT_ONCE=3', '-DTW_LEAST_TO_SHARE=18']
# What build.sh needs beside the program. The runtime is all files with this name.
RUNTIME = ['build.sh', *sorted(f for f in os.listdir(HERE) if re.fullmatch(r'twinkle\w*\.[ch]', f))]
# Copies of build.sh are not beside the compiler.
os.environ.setdefault('TWK', f'{ROOT}/target/twk')


def included(name):
    """Options to put the header `name` of the folder `system` into each file of a program. The store of what was compiled knows the options and
    not what is in such a file, so they also say that."""
    with open(f'{HERE}/system/{name}', 'rb') as f:
        return [f'-include{HERE}/system/{name}', f'-DTW_INCLUDED={int(hashlib.sha256(f.read()).hexdigest()[:12], 16)}']


def builder(twk):
    """What writes C and builds programs. run_all.py has the compiler as a native program for it, which starts at once.
    What a program has to print still comes from `twk`."""
    return os.environ.get('TWK_BUILDS', twk)


def native_twk(given, folder):
    """The path of a compiler that is a native program: `given`, for example from TWK_BUILDS, or a new one in the folder. The usual one runs Wasm."""
    twk = given and os.path.abspath(given)
    if twk and b'Deno' not in subprocess.run([twk, 'nonsense'], capture_output=True, stdin=subprocess.DEVNULL).stderr and twk != f'{ROOT}/target/twk':
        return twk
    subprocess.run([f'{HERE}/build.sh', f'{ROOT}/boot/main.tw', '-o', f'{folder}/twk'], check=True)
    return f'{folder}/twk'


def no_machine_code():
    """Whether this machine cannot run the machine code that the compiler makes, after saying so."""
    here = (platform.system(), platform.machine()) == ('Darwin', 'arm64') and not os.environ.get('NATIVE_TARGET')
    if not here:
        print('NOT RUN: machine code is only made for macOS on arm64 so far')
    return not here


def jobs(most):
    """How many programs may run at a time, for a check that wants `most`."""
    return min(most, int(os.environ.get('JOBS', most)))


def natively(command):
    """The command for a native program, which may have to run somewhere else."""
    return [*shlex.split(os.environ.get('NATIVE_RUN', '')), *command]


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
        shutil.copy(f'{HERE}/{f}', folder)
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
# a folder from elsewhere, as containers have them, can have errors of its own.
# The processor that programs are built for, and whether this machine only pretends to have it. Then a file is open in place of an
# input or output that is not there: that of the program.
PROCESSOR = os.environ.get('NATIVE_TARGET', platform.machine()).split('-')[0].replace('arm64', 'aarch64')
EMULATED = PROCESSOR != platform.machine().replace('arm64', 'aarch64')

# Rosetta runs programs for x86-64 on a Mac, also in a container. It makes one step of `push; mov; push` at the start of a function,
# and if the second `push` is the one that touches the guard of a stack, it ends the program without calling its handler. A real
# processor goes on. Which `push` it is depends on where the stack begins and on what the program has on it already, so also on
# the options of the build: no start is right for all. So there a program that dies exactly like this, without a word, is built
# again with OTHER_START in twinkle_processor.h. A mistake of ours shows with both.
#
# It also leaves all signals blocked now and then after `posix_spawn`, for which musl blocks them for a moment. Then a program never hears
# that one it has started has ended, and waits forever. `SigBlk` in /proc/PID/status is fffffffffffbfeff in that case, while our runtime
# never blocks the signals for faults. A few lines of plain C got stuck like that too, and on ARM nothing did. It happens mostly in
# processes.tw, so when that ends with a timeout here, run it again, or on a real processor, as on GitHub.
ROSETTA = EMULATED and PROCESSOR == 'x86_64'
ROSETTA_ENDS_IT = b'', None, 128 + signal.SIGSEGV
OTHER_START = (r'\(uintptr_t\)\(end\) - 24\)', '(uintptr_t)(end) - 40)')

WITH_FOLDER = ['sh', '-c', 'folder=$(mktemp -d) && "$@" "$folder"; code=$?; rm -rf "$folder"; exit $code', 'sh']


def every(path):
    with open(path, encoding='utf-8') as f:
        found = re.search(r'^// collect every (\d+)$', f.read(), re.M)
    return int(found[1]) if found else 1


def judge(path, args, folder):
    """What is wrong with the native programs."""
    base = os.path.join(folder, re.sub(r'\W', '_', os.path.relpath(path, ROOT)))
    p = subprocess.run([builder(args.twk), 'build', path, '--c-files', f'{base}_c'], capture_output=True, text=True,
                       env={**os.environ, 'NO_COLOR': '1'})
    if p.returncode:
        return [f'does not compile\n{p.stderr.strip()[:3000]}']
    want = outcome([*WITH_FOLDER, args.twk, 'run', path, '--'])
    problems = []
    for build in args.builds:
        exe = f'{base}_{build}'
        p = subprocess.run([f'{HERE}/build.sh', f'{base}_c', '-o', exe, *BUILDS[build]], capture_output=True, text=True)
        if p.returncode:
            problems.append(f'{build}: clang fails\n{p.stderr[:3000]}')
            continue
        modes = {'': {}}
        if build != 'check':
            modes[' with collections'] = often(every(path))
            modes[' with objects that move'] = moving(every(path))
        for mode, environment in modes.items():
            got = outcome(natively([*WITH_FOLDER, exe]), environment)
            for name, a, b in zip(('prints', 'error', 'exit code'), got, want):
                if a != b:
                    problems.append(f'{build}{mode}: {difference(name, a, b)}')
        os.remove(exe)
    return problems


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('paths', nargs='*', default=PROGRAMS)
    p.add_argument('--twk', default=os.environ.get('TWK', f'{ROOT}/target/twk'))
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
        for path, problems in zip(files, pool.map(lambda f: judge(f, args, folder), files)):
            if problems:
                failed += 1
                print(f'FAILED   {os.path.relpath(path, ROOT)}\n  ' + '\n  '.join(problems), flush=True)
    print(f'\n{len(files)} programs, {failed} failed')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
