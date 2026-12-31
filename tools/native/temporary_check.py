#!/usr/bin/env python3
"""Temporary files, and removing a folder with all that is in it (tools/native/twinkle_host_temporary.h, and
tools/js_runtime/node_host.mjs for Wasm). check.py compares both with programs/temporary_files.tw. Here is what that cannot see: the
folder in TMPDIR, several programs at once, few open files, folders that somebody changes while they are removed, and mistakes
in both versions.

    tools/native/temporary_check.py [--builds types,check]

Everything happens in new folders of the test. About a minute of processor time.
"""
import argparse
import glob
import os
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

from check import BUILDS, HERE, ROOT, WITH_FOLDER, change_file, copy_of_runtime, jobs, natively, outcome

PROGRAM = f'{HERE}/programs/temporary_files.tw'
CASES = f'{HERE}/system/temporary.tw'
HEADER = 'twinkle_host_temporary.h'

# TMPDIR, or none, and where new files are, or why there are none. $F is the folder of the case, and the program runs in `here` in it.
PLACES = [
    (None, '/tmp/'),
    ('', '/tmp/'),
    ('$F/a b/日本', 'FOLDER/a b/日本/'),
    ('$F/a b/', 'FOLDER/a b/'),
    ('$F/here/../a b/./日本//', 'FOLDER/a b/日本/'),
    ('$F/link', 'FOLDER/link/'),
    ('below', 'HERE/below/'),
    ('.', 'HERE/'),
    ('$F/missing', 'not found'),
    ('$F/closed', 'denied'),
    ('$F/file', "ENOTDIR: not a directory, {call} 'FOLDER/file/twinkle_XXXXXX'"),
]
# The scripts get the program with its arguments, of which the folder is the last one.
FOLDER = 'for F; do :; done; '
# `twk` does not even start with the other places, because Deno looks for its own files there.
FOR_DENO = [place for place in PLACES if place[0] is None or place[0].startswith('$F/') and '/..' not in place[0]]
# What the program leaves behind if it has a mistake goes with the folder too.
IN_FOLDER = FOLDER + 'export TMPDIR="$F"; "$0" "$@"'
# The rights must not depend on what the user allows others in general. %s is the command for TMPDIR.
IN_PLACE = FOLDER + ('umask 000; mkdir -p "$F/a b/日本" "$F/closed" "$F/here/below"; touch "$F/file"; ln -s "a b" "$F/link"; '
                     'chmod 500 "$F/closed"; cd "$F/here"; %s; "$0" "$@"')
# Each program writes down what it made. Then: what is there twice, how many there are, and how many files really.
AT_ONCE = FOLDER + ('export TMPDIR="$F/new"; mkdir "$TMPDIR"; for i in 1 2 3 4 5 6; do "$0" "$@" > "$F/out$i" & done; wait; '
                    'cat "$F"/out* | sort | uniq -d | head -3; cat "$F"/out* | wc -l; ls "$TMPDIR" | wc -l')

# What somebody else does at a bad moment, put into the runtime: a pattern, what comes before it, and how the case ends.
RACES = {
    'a link takes the place of a folder': (
        r'(    int below = openat\(fd, name, TW_FOLDER\);)',
        '    if (!strcmp(name, "victim")) {\n'
        '      if (!renameat(fd, name, fd, "../changed")) symlinkat("../outside", fd, name);\n    }\n'),
    'a folder moves while it is open': (
        r'(  int above = openat\(fd, "\.\.", TW_FOLDER\), error = 0;)',
        '  if (renameat(fd, "../../tree/victim", fd, "../../outside/victim")) tw_trap("nothing moved");\n'
        '  close(openat(fd, "../../changed", O_CREAT | O_WRONLY, 0600));\n'),
}
# A folder that has moved there is one more, and has to stay.
SAFE = {
    'a link takes the place of a folder': b'an error: true\nthe change happened: true\noutside: 21, with the file: true\n',
    'a folder moves while it is open': b'an error: true\nthe change happened: true\noutside: 22, with the file: true\n',
}

