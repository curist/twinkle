#!/usr/bin/env python3
"""`twk run` of the native compiler: it builds a native program, and the program takes its place.

    tools/native/run_check.py [--native TWK]

- Arguments, input, output and exit codes are those of the version with Deno, and errors show the same places as in a program that
  `twk build --native` makes.
- Ctrl-C in a terminal and a signal end the program itself, and whoever waits for `twk` sees that.
- A program that did not change is neither compiled nor linked again. A script between `twk` and the C compiler writes
  down what is asked for, so this counts and measures no time.
- A program goes on when somebody empties the store meanwhile, and two that start at once are both right.
- What cannot run has a clear error: no C compiler, an `extern` for JavaScript, a mistake in the program.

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
from concurrent.futures import ThreadPoolExecutor

from check import HERE, ROOT, limited, not_killed

LIMIT = 100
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
    # It says when it is there, and then only an end of its input or a signal ends it.
    'waits.tw': '''use @std.io.stdin

println("is there")
println("input <${input()}>")
println([1][input().len() + 1])
''' + INPUT,
    'script.tw': '''extern host {
  fn from_script(n: Int) Int
}
println(host.from_script(1))
''',
    'wrong.tw': 'x: Int = "text"\n',
    'project/twinkle.toml': '[project]\nname = "two"\nentries = ["one.tw", "two.tw"]\n',
    'project/one.tw': 'println("this is one")\n',
    'project/two.tw': 'println("this is two")\n',
}
# Between `twk` and the C compiler. What it is asked goes into a file: `compile`, `link`, or nothing for a question about the compiler. Zig would
# ask `CC` where the C library is, so it does not see that.
COMPILER = '''#!/bin/sh
case " $* " in
  *" -c "* | *" -S "* | *" -E "*) echo compile >> "$ASKED" ;;
  *" -o "*) echo link >> "$ASKED" ;;
esac
exec env -u CC REAL "$@"
'''
# `twk` with a mistake: a name, a script around the right one, which is $TWK, and what is noticed. Only what such a script can do is here.
MISTAKES = [
    ('the program is not the first of its arguments', 'if [ "$1" = run ]; then shift; file=$1; shift; exec "$TWK" run "$file" -- extra; fi; exec "$TWK" "$@"',
     'arguments and exit code: prints'),
    ('the exit code is lost', '"$TWK" "$@" || exit 1', 'arguments and exit code: ends with'),
    ('the input is empty', 'exec "$TWK" "$@" < /dev/null', 'input: prints'),
    ('the program is a child', '"$TWK" "$@"; exit $?', 'a signal: the program goes on'),
    ('Ctrl-C is held back', "trap '' INT; exec \"$TWK\" \"$@\"", 'Ctrl-C in a terminal'),
    ('the output is no terminal', '"$TWK" "$@" | cat', 'Ctrl-C in a terminal'),
    ('it builds again each time', 'if [ "$1" = run ]; then rm -rf "$TWINKLE_STORE"; fi; exec "$TWK" "$@"', 'the same again: asks the compiler'),
    ('it links again each time', 'if [ "$1" = run ]; then rm -f "$TWINKLE_STORE"/*.program; fi; exec "$TWK" "$@"', 'the same again: asks the compiler'),
    ('a changed program is the old one', 'if [ "$2" = changes.tw ]; then cp -n changes.tw first.tw; exec "$TWK" run first.tw; fi; exec "$TWK" "$@"', 'a changed file: prints'),
    ('errors have no places', 'exec "$TWK" "$@" 2> /dev/null', 'an error of the program: writes to stderr'),
]


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--native', default=os.environ.get('TWK_BUILDS'), help='the compiler as a native program (default: TWK_BUILDS, or builds it)')
    args = p.parse_args()
    if os.environ.get('NATIVE_TARGET'):
        print('ok     nothing: `twk run` needs a C compiler, and there is none in the container')
        return 0
    failed = 0

    def report(name, problem):
        nonlocal failed
        failed += bool(problem)
        print(f'{"FAILED" if problem else "ok":7}{name}' + (f'\n    {problem}' if problem else ''), flush=True)

    with tempfile.TemporaryDirectory() as work:
        work = os.path.realpath(work)
        native = args.native and os.path.abspath(args.native)
        # The usual one runs Wasm, and this is only about the other one.
        if not native or b'Deno' in subprocess.run([native, 'nonsense'], capture_output=True, stdin=subprocess.DEVNULL).stderr or native == f'{ROOT}/target/twk':
            native = f'{work}/twk'
            subprocess.run([f'{HERE}/build.sh', f'{ROOT}/boot/main.tw', '-o', native], check=True)
        deno = os.environ.get('TWK', f'{ROOT}/target/twk')
        compiler = f'{work}/compiler'
        with open(compiler, 'w') as f:
            f.write(COMPILER.replace('REAL', 'zig cc -mcpu=baseline -fno-sanitize=undefined' if shutil.which('zig') else 'clang'))
        os.chmod(compiler, 0o755)
        # The store of the runtime, which all copies begin with.
        first = f'{work}/first_store'

        class Place:
            """A folder with the programs, a store, and a `twk`."""
            def __init__(self, name, twk, **environment):
                self.folder, self.twk = f'{work}/{name}', twk
                shutil.rmtree(self.folder, ignore_errors=True)
                for file, text in PROGRAMS.items():
                    self.write(file, text)
                self.store, self.asked = f'{self.folder}/store', f'{self.folder}/asked'
                if os.path.isdir(first):
                    shutil.copytree(first, self.store)
                self.environment = {**os.environ, 'NO_COLOR': '1', 'TWINKLE_STORE': self.store, 'CC': compiler, 'ASKED': self.asked, 'TWK': native,
                                    'TWINKLE_C_RUNTIME': HERE, **environment}

            def write(self, file, text):
                os.makedirs(os.path.dirname(f'{self.folder}/{file}'), exist_ok=True)
                with open(f'{self.folder}/{file}', 'w') as f:
                    f.write(text)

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
                    if b'is there' in said and not typed:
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
            yield 'the first time', '' if 'compile' in asked and asked.count('link') == 1 else f'asks the compiler to {asked}'
            text = 'one\nlast without an end'
            yield 'input', differs(p.run('run', 'says.tw', input=text), prints=f'[says.tw]\ninput <{text}>\n', ends_with=7)
            asked = p.was_asked()
            yield 'the same again', f'asks the compiler to {asked}' if asked else ''

            p.write('changes.tw', 'println("old")\n')
            yield 'a file', differs(p.run('run', 'changes.tw'), prints='old\n', ends_with=0)
            p.write('changes.tw', 'println("new")\n')
            yield 'a changed file', differs(p.run('run', 'changes.tw'), prints='new\n', ends_with=0)
            p.was_asked()
            p.write('changes.tw', 'println("old")\n')
            yield 'and back', differs(p.run('run', 'changes.tw'), prints='old\n', ends_with=0) or ('it is built again' if p.was_asked() else '')

            made = subprocess.run([native, 'build', 'fails.tw', '--native', '-o', 'fails'], cwd=p.folder, env=p.environment, capture_output=True, text=True)
            want = subprocess.run([f'{p.folder}/fails'], cwd=p.folder, env=p.environment, capture_output=True, text=True)
            yield 'a program to compare with', '' if 'fails.tw:1:38' in want.stderr else f'{made.stderr}{want.stderr}'
            yield 'an error of the program', differs(p.run('run', 'fails.tw'), writes_to_stderr=want.stderr, prints=want.stdout, ends_with=want.returncode)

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
            yield 'Ctrl-C in a terminal', '' if code == -signal.SIGINT and 'is there' in said else f'ends with {code}, prints {said!r}'

        def only_right_ones(p):
            for words, want in [(['--target', 'one'], 'this is one\n'), (['--target', 'two'], 'this is two\n')]:
                yield f'a project, {words[1]}', differs(p.run('run', *words, folder='project'), prints=want, ends_with=0)
            for words in [], ['--target', 'three']:
                got, want = (Place(name, twk).run('run', *words, folder='project') for name, twk in (('left', p.twk), ('right', deno)))
                yield f'a project, {words or "no target"}, as with Deno', '' if got == want and got['ends with'] == 1 else f'{got}, and with Deno {want}'

            waits = p.start('run', 'waits.tw')
            waits.stdout.readline()
            shutil.rmtree(p.store)
            out, err = waits.communicate('more\n')
            yield 'the store is emptied while a program runs', '' if out == 'input <more\n>\n' and 'waits.tw:5:9' in err and waits.returncode == 1 else \
                f'{out!r}, {err!r}, {waits.returncode}'

            # The store has only the runtime and no room, so each build removes what the other one has made.
            texts = {f'at_once_{i}.tw': f'println("program {i % 2}")\n' for i in range(4)}
            for file, text in texts.items():
                p.write(file, text)
            with ThreadPoolExecutor(len(texts)) as pool:
                ended = [*pool.map(lambda file: p.run('run', file), texts)]
            wrong = [e for i, e in enumerate(ended) if differs(e, prints=f'program {i % 2}\n', ends_with=0)]
            yield 'several at once', f'{wrong}' if wrong else ''
            left = [f for f in os.listdir(p.store) if f.startswith('building.')]
            yield 'nothing is left of builds', f'{left}' if left else ''

            yield 'no C compiler', differs(p.run('run', 'says.tw', PATH='/no/such/folder', CC=''), prints='', ends_with=1,
                                           writes_to_stderr=re.compile('^error: there is no C compiler: install zig'))
            yield 'an `extern` for JavaScript', differs(p.run('run', 'script.tw'), prints='', ends_with=1, writes_to_stderr=re.compile('host.from_script'))
            for file in 'wrong.tw', 'none.tw':
                got, want = p.run('run', file), Place('right', deno).run('run', file)
                yield f'{file}, as with Deno', '' if got == want and got['ends with'] == 1 else f'{got}, and with Deno {want}'

        right = Place('native', native)
        for check in cases(right):
            report(*check)
        for check in only_right_ones(right):
            report(*check)

        # What the scripts build is there already. Only what they do wrong can make a difference.
        filled = Place('filled', native)
        filled.write('changes.tw', 'println("old")\n')
        for file in 'says.tw', 'fails.tw', 'waits.tw', 'changes.tw':
            filled.run('run', file)
        os.rename(filled.store, first)
        for i, (name, script, notices) in enumerate(MISTAKES):
            twk = f'{work}/wrong_{i}'
            with open(twk, 'w') as f:
                f.write(f'#!/bin/bash\n{script}\n')
            os.chmod(twk, 0o755)
            # The runtime is in the store, so nobody can see whether the first run compiles.
            wrong = [f'{case}: {problem}' for case, problem in cases(Place(f'place_{i}', twk)) if problem and case != 'the first time']
            report(f'noticed: {name}', '' if any(notices in w for w in wrong) else f'only {wrong}')
    print(f'{failed} failed')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
