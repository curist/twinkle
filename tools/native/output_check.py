#!/usr/bin/env python3
"""What happens when a program cannot write what it prints (tools/native/twinkle_output.c): nobody reads it any more, the disk is
full, or there is no output at all. And a terminal shows it at once. Natively and with `twk run`, which has to end the same way.

    tools/native/output_check.py

And what happens when somebody reads it slowly: then the program waits, also if the system gives it an error instead (O_NONBLOCK).

Nothing here depends on time: who reads a pipe is gone before the program starts, or begins when the program says that there is no
more room (system/slow_reader.c). A full disk is /dev/full on Linux and a
small image of a disk on macOS. Neither needs special rights. About 30 s of processor time.
"""
import argparse
import contextlib
import errno
import os
import re
import shutil
import subprocess
import sys
import tempfile

from check import BUILDS, EMULATED, HERE, ROOT, LIMIT, change_file, copy_of_runtime, included, limited, natively, not_killed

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
# What system/slow_reader.tw prints, what the reader does, and the exit code. The places that are full: no other system has trouble with
# /dev/tty. Nobody may try again without waiting, which would be 71.
SLOW = [(place, case, 'reads', code) for place in ('pipe', 'terminal', *([] if LINUX else ['/dev/tty']))
        for case, code in (('little', 0), ('much', 0), ('both', 0), ('much as an error', 0), ('fails', 1), ('only fails', 1), ('exits', 3))]
