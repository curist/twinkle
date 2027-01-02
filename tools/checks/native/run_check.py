#!/usr/bin/env python3
"""`twk run` of the native compiler: it becomes the program. Most run from memory, by our own machine code, and those with functions of C as a program file
that the C compiler makes. Where nothing runs from memory yet, all of them do.

    tools/checks/native/run_check.py [--twk TWK]

All of this goes for both ways:

- Arguments, input, output and exit codes are those of the version on Node, and errors show the same places as in a program that
  `twk build --native` makes.
- Ctrl-C in a terminal and a signal end the program itself, and whoever waits for `twk` sees that.
- What cannot run has a clear error: an `extern` for JavaScript, a mistake in the program.
- If nothing calls `main`, it says so before the program starts, and the program is the same as ever.

Through the C compiler:

- A program that did not change is neither compiled nor linked again. A script between `twk` and the C compiler writes
  down what is asked for, so this counts and measures no time.
- A program goes on when somebody empties the store meanwhile, and two that start at once are both right.
- Without a C compiler there is an error that says so.

From memory:

- Nobody asks the C compiler, there is no store, and no folder has to be writable.
- `twk` is deleted, or gets a signal, while it compiles. Its source is a pipe, so the test says when it goes on.
- The compiler itself runs from memory and runs a program from memory.

Then scripts stand for a `twk` that does something of this wrong, which has to be noticed for the right reason.
"""
import argparse
import os
import pty
import re
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor

from check import C_RUNTIME, HERE, ON_NODE, ROOT, limited, runs_images, not_killed

LIMIT = 100
UNCALLED = ('nothing calls `main`, so it does not run: a program runs the statements at its top level; '
            'write them there, or call `main()` at the end of the file')
