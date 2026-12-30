#!/usr/bin/env python3
"""That tools/native/build.sh compiles only what changed, and that nobody can tell from the program.

    tools/native/files_check.py

A program is edited step by step. After each step clang has to compile exactly the files whose text is new, and
the program has to be the same, byte for byte, as one from an empty store. This happens with traces and without.
A build of `twk` that makes the same tables must not compile anything again. Then the ways in which a store could
break: other options or headers, two builds at once, a build that somebody ends, a store that is too large or
that disappears. All of this counts files and measures no time.
"""
import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile

from check import HERE, ROOT, copy_of_runtime, read_c

ENTRY = 'examples/performance/native/awfy.tw'


def moved(text):
    """The first function of `queens` becomes the last one."""
    start, end = text.index('fn get_row_column('), text.index('// Returns true if')
    return f'{text[:start]}{text[end:]}\n{text[start:end]}'


# A name, a file of examples/performance/awfy/twinkle with a text and what comes in its place, or a function that
# changes it, and the most files that clang may compile then. `program` is one of them if a type, a global or a constant
# is new. With traces there is one more, which has the positions of all functions.
EDITS = [
    ('a comment', 'nbody', 'fn ', '// Nothing.\nfn ', 0),
    ('the body of a function', 'bounce', '1309', '1307', 1),
    ('a function in another place', 'queens', 'fn get_row_column(', moved, 0),
    ('a new function that nobody calls', 'queens', '\nfn ', '\nfn unused(n: Int) Int { n + 1 }\n\nfn ', 0),
    ('a new type', 'towers', '\npub fn run(', '\ntype Extra = .{ a: Int, b: Vector<Extra> }\n\n'
     'extra := Cell.new(Extra.{ a: 1, b: [] })\n\npub fn run(', 3),
]


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--twk', default=os.path.abspath(os.environ.get('TWK', f'{ROOT}/target/twk')))
    args = p.parse_args()
    failed = 0

    def report(name, problem=''):
        nonlocal failed
        failed += bool(problem)
        print(f'{"FAILED" if problem else "ok":7}{name}' + (f': {problem}' if problem else ''), flush=True)

    with tempfile.TemporaryDirectory() as folder:
        shutil.copytree(f'{ROOT}/examples/performance', f'{folder}/examples/performance')
        shutil.copy(f'{ROOT}/twinkle.toml', folder)
        stores = 0

        def empty():
            nonlocal stores
            stores += 1
            return f'{folder}/store{stores}'

        def command(name, store, *options, script=f'{HERE}/build.sh', **environment):
            """Each program is in a folder of its own, since its name is in its signature on macOS."""
            os.makedirs(f'{folder}/{name}', exist_ok=True)
            return ([script, f'{folder}/c', '-o', f'{folder}/{name}/program', '--verbose', *options],
                    {**os.environ, 'NATIVE_STORE': store, **environment})

        def build(name, store, *options, **more):
            """The names of the files that clang compiled, how many there are, and the program."""
            words, environment = command(name, store, *options, **more)
            built = subprocess.run(words, env=environment, capture_output=True, text=True)
            said = re.search(r'compiled (\d+) of (\d+) files:(.*)', built.stderr)
            if built.returncode or not said:
                raise RuntimeError(f'{name}: {built.stderr[:2000]}')
            names = said[3].split()
            assert len(names) == int(said[1])
            return names, int(said[2]), read(name)

        def read(name):
            with open(f'{folder}/{name}/program', 'rb') as f:
                return f.read()

        def write(*options):
            """Always into the same folder, as somebody would who edits a program."""
            subprocess.run([args.twk, 'build', f'{folder}/{ENTRY}', '--c-files', f'{folder}/c', *options],
                           check=True, stdout=subprocess.DEVNULL)
            return read_c(f'{folder}/c')

        # ── Edits ──
        for kind, options in ('without traces', ['--strip-debug']), ('with traces', []):
            store = empty()
            before = write(*options)
            names, of, program = build('first', store)
            report(f'{kind}, a first build compiles everything', '' if len(names) == of else f'{len(names)} of {of}')
            names, _, again = build('again', store)
            report(f'{kind}, the same program again', f'compiles {names}' if names else '' if again == program else 'other bytes')

            for i, (name, file, old, new, most) in enumerate(EDITS):
                path = f'{folder}/examples/performance/awfy/twinkle/{file}.tw'
                with open(path) as f:
                    text = f.read()
                if old not in text:
                    report(name, f'no {old!r} in {path}')
                    continue
                with open(path, 'w') as f:
                    f.write(new(text) if callable(new) else text.replace(old, new, 1))
                after = write(*options)
                names, _, program = build(f'edit{i}', store)
                changed = sorted(f for f in after if before.get(f) != after[f])
                before = after
                functions = [f for f in names if f != 'positions.c']
                problem = ''
                if sorted(names) != changed:
                    problem = f'compiles {sorted(names)}, and new are {changed}'
                elif len(functions) > most or most and not functions or not options and not most and not names:
                    problem = f'compiles {names}'
                elif build(f'whole{i}', empty())[2] != program:
                    problem = 'other bytes than with an empty store'
                report(f'{kind}, {name}', problem)
            if options:
                shutil.copytree(f'{ROOT}/examples/performance', f'{folder}/examples/performance', dirs_exist_ok=True)

        # ── The compiler, which makes the tables of calls ──
        def compiler(name, line=''):
            """Another file than `twk` that does the same, after `line`."""
            path = f'{folder}/{name}'
            with open(path, 'w') as f:
                f.write(f'#!/usr/bin/env bash\n{line}\nexec "{args.twk}" "$@"\n')
            os.chmod(path, 0o755)
            return path

        names, _, again = build('rebuilt', store, TWK=compiler('rebuilt_twk'))
        report('another build of the compiler', f'compiles {names}' if names else '' if again == program else 'other bytes')
        with open(f'{folder}/c/traces.txt') as f:
            version = f.read().strip()
        with open(f'{folder}/c/traces.txt', 'w') as f:
            f.write('later\n')
        words, environment = command('wrong_version', store)
        ended = subprocess.run(words, env=environment, capture_output=True, text=True)
        report('C and tables from different compilers', '' if ended.returncode and 'later' in ended.stderr else f'no error: {ended.stderr}')
        names, _, again = build('later', store, TWK=compiler('later_twk', 'set -- "${@/#later/' + version + '}"'))
        with_tables = sorted(f for f, text in before.items() if '\n#line 1 "twinkle/' in text)
        report('another version of the tables', f'compiles {names}, and tables are in {with_tables}' if sorted(names) != with_tables else
               '' if again == program else 'other bytes')
        with open(f'{folder}/c/traces.txt', 'w') as f:
            f.write(f'{version}\n')

        # ── The folder with the C ──
        with open(f'{folder}/c/left_over.c', 'w') as f:
            f.write('This is no C.\n')
        names, _, again = build('left_over', store)
        report('a file of an earlier build', f'compiles {names}' if names else '' if again == program else 'other bytes')
        # Then all hashes are others, and the functions still have their places in the program.
        texts = {file: text for file, text in read_c(f'{folder}/c').items() if file.endswith('.c')}
        for file in texts:
            with open(f'{folder}/c/{file}', 'a') as f:
                f.write('// A comment.\n')
        report('comments in all files', '' if build('comments', empty())[2] == program else 'another program')
        for file, text in texts.items():
            with open(f'{folder}/c/{file}', 'w') as f:
                f.write(text)
        os.rename(f'{folder}/c/files.txt', f'{folder}/list')
        for name, make in [('no list', lambda: None), ('an empty list', lambda: open(f'{folder}/c/files.txt', 'w').close())]:
            make()
            words, environment = command('no_list', store)
            ended = subprocess.run(words, env=environment, capture_output=True, text=True)
            report(name, '' if ended.returncode and 'files.txt is missing, or empty' in ended.stderr else f'no error: {ended.stderr}')
        os.replace(f'{folder}/list', f'{folder}/c/files.txt')

        # ── What else goes into a file ──
        names, of, _ = build('option', store, '-DTW_COUNT')
        report('another option', '' if len(names) == of else f'compiles {len(names)} of {of}')
        runtime = f'{folder}/runtime'
        copy_of_runtime(runtime)
        # With the same C library for Linux: the one that zig makes in another cache has other bytes.
        cache = os.environ.get('ZIG_GLOBAL_CACHE_DIR', f'{ROOT}/target/zig-cache')
        names, of, copied = build('copy', store, script=f'{runtime}/build.sh', ZIG_GLOBAL_CACHE_DIR=cache)
        report('the runtime in another folder', f'compiles {names}' if names else '' if copied == program else 'other bytes')
        with open(f'{runtime}/twinkle_host.h', 'a') as f:
            f.write('// Nothing.\n')
        names, of, _ = build('header', store, script=f'{runtime}/build.sh')
        report('a changed header', '' if len(names) == of else f'compiles {len(names)} of {of}')

        # ── A store that breaks ──
        shared = empty()
        both = [command(name, shared) for name in ('one', 'other')]
        running = [subprocess.Popen(words, env=environment, stderr=subprocess.PIPE, text=True) for words, environment in both]
        errors = [r.communicate()[1] for r in running]
        report('two builds at once', '\n'.join(errors) if any(r.returncode for r in running) else
               '' if read('one') == read('other') == program else 'other bytes')

        # Stands for clang and does something else at the first file that it compiles.
        def clang(name, act):
            real = 'zig cc' if shutil.which('zig') else 'clang'
            if os.environ.get('NATIVE_TARGET'):
                real += f' -target {os.environ["NATIVE_TARGET"]}'
            path = f'{folder}/{name}'
            with open(path, 'w') as f:
                f.write(f'#!/usr/bin/env bash\nif [[ " $* " == *" -c "* ]] && mkdir "{path}.once" 2>/dev/null; then\n'
                        f'  output="${{@: -1}}"\n  {act}\nfi\nexec {real} "$@"\n')
            os.chmod(path, 0o755)
            return path

        ended = empty()
        half = clang('half', 'echo half > "$output"; exit 1')
        words, environment = command('ended', ended, CC=half)
        code = subprocess.run(words, env=environment, capture_output=True).returncode
        good = build('reference', empty(), CC=half)[2]
        names, _, after = build('ended', ended, CC=half)
        report('a build that ends with half a file', 'it does not fail' if code == 0 else
               'nothing is compiled' if not names else '' if after == good else 'other bytes')

        gone = empty()
        removing = clang('removing', f'rm -f "{gone}"/*.o')
        os.makedirs(f'{removing}.once')
        build('gone', gone, CC=removing)
        os.rmdir(f'{removing}.once')
        # One file is missing. While clang compiles it, all others go.
        os.remove(next(e.path for e in os.scandir(gone) if e.is_file()))
        names, _, after = build('gone', gone, CC=removing)
        report('a store that somebody empties', f'compiles {names}' if len(names) != 1 else '' if after == good else 'other bytes')

        small = empty()
        _, _, after = build('small', small, NATIVE_STORE_MB='0')
        left = os.listdir(small)
        report('a store without room', f'{left} stay' if left else '' if after == program else 'other bytes')

        # Lists the store as if another build had removed something meanwhile.
        os.makedirs(f'{folder}/bin')
        with open(f'{folder}/bin/ls', 'w') as f:
            f.write('#!/bin/sh\n/bin/ls "$@"\necho "ls: building.x: No such file or directory" >&2\nexit 1\n')
        os.chmod(f'{folder}/bin/ls', 0o755)
        try:
            after = build('meanwhile', empty(), NATIVE_STORE_MB='0', PATH=f'{folder}/bin:{os.environ["PATH"]}')[2]
            report('a store that others clean at the same time', '' if after == program else 'other bytes')
        except RuntimeError as e:
            report('a store that others clean at the same time', str(e))
    print(f'{failed} failed')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
