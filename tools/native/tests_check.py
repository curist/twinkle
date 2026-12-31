#!/usr/bin/env python3
"""`twk test` of the native compiler: the tests are one native program, which splits into a process for each of them (twinkle_tests.c).

    tools/native/tests_check.py [--native TWK] [--without-node]

- Its output and exit codes are those of the Wasm version. For that the cases of tools/js_runtime/twk_blocks.test.mjs and twk_test.test.mjs run
  with the native `twk`, if there is node. How each way to end looks in the report is there.
- What a test changes, prints or ends is its own (tests/own.tw). They run at the same time: two of them wait for each other.
- The program splits before the first thing that reaches outside, and the values that come after that are made in each test.
- Who interrupts `twk` or ends it leaves no test behind. All processes have the same pipe open, and its end is that of the last one.
- A test that leaves a process behind does not wait for it.
- A test without an end does not keep the others from theirs, and a limit of the shell for processor time ends it alone.

Then mistakes in the runtime, each of which has to be noticed for the right reason. Nothing here waits for the clock.
"""
import argparse
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading

from check import HERE, ROOT, copy_of_runtime, limited, not_killed

LIMIT = 100
# The tests of own.tw that must not pass, with what they say.
WRONG = {'a signal': r'error: the process of the test was ended by signal 9 \(.*\)\n', 'an abort in C': r'error: the process of the test was ended by signal 6 ', 'an end in C': r'error: the process of the test ended with code 0, before the end of the test\n'}
PIPES = ['changed', 'one', 'two', 'gate', 'said', 'there', 'never', 'news']

# Modules with one value that reaches outside, and tests that print it. What the program says about where it splits, and whether all tests print the same:
# None if that is up to the machine.
FIRST = {
    'a function of C': ('extern "c" c from "native/calls.h" {\n  fn process_id() Int\n}\nvalue := c.process_id()', 'call_c_process_id', False),
    'a random number': ('use @std.math\nvalue := math.random()', 'host_Math_random', False),
    'the time': ('use @std.timestamp\nvalue := timestamp.now().to_unix_ms()', 'host_twinkle_runtime_unix_ms', None),
    'a new folder': ('use @std.fs\nvalue := fs.make_temp_dir().unwrap()', 'host_twinkle_runtime_make_temp_dir', False),
    'a file that is written': ('use @std.fs\nfn written(n: Int) Int {\n  fs.write_text("written", "x").unwrap()\n  n\n}\nvalue := written(7)', 'host_twinkle_runtime_write_file', True),
    'a task': ('value := Task.spawn(fn() { 7 }).await()', 'host_task_task_create', True),
    'printing': ('fn shown(n: Int) Int {\n  println("made")\n  n\n}\nvalue := shown(7)', 'host_twinkle_runtime_println', True),
    'a device': ('use @std.fs\nvalue := "<${fs.read_text("/dev/null").unwrap()}>"', 'a special file', True),
    # Only one test can read what comes through it.
    'a pipe': ('use @std.fs\nvalue := fs.read_text("news").unwrap()', 'a special file', None),
    'an error': ('fn at(xs: Vector<Int>, i: Int) Int { xs[i] }\nvalue := at([1], 3)', 'an error', True),
    'nothing': ('use @std.fs\nuse @std.proc\nvalue := "${fs.read_text("twinkle.toml").unwrap().len()} ${proc.args()} ${proc.env("HOME")}"', 'host_twinkle_runtime_chosen_test', True),
}
if sys.platform == 'linux':
    FIRST['a file below /proc'] = 'use @std.fs\nvalue := fs.read_text("/proc/sys/kernel/random/uuid").unwrap()', 'a special file', False
WAITS = '''use @std.fs

fn wait() {
  fs.write_text("there", "x").unwrap()
  _ := fs.read_text("never")
}

test "waits" {
  wait()
}

test "waits too" {
  wait()
}
'''
SPINS = '''fn spin(n: Int) Int {
  if n < 0 {
    n
  } else {
    spin((n + 1) % 1000)
  }
}

test "without an end" {
  println(spin(1))
}

test "with an end" {}
'''
FULL = '''type List = { End, Node(Vector<Int>, List) }

fn grow(l: List, n: Int) List {
  grow(.Node([n, n + 1, n + 2], l), n + 1)
}

test "needs much" {
  _ := grow(.End, 0)
}

test "needs nothing" {}
'''
# A machine that has little memory for each test.
SMALL = ('twinkle_heap.c', r'uint64_t memory = tw_usable_memory\(\);', 'uint64_t memory = ((uint64_t)400 << 20) * tw_tests_at_once;')