# A name, what notices it, a pattern in the header that is there once, and what comes in its place.
MISTAKES = [
    ('others can look into a folder', 'program', r'!mkdtemp\(path\)', '(!mkdtemp(path) || chmod(path, 0755))'),
    ('others can read a file', 'program', r'if \(fd >= 0\) close\(fd\);\n  return error;', 'if (fd >= 0) fchmod(fd, 0644), close(fd);\n  return error;'),
    ('a file may be there already', 'program', r'\(fd = mkostemp\(path, O_CLOEXEC\)\) < 0', '(fd = open(path, O_RDWR | O_CREAT | O_CLOEXEC, 0600)) < 0'),
    ('a new file stays open', 'few open files', r'if \(fd >= 0\) close\(fd\);\n  return error;', 'return error;'),
    ('links are followed', 'program', r'&info, AT_SYMLINK_NOFOLLOW', '&info, 0'),
    ('hidden files stay', 'program', r'if \(!strcmp\(e->d_name, "\."\) \|\| !strcmp\(e->d_name, "\.\."\)\) continue;', "if (*e->d_name == '.') continue;"),
    ('an error does not say what it is about', 'program', r'if \(!r\.where\) return', 'return'),
    ('an entry that stays is no error', 'program', r'  tw_note_error\(r, error, true\);\n  return fd;', '  return fd;'),
    ('folders on the way down stay open', 'few open files', r'      close\(fd\);\n      return below;', '      return below;'),
    ('folders on the way up stay open', 'few open files', r'  close\(fd\);\n  free\(r->folders\[--r->depth\]\.names\);', '  free(r->folders[--r->depth].names);'),
    ('a link counts as a folder', 'a link takes the place of a folder', r'O_DIRECTORY \| O_NOFOLLOW', 'O_DIRECTORY'),
    ('nobody looks where the way up leads', 'a folder moves while it is open',
     r'info\.st_dev != f->device \|\| info\.st_ino != f->number', 'false'),
]
# The same for Wasm, in node_host.mjs.
MISTAKES_IN_JS = [
    ('others can read a file', 'program', r'"wx", 0o600', '"wx", 0o644'),
    ('a file may be there already', 'at once', r'Math\.random\(\)\.toString\(36\)\.slice\(2\);\n    try \{\n      closeSync\(openSync\(path, "wx"',
     '"same";\n    try {\n      closeSync(openSync(path, "w"'),
    ('links are followed', 'program', r'if \(!lstatSync\(at\)', 'if (!statSync(at)'),
    ('an error does not say what it is about', 'program', r'\n      if \(at !== path\) delete first\.code;', ''),
    ('an entry that stays is no error', 'program', r' \|\| first\) return;', ' || at !== path) return;'),
]


