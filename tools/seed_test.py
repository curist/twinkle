#!/usr/bin/env python3
"""Tests of how builds start: tools/seed.py, tools/self_host.sh and their targets in the Makefile.

    tools/seed_test.py [NAME ...]     the tests, or some of them
    tools/seed_test.py --mistakes     puts mistakes into copies of these files, each of which the tests have to notice

The files are the real ones, in a small repository with a stand-in for Node. A compiler is a file there that says what source it is from
and which compiler wrote it, so the steps of a build show in the last one. The package with the first one comes from a server here, which
takes the place of npm. The native compiler is this file with such a text at its end. The source is a file with these lines:

    knows NAME ...       features that the compiler has
    uses NAME ...        features that its source needs
    bridge NAME ...      features that the bridge module needs, which is built first
    generator N          the code generator, which decides what the compiler writes
    mistake              no compiler takes the source
    broken               the compiler takes no source
    restless             the compiler never writes the same as the one before

No test waits for time to pass.
"""
import hashlib
import http.server
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CHECKED = ['Makefile', 'tools/seed.py', 'tools/self_host.sh', 'tools/generate_core_lib.py', 'tools/without_tests.py', 'tools/test.py']
PLAIN = 'knows a\nuses a\ngenerator 1\n'


# ---- The stand-ins, which are this file under other names

# Before what a native compiler is. No line of this file looks like it.
NATIVE = '\n' + '#' + ' native: '

def note(text):
    with open(os.environ['STAND_IN_LOG'], 'a') as log:
        log.write(f'{text}\n')


def compiled(by, part='uses'):
    """What a compiler makes of the source in this folder, if it knows what this part of it needs."""
    lines = [line.split() for line in Path('boot/main.tw').read_text().splitlines()]
    source = {name: words for name, *words in lines if name in
              ('knows', 'uses', 'bridge', 'generator', 'mistake', 'broken', 'restless')}
    unknown = set(source.get(part, [])) - set(by['knows'])
    if 'mistake' in source or unknown or by.get('broken'):
        sys.exit(f'error: the compiler does not take this: {unknown or "a mistake"}')
    everything = b''.join(file.read_bytes() for file in sorted(Path('boot').rglob('*.tw')))
    return {
        'knows': source['knows'], 'generator': source['generator'], 'broken': 'broken' in source,
        'source': hashlib.sha256(everything).hexdigest(), 'written by': by['generator'],
        'round': by['round'] + 1 if 'restless' in source else 0,
    }


def stand_in(name, words):
    if name == 'twk':
        # The native compiler.
        by = json.loads(Path(sys.argv[0]).read_text().rpartition(NATIVE)[2])
        note(f'native {os.getcwd()}')
        Path(words[-1]).write_text(json.dumps(compiled(by)))
    elif name == 'node' and Path(words[0]).name in ('node_main.mjs', 'node.mjs'):
        # The compiler of a package is beside its JavaScript, unless the environment names another one, as with the real one.
        released = Path(words[0]).name == 'node.mjs'
        by = json.loads(Path(os.environ.get('BOOT_WASM') or Path(words[0]).with_name('boot.wasm')).read_text())
        words = words[1:]
        note(f'{"first-" * released}{words[0]} {os.getcwd()}')
        result = compiled(by, {'run': 'bridge', 'build': 'uses'}[words[0]])
        if '--native' in words:
            if os.environ.get('STAND_IN_NO_C'):
                sys.exit('error: no C today')
            Path(words[-1]).write_text(Path(__file__).read_text() + NATIVE + json.dumps(result))
            Path(words[-1]).chmod(0o755)
        elif words[0] == 'build':
            Path(words[-1]).write_text(json.dumps(result))
    elif name == 'node' and words[0] == '-e':
        sys.exit(1 if os.environ.get('STAND_IN_OLD_NODE') else 0)
    elif name == 'node' and words[0] == '--version':
        print('v1.2.3')


# ---- The small repository

