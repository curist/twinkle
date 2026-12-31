#!/usr/bin/env python3
"""What happens when a program cannot write what it prints (tools/native/twinkle_output.c): nobody reads it any more, the disk is
full, or there is no output at all. And a terminal shows it at once. Natively and with `twk run`, which has to end the same way.

    tools/native/output_check.py

Nothing here depends on time: who reads a pipe is gone before the program starts. A full disk is /dev/full on Linux and a
small image of a disk on macOS. Neither needs special rights. About 30 s of processor time.
"""
import argparse
import contextlib
import errno
import os
import re
import subprocess
import sys
import tempfile

from check import BUILDS, EMULATED, HERE, ROOT, LIMIT, copy_of_runtime, limited, natively, not_killed

LINUX = 'linux' in os.environ.get('NATIVE_TARGET', sys.platform)
FULL = 'No space left on device'
# How a shell starts the program, with $d as a folder of its own. The reader of the pipe closes it, and only then
# says so.
PIPE = ('mkfifo "$d/gone"; { read _ < "$d/gone"; %s; echo $? > "$d/code"; } | { exec 0<&-; echo > "$d/gone"; }; '
        'code=$(cat "$d/code")')
PLACES = {
    'nobody reads it': PIPE % '"$@" 2> "$d/err"',
    'nobody reads it, and the signal is ignored': PIPE % '''trap '' PIPE; "$@" 2> "$d/err"''',
    'a full disk': '"$@" > "$full" 2> "$d/err"; code=$?',
    'a file that is too large': '''ulimit -f 8; trap '' XFSZ; "$@" > "$d/out" 2> "$d/err"; code=$?''',
    'no output': '"$@" >&- 2> "$d/err"; code=$?',
    'nobody reads errors': PIPE % '"$@" 2>&1 > "$d/out"',
    'a full disk for errors': '"$@" > "$d/out" 2> "$full"; code=$?',
}
SHELL = 'd=$(mktemp -d); touch "$d/err"; %s; echo "$code"; [ -e "$d/effect" ] && echo effect; cat "$d/err"; rm -rf "$d"'
QUIET = (0, None, False)
# A place, the argument for system/output.tw, and how that ends: the code, the error, and whether the program did what comes after
# its output. The last one is the code on Wasm if it is another one.
CASES = [
    *((place, case, QUIET) for place in list(PLACES)[:2] for case in ('little', 'much', 'waits', 'task', 'fails', 'exits')),
    *(('a full disk', case, (1, FULL, False)) for case in ('little', 'much', 'waits', 'fails', 'exits')),
    # On Wasm it is an error of the task, which another one can catch. Natively nobody knows whose output it was.
    ('a full disk', 'task', (1, FULL, False), 0),
    ('a file that is too large', 'much', (1, 'File too large', False)),
    ('no output', 'little', (0, None, False)),
    ('no output', 'waits', (0, None, True)),
    ('no output', 'fails', (1, 'on purpose', False)),
    ('no output', 'exits', (3, None, False)),
    ('nobody reads errors', 'message', QUIET),
    ('nobody reads errors', 'empty line', QUIET),
    # Wasm loses the error and the code.
    ('nobody reads errors', 'fails', (1, None, False), 0),
    ('a full disk for errors', 'message', (1, None, False)),
    ('a full disk for errors', 'fails', (1, None, False)),
]
# The same for calls/prints, where a library of C prints without a word about errors. There is none of it on Wasm.
PRINTS, IN_TASK = f'{HERE}/calls/prints/main.tw', f'{HERE}/calls/prints/task.tw'
FOR_LIBRARY = [
    *((place, case, QUIET) for place in list(PLACES)[:2] for case in ('ends', 'goes on', 'at once', 'waits', 'in a task', 'waits in a task')),
    *(('a full disk', case, (1, 'cannot write the output', False)) for case in ('ends', 'goes on', 'at once', 'waits', 'in a task', 'waits in a task')),
]
# Shows what a program prints to a terminal, on macOS and on Linux. The terminal ends lines in its own way, and the tool adds lines about itself.
TERMINAL = ('d=$(mktemp -d); if [ "$(uname)" = Darwin ]; then script -q "$d/all" "$1" "$2" > "$d/shown"; else script -qec "'"'$1' '$2'"'" "$d/all" > "$d/shown"; fi; '
            'cat "$d/shown"; rm -rf "$d"')
