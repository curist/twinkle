#!/usr/bin/env python3
"""That `twk build --native` compiles only what changed, and that nobody can tell from the program.

    tools/checks/native/files_check.py [--twk TWK]

A program is edited step by step. After each step clang has to compile exactly the files whose text is new, and
the program has to be the same, byte for byte, as one whose changed files are compiled from scratch. This happens with traces and without.
C from another `twk` is refused. Then the ways in which a store could
break: other options or headers, two builds at once, a build that somebody ends, a store that is too large or
that disappears. All of this counts files and measures no time. It uses a real C compiler. More about the store, with a
script that stands for one, is in src/tests/suites/native_build_suite.tw.
"""
import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

from check import C_RUNTIME, HERE, ROOT, copy_of_runtime, read_c

MODULES = 'examples/performance/awfy/twinkle'
# The program has a few of these modules, and enough functions that take clang no time to get a second file of functions.
STEPS = 100
PROGRAM = {
    'steps.tw': ''.join(f'''pub fn step_{i}(n: Int) {{
  if n > {i} {{ println("more than {i}") }}
  if n == {i} {{ println("the same as {i}") }}
  if n < {i} {{ println("less than {i}") }}
}}

''' for i in range(STEPS)),
    'main.tw': 'use steps\n' + ''.join(f'use {MODULES.replace("/", ".")}.{m}\n' for m in ('bounce', 'nbody', 'queens', 'towers')) +
    'println("${bounce.run(1)} ${nbody.run(1)} ${queens.run(1)} ${towers.run(1)}")\n' +
    ''.join(f'steps.step_{i}(7)\n' for i in range(STEPS)),
}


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
        shutil.copytree(f'{ROOT}/{MODULES}', f'{folder}/{MODULES}')
        for file, text in PROGRAM.items():
            with open(f'{folder}/{file}', 'w') as f:
                f.write(text)
        shutil.copy(f'{ROOT}/twinkle.toml', folder)
        stores = 0

        def empty():
            nonlocal stores
            stores += 1
            return f'{folder}/store{stores}'

        def command(name, store, *options, **environment):
            """Each program is in a folder of its own, since its name is in its signature on macOS."""
            os.makedirs(f'{folder}/{name}', exist_ok=True)
            words = [args.twk, 'build', f'{folder}/c', '--native', '-o', f'{folder}/{name}/program', '--verbose']
            if options:
                words += ['--c-options', ' '.join(options)]
            # The runtime of this folder, which can be newer than the one inside the compiler.
            return words, {**os.environ, 'TWINKLE_STORE': store, 'TWINKLE_C_RUNTIME': C_RUNTIME, **environment}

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
            subprocess.run([args.twk, 'build', f'{folder}/main.tw', '--c-files', f'{folder}/c', *options],
                           check=True, stdout=subprocess.DEVNULL)
            return read_c(f'{folder}/c')

        # ── Edits ──
        for kind, options in ('without traces', ['--strip-debug']), ('with traces', []):
            store = empty()
            before = write(*options)
            functions = {file for file in before if file.endswith('.c')} - {'collector.c', 'positions.c', 'program.c'}
            report(f'{kind}, the functions are in more than one file', '' if len(functions) > 1 else f'only in {functions}')
            names, of, program = build('first', store)
            report(f'{kind}, a first build compiles everything', '' if len(names) == of else f'{len(names)} of {of}')
            # Files that no edit touches keep their objects from this first empty build. Copying them saves compiling
            # the runtime again for each fresh reference, while every changed file still compiles from nothing.
            base = f'{store}_base'
            shutil.copytree(store, base)
            if options:
                # Nobody asked for it, and with it objects are several times larger. Zig adds it by itself.
                objects = [open(f'{store}/{name}', 'rb').read() for name in os.listdir(store) if name.endswith('.o')]
                described = sum(b'debug_info' in o for o in objects)
                report(f'{kind}, objects have nothing for debuggers', '' if objects and not described else f'{described} of {len(objects)} have')
            names, _, again = build('again', store)
            report(f'{kind}, the same program again', f'compiles {names}' if names else '' if again == program else 'other bytes')

            for i, (name, file, old, new, most) in enumerate(EDITS):
                path = f'{folder}/{MODULES}/{file}.tw'
                with open(path) as f:
                    text = f.read()
                if old not in text:
                    report(name, f'no {old!r} in {path}')
                    continue
                with open(path, 'w') as f:
                    f.write(new(text) if callable(new) else text.replace(old, new, 1))
                after = write(*options)
                was = program
                names, _, program = build(f'edit{i}', store)
                changed = sorted(f for f in after if before.get(f) != after[f])
                before = after
                functions = [f for f in names if f != 'positions.c']
                problem = ''
                if sorted(names) != changed:
                    problem = f'compiles {sorted(names)}, and new are {changed}'
                elif len(functions) > most or most and not functions or not options and not most and not names:
                    problem = f'compiles {names}'
                elif changed:
                    whole = empty()
                    shutil.copytree(base, whole)
                    if build(f'whole{i}', whole)[2] != program:
                        problem = 'other bytes than when the changed files are compiled from scratch'
                elif program != was:
                    problem = 'other bytes than before the edit'
                report(f'{kind}, {name}', problem)
            if options:
                shutil.copytree(f'{ROOT}/{MODULES}', f'{folder}/{MODULES}', dirs_exist_ok=True)

        # ── The compiler, which the runtime belongs to ──
        with open(f'{folder}/c/version.txt') as f:
            version = f.read()
        for name, text in ('another compiler', f'0{version}'), ('a compiler that does not say its version', None):
            os.remove(f'{folder}/c/version.txt')
            if text:
                with open(f'{folder}/c/version.txt', 'w') as f:
                    f.write(text)
            words, environment = command('wrong_version', store)
            ended = subprocess.run(words, env=environment, capture_output=True, text=True)
            report(f'C from {name}', '' if ended.returncode and 'another version of twk has written' in ended.stderr else f'no error: {ended.stderr}')
            with open(f'{folder}/c/version.txt', 'w') as f:
                f.write(version)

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
        whole, _, _ = build('all', empty())
        names, _, _ = build('option', store, '-DTW_COUNT')
        # What shows errors gets no option of the program. Its files are among those of the first build with traces.
        renderer = [f for f in whole if f.startswith('renderer/')]
        report('another option', '' if renderer and sorted(names) == sorted(set(whole) - set(renderer)) else f'compiles {names} of {whole}')
        runtime = f'{folder}/runtime'
        copy_of_runtime(runtime)
        names, of, copied = build('copy', store, TWINKLE_C_RUNTIME=runtime)
        report('the runtime in another folder', f'compiles {names}' if names else '' if copied == program else 'other bytes')
        with open(f'{runtime}/twinkle_host.h', 'a') as f:
            f.write('// Nothing.\n')
        names, of, _ = build('header', store, TWINKLE_C_RUNTIME=runtime)
        report('a changed header', '' if len(names) == of else f'compiles {len(names)} of {of}')

        # ── A store that breaks ──
        # Stands for clang and does something else at the first file that it compiles.
        def clang(name, act):
            real = 'zig cc' if shutil.which('zig') else 'clang'
            path = f'{folder}/{name}'
            with open(path, 'w') as f:
                f.write(f'#!/usr/bin/env bash\nif [[ " $* " == *" -c "* ]] && mkdir "{path}.once$WHO" 2>/dev/null; then\n'
                        f'  output="${{@: -1}}"\n  {act}\nfi\nexec {real} "$@"\n')
            os.chmod(path, 0o755)
            return path

        # Each build says that it is about to compile a first file, and then waits until the other one says it too.
        meets, shared = clang('meets', f'[ -z "$WHO" ] || (cd "{folder}" && exec 3<>came_$OTHER && echo >came_$WHO && read _ <&3)'), empty()
        names = 'one', 'other'
        for name in names:
            os.mkfifo(f'{folder}/came_{name}')
            os.makedirs(f'{folder}/{name}')

        def beside(name, other):
            words, environment = command(name, shared, CC=meets, WHO=name, OTHER=other)
            built = subprocess.run(words, env=environment, capture_output=True, text=True)
            # The other one must not wait for a build that is over.
            os.write(pipes[name], b'\n')
            return built.returncode, built.stderr, re.findall(r'compiled (\d+) of', built.stderr)

        # Open all the time, so that nobody waits for a pipe to be opened and nothing in it is lost.
        pipes = {name: os.open(f'{folder}/came_{name}', os.O_RDWR) for name in names}
        with ThreadPoolExecutor(2) as pool:
            both = list(pool.map(beside, names, reversed(names)))
        for pipe in pipes.values():
            os.close(pipe)
        good = build('alone', empty(), CC=meets)[2]
        report('two builds at once', '\n'.join(said for _, said, _ in both) if any(code for code, _, _ in both) else
               f'one of them had nothing to do: {both}' if any(compiled in ([], ['0']) for _, _, compiled in both) else
               '' if read('one') == read('other') == good else 'other bytes')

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
        # The store has objects, and the C that `twk` itself writes: lists of files, and each text.
        texts, compiled = [], []
        for name in sorted(os.listdir(gone)):
            with open(f'{gone}/{name}', 'rb') as f:
                (compiled if f.read(4) in (b'\x7fELF', b'\xcf\xfa\xed\xfe') else texts).append(f'{gone}/{name}')
        report('the store has objects and texts', '' if texts and compiled else f'{len(compiled)} and {len(texts)}')
        for text in texts:
            os.remove(text)
        names, _, after = build('gone', gone, CC=removing)
        report('a store without the texts', f'compiles {names}' if names else '' if after == good else 'other bytes')

        # One object is missing. While clang compiles it, all others go.
        os.remove(compiled[0])
        names, _, after = build('gone', gone, CC=removing)
        report('a store that somebody empties', f'compiles {names}' if len(names) != 1 else '' if after == good else 'other bytes')

        small = empty()
        _, _, after = build('small', small, TWINKLE_STORE_MB='0')
        left = os.listdir(small)
        report('a store without room', f'{left} stay' if left else '' if after == program else 'other bytes')
    print(f'{failed} failed')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
