#!/usr/bin/env python3
"""A program that starts from memory in the runtime of another one, see docs/design/running-from-memory.md.

    tools/native/run_from_memory_check.py [--no-mistakes]

- system/start_image.c hands bytes to a new start of itself. That is all that runs on Linux so far.
- machine_code/start_image.tw starts images, and what they do is compared with programs that clang has made: arguments, input, output, exit codes, signals,
  errors with their places, open files, other programs that they start.
- machine_code/run_image.tw runs the same images in other processes, several at once, with an empty input.
- What is no image, or one for another runtime, is refused before anything runs.
- With the hardened runtime of macOS it needs the right to run code from memory, and says so without it.
- Only a program that uses `start_image` has the loader in it.

Then the same with mistakes in the runtime. Nothing here waits for a clock. About a minute of processor time.
"""
import argparse
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

from check import HERE, ROOT, change_file, copy_of_runtime, jobs, limited, natively, no_machine_code

MACHINE_CODE = f'{HERE}/machine_code'
RUN, START, CODE, HOST, PROCESS = 'twinkle_run_image.h', 'twinkle_start_image.c', 'twinkle_machine_code.h', 'twinkle_host.h', 'twinkle_process.c'
SAYS = '''use @std.fs
use @std.io.stdin
use @std.proc

for arg in proc.args().slice(1, proc.args().len()) { println("[${arg}]") }
text := ""
for !stdin.eof() {
  text = .concat(String.from_utf8(stdin.read_chunk(1000)).unwrap())
}
println("input <${text}> in ${proc.cwd()}, ${proc.env("ONE")}")
println("open: ${fs.list_dir("/dev/fd").unwrap().map(fn(e) { e.name }).sort()}")
child := proc.command(["/bin/ls", "/dev/fd"]).run().unwrap()
println("open in another program: ${child.stdout.trim().split("\\n")}")
println(Task.spawn(fn() { text.len() }).await())
eprintln("to stderr")
proc.exit(7)
'''
FAILS = '''type Point = .{ x: Int, names: Vector<String> }
fn at(xs: Vector<Int>, i: Int) Int { xs[i] }

println("before ${Point.{ x: 1, names: ["a"] }.names}")
println(at([1, 2], 5))
'''
# Only the end of its input ends it, or a signal.
WAITS = '''use @std.io.stdin
use @std.io.stdout
stdout.write_text("here\\n")
_ := stdin.read_chunk(10)
println("end")
'''
PROGRAMS = {'says': SAYS, 'fails': FAILS, 'waits': WAITS}
SYSTEM = 'linux' if 'linux' in os.environ.get('NATIVE_TARGET', sys.platform) else 'darwin'
ARGUMENTS = ['a b', '', '(image 1)', '--made', '日本']


def outcome(command, **options):
    p = subprocess.run(limited(command, 100), capture_output=True, text=True, **{'input': 'some\ninput', **options})
    return p.stdout, p.stderr, p.returncode


# What the system does in system/start_image.c, and what that says then.
HANDED = '[name][word][][(image 1)][a b]\n'
CASES = {
    'as usual': ('', None, HANDED),
    'no memory': ('', ('ftruncate(m->file, (off_t)m->size)', '(errno = ENOMEM, -1)'), 'there is no memory for the program: ENOMEM\n'),
    'no start': ('', ('execv(next.path, next.words)', 'errno = ENOENT'), 'this program does not start again: ENOENT\n'),
    'the name stays': ('darwin', ('shm_unlink(name)', '(shm_unlink(name), errno = EPERM, -1)'), 'the memory for the program keeps its name: EPERM\n'),
    'the name is there already': ('darwin', ('file = shm_open(name, O_RDWR | O_CREAT | O_EXCL, 0);',
                                             'static bool again; file = again ? shm_open(name, O_RDWR | O_CREAT | O_EXCL, 0) : (errno = EEXIST, -1); again = true;'), HANDED),
}