# The reader goes away in the middle.
SLOW += [('pipe', 'much', 'goes', 0), ('pipe', 'fails', 'goes', 0)]
# Another task goes on while one waits for the reader.
SLOW += [('pipe', 'another task', 'asks', 0), ('terminal', 'another task', 'asks', 0)]
SLOW += [] if LINUX else [('pipe', 'by their names', 'answers', 0)]
# The same for a library of C, in calls/prints. On Linux, more than the buffer holds goes wrong in one call, but not without a word. In `ends` nobody has
# waited before that call, so the place is certainly full then.
SLOW_LIBRARY = [('pipe', 'little by little', 'reads', 0), *((place, 'ends', 'reads', 1 if LINUX else 0) for place in ('pipe', 'terminal'))]
SLOW_LIBRARY += [] if LINUX else [('pipe', 'in order', 'reads', 0), ('terminal', 'in order', 'reads', 0)]
NO_WAITING = 'error: cannot write the output: Resource temporarily unavailable\n'
# Mistakes: a name, a file, a pattern, its replacement, the case that has to notice it, and what is wrong then. None is for the exit code alone.
OUTPUT = 'twinkle_output.c'
SLOW_MISTAKES = [
    ('a slow reader is an error', OUTPUT, r'if \(error == EAGAIN\) tw_wait_for_file\(fd, true\);\n      else if', 'if', ('pipe', 'much', 'reads'), 'ended with 1, and never waited instead of 0'),
    ('a program does not wait, but asks all the time', OUTPUT, r'if \(error == EAGAIN\) tw_wait_for_file\(fd, true\);', 'if (error == EAGAIN) {}', ('pipe', 'much', 'reads'),
     'ended with 71, and never waited instead of 0'),
    ('a program makes the place wait', OUTPUT, r'if \(error == EAGAIN\) tw_wait_for_file\(fd, true\);', 'if (error == EAGAIN) tw_wait_for_file(fd, true), fcntl(fd, F_SETFL, 0);', ('pipe', 'little', 'reads'),
     'ended with 0, and the place is not as it was instead of 0'),
    ('a program writes again what was written', OUTPUT, r'\n      part->iov_base = [^\n]*', '', ('pipe', 'much as an error', 'reads'), 'printed something else'),
    ('a program forgets the rest', OUTPUT, r'(part->iov_len) -= done;', r'\1 = 0;', ('pipe', 'much as an error', 'reads'), 'printed something else'),
    ('the message of an error does not wait', OUTPUT, r'if \(length > 0\) tw_write_all\(2, ([^,]*), ([^;]*)\);', r'if (length > 0 && write(2, \1, \2) < 0) {}',
     ('pipe', 'only fails plainly', 'reads'), 'printed something else'),
    *([('the C library writes what it keeps', OUTPUT, r'size_t count = count_kept\(\);', 'size_t count = 0;', ('pipe', 'much', 'reads'), 'ended with 1 instead of 0'),
       ('what libraries print little by little is not written in between', OUTPUT, r'__fpending\(stdout\) > ROOM / 2', 'false', ('pipe', 'little by little', 'reads'),
        'ended with 1 instead of 0')] if LINUX else
      [('the C library writes as it likes', OUTPUT, r'stream->_write = write_for_library;', '', ('pipe', 'ends', 'reads'), 'ended with 1 instead of 0'),
       ('only what can be asked with poll is waited for', OUTPUT, r'!\(question\.revents & POLLNVAL\)', 'true', ('/dev/tty', 'much', 'reads'), 'ended with 71, and never waited instead of 0'),
       ('a file that gives nothing yet is an error', 'twinkle_host.h', r'if \(error == EAGAIN\) \{', 'if (false) {', ('pipe', 'by their names', 'answers'),
        'printed something else')]),
]
OWN_BUFFER = 'first\n' + 1000 * 'second\n' + 'third\nfourth\nfourth\nfifth\nsixth'
# A name, a file, a pattern, its replacement, the case that has to notice it, and how that ends then.
MISTAKES = [
    ('what is left at the end is not looked at', 'twinkle_output.c', r'    if \(error\) return error;\n    forget_kept\(\);(?s:.*?)EAGAIN : EIO;', '    (void)error;\n    forget_kept();\n  }\n  return 0;',
     ('a full disk', 'little'),
     (0, None, False)),
    ('nobody notices a message that is not written', 'twinkle_output.c', r'error = (is_kept && fits[^:]*:) (write_line\([^;]*\));',
     r'error = \1 (\2, 0);', ('nobody reads errors', 'message'),
     (0, None, True)),
    ('the end of a line is not written', 'twinkle_output.c', r'line \? 2 : 1', '1', ('nobody reads errors', 'empty line'),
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

        def with_own_buffer(program):
            return subprocess.run(natively([*program, 'own buffer']), capture_output=True, text=True).stdout == OWN_BUFFER

        # The reader is a program for the same system, beside the one that it reads.
        reader = f'{folder}/reader'
        target = os.environ.get('NATIVE_TARGET')
        subprocess.run([*(['zig', 'cc'] if shutil.which('zig') else ['clang']), *(['-target', target] if target else []), '-Wall', '-Werror',
                        f'{HERE}/system/slow_reader.c', *(['-lutil'] if LINUX and not target else []), '-o', reader], check=True)

        def what_is_wrong(program, place, case, then, code):
            case = case.removesuffix(' plainly')
            run = subprocess.run(natively(limited([reader, place, then, *program, case], LIMIT)), capture_output=True, stdin=subprocess.DEVNULL,
                                 env={**os.environ, 'NO_COLOR': '1'})
            ended = run.stderr.decode(errors='replace')
            if ended != str(code):
                return f'ended with {ended} instead of {code}'
            if then == 'goes':
                return None
            if code == 1 and NO_WAITING.encode() in run.stdout:
                return None if LINUX and case == 'ends' else 'did not wait'
            # The same with a pipe as others have it.
            usual = subprocess.run(natively(limited(['sh', '-c', 'echo an answer | "$@" 2>&1 | cat', 'sh', *program, case, '/dev/null', '/dev/null'], LIMIT)),
                                   capture_output=True, stdin=subprocess.DEVNULL, env={**os.environ, 'NO_COLOR': '1'}).stdout
            wanted = usual.replace(b'an answer\n\n', b'an answer\n')
            return None if run.stdout == wanted else 'printed something else'

        # Without the order of Wasm, since tasks have only one thread then.
        slow = ['-O0', *included('slow_reader.h')]
        slow_program = f'{HERE}/system/slow_reader.tw'
        of_slow, plain_of_slow = build('slow', slow, source=slow_program), build('slow_plain', [*slow, '--strip-debug'], source=slow_program)
        # What belongs to a C library goes through the preprocessor first, and would get the header twice. Only the runtime needs it.
        with open(f'{HERE}/system/slow_reader.h') as f:
            header = f.read().replace('#pragma once', '')

        def build_library(name, folder_of_runtime):
            change_file(folder_of_runtime, OUTPUT, r'\A', lambda _: header)
            return build(name, ['-O0'], folder_of_runtime, PRINTS)

        copy_of_runtime(f'{folder}/slow_library_runtime')
        library_of_slow = build_library('slow_library', f'{folder}/slow_library_runtime')
        for place, case, then, code in SLOW:
            expect(f'a slow reader, {place}, {case}, {then}', what_is_wrong(of_slow, place, case, then, code), None)
        expect('a slow reader, pipe, only fails, without a trace', what_is_wrong(plain_of_slow, 'pipe', 'only fails', 'reads', 1), None)
        for place, case, then, code in SLOW_LIBRARY:
            expect(f'a library and a slow reader, {place}, {case}', what_is_wrong(library_of_slow, place, case, then, code), None)
        codes = {(place, case, then): code for place, case, then, code in [*SLOW, *SLOW_LIBRARY]}
        for i, (name, file, pattern, replacement, noticed, shows) in enumerate(SLOW_MISTAKES):
            problem = copy_of_runtime(f'{folder}/slow_{i}', file, pattern, replacement)
            if problem:
                expect(name, problem, None)
                continue
            plain = noticed[1].endswith(' plainly')
            if noticed[1] in [x[1] for x in SLOW_LIBRARY]:
                program = build_library(f'slow_{i}_program', f'{folder}/slow_{i}')
            else:
                program = build(f'slow_{i}_program', [*slow, *(['--strip-debug'] if plain else [])], f'{folder}/slow_{i}', slow_program)
            expect(f'noticed: {name}', what_is_wrong(program, *noticed, 1 if plain else codes[noticed]), shows)

        for name in 'O0', 'O2':
            program = build(name, BUILDS[name])
            for place, case, want, *_ in CASES:
                if place == 'no output' and EMULATED:
                    continue
                expect(f'{name} {place}, {case}', fits(outcome(place, case, program, True), want), want)
            library = build(f'{name}_library', BUILDS[name], source=PRINTS)
            printed = subprocess.run(natively([*library, 'in order']), capture_output=True, text=True).stdout
            expect(f'{name} a library prints between lines of the program', printed, 'first\nsecond\nthird\n' + 20000 * 'fourth\n' + 'fifth\n')
            expect(f'{name} a library chooses another buffer', with_own_buffer(library), True)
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

        # Deno has a buffer of its own for its output. tools/js_runtime/slow_reader.test.mjs is about pipes there, and about Node.
        if target or not shutil.which('deno'):
            print('left out: a terminal that Deno writes to, which needs Deno on the system of the programs', flush=True)
        else:
            scripts = f'{ROOT}/tools/js_runtime'
            with open(f'{ROOT}/tools/deno_v8_flags') as f:
                deno = ['deno', 'run', '--no-check', '-A', f'--v8-flags={f.read().strip()}', '--preload', f'{scripts}/fixtures/tells_of_waits.mjs', f'{scripts}/deno_main.mjs', 'run', slow_program, '--']
            for case, code in (('little', 0), ('much', 0), ('both', 0), ('fails', 1)):
                expect(f'on Wasm: a slow reader, terminal, {case}', what_is_wrong([shutil.which('deno'), *deno[1:]], 'terminal', case, 'reads', code), None)

        for i, (name, file, pattern, replacement, shows) in enumerate(LATE):
            problem = copy_of_runtime(f'{folder}/late_{i}', file, pattern, replacement)
            expect(f'noticed: {name}', problem or in_terminal(build(f'late_{i}_program', ['-O0'], f'{folder}/late_{i}', PRINTS)), shows)

        problem = copy_of_runtime(f'{folder}/own_buffer', OUTPUT, r'if \(count\) \{', '{')
        expect('noticed: what is in the buffer of a library is thrown away', problem or with_own_buffer(build('own_buffer_program', ['-O0'], f'{folder}/own_buffer', PRINTS)), False)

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