class Registry(http.server.ThreadingHTTPServer):
    """Has the packages that a test released, and knows what was asked for."""
    def __init__(self):
        super().__init__(('127.0.0.1', 0), Answer)
        self.packages, self.asked, self.cut = {}, [], False
        self.thread = threading.Thread(target=self.serve_forever, daemon=True)
        self.thread.start()

    def release(self, version, **compiler):
        new = {'knows': ['a', 'b'], 'generator': 'released', 'round': 0, **compiler}
        files = {'package/node.mjs': '// runs what is beside it', 'package/boot.wasm': json.dumps(new)}
        packed = io.BytesIO()
        with tarfile.open(fileobj=packed, mode='w:gz') as tar:
            for name, text in files.items():
                info = tarfile.TarInfo(name)
                info.size = len(text.encode())
                tar.addfile(info, io.BytesIO(text.encode()))
        self.packages[f'/@twinkle-lang/twinkle/-/twinkle-{version}.tgz'] = packed.getvalue()
        return packed.getvalue()

    def close(self):
        self.shutdown()
        self.thread.join()
        self.server_close()


class Answer(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.server.asked.append(self.path)
        package = self.server.packages.get(self.path)
        self.send_response(200 if package else 404)
        self.send_header('Content-Length', str(len(package or b'')))
        self.end_headers()
        self.wfile.write((package or b'')[:10 if self.server.cut else None])

    def log_message(self, *_):
        pass


class Place:
    def __init__(self, folder, mistake):
        self.folder = Path(folder).resolve()
        self.repo, self.seeds, self.log = self.folder / 'repo', self.folder / 'seeds', self.folder / 'log'
        programs = self.folder / 'programs'
        programs.mkdir()
        shutil.copy(__file__, programs / 'node')
        (programs / 'node').chmod(0o755)
        self.log.touch()
        self.npm = Registry()
        self.environment = {
            **{n: v for n, v in os.environ.items()
               if not n.startswith(('MAKE', 'MFLAGS', 'TWINKLE_', 'TWK_', 'GIT_', 'BOOT_WASM', 'STAGE2_WASM',
                                    'RENDERER_WASM'))},
            'PATH': f'{programs}{os.pathsep}{os.environ["PATH"]}', 'TWINKLE_SEEDS': str(self.seeds),
            'TWINKLE_REGISTRY': f'http://127.0.0.1:{self.npm.server_port}/', 'no_proxy': '127.0.0.1',
            'STAND_IN_LOG': str(self.log), 'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_CONFIG_SYSTEM': os.devnull,
            **{f'GIT_{who}_{what}': 'test' for who in ('AUTHOR', 'COMMITTER') for what in ('NAME', 'EMAIL')},
        }
        for name in CHECKED:
            self.write(name, (ROOT / name).read_text())
        for name in ('seed.py', 'self_host.sh'):
            (self.repo / 'tools' / name).chmod(0o755)
        if mistake:
            name, right, wrong = mistake
            text = (self.repo / name).read_text()
            assert text.count(right) == 1, f'{name} has {text.count(right)} times: {right}'
            self.write(name, text.replace(right, wrong))
        for name in ('boot/native_trace_renderer.tw', 'boot/stdlib/a.tw',
                     'boot/stdlib/b.tw', 'boot/compiler/codegen/c/call_table.tw', 'tools/generate_bridge_bytes.mjs',
                     *(f'tools/js_runtime/{part.name}' for part in (ROOT / 'tools/js_runtime').glob('*.mjs'))):
            self.write(name, '')
        self.write('tools/npm/package.json', '{"version": "1"}')
        self.write('.gitignore', '/target\nboot/lib/module/core_lib.tw\n__pycache__/\n')
        self.write('boot/lib/module/other.tw', '')
        self.write('boot/main.tw', PLAIN)
        self.git('init', '-q', '-b', 'main')
        self.npm.release('1.0.0')
        expect(self.run('make', 'pin-seed', 'VERSION=1.0.0'), 0)
        self.npm.asked.clear()
        self.commit()

    def write(self, name, text):
        (self.repo / name).parent.mkdir(parents=True, exist_ok=True)
        (self.repo / name).write_text(text)

    def git(self, *words):
        return subprocess.run(['git', *words], cwd=self.repo, env=self.environment, check=True,
                              stdout=subprocess.PIPE, text=True).stdout.strip()

    def commit(self):
        self.git('add', '-A')
        self.git('commit', '-q', '-m', 'change')
        return self.git('rev-parse', 'HEAD')

    def start(self, *words, folder=None, **more):
        return subprocess.Popen(words, cwd=folder or self.repo, env={**self.environment, **more}, text=True,
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)

    def run(self, *words, **more):
        return ended(self.start(*words, **more))

    def source(self, text):
        """Changes the source. Make compares times, and tests are faster than those of some file systems."""
        self.write('boot/main.tw', text)
        shutil.rmtree(self.repo / 'target', ignore_errors=True)

    def all_built_long_ago(self):
        """The compiler is newer than all other files, and a file that is written now is newer than the compiler."""
        for file in self.repo.rglob('*'):
            if file.is_file():
                os.utime(file, (1e9, 1e9) if file.name in ('boot.wasm', 'twk') else (5e8, 5e8))

    def pin(self):
        text = (self.repo / 'tools/seed.pin').read_text()
        return dict(line.split() for line in text.splitlines() if not line.startswith('#'))

    def seed(self):
        return self.seeds / f'{self.pin()["sha256"]}.tgz'

    def forget_seeds(self):
        shutil.rmtree(self.seeds)
        self.log.write_text('')

    def calls(self, name):
        return [line for line in self.log.read_text().splitlines() if line.startswith(f'{name} ')]

    def built(self, folder=None):
        return json.loads(((folder or self.repo) / 'target/boot.wasm').read_text())

    def native(self):
        return json.loads((self.repo / 'target/twk').read_text().rpartition(NATIVE)[2])

    def nothing_left(self):
        """Neither a build nor a download left anything behind."""
        names = {p.name for p in self.seeds.iterdir()}
        same({n for n in names if not re.fullmatch('[0-9a-f]{64}[.]tgz', n)}, set())
        for file in self.seeds.glob('*'):
            same(hashlib.sha256(file.read_bytes()).hexdigest(), file.stem)
        target = self.repo / 'target'
        same([p for p in target.rglob('boot.wasm.*')] if target.exists() else [], [])


def ended(process):
    output, _ = process.communicate()
    return process.returncode, output


def same(got, wanted):
    if got != wanted:
        raise AssertionError(f'got {got}\nwanted {wanted}')


def expect(result, code, *texts, without=()):
    got, output = result
    if (got != 0) != (code != 0):
        raise AssertionError(f'ended with {got}:\n{output}')
    for text in texts:
        if text not in output:
            raise AssertionError(f'does not say "{text}":\n{output}')
    for text in without:
        if text in output:
            raise AssertionError(f'says "{text}":\n{output}')


# ---- The tests

def test_a_missing_seed_is_fetched_once_for_all_worktrees(p):
    p.forget_seeds()
    expect(p.run('make', 'bootstrap'), 0, 'once for this machine')
    same(p.npm.asked, ['/@twinkle-lang/twinkle/-/twinkle-1.0.0.tgz'])
    p.nothing_left()
    other = p.folder / 'other'
    p.git('worktree', 'add', '-q', other)
    expect(p.run('make', 'bootstrap', folder=other), 0)
    same(len(p.npm.asked), 1)
    same(p.built(other), p.built())
    same(p.git('status', '--porcelain'), '')


def test_with_the_seed_there_a_build_needs_no_network(p):
    p.npm.close()
    expect(p.run('make', 'bootstrap'), 0)


def test_a_build_ends_with_a_compiler_that_reproduces_itself(p):
    p.source(PLAIN.replace('generator 1', 'generator 2'))
    p.log.write_text('')
    expect(p.run('make', 'target/twk'), 0)
    same((p.built()['generator'], p.built()['written by']), (['2'], ['2']))
    # The seed builds, with the JavaScript of its package. Then the new compiler on Node, the native one, and at last boot.wasm on Node.
    same([line.split()[0] for line in p.log.read_text().splitlines()], ['first-run', 'first-build', 'build', 'native', 'build'])
    same(p.native()['generator'], ['2'])


def test_the_native_compiler_comes_from_boot_wasm_if_it_is_gone(p):
    expect(p.run('make', 'target/twk'), 0)
    p.all_built_long_ago()
    (p.repo / 'target/twk').unlink()
    p.log.write_text('')
    expect(p.run('make', 'target/twk'), 0)
    same((len(p.calls('build')), len(p.calls('native'))), (1, 0))
    same(p.native(), p.built())


def test_the_native_compiler_is_as_new_as_boot_wasm(p):
    expect(p.run('make', 'target/twk'), 0)
    p.all_built_long_ago()
    os.utime(p.repo / 'target/twk', (9e8, 9e8))
    p.log.write_text('')
    expect(p.run('make', 'target/twk'), 0)
    same(len(p.calls('build')), 1)


def test_nothing_is_built_if_nothing_changed(p):
    expect(p.run('make', 'bootstrap', 'target/twk'), 0)
    p.log.write_text('')
    p.all_built_long_ago()
    expect(p.run('make', 'bootstrap', 'target/twk'), 0)
    same(p.log.read_text(), '')


def test_a_library_file_that_is_gone_is_gone_from_the_compiler(p):
    expect(p.run('make', 'bootstrap'), 0)
    before = p.built()
    (p.repo / 'boot/stdlib/a.tw').unlink()
    p.all_built_long_ago()
    expect(p.run('make', 'bootstrap'), 0)
    if p.built() == before:
        raise AssertionError('it still has the file')


CODE = r'''//! A module.
use @std.path
use lib.words.{joined, split as cut}

// Says it.
fn hello(name: String) String { path.join("${joined("{")} {", "\"${name}") }

type Named = .{ name: String }

most := 2

// Only `"${..}"` uses it.
fn to_string(n: Named) String { hello(n.loud()) }

fn loud(n: Named) String { n.name }

pub fn shown(name: String) String { "${Named.{ name }}" }

// Its variables and texts are not what the tests have under these names.
pub fn other(names: Vector<String>) String {
  again := names.map(fn(case_of) { case_of })
  for i in 0..most { println("\${${i}") }
  for (counted, limit) in again.map(fn(n) { (n, 1) }) { println("${counted} said ${limit}") }
  case names.first() {
    .Some(assert) => assert,
    .None => "said",
  }
}
'''

TESTS_BESIDE = r'''
// ── Tests ──
use @std.testing.assert
use lib.words.{counted}

type Case = .{ name: String, said: String }

// Only `==` uses it.
fn eq(a: Case, b: Case) Bool { counted(a.name) == counted(b.name) }

cases: Vector<Case> = [
  .{ name: "a", said: "}" },
]

limit := 1
fn case_of(n: Int) String { cases[n].name }

fn said(name: String) String {
  again(name)
}
fn again(name: String) String { if name == "" { said("a") } else { hello(name) } }

// The bracket in the name closes nothing.
test "a } and \" {" {
  try assert.equal(said("a"), "}${counted("{")}")
  try assert.is_true(cases[0] == cases[0])
  try assert.equal(most, 2)
  try assert.equal(loud(Named.{ name: case_of(limit) }), "a")
  try assert.equal(to_string(Named.{ name: "a" }), hello("a"))
}

test r"cut \" {
  text :=
    \\ }
    \\
  _ := '}'  // }
}
'''


def test_tests_next_to_the_code_are_no_part_of_the_compiler(p):
    def made_of(text):
        p.write('boot/compiler/codegen/c/call_table.tw', text)
        expect(p.run('python3', 'tools/generate_core_lib.py'), 0)
        return (p.repo / 'boot/lib/module/core_lib.tw').read_text()

    p.write('boot/lib/words.tw', '')
    code = made_of(CODE)
    same(made_of(CODE + TESTS_BESIDE), code)
    # Everything else is noticed: the code, an import of it that the tests use too, and what comes behind a test.
    same_import = TESTS_BESIDE.replace('counted(', 'joined(')
    for other in (CODE.replace('path.join', 'path.joined'), CODE.replace('{joined, split as cut}', '{joined}'),
                  CODE.replace('use @std.path\n', '')):
        if made_of(other + same_import) == code:
            raise AssertionError(f'this is taken for the same:\n{other}')
    if made_of(CODE + TESTS_BESIDE + '\nfn more() Int { 1 }\n') == code:
        raise AssertionError('a function behind the tests is not noticed')
    if made_of(CODE + TESTS_BESIDE + '\nfn more() String { said("a") }\n') == code:
        raise AssertionError('a function that the code uses is taken for one of the tests')
    if made_of((CODE + TESTS_BESIDE).replace('hello(n.loud())', 'n.loud()')) == code:
        raise AssertionError('a method that only syntax calls is taken for one of the tests')
    # The compiler says what is wrong with a mistake, so that is not for this to do.
    made_of(CODE + TESTS_BESIDE + 'fn (')


def test_a_damaged_seed_is_fetched_again(p):
    p.seed().write_bytes(p.npm.release('bad', generator='bad'))
    expect(p.run('make', 'bootstrap'), 0, 'is damaged')
    same(len(p.npm.asked), 1)
    p.nothing_left()


def test_a_package_that_differs_from_the_pin_is_not_used(p):
    p.forget_seeds()
    right = p.pin()['sha256']
    other = hashlib.sha256(p.npm.release('1.0.0', generator='bad')).hexdigest()
    expect(p.run('make', 'bootstrap'), 1, right, other, 'It is not used')
    same(p.seeds.exists(), False)
    same(p.log.read_text(), '')
    same((p.repo / 'target/boot.wasm').exists(), False)


def test_without_a_network_it_says_where_the_package_belongs(p):
    package = p.seed().read_bytes()
    p.forget_seeds()
    p.npm.close()
    expect(p.run('make', 'bootstrap'), 1, 'cannot fetch http://', 'twinkle-1.0.0.tgz', str(p.seed()), without=['Traceback', 'pin-seed'])
    p.seeds.mkdir()
    p.seed().write_bytes(package)
    expect(p.run('make', 'bootstrap'), 0)


def test_a_package_that_ends_too_early_is_not_used(p):
    p.forget_seeds()
    p.npm.cut = True
    expect(p.run('make', 'bootstrap'), 1, 'cannot fetch', without=['Traceback'])
    same(p.seeds.exists(), False)


def test_a_version_that_was_never_released_is_an_error(p):
    before = p.pin()
    expect(p.run('make', 'pin-seed', 'VERSION=7.0.0'), 1, 'there is no version 7.0.0')
    expect(p.run('make', 'pin-seed'), 1, 'which version')
    same(p.pin(), before)


def test_a_build_that_fails_later_keeps_the_last_compiler(p):
    for line, text in (('broken', 'but cannot build the compiler'), ('restless', 'no fixed point')):
        p.source(f'{PLAIN}{line}\n')
        p.write('target/boot.wasm', 'the last one')
        os.utime(p.repo / 'target/boot.wasm', (1e9, 1e9))
        expect(p.run('make', 'bootstrap'), 1, text, without=['pin-seed'])
        same((p.repo / 'target/boot.wasm').read_text(), 'the last one')
        same((p.repo / 'target/twk').exists(), False)
        p.nothing_left()


def test_a_machine_without_a_C_compiler_hears_that(p):
    p.source(PLAIN)
    expect(p.run('make', 'bootstrap', STAND_IN_NO_C='1'), 1, 'no C today', 'as a native program', without=['pin-seed'])
    same((p.repo / 'target/boot.wasm').exists(), False)


def test_a_machine_with_an_old_node_hears_that(p):
    p.source(PLAIN)
    expect(p.run('make', 'bootstrap', STAND_IN_OLD_NODE='1'), 1, 'Node.js v1.2.3 is too old', without=['pin-seed'])


def test_a_machine_without_node_hears_that(p):
    nothing = p.folder / 'nothing'
    nothing.mkdir()
    expect(p.run(shutil.which('bash'), 'tools/self_host.sh', 'target/boot.wasm', 'none', PATH=str(nothing), TWK_CLI='none'),
           1, 'there is no Node.js')


def test_a_source_that_the_seed_does_not_know_needs_a_newer_release(p):
    for part in 'bridge', 'uses':
        p.source(f'knows a b c\n{part} a c\ngenerator 1\n')
        expect(p.run('make', 'bootstrap'), 1, 'the seed cannot build this source', 'The seed is version 1.0.0', 'make pin-seed VERSION=')
        p.nothing_left()
    old = p.seed()
    p.npm.release('1.1.0', knows=['a', 'b', 'c'])
    expect(p.run('make', 'pin-seed', 'VERSION=1.1.0'), 0, 'Commit tools/seed.pin')
    same((p.pin()['version'], old.exists(), p.seed() != old), ('1.1.0', True, True))
    expect(p.run('make', 'bootstrap'), 0)
    p.nothing_left()


def test_a_pin_after_a_conflict_is_an_error(p):
    pin = (p.repo / 'tools/seed.pin').read_text()
    p.write('tools/seed.pin', f'<<<<<<< one\n{pin}=======\n{pin}>>>>>>> other\n')
    expect(p.run('make', 'bootstrap'), 1, 'If two branches moved the pin')


def test_the_seed_uses_its_own_files(p):
    wrong = p.folder / 'wrong.wasm'
    wrong.write_text(json.dumps({'knows': [], 'generator': 'wrong', 'round': 0}))
    expect(p.run('make', 'bootstrap', BOOT_WASM=str(wrong)), 0)


# ---- Mistakes: the test that notices it, a file, what is right in it, and what is wrong

MISTAKES = [
    (test_a_damaged_seed_is_fetched_again,
     'tools/seed.py', 'if checksum_of(package) == checksum:',
     'if True:'),
    (test_a_missing_seed_is_fetched_once_for_all_worktrees,
     'tools/seed.py', "    store(folder(), package)\n    return package",
     '    return package'),
    (test_a_package_that_differs_from_the_pin_is_not_used,
     'tools/seed.py', 'if got != checksum:',
     'if False:'),
    (test_a_package_that_ends_too_early_is_not_used,
     'tools/seed.py', 'http.client.HTTPException, ',
     ''),
    (test_without_a_network_it_says_where_the_package_belongs,
     'tools/seed.py', '{getattr(e, "reason", e)}{by_hand}',
     '{getattr(e, "reason", e)}'),
    (test_a_version_that_was_never_released_is_an_error,
     'tools/seed.py', 'if e.code == 404:',
     'if False:'),
    (test_a_missing_seed_is_fetched_once_for_all_worktrees,
     'tools/seed.py', 'os.replace(new.name, seeds /',
     'shutil.copy(new.name, seeds /'),
    (test_a_build_that_fails_later_keeps_the_last_compiler,
     'tools/seed.py', 'if code == CANNOT_START:',
     'if code:'),
    (test_a_source_that_the_seed_does_not_know_needs_a_newer_release,
     'tools/seed.py', 'CANNOT_START = 3',
     'CANNOT_START = 4'),
    (test_the_seed_uses_its_own_files,
     'tools/self_host.sh', 'env -u BOOT_WASM -u RENDERER_WASM',
     'env -u RENDERER_WASM'),
    (test_a_build_that_fails_later_keeps_the_last_compiler,
     'tools/self_host.sh', 'trap \'rm -rf "$dir"\' EXIT',
     ''),
    (test_a_build_ends_with_a_compiler_that_reproduces_itself,
     'tools/self_host.sh', '"$dir/twk" build -o "$dir/boot.wasm" ||',
     'cp "$dir/new.wasm" "$dir/boot.wasm" ||'),
    (test_a_build_that_fails_later_keeps_the_last_compiler,
     'tools/self_host.sh', 'if ! cmp "$dir/boot.wasm" "$dir/again.wasm"; then',
     'if false; then'),
    (test_a_build_ends_with_a_compiler_that_reproduces_itself,
     'tools/self_host.sh', 'mv "$dir/twk" "$twk"',
     'true'),
    (test_a_build_ends_with_a_compiler_that_reproduces_itself,
     'Makefile', 'if [ ! -x $@ ] || [ $< -nt $@ ]; then',
     'if true; then'),
    (test_the_native_compiler_comes_from_boot_wasm_if_it_is_gone,
     'Makefile', 'if [ ! -x $@ ] || [ $< -nt $@ ]; then',
     'if false; then'),
    (test_the_native_compiler_is_as_new_as_boot_wasm,
     'Makefile', ' || [ $< -nt $@ ]',
     ''),
    (test_a_machine_with_an_old_node_hears_that,
     'tools/self_host.sh', 'if ! node -e',
     'if false && node -e'),
    (test_a_machine_without_a_C_compiler_hears_that,
     'tools/self_host.sh', "|| new_cannot 'as a native program'",
     '|| exit 3'),
    (test_a_machine_without_node_hears_that,
     'tools/self_host.sh', 'if ! command -v node >/dev/null; then',
     'if false; then'),
    (test_a_source_that_the_seed_does_not_know_needs_a_newer_release,
     'tools/self_host.sh', 'build -o "$dir/new.wasm" || exit 3',
     'build -o "$dir/new.wasm"'),
    (test_a_source_that_the_seed_does_not_know_needs_a_newer_release,
     'tools/self_host.sh', 'gen_bridge_wasm.tw || exit 3',
     'gen_bridge_wasm.tw'),
    (test_a_build_that_fails_later_keeps_the_last_compiler,
     'tools/self_host.sh', "|| new_cannot 'as a native program'",
     '|| exit 3'),
    (test_a_build_that_fails_later_keeps_the_last_compiler,
     'tools/self_host.sh', "printf '\\n==> Let boot.wasm build itself on Node\\n'",
     'cp "$dir/boot.wasm" "$output"'),
    (test_nothing_is_built_if_nothing_changed,
     'tools/generate_core_lib.py', 'if not out_path.exists() or out_path.read_text(encoding="utf-8") != output:',
     'if True:'),
    (test_tests_next_to_the_code_are_no_part_of_the_compiler,
     'tools/generate_core_lib.py', "without_tests(file.read_text(encoding='utf-8'))",
     "file.read_text(encoding='utf-8')"),
    (test_tests_next_to_the_code_are_no_part_of_the_compiler,
     'tools/generate_core_lib.py', 'without_tests((folder / name).read_text(encoding="utf-8"))',
     '(folder / name).read_text(encoding="utf-8")'),
    (test_tests_next_to_the_code_are_no_part_of_the_compiler,
     'tools/without_tests.py', ' and not names & needed',
     ''),
    (test_tests_next_to_the_code_are_no_part_of_the_compiler,
     'tools/without_tests.py', "    if source[i] != '\"':\n",
     '    if True:\n'),
    (test_tests_next_to_the_code_are_no_part_of_the_compiler,
     'tools/without_tests.py', '    except IndexError:',
     '    except KeyError:'),
    (test_tests_next_to_the_code_are_no_part_of_the_compiler,
     'tools/without_tests.py', '            following += uses.get(word, ())',
     '            pass'),
    (test_tests_next_to_the_code_are_no_part_of_the_compiler,
     'tools/without_tests.py', '                uses.setdefault(each, {name}).update({name} | words_in(codes[i]))',
     '                pass'),
    (test_tests_next_to_the_code_are_no_part_of_the_compiler,
     'tools/without_tests.py', "[private[i]] + ['.' + private[i]] * code.startswith('fn ')",
     '[private[i]]'),
    (test_tests_next_to_the_code_are_no_part_of_the_compiler,
     'tools/without_tests.py', "r'(?:(?<=\\.\\.)|(?<!\\.)\\.?)\\b",
     "r'(?<!\\.)\\.?\\b"),
    (test_tests_next_to_the_code_are_no_part_of_the_compiler,
     'tools/without_tests.py', "i += 2 if code[i] == '\\\\' else 1",
     'i += 1'),
    (test_tests_next_to_the_code_are_no_part_of_the_compiler,
     'tools/without_tests.py', "if not any(start <= word.start() < end for start, end in hidden.get(word[0], ()))",
     'if True'),
    (test_tests_next_to_the_code_are_no_part_of_the_compiler,
     'tools/without_tests.py', 'if i in private and i not in always else set()',
     'if False else set()'),
    (test_a_library_file_that_is_gone_is_gone_from_the_compiler,
     'Makefile', 'boot/lib/module/core_lib.tw: FORCE',
     'boot/lib/module/core_lib.tw: $(CORE_LIB_SRCS)'),
]

TESTS = {name[len('test_'):]: test for name, test in globals().items() if name.startswith('test_')}


def problem(test, mistake=None):
    """What a test says, or None if it passes."""
    with tempfile.TemporaryDirectory() as folder:
        try:
            test(Place(folder, mistake))
        except (AssertionError, OSError, ValueError) as error:
            return str(error) or 'failed'


def main():
    if sys.argv[1:] == ['--mistakes']:
        missed = 0
        for test, *mistake in MISTAKES:
            noticed = problem(test, mistake)
            missed += noticed is None
            name, right, wrong = mistake
            print(f'{"noticed" if noticed else "MISSED"}: {name}: {right.strip()} -> {wrong.strip() or "nothing"}', flush=True)
        sys.exit(1 if missed else 0)
    failed = 0
    for name in sys.argv[1:] or TESTS:
        found = problem(TESTS[name])
        failed += found is not None
        print(f'{"FAILED" if found else "ok"}: {name.replace("_", " ")}' + (f'\n{found}' if found else ''), flush=True)
    sys.exit(1 if failed else 0)


if __name__ == '__main__':
    me = os.path.basename(sys.argv[0])
    if me in ('node', 'twk'):
        stand_in(me, sys.argv[1:])
    else:
        main()