def hands_over(twk, folder, name, mistake=None):
    """What is wrong with the memory between two starts, without an image."""
    _, change, want = CASES[name]
    here = f'{folder}/over{abs(hash((name, mistake)))}'
    copy_of_runtime(here)
    for old, new in filter(None, (mistake, change)):
        make_change(here, START, old, new)
    p = subprocess.run([f'{here}/build.sh', f'{HERE}/system/start_image.c', '-o', f'{here}/over', '-DTW_NEVER_FREE'], capture_output=True, text=True, env={**os.environ, 'TWK': twk})
    if p.returncode:
        sys.exit(f'{name}: does not build\n{p.stderr[:3000]}')
    got = outcome(natively([f'{here}/over']))
    return [] if got == (want, '', 0) else [f'{got}']


def make_change(folder, file, old, new):
    wrong = change_file(folder, file, re.escape(old), lambda _: new)
    if wrong:
        sys.exit(f'{file}: {old}: {wrong}')


def make_programs(twk, folder):
    """The same programs from clang and as images."""
    for name, source in PROGRAMS.items():
        with open(f'{folder}/{name}.tw', 'w') as f:
            f.write(source)
        subprocess.run([f'{HERE}/build.sh', f'{folder}/{name}.tw', '-o', f'{folder}/{name}'], check=True, env={**os.environ, 'TWK': twk})
        subprocess.run([twk, 'run', f'{ROOT}/boot/tests/make_whole_program.tw', '--', f'{folder}/{name}.tw', f'{folder}/{name}'], check=True)
    with open(f'{folder}/says.image', 'rb') as f:
        image = bytearray(f.read())
    image[5] ^= 1
    with open(f'{folder}/other.image', 'wb') as f:
        f.write(image)


def build_starter(twk, runtime, out, name='start_image'):
    p = subprocess.run([f'{runtime}/build.sh', f'{MACHINE_CODE}/{name}.tw', '-o', out], capture_output=True, text=True, env={**os.environ, 'TWK': twk})
    return p.stderr[:3000] if p.returncode else ''


def signals(command):
    """A program that waits gets signals itself, and its number is that of the process that was started."""
    problems = []
    for ignored in False, True:
        before = (lambda: signal.signal(signal.SIGHUP, signal.SIG_IGN)) if ignored else None
        with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, preexec_fn=before) as p:
            first = p.stdout.readline()
            p.send_signal(signal.SIGHUP)
            # One that ignores the signal needs its input to go on.
            rest = p.communicate('x')[0] if ignored else p.stdout.read()
        want = ('here\n', 'end\n', 0) if ignored else ('here\n', '', -signal.SIGHUP)
        if (first, rest, p.returncode) != want:
            problems.append(f'a signal, {"ignored" if ignored else "not ignored"}: {(first, rest, p.returncode)}')
    return problems


def wrong_images(starter, programs):
    problems = []
    for what, command, text in (
            ('another runtime', [starter, f'{programs}/other.image', 'x'], 'it was made for another runtime'),
            ('a file with something else', [starter, f'{programs}/says.tw', 'x'], 'it was made for another runtime'),
            ('an empty one', [starter, '/dev/null', 'x'], 'there is no memory for the program'),
            ('no name', [starter, f'{programs}/says.image'], 'a program needs a name'),
            ('no open file', [starter, '(image 77)'], 'there is none'),
            ('a file without a size', [starter, '(image 0)'], 'there is none'),
            ('no number', [starter, '(image )'], 'the word for it is not complete'),
            ('more behind the number', [starter, '(image 5) x'], 'the word for it is not complete'),
            ('no end', [starter, '(image 5'], 'the word for it is not complete')):
        out, error, code = outcome(command)
        if out or text not in error or error.count('\n') != 1 or code not in (1, 5):
            problems.append(f'{what}: {(out, error, code)}')
    return problems