def node(runtime):
    return ['env', f'BOOT_WASM={os.path.realpath(f"{ROOT}/target/boot.wasm")}', 'node', f'{runtime}/node_main.mjs', 'run']


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--twk', default=os.environ.get('TWK', f'{ROOT}/target/twk'))
    p.add_argument('--builds', default=','.join(b for b in ('types', 'check') if b in BUILDS))
    args = p.parse_args()
    failed = 0

    def expect(name, got, want):
        nonlocal failed
        failed += got != want
        print(f'{"ok" if got == want else "FAILED":7}{name}' + ('' if got == want else f': {got}, wanted {want}'), flush=True)

    with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(jobs(4)) as pool:
        in_c = {}
        for path in PROGRAM, CASES:
            in_c[path] = f'{folder}/{os.path.basename(path)[:-3]}'
            subprocess.run([os.environ.get('TWK_BUILDS', args.twk), 'build', path, '--c-files', in_c[path]], check=True, stdout=subprocess.DEVNULL)

        def build(path, name, options, runtime=HERE):
            subprocess.run([f'{runtime}/build.sh', in_c[path], '-o', f'{folder}/{name}', *options], check=True)
            return f'{folder}/{name}'

        def in_shell(script, how):
            """`how` is a command for the program with its case, and the folder comes behind it."""
            return [*WITH_FOLDER, 'sh', '-c', script, *how]

        def few_files(program):
            return in_shell(f'ulimit -n 40; {IN_FOLDER}', [program, 'few open files'])

        few = (b'wide: ok\ndeep: ok\nthey exist: false false\n', None, 0)
        # Nothing is there twice.
        at_once = ['600', '600']
        want = outcome(in_shell(IN_FOLDER, [args.twk, 'run', PROGRAM, '--']))
        expect('the program on Wasm', (want[0].count(b'\n') > 50, *want[1:]), (True, None, 0))

        # ── What is right ──
        def look_at(name, how, places):
            for where, result in places:
                script = IN_PLACE % ('unset TMPDIR' if where is None else f'export TMPDIR="{where}"')
                rights = {'dir': 'drwx------', 'file': '-rw-------'}
                wanted = ''.join(f'{kind}: {result}, new: true, {rights[kind]}\n' if result.endswith('/') else
                                 f'{kind}: {result.format(call=call)}\n' for kind, call in (('dir', 'mkdtemp'), ('file', 'mkstemp')))
                yield f'{name}, TMPDIR {where!r}', in_shell(script, [*how, 'place']), (wanted.encode(), None, 0)

        def count(command):
            said = outcome(command)
            return said[0].decode().split(), *said[1:]

        def at_once_with(how):
            return in_shell(AT_ONCE, [*how, 'many'])

        programs = {'Wasm': [args.twk, 'run', CASES, '--']}
        for name in args.builds.split(','):
            programs[name] = [build(CASES, f'cases_{name}', BUILDS[name])]
        looks = [(name, natively(command) if where != 'Wasm' else command, wanted) for where, how in programs.items()
                 for name, command, wanted in look_at(where, how, FOR_DENO if where == 'Wasm' else PLACES)]
        if shutil.which('node'):
            looks += look_at('Node', [*node(f'{ROOT}/tools/js_runtime'), CASES, '--'], PLACES)
        for (name, _, wanted), got in zip(looks, pool.map(lambda look: outcome(look[1]), looks)):
            expect(name, got, wanted)
        for where, how in programs.items():
            command = at_once_with(how)
            expect(f'{where}, several programs at once', count(natively(command) if where != 'Wasm' else command), (at_once, None, 0))
            if where != 'Wasm':
                expect(f'{where}, few open files', outcome(natively(few_files(how[0]))), few)

        # ── Somebody else ──
        races = {}
        for n, (name, (pattern, before)) in enumerate(RACES.items()):
            races[name] = f'{folder}/race_{n}'
            expect(f'the place where {name}', copy_of_runtime(races[name], HEADER, pattern, before.replace('\\', r'\\') + r'\1'), None)
            program = build(CASES, f'race_{n}.exe', BUILDS['types'], races[name])
            expect(name, outcome(natively([*WITH_FOLDER, program, name])), (SAFE[name], None, 0))

        # ── Mistakes ──
        def judge(got, wanted):
            return 'noticed' if got != wanted else 'nobody notices it'

        def notices(numbered):
            n, (name, by, pattern, instead) = numbered
            here = f'{folder}/mistake_{n}'
            shutil.copytree(races[by], here) if by in races else copy_of_runtime(here)
            problem = change_file(here, HEADER, pattern, lambda _: instead)
            if problem:
                return name, problem
            path = PROGRAM if by == 'program' else CASES
            program = build(path, f'mistake_{n}.exe', BUILDS['types'], here)
            command, wanted = {
                'program': (in_shell(IN_FOLDER, [program]), want),
                'few open files': (few_files(program), few),
            }.get(by) or ([*WITH_FOLDER, program, by], (SAFE[by], None, 0))
            return name, judge(outcome(natively(command)), wanted)

        for name, result in pool.map(notices, enumerate(MISTAKES)):
            expect(f'mistake: {name}', result, 'noticed')

        # Node, since `twk` has these files inside.
        def on_node(name, by, *change):
            here = f'{folder}/js_{name}'
            os.makedirs(here)
            for file in glob.glob(f'{ROOT}/tools/js_runtime/*.mjs'):
                shutil.copy(file, here)
            problem = change_file(here, 'node_host.mjs', *change) if change else None
            if problem:
                return problem
            run = node(here)
            if by == 'program':
                return judge(outcome(in_shell(IN_FOLDER, [*run, PROGRAM, '--'])), want)
            return judge(count(at_once_with([*run, CASES, '--'])), (at_once, None, 0))

        def notices_in_js(numbered):
            n, (_, by, pattern, instead) = numbered
            return on_node(f'mistake_{n}', by, pattern, lambda _: instead)

        if shutil.which('node'):
            for by, result in zip(('program', 'at once'), pool.map(on_node, ('right_1', 'right_2'), ('program', 'at once'))):
                expect(f'without a mistake on Node: {by}', result, 'nobody notices it')
            for (name, *_), result in zip(MISTAKES_IN_JS, pool.map(notices_in_js, enumerate(MISTAKES_IN_JS))):
                expect(f'mistake on Node: {name}', result, 'noticed')
        else:
            print('there is no node, so nobody looks at mistakes in node_host.mjs')
    print(f'{failed} failed')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