T = 'twinkle_tests.c'


def harmless(name):
    """The mistake to go on at this place without a split."""
    return T, r'(void tw_split_for_tests\(const char \*reaches\) \{\n)', rf'\1  if (strstr(reaches, "{name}")) return;\n'


# A name, the file, what is changed in it, and what is noticed.
MISTAKES = [
    ('tests share their memory', 'twinkle.c', r'(void \*p = mmap\(0, size, PROT_READ \| PROT_WRITE, )MAP_PRIVATE', r'\1MAP_SHARED', 'sees the value from before: |meets another: |is met: |prints'),
    ('a crash ends the others too', T, r'(static void tell_result\(struct running \*r, int status\) \{\n)', r'\1  if (WIFSIGNALED(status)) kill_all(), _exit(128);\n', 'ended with code 128 before this test did'),
    ('tests print into the same file', T, r'\.output = blocks \? new_output\(\) : -1', '.output = blocks ? r == running ? new_output() : dup(running->output) : -1',
     'prints much: |prints as well: |the last one: '),
    ('a result has the number of another test', T, r'\.test = r->test,\n', '.test = blocks - 1 - r->test,\n', 'the last one: '),
    ('nobody waits for the last tests', T, r'next < count \|\| running_count;', 'next < count;', 'the last one: '),
    ('two tests have the same random numbers', T, r'  TW_STATE->room\.thread->random_left = 0;\n', '', 'the same random numbers'),
    ('what is printed stays in the program', T, r'  if \(blocks\) setvbuf\(stdout, 0, _IOLBF, 0\);\n', '', 'a signal: prints'),
    ('an end in C is right', T, r'!\(t->at_end && !code\)', 'code', 'an end in C: '),
    ('a thread before it splits', T, r'(\nvoid tw_tests_begin\(void\) \{\n)', r'\nstatic void *nothing(void *data) { return data; }\1  tw_start_thread(nothing, 0, false);\n',
     'has started a thread before it splits'),
    ('a function of C counts as harmless', *harmless('process_id'), 'a function of C: '),
    ('random numbers count as harmless', *harmless('random'), 'a random number: '),
    ('the time counts as harmless', *harmless('unix_ms'), 'the time: '),
    ('a new folder counts as harmless', *harmless('temp_dir'), 'a new folder: '),
    ('writing a file counts as harmless', *harmless('write_file'), 'a file that is written: '),
    ('a task counts as harmless', *harmless('task_create'), 'a task: '),
    ('printing counts as harmless', *harmless('println'), 'printing: .*has printed something before it splits'),
    *((f'{name} counts as a usual file', 'twinkle_host.h', r'!S_ISREG\(info\.st_mode\) \|\| !info\.st_size', wrong, f'{name}: ')
      for name, wrong in {'a device': '!S_ISREG(info.st_mode) && !S_ISCHR(info.st_mode)', 'a pipe': '!S_ISREG(info.st_mode) && !S_ISFIFO(info.st_mode)',
                          'a file below /proc': '!S_ISREG(info.st_mode)'}.items() if name in FIRST),
    ('who runs the tests is interrupted alone', T, r'      if \(bytes\[i\]\) stop_tests\(bytes\[i\]\);\n', '      if (bytes[i]) kill_all(), _exit(128 + bytes[i]);\n',
     'nobody says which tests were running'),
]


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--native', default=os.environ.get('TWK_BUILDS'), help='the compiler as a native program (default: TWK_BUILDS, or builds it)')
    p.add_argument('--without-node', action='store_true', help='leave out the cases of the Wasm version')
    args = p.parse_args()
    if os.environ.get('NATIVE_TARGET'):
        print('ok     nothing: `twk test` needs a C compiler, and there is none in the container')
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

        class Project:
            """A folder with own.tw and other tests, whose programs have the runtime in a folder of its own."""
            def __init__(self, name, runtime=HERE):
                self.folder = f'{work}/{name}'
                shutil.copytree(f'{HERE}/tests', self.folder)
                for pipe in PIPES:
                    os.mkfifo(f'{self.folder}/{pipe}')
                self.environment = {**os.environ, 'NO_COLOR': '1', 'TWK_TEST_FILTER': '', 'TWK_TEST_REPORT': '', 'TW_TEST_STATS': '1', 'TWINKLE_STORE': f'{work}/store',
                                    'TWINKLE_C_RUNTIME': runtime}

            def write(self, file, text):
                with open(f'{self.folder}/{file}', 'w') as f:
                    f.write(text)

            def start(self, *words, limit=LIMIT, **more):
                return subprocess.Popen(limited([native, 'test', *words], limit), cwd=self.folder, env=self.environment, stdin=subprocess.DEVNULL,
                                        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, errors='replace', **more)

            def test(self, file, **more):
                """What it says for each test, in order: the mark, the name, and the lines below it. Then the whole output, stderr and the code."""
                p = self.start(file, '--verbose', **more)
                out, err = p.communicate()
                not_killed(p.returncode, [file])
                parts = re.split(r'^  ([✓✗]) (.*)\n', re.sub(r'^Ran .*\n\Z', '', out, flags=re.M), flags=re.M)
                return list(zip(parts[1::3], parts[2::3], parts[3::3])), out, err, p.returncode

        with open(f'{HERE}/tests/own.tw') as f:
            names = re.findall(r'^test "(.*)"', f.read(), re.M)

        def printed(text):
            """What a test printed, from the lines below its name."""
            found = re.search(r'^    printed:\n((?:    .*\n)*)', text, re.M)
            return re.sub('^    ', '', found[1], flags=re.M) if found else ''

        def own(project):
            """What is wrong in own.tw, by test."""
            tests, out, err, code = project.test('own.tw')
            if [name for _, name, _ in tests] != names:
                yield f'the tests are {[name for _, name, _ in tests]}: {out[-2000:]}{err[-2000:]}'
                return
            said = {name: printed(text) for _, name, text in tests}
            want = {**{name: '' for name in names}, 'the last one': 'still here\n', 'a signal': 'before the signal\n', 'an abort in C': 'before\n', 'leaves a process': 'started 0\n',
                    **{f'prints {word}': ''.join(f'{which} {i}\n' for i in range(20000)) for word, which in (('much', 'much'), ('as well', 'well'))}}
            pairs = {'random numbers': [name for name in names if 'random' in name], 'folders': [name for name in names if 'folder' in name]}
            for mark, name, text in tests:
                reason = WRONG.get(name)
                if (mark == '✗') != bool(reason) or (reason and not re.search(reason, text)):
                    yield f'{name}: {mark} {text[:1000]}'
                elif name not in sum(pairs.values(), []) and said[name] != want[name]:
                    yield f'{name}: prints {said[name][:300]!r}'
            for what, two in pairs.items():
                values = {said[name] for name in two}
                if len(values) != len(two) or '' in values:
                    yield f'the same {what}: {values}'
            if code != 1 or f'Ran {len(names)} tests: {len(names) - len(WRONG)} passed, {len(WRONG)} failed' not in out:
                yield f'ends with {code}: {out[-300:]}{err}'

        def left_behind(project):
            """The process that a test has left goes on when `twk` has ended, and nobody waited for it."""
            with open(f'{project.folder}/gate', 'w') as f:
                f.write('hello\n')
            with open(f'{project.folder}/said') as f:
                said = f.read()
            return '' if said == 'hello\n' else f'it says {said!r}'

        def let_go(project):
            """The same process ends, if there is one. Nobody waits here."""
            gate, _ = (os.open(f'{project.folder}/{pipe}', os.O_RDWR) for pipe in ('gate', 'said'))
            os.write(gate, b'end\n')

        def first(project, name):
            source, reaches, same = FIRST[name]
            wanted = ['one'] if name == 'a pipe' else ['one', 'two']
            project.write('first.tw', source + ''.join(f'\ntest "{test}" {{\n  println("${{value}}")\n}}\n' for test in wanted))
            if name == 'a pipe':
                threading.Thread(target=project.write, args=('news', 'read once'), daemon=True).start()
            tests, out, err, code = project.test('first.tw')
            if f'goes on from: {reaches}\n' not in re.sub(r'(call_c_process_id)_\w+', r'\1', err):
                return f'{out}{err}'
            if [(mark, test) for mark, test, _ in tests] != [('✗' if name == 'an error' else '✓', test) for test in wanted]:
                return f'{out}{err}'
            if name == 'an error':
                return '' if all('index 3 out of bounds' in text for _, _, text in tests) else out
            values = [printed(text) for _, _, text in tests]
            if name == 'printing' and values != ['made\n7\n'] * 2:
                return f'prints {values}'
            return '' if all(values) and same in (None, values[0] == values[-1]) else f'the values are {values}'

        def ended(project, end):
            """Two tests wait for ever, until `end` does something to `twk`. Gives its exit code and what it says, when no process is left."""
            project.write('waits.tw', WAITS)
            is_open, all_have = os.pipe()
            p = project.start('waits.tw', pass_fds=[all_have], start_new_session=True)
            os.close(all_have)
            # Each of them writes one byte. For writing as well, so that it has no end between the two.
            there = os.open(f'{project.folder}/there', os.O_RDWR)
            for _ in range(2):
                os.read(there, 1)
            os.close(there)
            end(p)
            _, err = p.communicate()
            while os.read(is_open, 100):
                pass
            os.close(is_open)
            return p.returncode, re.sub('^tests at a time.*\n', '', err)

        def interrupted(project, end, code):
            got = ended(project, end)
            want = code, ''.join(f'interrupted while this was running: waits.tw: test "{name}"\n' for name in ('waits', 'waits too'))
            return '' if (got[0], got[1].lstrip('\n')) == want else f'nobody says which tests were running: {got}'

        if not args.without_node and shutil.which('node'):
            done = subprocess.run(['node', '--test', *(f'{ROOT}/tools/js_runtime/{name}.test.mjs' for name in ('twk_blocks', 'twk_test'))], capture_output=True, text=True,
                                  env={**os.environ, 'TESTED_TWK': native, 'TWINKLE_STORE': f'{work}/store', 'TWINKLE_C_RUNTIME': HERE})
            report('the same as on Wasm', done.stdout + done.stderr if done.returncode else '')
        right = Project('right')
        wrong = '\n    '.join(own(right))
        report('each test has its own', wrong)
        if not wrong:
            report('a process that a test leaves behind', left_behind(right))
        for name in FIRST:
            report(f'a value that is {name}' if name != 'nothing' else 'no value reaches outside', first(right, name))
        report('SIGINT to twk', interrupted(right, lambda p: p.send_signal(signal.SIGINT), 130))
        report('SIGTERM to twk', interrupted(right, lambda p: p.send_signal(signal.SIGTERM), 143))
        report('Ctrl-C to all that belong to the terminal', interrupted(right, lambda p: os.killpg(p.pid, signal.SIGINT), 130))
        code, err = ended(right, lambda p: p.kill())
        report('twk is killed', '' if (code, err) == (-signal.SIGKILL, '') else f'{code} {err}')

        right.write('first.tw', 'test "a" {}\n')
        p = subprocess.run([native, 'test', 'first.tw'], cwd=right.folder, env={**right.environment, 'PATH': '/no/such/folder', 'CC': ''}, capture_output=True, text=True)
        report('no C compiler', '' if p.returncode == 1 and p.stderr.startswith('error: there is no C compiler: install zig') and not p.stdout else f'{p}')

        right.write('spins.tw', SPINS)
        # Once for the store: the limit is not for the compiler.
        subprocess.run([native, 'test', 'spins.tw', '--filter', 'with an'], cwd=right.folder, env=right.environment, capture_output=True, check=True)
        tests, out, err, code = right.test('spins.tw', limit=5)
        report('a test without an end', '' if [mark for mark, _, _ in tests] == ['✗', '✓'] and f'ended by signal {int(signal.SIGXCPU)} ' in out else f'{out}{err}')

        small = f'{work}/small'
        problem = copy_of_runtime(small, *SMALL)
        project = Project('full', small)
        project.write('full.tw', FULL)
        tests, out, err, code = project.test('full.tw')
        said = 'out of memory: the program holds too much for 200 MB, its share while 2 tests run at a time (TW_HEAP_MB sets another limit)'
        report('a full memory says whose share it was', problem or ('' if said in out and [mark for mark, _, _ in tests] == ['✗', '✓'] else f'{out}{err}'))

        for i, (name, file, pattern, replacement, notices) in enumerate(MISTAKES):
            runtime = f'{work}/runtime_{i}'
            problem = copy_of_runtime(runtime, file, pattern, replacement)
            if not problem:
                project = Project(f'mistake_{i}', runtime)
                case = 'printing' if 'before it splits' in notices else notices.split(': ')[0]
                if case in FIRST:
                    found = first(project, case)
                    wrong = found and f'{case}: {found}'
                elif 'which tests were running' in notices:
                    wrong = interrupted(project, lambda p: p.send_signal(signal.SIGINT), 130)
                else:
                    wrong = '\n    '.join(own(project))
                    let_go(project)
                problem = '' if re.search(notices, wrong, re.S) else f'nobody notices it: {wrong}'
            report(f'noticed: {name}', problem)
    print(f'{failed} failed')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