# Programs that read their input have this.
INPUT = '''
fn input() String {
  text := ""
  for !stdin.eof() {
    text = .concat(String.from_utf8(stdin.read_chunk(1000)).unwrap())
  }
  text
}
'''
PROGRAMS = {
    'says.tw': '''use @std.io.stdin
use @std.proc

for arg in proc.args() {
  println("[${arg}]")
}
println("input <${input()}>")
eprintln("to stderr")
proc.exit(7)
''' + INPUT,
    'fails.tw': '''fn at(xs: Vector<Int>, i: Int) Int { xs[i] }

println("before")
println(at([1, 2], 5))
''',
    # It says when it is there and where, and then only an end of its input or a signal ends it.
    'waits.tw': '''use @std.io.stdin
use @std.io.stdout

println("is there, terminal: ${stdout.is_terminal()}")
println("input <${input()}>")
println([1][input().len() + 1])
''' + INPUT,
    'script.tw': '''extern host {
  fn from_script(n: Int) Int
}
println(host.from_script(1))
''',
    'has_main.tw': 'pub n := 1\nfn main() {}\n',
    'wrong.tw': 'x: Int = "text"\n',
    'project/twinkle.toml': '[project]\nname = "two"\nentries = ["one.tw", "two.tw"]\n',
    'project/one.tw': 'println("this is one")\n',
    'project/two.tw': 'println("this is two")\n',
}
# At the end of a program, so that all places in it stay the same.
OF_C = '''
extern "c" c from "math.h" {
  fn cos(x: Float) Float
}
println(c.cos(0.0))
'''
WITH_C = {file: text + OF_C if re.fullmatch('(says|fails|waits).tw', file) else text for file, text in PROGRAMS.items()}
WITH_C['twinkle.toml'] = '[c]\n'
# What comes after the end of a program is left out of it, and with it a call of C.
WITH_C['says.tw'] = WITH_C['says.tw'].replace('proc.exit(7)', 'if c.cos(0.0) == 1.0 { proc.exit(7) }')
# The texts of programs with a `main`, and whether nothing calls it. All of them print the same.
WITH_MAIN = {
    'never.tw': ('fn main() { println("from main") }\n', True),
    'called.tw': ('fn main() {}\nmain()\n', False),
    'public.tw': ('pub fn main() { println("from main") }\n', False),
    'parameter.tw': ('fn main(n: Int) { println(n) }\n', False),
    # Only the entry counts.
    'imports.tw': ('use has_main.{n}\n_ := n\n', False),
}
# Between `twk` and the C compiler. What it is asked goes into a file: `compile`, `link`, `headers`, or nothing for a question about the compiler. The
# headers of C functions are read each time, since they can be other ones. Zig would
# ask `CC` where the C library is, so it does not see that.
COMPILER = '''#!/bin/sh
case " $* " in
  *" -E "*) echo headers >> "$ASKED" ;;
  *" -c "* | *" -S "*) echo compile >> "$ASKED" ;;
  *" -o "*) echo link >> "$ASKED" ;;
esac
exec env -u CC REAL "$@"
'''
# `twk` with a mistake: a name, a script around the right one, which is $TWK, and what is noticed. Only what such a script can do is here.
IN_EACH_WAY = [
    ('the program is not the first of its arguments', 'if [ "$1" = run ]; then shift; file=$1; shift; exec "$TWK" run "$file" -- extra; fi; exec "$TWK" "$@"',
     'arguments and exit code: prints'),
    ('the exit code is lost', '"$TWK" "$@" || exit 1', 'arguments and exit code: ends with'),
    ('the input is empty', 'exec "$TWK" "$@" < /dev/null', 'input: prints'),
    ('the program is a child', '"$TWK" "$@"; exit $?', 'a signal: the program goes on'),
    ('Ctrl-C is held back', "trap '' INT; exec \"$TWK\" \"$@\"", 'Ctrl-C in a terminal'),
    ('the output is no terminal', '"$TWK" "$@" | cat', 'Ctrl-C in a terminal'),
    ('it does not say that nothing calls `main`', 'if [ "$2" = never.tw ]; then exec "$TWK" "$@" 2> /dev/null; fi; exec "$TWK" "$@"',
     'never.tw: writes to stderr'),
    ('what it says of `main` is in the output', 'if [ "$2" = never.tw ]; then exec "$TWK" "$@" 2>&1; fi; exec "$TWK" "$@"', 'never.tw: prints'),
    ('errors have no places', 'exec "$TWK" "$@" 2> /dev/null', 'an error of the program: writes to stderr'),
]
FROM_MEMORY = [
    ('it asks the C compiler', '"$CC" -c /dev/null -o /dev/null 2> /dev/null; exec "$TWK" "$@"', 'nobody asks the C compiler'),
    ('it needs a store', 'mkdir -p "$TWINKLE_STORE" || exit 1; exec "$TWK" "$@"', 'there is no store'),
]
THROUGH_C = [
    ('it builds again each time', 'if [ "$1" = run ]; then rm -rf "$TWINKLE_STORE"; fi; exec "$TWK" "$@"', 'the same again: asks the compiler'),
    ('it links again each time', 'if [ "$1" = run ]; then rm -f "$TWINKLE_STORE"/*.program; fi; exec "$TWK" "$@"', 'the same again: asks the compiler'),
    ('a changed program is the old one', 'if [ "$2" = changes.tw ]; then cp -n changes.tw first.tw; exec "$TWK" run first.tw; fi; exec "$TWK" "$@"', 'a changed file: prints'),
]


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--twk', default=os.environ.get('TWK', f'{ROOT}/target/twk'))
    args = p.parse_args()
    failed = 0

    def report(name, problem):
        nonlocal failed
        failed += bool(problem)
        print(f'{"FAILED" if problem else "ok":7}{name}' + (f'\n    {problem}' if problem else ''), flush=True)

    with tempfile.TemporaryDirectory() as work:
        work = os.path.realpath(work)
        native = os.path.abspath(args.twk)
        compiler = f'{work}/compiler'
        with open(compiler, 'w') as f:
            f.write(COMPILER.replace('REAL', 'zig cc -mcpu=baseline -fno-sanitize=undefined' if shutil.which('zig') else 'clang'))
        os.chmod(compiler, 0o755)
        # The store of the runtime, which all copies begin with.
        first = f'{work}/first_store'

        class Place:
            """A folder with the programs, a store, and a `twk`. The programs go through C if they need it."""
            def __init__(self, name, twk, needs_c=False, **environment):
                self.folder, self.twk = f'{work}/{name}', twk
                self.needs_c = needs_c
                self.through_c = needs_c or not runs_images()
                shutil.rmtree(self.folder, ignore_errors=True)
                for file, text in (WITH_C if needs_c else PROGRAMS).items():
                    self.write(file, text)
                self.store, self.asked = f'{self.folder}/store', f'{self.folder}/asked'
                if self.through_c and os.path.isdir(first):
                    shutil.copytree(first, self.store)
                self.environment = {**os.environ, 'NO_COLOR': '1', 'TWINKLE_STORE': self.store, 'CC': compiler, 'ASKED': self.asked, 'TWK': native,
                                    'TWINKLE_C_RUNTIME': C_RUNTIME, **environment}

            def write(self, file, text):
                os.makedirs(os.path.dirname(f'{self.folder}/{file}'), exist_ok=True)
                with open(f'{self.folder}/{file}', 'w') as f:
                    f.write(text)

            def write_changes(self, word):
                self.write('changes.tw', f'println("{word}")\n' + (OF_C if self.through_c else ''))

            def command(self, *words):
                return limited([self.twk, *words], LIMIT)

            def run(self, *words, input='', folder='', **environment):
                done = subprocess.run(self.command(*words), cwd=f'{self.folder}/{folder}', input=input, capture_output=True, text=True,
                                      timeout=20 * LIMIT, env={**self.environment, **environment})
                not_killed(done.returncode, words)
                return {'prints': done.stdout, 'writes to stderr': done.stderr, 'ends with': done.returncode}

            def was_asked(self):
                """What the C compiler had to do since the last question."""
                if not os.path.exists(self.asked):
                    return []
                with open(self.asked) as f:
                    said = f.read().split()
                os.remove(self.asked)
                return said

            def start(self, *words, **more):
                return subprocess.Popen(self.command(*words), cwd=self.folder, env=self.environment, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        stderr=subprocess.PIPE, text=True, **more)

        def differs(got, **want):
            for what, value in want.items():
                what = what.replace('_', ' ')
                if not (value.search(got[what]) if isinstance(value, re.Pattern) else got[what] == value):
                    return f'{what} {got[what]!r}, wanted {value!r}'
            return ''

        def in_terminal(p):
            """What a program in a terminal of its own prints, and how it ends, after somebody typed Ctrl-C there."""
            pid, terminal = pty.fork()
            if not pid:
                # Whoever starts this test in the background of a script ignores both, and programs inherit that.
                for number in signal.SIGINT, signal.SIGQUIT:
                    signal.signal(number, signal.SIG_DFL)
                os.chdir(p.folder)
                os.execve('/bin/sh', p.command('run', 'waits.tw'), p.environment)
            said = b''
            try:
                typed = False
                while more := os.read(terminal, 1000):
                    said += more
                    if b'is there, terminal: ' in said and not typed:
                        typed = True
                        # Then Ctrl-\, for a program that does not get the first one. Whoever gets both ends with the lower number.
                        os.write(terminal, b'\x03\x1c')
            except OSError:
                # On Linux the end of the last program there is an error.
                pass
            _, status = os.waitpid(pid, 0)
            os.close(terminal)
            return said.decode(errors='replace'), os.waitstatus_to_exitcode(status)

        def cases(p):
            """A name and what is wrong, one after the other."""
            done = p.run('run', 'says.tw', '--', 'a', 'b c', '--d', '')
            yield 'arguments and exit code', differs(done, prints='[says.tw]\n[a]\n[b c]\n[--d]\n[]\ninput <>\n', writes_to_stderr='to stderr\n', ends_with=7)
            asked = p.was_asked()
            if p.through_c:
                yield 'the first time', '' if 'compile' in asked and asked.count('link') == 1 else f'asks the compiler to {asked}'
            else:
                yield 'nobody asks the C compiler', f'asks it to {asked}' if asked else ''
                yield 'there is no store', f'{os.listdir(p.store)}' if os.path.exists(p.store) else ''
            text = 'one\nlast without an end'
            yield 'input', differs(p.run('run', 'says.tw', input=text), prints=f'[says.tw]\ninput <{text}>\n', ends_with=7)
            asked = [what for what in p.was_asked() if what != 'headers']
            yield 'the same again', f'asks the compiler to {asked}' if asked else ''

            old, new = (f'{word}\n' + ('1\n' if p.through_c else '') for word in ('old', 'new'))
            p.write_changes('old')
            yield 'a file', differs(p.run('run', 'changes.tw'), prints=old, ends_with=0)
            p.write_changes('new')
            yield 'a changed file', differs(p.run('run', 'changes.tw'), prints=new, ends_with=0)
            p.was_asked()
            p.write_changes('old')
            yield 'and back', differs(p.run('run', 'changes.tw'), prints=old, ends_with=0) or ('it is built again' if {'compile', 'link'} & {*p.was_asked()} else '')

            want = fails[p.needs_c]
            yield 'an error of the program', differs(p.run('run', 'fails.tw'), writes_to_stderr=want.stderr, prints=want.stdout, ends_with=want.returncode)

            for file, (text, is_lost) in WITH_MAIN.items():
                p.write(file, f'use @std.proc\n{text}eprintln("has started")\nprintln("at the top")\n' + (OF_C if p.through_c else '') + 'proc.exit(3)\n')
                said = f'warning: {UNCALLED}\n --> {file}:2:4\n  |\n2 | {text}  |    ^^^^\n\n' if is_lost else ''
                yield file, differs(p.run('run', file), prints='at the top\n' + ('1\n' if p.through_c else ''), writes_to_stderr=f'{said}has started\n', ends_with=3)

            waits = p.start('run', 'waits.tw')
            waits.stdout.readline()
            waits.send_signal(signal.SIGTERM)
            code = waits.wait()
            # A program that has ended has closed its output. Otherwise it was a child, and goes on.
            ended = select.select([waits.stdout], [], [], 0)[0] and not waits.stdout.read()
            waits.stdin.close()
            waits.stdout.close()
            waits.stderr.close()
            yield 'a signal', f'ends with {code}' if code != -signal.SIGTERM else '' if ended else 'the program goes on'
            said, code = in_terminal(p)
            yield 'Ctrl-C in a terminal', '' if code == -signal.SIGINT and 'is there, terminal: true' in said else f'ends with {code}, prints {said!r}'

        def errors_and_projects(p):
            for words, want in [(['--target', 'one'], 'this is one\n'), (['--target', 'two'], 'this is two\n')]:
                yield f'a project, {words[1]}', differs(p.run('run', *words, folder='project'), prints=want, ends_with=0)
            for words in [], ['--target', 'three']:
                got, want = (Place(name, twk).run('run', *words, folder='project') for name, twk in (('left', p.twk), ('right', ON_NODE)))
                yield f'a project, {words or "no target"}, as on Node', '' if got == want and got['ends with'] == 1 else f'{got}, and on Node {want}'
            yield 'an `extern` for JavaScript', differs(p.run('run', 'script.tw'), prints='', ends_with=1, writes_to_stderr=re.compile('host.from_script'))
            places = p, Place('right', ON_NODE)
            for place in places:
                place.write('only_main.tw', 'fn main() { println("from main") }\n')
            got, want = (place.run('run', 'only_main.tw') for place in places)
            yield 'only a `main`, as on Node', '' if got == want and UNCALLED in got['writes to stderr'] and not got['prints'] and not got['ends with'] else \
                f'{got}, and on Node {want}'
            for file in 'wrong.tw', 'none.tw':
                got, want = p.run('run', file), Place('right', ON_NODE).run('run', file)
                yield f'{file}, as on Node', '' if got == want and got['ends with'] == 1 else f'{got}, and on Node {want}'

        def with_the_store(p):
            waits = p.start('run', 'waits.tw')
            waits.stdout.readline()
            shutil.rmtree(p.store)
            out, err = waits.communicate('more\n')
            yield 'the store is emptied while a program runs', '' if out == 'input <more\n>\n' and 'waits.tw:6:9' in err and waits.returncode == 1 else \
                f'{out!r}, {err!r}, {waits.returncode}'

            # The store has only the runtime and no room, so each build removes what the other one has made.
            texts = {f'at_once_{i}.tw': f'println("program {i % 2}")\n{OF_C}' for i in range(4)}
            for file, text in texts.items():
                p.write(file, text)
            with ThreadPoolExecutor(len(texts)) as pool:
                ended = [*pool.map(lambda file: p.run('run', file), texts)]
            wrong = [e for i, e in enumerate(ended) if differs(e, prints=f'program {i % 2}\n1\n', ends_with=0)]
            yield 'several at once', f'{wrong}' if wrong else ''
            left = [f for f in os.listdir(p.store) if f.startswith('building.')]
            yield 'nothing is left of builds', f'{left}' if left else ''
            yield 'no C compiler', differs(p.run('run', 'says.tw', PATH='/no/such/folder', CC=''), prints='', ends_with=1,
                                           writes_to_stderr=re.compile('^error: there is no C compiler: install zig.*`twk run` and `twk test` can run without one', re.S))

        def while_it_compiles(p, then):
            """What a program says if `then` happens while `twk` waits for its source."""
            source, own = f'{p.folder}/comes_late.tw', f'{p.folder}/twk'
            os.mkfifo(source)
            # A new file each time: macOS ends a program whose file was written over.
            shutil.copy(p.twk, own)
            # Without a shell around it, since a signal is for `twk`.
            waits = subprocess.Popen([own, 'run', 'comes_late.tw'], cwd=p.folder, env=p.environment, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE, text=True)

            def open_if_ended():
                waits.wait()
                os.close(os.open(source, os.O_RDONLY | os.O_NONBLOCK))
            # Opens as soon as somebody reads, or if `twk` has ended and never will.
            watches = threading.Thread(target=open_if_ended)
            watches.start()
            late = os.open(source, os.O_WRONLY)
            then(waits, own)
            try:
                os.write(late, b'println("here")\n')
            except BrokenPipeError:
                pass
            os.close(late)
            out, err = waits.communicate()
            watches.join()
            os.remove(source)
            if os.path.exists(own):
                os.remove(own)
            return {'prints': out, 'writes to stderr': err, 'ends with': waits.returncode}

        def without_files(p):
            closed = f'{p.folder}/closed'
            os.makedirs(closed)
            os.chmod(closed, 0o500)
            done = subprocess.run(p.command('run', '../says.tw', 'a'), cwd=closed, input='', capture_output=True, text=True,
                                  env={'PATH': '/no/such/folder', 'TMPDIR': closed})
            yield 'no C compiler, no HOME and nowhere to write', '' if done.stdout == '[../says.tw]\n[a]\ninput <>\n' and done.returncode == 7 else f'{done}'
            yield 'the source comes late', differs(while_it_compiles(p, lambda twk, path: None), prints='here\n', writes_to_stderr='', ends_with=0)
            # Linux reopens /proc/self/exe even after unlink. macOS needs the path.
            deleted = while_it_compiles(p, lambda twk, path: os.remove(path))
            if sys.platform == 'linux':
                yield 'twk is deleted while it compiles', differs(deleted, prints='here\n', writes_to_stderr='', ends_with=0)
            else:
                yield 'twk is deleted while it compiles', differs(
                    deleted, prints='', ends_with=1,
                    writes_to_stderr='error: this program does not start again: no such file or directory\n')

            def kill(twk, path):
                twk.send_signal(signal.SIGINT)
                twk.wait()
            yield 'a signal while it compiles', differs(while_it_compiles(p, kill), prints='', writes_to_stderr='', ends_with=-signal.SIGINT)
            done = p.run('run', f'{ROOT}/src/main.tw', '--', 'run', 'says.tw', 'a', '(image 1)')
            yield 'a compiler from memory', differs(done, prints='[says.tw]\n[a]\n[(image 1)]\ninput <>\n', writes_to_stderr='to stderr\n', ends_with=7)

        def notice(mistakes, needs_c):
            for i, (name, script, notices) in enumerate(mistakes):
                twk = f'{work}/wrong_{i}'
                with open(twk, 'w') as f:
                    f.write(f'#!/bin/bash\n{script}\n')
                os.chmod(twk, 0o755)
                # The runtime is in the store, so nobody can see whether the first run compiles.
                wrong = [f'{case}: {problem}' for case, problem in cases(Place(f'place_{i}', twk, needs_c)) if problem and case != 'the first time']
                report(f'noticed: {name}', '' if any(notices in w for w in wrong) else f'only {wrong}')

        # How the program with an error ends if `twk build --native` has made it. Once for all places, since this compiles the runtime.
        fails = {}
        for needs_c in False, True:
            p = Place('compared', native, needs_c, TWINKLE_STORE=f'{work}/store_of_compared')
            made = subprocess.run([native, 'build', 'fails.tw', '--native', '-o', 'fails'], cwd=p.folder, env=p.environment, capture_output=True, text=True)
            fails[needs_c] = subprocess.run([f'{p.folder}/fails'], cwd=p.folder, env=p.environment, capture_output=True, text=True)
            report(f'a program to compare with{", with C" if needs_c else ""}', '' if 'fails.tw:1:38' in fails[needs_c].stderr else f'{made.stderr}{fails[needs_c].stderr}')

        if runs_images():
            print('── from memory')
            right = Place('native', native)
            for checks in cases, errors_and_projects, without_files:
                for check in checks(right):
                    report(*check)
            notice(IN_EACH_WAY + FROM_MEMORY, False)

        print('── through the C compiler')
        right = Place('native_c', native, needs_c=True)
        for checks in cases, errors_and_projects, with_the_store:
            for check in checks(right):
                report(*check)
        # What the scripts build is there already. Only what they do wrong can make a difference.
        filled = Place('filled', native, needs_c=True)
        filled.write_changes('old')
        for file in 'says.tw', 'fails.tw', 'waits.tw', 'changes.tw':
            filled.run('run', file)
        os.rename(filled.store, first)
        notice((IN_EACH_WAY if not runs_images() else []) + THROUGH_C, True)
    print(f'{failed} failed')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