AT_ONCE = 'no end of line, a line\n'
# Mistakes in what a terminal gets, and what it gets then.
LATE = [
    ('a terminal gets its output late', 'twinkle_output.c', r'in_terminal = isatty\(1\)', 'in_terminal = false', ''),
    ('a terminal gets what a library prints late', 'twinkle_output.c', r'in_terminal \? _IOLBF : _IOFBF', '_IOFBF', 'no end of line, '),
]
# A name, a file, a pattern, its replacement, the case that has to notice it, and how that ends then.
MISTAKES = [
    ('what is left at the end is not looked at', 'twinkle_output.c', r'if \(fflush\(stdout\)\) return tw_errno\(\);(?s:.*?)(EPIPE : EIO;)', 'fflush(stdout);\n  return 0;',
     ('a full disk', 'little'),
     (0, None, False)),
    ('nobody notices a message that is not written', 'twinkle_output.c', r'if \(length && fwrite\(bytes, 1, length, stream\) != length\) return tw_errno\(\);',
     'if (length) fwrite(bytes, 1, length, stream);', ('nobody reads errors', 'message'),
     (0, None, True)),
    ('nobody notices the end of a line that is not written', 'twinkle_output.c', r"if \(line && putc\('\\n', stream\) == EOF\) return tw_errno\(\);",
     'if (line) putc(10, stream);', ('nobody reads errors', 'empty line'),
     (0, None, True)),
    ('nobody looks at what a library printed', 'twinkle_output.c', r'if \(!ferror\(stdout\)\) return 0;', 'return 0;', ('nobody reads it', 'at once'),
     (0, None, True)),
    ('nobody thinks of what a library printed', 'twinkle_calls.h', r'(\(f\(all\)), tw_others_print\(\)', r'\1', ('nobody reads it', 'waits'),
     (0, None, True)),
    ('nobody thinks of what a library printed in a task', 'twinkle_calls.h', r'(tw_call\(f, all\)), tw_others_print\(\)', r'\1', ('nobody reads it', 'waits in a task'),
     (0, None, True)),
    ('the signal ends the program', 'twinkle_output.c', r'\n  sigaction\(SIGPIPE, &action, 0\);', '', ('nobody reads it', 'little'),
     (141, None, False)),
    ('a closed pipe is an error', 'twinkle_output.c', r'\n  if \(error == EPIPE\) tw_exit\(0\);', '', ('nobody reads it', 'little'),
     (1, 'cannot write the output: Broken pipe', False)),
    ('a closed output is an error', 'twinkle_output.c', r'open\("/dev/null", O_RDWR\) != fd', 'false', ('no output', 'little'),
     (1, 'cannot write the output: Bad file descriptor', False)),
    ('a program that waits keeps its output', 'twinkle_loop.c', r'tw_output_is_left\(\)', 'false', ('a full disk', 'waits'),
     (1, FULL, True)),
    # Then the output fails in the middle of the message, which is lost.
    ('an error comes before the output', 'twinkle_trace.c', r'\n  if \(!again && tw_program_runs\) tw_flush_output\(\);', '', ('a full disk', 'fails'),
     (1, None, False)),
]


# The bytes of the disk that gets full.
DISK = 1 << 20


