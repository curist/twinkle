#!/usr/bin/env python3
"""`twk test` of the native compiler: the tests are one native program, which splits into a process for each of them (twinkle_tests.c). It runs from memory, by
our own machine code, or is a program file that the C compiler makes, if the project uses C. Where nothing runs from memory yet, all are such files.

    tools/native/tests_check.py [--native TWK] [--without-node]

All of this goes for both ways:

- Its output and exit codes are those of the Wasm version. For that the cases of tools/js_runtime/twk_blocks.test.mjs, twk_test.test.mjs and
  long_tests.test.mjs run with the native `twk`, if there is node. How each way to end looks in the report is there.
- What a test changes, prints or ends is its own (tests/own.tw). They run at the same time: two of them wait for each other.
- The program splits before the first thing that reaches outside, and the values that come after that are made in each test.
- How long a test took and how little it worked is in the list of those that took long, and what a test program says about its own tests too.
- Who interrupts `twk` or ends it leaves no test behind, and is told where the tests were. What a test says at its limit is for test_limits_check.py. All processes have the same pipe open, and its end is that of the last one.
- A test without an end does not keep the others from theirs, and a limit of the shell for processor time ends it alone.

And for one of them: a test that leaves a process behind does not wait for it, and a full memory says whose share it was. From memory it needs no C compiler
and no store.

Then mistakes in the runtime, each of which has to be noticed for the right reason. What both ways have in common is changed for those with C, which take the
runtime from a folder. For what only tests from memory have, machine_code/start_tests.tw stands for `twk`. Nothing here waits for the clock.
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

from check import HERE, ROOT, change_file, copy_of_runtime, limited, native_twk, no_machine_code, not_killed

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
  // So that this is not the last call, for which the C compiler leaves no trace.
  println("never")
}

test "waits" {
  wait()
}

test "waits too" {
  wait()
}
'''
SLEEPS = {'times.tw': 'use @std.time\n\ntest "waits" {\n  time.sleep(400)\n}\n',
          'suite.tw': 'use @std.testing\nuse @std.time\n\ntesting.run_all([testing.suite("s").test("waits", fn() {\n  time.sleep(400)\n  .Ok\n})])\n'}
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
# So little of C that a project goes through the C compiler. At the end of a program, so that all places in it stay the same.
OF_C = '\nextern "c" unused from "math.h" {\n  fn cos(x: Float) Float\n}\nof_c := if 1 > 2 { unused.cos(0.0) } else { 0.0 }\n'
SMALL = ('twinkle_heap.c', r'uint64_t memory = tw_usable_memory\(\);', 'uint64_t memory = ((uint64_t)400 << 20) * tw_tests_at_once;')

T = 'twinkle_tests.c'


def harmless(name):
    """The mistake to go on at this place without a split."""
    return T, r'(void tw_split_for_tests\(const char \*reaches\) \{\n)', rf'\1  if (strstr(reaches, "{name}")) return;\n'


# A name, the file, what is changed in it, and what is noticed.
MISTAKES = [
    ('tests share their memory', 'twinkle.c', r'(void \*p = mmap\(0, size, PROT_READ \| PROT_WRITE, )MAP_PRIVATE', r'\1MAP_SHARED', 'sees the value from before: |meets another: |is met: |prints'),
    ('a crash ends the others too', T, r'(static void tell_result\(struct running \*r, int status, .*\) \{\n)', r'\1  if (WIFSIGNALED(status)) kill_all(), _exit(128);\n', 'ended with code 128 before this test did'),
    ('tests print into the same file', T, r'\.output = new_output\(\)', '.output = r == running ? new_output() : dup(running->output)',
     'prints much: |prints as well: |the last one: '),
    ('a result has the number of another test', T, r'\.test = r->test,\n', '.test = blocks - 1 - r->test,\n', 'the last one: '),
    ('nobody waits for the last tests', T, r'\(next < count && !interrupted_by\) \|\| running_count;', 'next < count && !interrupted_by;', 'the last one: '),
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
    ('nobody knows how long a test took', T, r'\.took = .*,\n', '.took = 0,\n', 'the times: '),
    ('a test that waits seems to work', T, r'\.worked = .*,\n', '.worked = (int64_t)1 << 40,\n', 'the times: '),
    ('what a program says about times is lost', T, r' \|\| tw_write_all\(notes, times, size\)', '', 'the times: '),
    ('who runs the tests is interrupted alone', T, r'      if \(bytes\[i\]\) ask_tests\(bytes\[i\]\);\n', '      if (bytes[i]) kill_all(), _exit(128 + bytes[i]);\n',
     'nobody says which tests were running'),
]


# Two tests that each start_tests.tw can run, and mistakes in what only tests from memory have: a name, the file, the old and the new text, and what is noticed.
TWO = 'use @std.math\n\nvalue := math.random()\n\ntest "one" {\n  println("${value}")\n}\n\ntest "two" {\n  println("${value}")\n}\n'
FROM_MEMORY = [
    ('nobody splits before the code reaches outside', 'twinkle_machine_code.h', 'p->kind == TW_IS_NO_TEST ? tw_addresses_of_runtime : tw_addresses_for_tests', 'tw_addresses_of_runtime',
     'other tests'),
    ('the program does not know that it has tests', 'twinkle_machine_code.h', '.start = (enum tw_start)p->kind', '.start = TW_IS_NO_TEST', 'other tests'),
    ('there are fewer tests', 'twinkle_machine_code.h', '.test_blocks = (int64_t)p->test_blocks', '.test_blocks = (int64_t)p->test_blocks - 1', 'other tests'),
    ('the image is not for the tests', T, 's->error = fcntl(s->image.file, F_SETFD, 0) ? tw_errno() : posix_spawn', 's->error = posix_spawn',
     'writes to stderr: error: internal: the program cannot run from memory: there is none'),
    ('the image stays open', T, 'else close(s->image.file);', '', 'other files are open'),
    ('an error of the start is lost', T, '*image = s.image;\n  return s.error;', 'return 0;', 'says nothing of the start'),
]
NO_START = T, 'posix_spawn(&process, next.path,', 'posix_spawn(&process, "/no/such/file",'


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--native', default=os.environ.get('TWK_BUILDS'), help='the compiler as a native program (default: TWK_BUILDS, or builds it)')
    p.add_argument('--twk', default=os.path.abspath(os.environ.get('TWK', f'{ROOT}/target/twk')))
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
        native = native_twk(args.native, work)

        class Project:
            """A folder with own.tw and other tests, whose programs have the runtime in a folder of its own."""
            def __init__(self, name, runtime=HERE, with_c=True):
                self.folder, self.with_c = f'{work}/{name}', with_c
                shutil.copytree(f'{HERE}/tests', self.folder)
                with open(f'{HERE}/tests/own.tw') as f:
                    own = f.read()
                if with_c:
                    self.write('twinkle.toml', 'name = "tests"\n\n[c]\nfiles = ["native/nothing.c"]\n')
                    self.write('native/nothing.c', 'int nothing;\n')
                else:
                    own = re.sub(r'^(?:extern "c"|test ).*\n(?:  .*\n)*?  (?:fn end_in_c|.*\bc\.)(?:.*\n)*?}\n', '', own, flags=re.M)
                    self.write('own.tw', own)
                self.names = re.findall(r'^test "(.*)"', own, re.M)
                for pipe in PIPES:
                    os.mkfifo(f'{self.folder}/{pipe}')
                self.environment = {**os.environ, 'NO_COLOR': '1', 'TWK_TEST_FILTER': '', 'TWK_TEST_REPORT': '', 'TW_TEST_STATS': '1', 'TWINKLE_STORE': f'{work}/store',
                                    'TWINKLE_C_RUNTIME': runtime}

            def write(self, file, text):
                if self.with_c and file.endswith('.tw') and 'extern "c"' not in text:
                    text += OF_C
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

        def printed(text):
            """What a test printed, from the lines below its name."""
            found = re.search(r'^    printed:\n((?:    .*\n)*)', text, re.M)
            return re.sub('^    ', '', found[1], flags=re.M) if found else ''

        def own(project):
            """What is wrong in own.tw, by test."""
            names, wrong = project.names, {name: reason for name, reason in WRONG.items() if name in project.names}
            tests, out, err, code = project.test('own.tw')
            if [name for _, name, _ in tests] != names:
                yield f'the tests are {[name for _, name, _ in tests]}: {out[-2000:]}{err[-2000:]}'
                return
            said = {name: printed(text) for _, name, text in tests}
            want = {**{name: '' for name in names}, 'the last one': 'still here\n', 'a signal': 'before the signal\n', 'an abort in C': 'before\n', 'leaves a process': 'started 0\n',
                    **{f'prints {word}': ''.join(f'{which} {i}\n' for i in range(20000)) for word, which in (('much', 'much'), ('as well', 'well'))}}
            pairs = {'random numbers': [name for name in names if 'random' in name], 'folders': [name for name in names if 'folder' in name]}
            for mark, name, text in tests:
                reason = wrong.get(name)
                if (mark == '✗') != bool(reason) or (reason and not re.search(reason, text)):
                    yield f'{name}: {mark} {text[:1000]}'
                elif name not in sum(pairs.values(), []) and said[name] != want[name]:
                    yield f'{name}: prints {said[name][:300]!r}'
            for what, two in pairs.items():
                values = {said[name] for name in two}
                if len(values) != len(two) or '' in values:
                    yield f'the same {what}: {values}'
            ran = f'Ran {len(names)} tests: {len(names) - len(wrong)} passed' + (f', {len(wrong)} failed' if wrong else '')
            if code != bool(wrong) or f'{ran}\n' not in out:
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

        def times(project):
            """Both sleep, so each is the longest of its run, and has hardly worked."""
            for file, name in ('times.tw', r'times\.tw: test "waits" \(worked \d+ ms\)'), ('suite.tw', r's::waits'):
                project.write(file, SLEEPS[file])
                out, err = project.start(file).communicate()
                if not re.search(rf'^ +[\d.]+ m?s +100%  {name}$', out, re.M):
                    return f'the times: {file}: {out}{err}'
            return ''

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
            """Each test that was running has its name there, and below it where it was."""
            got = ended(project, end)
            want = code, ''.join(f'interrupted while this was running: waits.tw: test "{name}"\n    the test is in a call of C or of the system\n      at wait (waits.tw:5:8)\n'
                                 f'      at test "{name}" (waits.tw:{line}:3)\n' for name, line in (('waits', 11), ('waits too', 15)))
            return '' if (got[0], got[1].lstrip('\n')) == want else f'nobody says which tests were running: {got}'

        def one_way(right):
            """What goes for both ways."""
            if not args.without_node and shutil.which('node'):
                # Which tests are chosen is clear before there is a program, so that is the same for both ways. Clang takes most of the time here.
                left_out = ['--test-skip-pattern', 'twk test: (chooses|a folder in)'] if right.with_c and not no_machine_code() else []
                done = subprocess.run(['node', '--test', *left_out, *(f'{ROOT}/tools/js_runtime/{name}.test.mjs' for name in ('twk_blocks', 'twk_test', 'long_tests'))], capture_output=True, text=True,
                                      env={**os.environ, 'TESTED_TWK': native, 'TESTED_WITH_C': '1' if right.with_c else '', 'TWINKLE_STORE': right.environment['TWINKLE_STORE'],
                                           'TWINKLE_C_RUNTIME': HERE})
                report('the same as on Wasm', done.stdout + done.stderr if done.returncode else '')
            wrong = '\n    '.join(own(right))
            report('each test has its own', wrong)
            report('how long the tests took', times(right))
            if right.with_c and not wrong:
                report('a process that a test leaves behind', left_behind(right))
            for name in FIRST:
                if right.with_c or name != 'a function of C':
                    report(f'a value that is {name}' if name != 'nothing' else 'no value reaches outside', first(right, name))
            report('SIGINT to twk', interrupted(right, lambda p: p.send_signal(signal.SIGINT), 130))
            report('SIGTERM to twk', interrupted(right, lambda p: p.send_signal(signal.SIGTERM), 143))
            report('Ctrl-C to all that belong to the terminal', interrupted(right, lambda p: os.killpg(p.pid, signal.SIGINT), 130))
            code, err = ended(right, lambda p: p.kill())
            report('twk is killed', '' if (code, err) == (-signal.SIGKILL, '') else f'{code} {err}')

            right.write('spins.tw', SPINS)
            # Once for the store: the limit is not for the compiler.
            subprocess.run([native, 'test', 'spins.tw', '--filter', 'with an'], cwd=right.folder, env=right.environment, capture_output=True, check=True)
            tests, out, err, code = right.test('spins.tw', limit=5)
            report('a test without an end', '' if [mark for mark, _, _ in tests] == ['✗', '✓'] and f'ended by signal {int(signal.SIGXCPU)} ' in out else f'{out}{err}')

            right.write('first.tw', 'test "a" {}\n')
            p = subprocess.run([native, 'test', 'first.tw'], cwd=right.folder, env={**right.environment, 'PATH': '/no/such/folder', 'CC': ''}, capture_output=True, text=True)
            if right.with_c:
                wanted = p.returncode == 1 and p.stderr.startswith('error: there is no C compiler: install zig') and not p.stdout
            else:
                wanted = p.returncode == 0 and 'Ran 1 test: 1 passed' in p.stdout and not os.path.exists(right.environment['TWINKLE_STORE'])
            report('no C compiler', '' if wanted else f'{p}')

        def with_mistakes_from_memory():
            """Without one first, and then with each."""
            project = Project('two', with_c=False)
            project.write('two.tw', TWO)
            made = subprocess.run([args.twk, 'run', f'{ROOT}/boot/tests/make_whole_program.tw', '--', 'two.tw', f'{work}/two', 'tests'], cwd=project.folder, capture_output=True, text=True)
            if made.returncode:
                return report('an image with tests', made.stdout + made.stderr)

            def wrong_with(name, *changes):
                runtime = f'{work}/memory_{name}'
                copy_of_runtime(runtime)
                for file, old, new in changes:
                    problem = change_file(runtime, file, re.escape(old), lambda _: new)
                    if problem:
                        return problem
                built = subprocess.run([f'{runtime}/build.sh', f'{HERE}/machine_code/start_tests.tw', '-o', f'{runtime}/start'], capture_output=True, text=True, env={**os.environ, 'TWK': args.twk})
                if built.returncode:
                    return f'does not build: {built.stderr[:3000]}'
                p = subprocess.run(limited([f'{runtime}/start', f'{work}/two.image'], LIMIT), capture_output=True, text=True, stdin=subprocess.DEVNULL)
                not_killed(p.returncode, [f'{name}'])
                if NO_START in changes:
                    want = 'error: this program does not start again: no such file or directory\n'
                    return '' if (p.stdout, p.stderr, p.returncode) == ('', want, 5) else f'says nothing of the start: {p}'
                if p.stderr:
                    return f'writes to stderr: {p.stderr}'
                # Of `twk`: input, both outputs, the connection, and the folder that it looks into.
                is_open = re.search(r'^open: (.*)$', p.stdout, re.M)
                if not is_open or len(is_open[1].split(',')) != 5:
                    return f'other files are open: {p.stdout}'
                values = re.findall(r'^── (\d) 0\n(0\.\d+)\n', p.stdout, re.M)
                if sorted(number for number, _ in values) != ['0', '1']:
                    return f'other tests: {p.stdout}'
                return 'the same value' if values[0][1] == values[1][1] else ''

            report('a small program that runs tests from memory', wrong_with('right'))
            report('it does not start again', wrong_with('no_start', NO_START))
            for i, (name, file, old, new, notices) in enumerate(FROM_MEMORY):
                change = file, old, new
                found = wrong_with(i, change, NO_START) if 'of the start' in notices else wrong_with(i, change)
                report(f'noticed: {name}', '' if found.startswith(notices) else f'nobody notices it: {found}')

        if not no_machine_code():
            print('── from memory')
            project = Project('from_memory', with_c=False)
            project.environment['TWINKLE_STORE'] = f'{work}/no_store'
            one_way(project)
            with_mistakes_from_memory()
        print('── through the C compiler')
        one_way(Project('right'))

        small = f'{work}/small'
        problem = copy_of_runtime(small, *SMALL)
        project = Project('full', small)
        project.write('full.tw', FULL)
        # The limit of whoever runs this would replace the share.
        project.environment.pop('TW_HEAP_MB', None)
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
                elif notices == 'the times: ':
                    wrong = times(project)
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