def wrong_with(starter, programs):
    """What a starter does in another way than programs of clang do."""
    problems = []
    environment = {'PATH': '/usr/bin:/bin', 'ONE': 'two', 'TMPDIR': f'{programs}/closed'}
    for name in 'says', 'fails':
        # Nobody can write where it runs, or where new files usually are.
        options = {'cwd': f'{programs}/closed', 'env': environment}
        want = outcome([f'{programs}/{name}', *ARGUMENTS], **options)
        got = outcome([starter, f'{programs}/{name}.image', f'{programs}/{name}.tw', *ARGUMENTS], **options)
        if got != want:
            problems.append(f'{name}: {got}\n  wanted {want}')
    problems += signals([starter, f'{programs}/waits.image', 'waits'])
    return problems + wrong_images(starter, programs)


def wrong_in_others(runner, programs):
    """The same for images that run in another process."""
    problems = []
    for name in 'says', 'fails':
        command = [f'{programs}/{name}', *ARGUMENTS]
        want = outcome(command, input='')
        got = outcome([runner, f'{programs}/{name}.image', f'{programs}/{name}.tw', *ARGUMENTS])
        if got != want:
            problems.append(f'{name}: {got}\n  wanted {want}')
    for what, arguments, text, code in (('another runtime', [f'{programs}/other.image', 'x'], 'it was made for another runtime', 1),
                                        ('an empty one', ['/dev/null', 'x'], 'there is no memory for the program', 5),
                                        ('no name', [f'{programs}/says.image'], 'a program needs a name', 5)):
        got = outcome([runner, *arguments])
        if got[0] or text not in got[1] or got[2] != code:
            problems.append(f'{what}: {got}')
    return problems


# What a release has to ask the system for.
ENTITLEMENTS = '''<?xml version="1.0" encoding="UTF-8"?>
<plist version="1.0"><dict><key>com.apple.security.cs.allow-jit</key><true/></dict></plist>
'''


def signed(starter, programs, folder):
    """A copy that is signed on this machine like a release, with the right to run code from memory and without it."""
    with open(f'{folder}/entitlements', 'w') as f:
        f.write(ENTITLEMENTS)
    problems = []
    want = outcome([f'{programs}/fails', 'a'])
    refused = ('', 'error: internal: the program cannot run from memory: the system gives no memory for code\n', 1)
    for name, options, expected in ('with_right', ['--entitlements', f'{folder}/entitlements'], want), ('without', [], refused):
        copy = f'{folder}/{name}'
        shutil.copy(starter, copy)
        subprocess.run(['codesign', '--force', '--sign', '-', '--options', 'runtime', *options, copy], check=True, capture_output=True)
        got = outcome([copy, f'{programs}/fails.image', f'{programs}/fails.tw', 'a'])
        if got != expected:
            problems.append(f'{name}: {got}\n  wanted {expected}')
    return problems


def loader_is_in(exe):
    with open(exe, 'rb') as f:
        return b'the word for it is not complete' in f.read()