def fill(file, size):
    """Writes pieces until there is no room for another one. No other error is as good, and the disk has an end."""
    for _ in range(DISK // size + 1):
        try:
            file.write(bytes(size))
        except OSError as error:
            if error.errno != errno.ENOSPC:
                raise
            return
    raise RuntimeError(f'{DISK} bytes and more fit on a disk of that size')


@contextlib.contextmanager
def full_disk(folder):
    """A file that has no room for a single byte, on this system."""
    if sys.platform != 'darwin':
        yield '/dev/full'
        return
    image, disk = f'{folder}/disk.dmg', f'{folder}/disk'
    quietly = {'check': True, 'stdout': subprocess.DEVNULL, 'stderr': subprocess.DEVNULL}
    subprocess.run(['hdiutil', 'create', '-size', f'{DISK >> 20}m', '-fs', 'HFS+', '-volname', 'full', '-o', image], **quietly)
    subprocess.run(['hdiutil', 'attach', image, '-nobrowse', '-mountpoint', disk], **quietly)
    try:
        open(f'{disk}/out', 'w').close()
        with open(f'{disk}/rest', 'wb', buffering=0) as f:
            for size in (4096, 1):
                fill(f, size)
        yield f'{disk}/out'
    finally:
        subprocess.run(['hdiutil', 'detach', disk, '-force'], **quietly)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--twk', default=os.environ.get('TWK', f'{ROOT}/target/twk'))
    args = p.parse_args()
    failed = 0

    def expect(name, got, want):
        nonlocal failed
        failed += got != want
        print(f'{"ok" if got == want else "FAILED":7}{name}' + ('' if got == want else f': {got}, wanted {want}'), flush=True)

    with open(os.devnull, 'wb', buffering=0) as never_full:
        try:
            ends = fill(never_full, 4096)
        except RuntimeError as error:
            ends = str(error)
    expect('a disk that never gets full is an error', ends, f'{DISK} bytes and more fit on a disk of that size')

    source = f'{HERE}/system/output.tw'
    with tempfile.TemporaryDirectory() as folder, full_disk(folder) as full:
        def build(name, options, runtime=HERE, source=source):
            subprocess.run([f'{runtime}/build.sh', source, '-o', f'{folder}/{name}', *options], check=True, env={**os.environ, 'TWK': args.twk})
            return [f'{folder}/{name}']

        def outcome(place, case, command, native):
            # The effect is a file in the folder of the shell.
            script = SHELL % PLACES[place].replace('"$@"', '"$@" "$d/effect"')
            here = '/dev/full' if native and LINUX else full
            whole = ['sh', '-c', f'full=$1; shift; {script}', 'sh', here, *command, case]
            run = subprocess.run(natively(limited(whole, LIMIT)) if native else limited(whole, LIMIT), capture_output=True, text=True,
                                 env={**os.environ, 'NO_COLOR': '1', 'TW_HEAP_MB': '500'}, stdin=subprocess.DEVNULL)
            not_killed(run.returncode, whole)
            code, *rest = run.stdout.split('\n')
            effect = rest[:1] == ['effect']
            error = re.search(r'^error: (.*)$', run.stdout, re.M)
            return int(code) if code.isdigit() else run.stdout + run.stderr, error[1] if error else None, effect

        def fits(got, want):
            """`got`, or `want` if the only difference is what else the message of the error says."""
            return want if got[0] == want[0] and got[2] == want[2] and want[1] and want[1] in (got[1] or '') else got

        def in_terminal(program):
            run = subprocess.run(natively(limited(['sh', '-c', TERMINAL, 'sh', *program, 'leaves'], LIMIT)), capture_output=True, text=True, stdin=subprocess.DEVNULL)
            # At its start the terminal can show how it writes the end of the input.
            return run.stdout.replace('\r', '').replace('^D\b\b', '') + run.stderr

        for name in 'O0', 'O2':
            program = build(name, BUILDS[name])
            for place, case, want, *_ in CASES:
                if place == 'no output' and EMULATED:
                    continue
                expect(f'{name} {place}, {case}', fits(outcome(place, case, program, True), want), want)
            library = build(f'{name}_library', BUILDS[name], source=PRINTS)
            printed = subprocess.run(natively([*library, 'in order']), capture_output=True, text=True).stdout
            expect(f'{name} a library prints between lines of the program', printed, 'first\nsecond\nthird\n' + 20000 * 'fourth\n' + 'fifth\n')
            expect(f'{name} a terminal shows all at once', in_terminal(library), AT_ONCE)
            kept = subprocess.run(natively([*library, 'leaves']), capture_output=True, text=True).stdout
            expect(f'{name} a pipe gets it later', kept, '')
            in_task = build(f'{name}_task', BUILDS[name], source=IN_TASK)
            for place, case, want in FOR_LIBRARY:
                expect(f'{name} a library, {place}, {case}', fits(outcome(place, case, in_task if case.endswith('in a task') else library, True), want), want)
        printed = subprocess.run(natively([*program, 'child']), capture_output=True, text=True).stdout
        expect('programs that this one starts end with the signal', printed, '141 \n')

        wasm = [args.twk, 'run', source, '--']
        for place, case, want, *other in CASES:
            got = fits(outcome(place, case, wasm, False), want)
            expect(f'on Wasm: {place}, {case}', got[0] if other else got, other[0] if other else want)

        for i, (name, file, pattern, replacement, shows) in enumerate(LATE):
            problem = copy_of_runtime(f'{folder}/late_{i}', file, pattern, replacement)
            expect(f'noticed: {name}', problem or in_terminal(build(f'late_{i}_program', ['-O0'], f'{folder}/late_{i}', PRINTS)), shows)

        wants = {(place, case): want for place, case, want, *_ in [*CASES, *FOR_LIBRARY]}
        for i, (name, file, pattern, replacement, noticed, shows) in enumerate(MISTAKES):
            if noticed[0] == 'no output' and EMULATED:
                continue
            problem = copy_of_runtime(f'{folder}/mistake_{i}', file, pattern, replacement)
            if problem:
                expect(name, problem, None)
                continue
            program = build(f'mistake_{i}_program', ['-O0'], f'{folder}/mistake_{i}', IN_TASK if noticed[1].endswith('in a task') else PRINTS if noticed in [c[:2] for c in FOR_LIBRARY] else source)
            got = outcome(*noticed, program, True)
            assert shows != wants[noticed]
            expect(f'noticed: {name}', fits(got, shows), shows)
    print(f'{failed} failed')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