# A name, a file of the runtime, what is there once, what comes in its place, and a word of the problem that it makes.
MISTAKES = [
    ('the image stays open', RUN, '  close((int)file);\n', '', 'says'),
    ('the word stays', RUN, '  for (int i = 1; i < count; i++) words[i] = words[i + 1];\n  tw_main(count - 1,', '  tw_main(count,', 'says'),
    ('another runtime does not matter', RUN, 'size >= sizeof image->agreed && memcmp', 'false && memcmp', 'another runtime'),
    ('what comes behind the number does not matter', RUN, 'strcmp(end, ")")', 'false', 'more behind the number'),
    ('one address is missing', CODE, 'i < p->runtime_size / 8; i++) addresses', 'i + 1 < p->runtime_size / 8; i++) addresses', 'says'),
    ('errors have no places', CODE, '.call_tables = p->positions_size ? call_tables : 0', '.call_tables = 0', 'fails'),
    ('one argument is missing', START, 'for (size_t i = 1; i <= count; i++) to->words[i + 1]', 'for (size_t i = 2; i <= count; i++) to->words[i]', 'says'),
    ('no name does not matter', HOST, 'if (TW_LENGTH(arguments) < 1) return tw_new_text', 'if (false) return tw_new_text', 'no name'),
    ('the image is not for the next program', START, 'if (!fcntl(s->memory.file, F_SETFD, 0)) execv', 'execv', 'says'),
]
# The same for machine_code/run_image.tw.
IN_OTHERS = [
    ('the other process does not get the image', PROCESS, 'fcntl(s->image->file, F_SETFD, 0)', 'false', 'says'),
    ('the image stays open behind a start', PROCESS, '  else close(s->image->file);\n', '', 'says'),
    ('the word is missing', PROCESS, 's->path = next.path, s->words = next.words', 's->path = next.path', 'says'),
]
# The same for system/start_image.c, on each system: with the case that notices it.
OVER = [
    ('others keep their rights', 'linux', 'as usual', 'fchmod(file, 0)', '0'),
    ('a name that stays does not matter', 'darwin', 'the name stays', '    m->file = file;\n    tw_image_failed(m, "the memory for the program keeps its name");\n    return -1;\n', ''),
    ('a name that is there ends it', 'darwin', 'the name is there already', 'file < 0 && tw_errno() == EEXIST', 'false'),
    ('others have rights', 'darwin', 'as usual', 'O_EXCL, 0)', 'O_EXCL, 0666)'),
    ('it can still be changed', 'linux', 'as usual', 'F_SEAL_WRITE | ', ''),
    ('it can still be made shorter', 'linux', 'as usual', 'F_SEAL_SHRINK | ', ''),
    ('its memory stays after an error', '', 'no start', '  m->at = 0, m->file = -1;\n', ''),
]


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--twk', default=os.path.abspath(os.environ.get('TWK', f'{ROOT}/target/twk')))
    p.add_argument('--no-mistakes', action='store_true')
    p.add_argument('--jobs', type=int, default=jobs(4))
    args = p.parse_args()
    failed = []

    def say(name, problems):
        failed.extend(problems)
        print(f'{"FAILED" if problems else "ok":7}{name}' + ''.join(f'\n  {x}' for x in problems), flush=True)

    with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(args.jobs) as pool:
        def over(name):
            return hands_over(args.twk, folder, name)

        def over_with(case):
            _, _, name, old, new = case
            return [] if hands_over(args.twk, folder, name, (old, new)) else ['not noticed']

        cases = [name for name, (system, *_) in CASES.items() if system in ('', SYSTEM)]
        for name, problems in zip(cases, pool.map(over, cases)):
            say(f'handing over, {name}', problems)
        mistakes = [] if args.no_mistakes else [m for m in OVER if m[1] in ('', SYSTEM)]
        for case, problems in zip(mistakes, pool.map(over_with, mistakes)):
            say(case[0], problems)
        if no_machine_code():
            print('images only run on macOS with arm64 so far')
            return 1 if failed else 0

        programs = f'{folder}/programs'
        os.makedirs(f'{programs}/closed')
        os.chmod(f'{programs}/closed', 0o500)
        make_programs(args.twk, programs)
        starter = f'{folder}/start'
        wrong = build_starter(args.twk, HERE, starter)
        say('images', [wrong] if wrong else wrong_with(starter, programs))
        runner = f'{folder}/run'
        wrong = build_starter(args.twk, HERE, runner, 'run_image')
        say('images in other processes', [wrong] if wrong else wrong_in_others(runner, programs))
        say('who has the loader', [] if loader_is_in(starter) and not loader_is_in(f'{programs}/says') else ['not only those that use `start_image`'])

        say('signed like a release', signed(starter, programs, folder))

        def mistake(case):
            number, (source, wrong_in, (name, file, old, new, word)) = case
            here = f'{folder}/changed{number}'
            copy_of_runtime(here)
            make_change(here, file, old, new)
            wrong = build_starter(args.twk, here, f'{here}/start', source)
            problems = [f'does not build: {wrong}'] if wrong else wrong_in(f'{here}/start', programs)
            return name, [] if not wrong and any(x.startswith(word) for x in problems) else [f'not noticed: {problems}']

        if not args.no_mistakes and not failed:
            for name, problems in pool.map(mistake, enumerate([('start_image', wrong_with, m) for m in MISTAKES]
                                                                 + [('run_image', wrong_in_others, m) for m in IN_OTHERS])):
                say(name, problems)
    print(f'{len(failed)} failed')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
