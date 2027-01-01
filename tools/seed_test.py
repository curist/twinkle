#!/usr/bin/env python3
"""Tests of how builds start: tools/seed.py, tools/self_host.sh and their targets in the Makefile.

    tools/seed_test.py [NAME ...]     the tests, or some of them
    tools/seed_test.py --mistakes     puts mistakes into copies of these files, each of which the tests have to notice

The files are the real ones, in a small repository with stand-ins for cargo and Node. A compiler is a file
there that says what source it is from and which compiler wrote it, so the
steps of a build show in the last one. The native compiler is this file with such a text at its end. The source is a file with these lines:

    knows NAME ...       features that the compiler has
    uses NAME ...        features that its source needs
    bridge NAME ...      features that the bridge module needs, which is built first
    generator N          the code generator, which decides what the compiler writes
    mistake              no compiler takes the source
    broken               the compiler takes no source
    restless             the compiler never writes the same as the one before
    inherits             what the Rust compiler wrote into the first compiler stays in all later ones

No test waits for time to pass.
"""
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CHECKED = ['Makefile', 'tools/seed.py', 'tools/self_host.sh', 'tools/generate_core_lib.py', 'tools/without_tests.py']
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
              ('knows', 'uses', 'bridge', 'generator', 'mistake', 'broken', 'restless', 'inherits')}
    unknown = set(source.get(part, [])) - set(by['knows'])
    if 'mistake' in source or unknown or by.get('broken'):
        sys.exit(f'error: the compiler does not take this: {unknown or "a mistake"}')
    everything = b''.join(file.read_bytes() for file in sorted(Path('boot').rglob('*.tw')))
    return {
        'knows': source['knows'], 'generator': source['generator'], 'broken': 'broken' in source,
        'source': hashlib.sha256(everything).hexdigest(), 'written by': by['generator'],
        'round': by['round'] + 1 if 'restless' in source else 0,
        'rust': by['rust'] if 'inherits' in source else '',
    }


def stand_in(name, words):
    if name == 'cargo':
        note(f'cargo {os.getcwd()} {sorted(v for v in os.environ if v.startswith(("TWINKLE_", "MAKEOVERRIDES")))}')
        go = os.environ.get('STAND_IN_GO')
        if go and not os.path.exists(f'{go}.used'):  # only the first one stops
            open(f'{go}.used', 'w').close()
            print('cargo has started', flush=True)
            open(go).read(1)
        if os.environ.get('STAND_IN_CARGO_FAILS'):
            sys.exit('error: no Rust today')
        os.makedirs('target/release', exist_ok=True)
        shutil.copy(sys.argv[0], 'target/release/twk')
    elif name == 'twk' and Path(sys.argv[0]).parent.name != 'release':
        # The native compiler.
        by = json.loads(Path(sys.argv[0]).read_text().rpartition(NATIVE)[2])
        note(f'native {os.getcwd()}')
        Path(words[-1]).write_text(json.dumps(compiled(by)))
    elif name == 'twk':
        rust = {'knows': Path('src/knows.rs').read_text().split(), 'generator': 'rust', 'round': 0,
                'rust': Path('src/main.rs').read_text()}
        Path(words[-1]).write_text(json.dumps(compiled(rust)))
    elif name == 'node' and words[0] == 'tools/js_runtime/node_main.mjs':
        by = json.loads(Path(os.environ['BOOT_WASM']).read_text())
        words = words[1:]
        note(f'{words[0]} {os.getcwd()}')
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

class Place:
    def __init__(self, folder, mistake):
        self.folder = Path(folder).resolve()
        self.repo, self.seeds, self.log = self.folder / 'repo', self.folder / 'seeds', self.folder / 'log'
        programs = self.folder / 'programs'
        programs.mkdir()
        for name in ('cargo', 'node'):
            shutil.copy(__file__, programs / name)
            (programs / name).chmod(0o755)
        self.log.touch()
        self.environment = {
            **{n: v for n, v in os.environ.items()
               if not n.startswith(('MAKE', 'MFLAGS', 'TWINKLE_', 'TWK_', 'GIT_', 'BOOT_WASM', 'STAGE2_WASM'))},
            'PATH': f'{programs}{os.pathsep}{os.environ["PATH"]}', 'TWINKLE_SEEDS': str(self.seeds),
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
        for name in ('Cargo.toml', 'Cargo.lock', 'src/main.rs', 'boot/native_trace_renderer.tw', 'boot/stdlib/a.tw',
                     'boot/stdlib/b.tw', 'boot/compiler/codegen/c/call_table.tw', 'tools/generate_bridge_bytes.mjs',
                     *(f'tools/js_runtime/{part.name}' for part in (ROOT / 'tools/js_runtime').glob('*.mjs'))):
            self.write(name, '')
        self.write('src/knows.rs', 'a b')
        self.write('tools/npm/package.json', '{"version": "1"}')
        self.write('.gitignore', '/target\nboot/lib/module/core_lib.tw\n__pycache__/\n')
        self.write('boot/lib/module/other.tw', '')
        self.write('boot/main.tw', PLAIN)
        self.git('init', '-q', '-b', 'main')
        self.commit()
        # The first seed has to come from somewhere, and that is what the tests are about, too.
        expect(self.run('make', 'pin-seed'), 0)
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
        return self.seeds / f'{self.pin()["sha256"]}.wasm'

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
        """Neither a build nor a seed in the making left anything behind."""
        names = {p.name for p in self.seeds.iterdir()}
        same({n for n in names if not re.fullmatch('lock|[0-9a-f]{64}[.]wasm', n)}, set())
        for file in self.seeds.glob('*.wasm'):
            same(hashlib.sha256(file.read_bytes()).hexdigest(), file.stem)
        target = self.repo / 'target'
        same([p for p in target.rglob('boot.wasm.*')] if target.exists() else [], [])


def ended(process):
    output, _ = process.communicate()
    return process.returncode, output


def until(process, text):
    """Reads what the process says until this text comes. If it ends without, the test ends too."""
    seen = ''
    for line in process.stdout:
        seen += line
        if text in line:
            return
    raise AssertionError(f'it ended without saying "{text}":\n{seen}')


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

def test_a_missing_seed_is_made_once_for_all_worktrees(p):
    p.forget_seeds()
    expect(p.run('make', 'stage2'), 0, 'once for this machine')
    same(len(p.calls('cargo')), 1)
    p.nothing_left()
    other = p.folder / 'other'
    p.git('worktree', 'add', '-q', other)
    expect(p.run('make', 'stage2', folder=other), 0)
    same(len(p.calls('cargo')), 1)
    same(p.built(other), p.built())
    same(p.git('status', '--porcelain'), '')


def test_a_build_ends_with_a_compiler_that_reproduces_itself(p):
    p.source(PLAIN.replace('generator 1', 'generator 2'))
    p.log.write_text('')
    expect(p.run('make', 'stage2', 'target/twk'), 0)
    same((p.built()['generator'], p.built()['written by']), (['2'], ['2']))
    # The seed and the new compiler build on Node, then the native one, and at last boot.wasm on Node.
    same((len(p.calls('cargo')), len(p.calls('build')), len(p.calls('native'))), (0, 3, 1))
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
    expect(p.run('make', 'stage2', 'target/twk'), 0)
    p.log.write_text('')
    p.all_built_long_ago()
    expect(p.run('make', 'stage2', 'target/twk'), 0)
    same(p.log.read_text(), '')


def test_a_library_file_that_is_gone_is_gone_from_the_compiler(p):
    expect(p.run('make', 'stage2'), 0)
    before = p.built()
    (p.repo / 'boot/stdlib/a.tw').unlink()
    p.all_built_long_ago()
    expect(p.run('make', 'stage2'), 0)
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


def test_a_damaged_seed_is_made_again(p):
    p.forget_seeds()
    p.seeds.mkdir()
    wrong = json.dumps({'knows': ['a'], 'generator': 'bad', 'round': 0, 'rust': ''})
    p.seed().write_text(wrong)
    expect(p.run('make', 'stage2'), 0, 'is damaged')
    same(len(p.calls('cargo')), 1)
    p.nothing_left()


def test_a_seed_that_differs_from_the_pin_is_not_used(p):
    p.forget_seeds()
    right = p.pin()['sha256']
    p.write('tools/seed.pin', f'commit {p.pin()["commit"]}\nsha256 {"1" * 64}\n')
    expect(p.run('make', 'stage2'), 1, right, '1' * 64, 'It is not used')
    same([f.name for f in p.seeds.iterdir()], ['lock'])
    same(p.calls('build ' + str(p.repo)), [])
    same((p.repo / 'target/boot.wasm').exists(), False)


def stopping(p):
    """The first cargo stops until somebody writes to the file that this returns."""
    p.forget_seeds()
    go = p.folder / 'go'
    os.mkfifo(go)
    return go, os.open(go, os.O_RDWR)


def test_two_at_once_make_one_seed(p):
    go, writer = stopping(p)
    other = p.folder / 'other'
    p.git('worktree', 'add', '-q', other)
    first = p.start('make', 'stage2', STAND_IN_GO=str(go))
    until(first, 'cargo has started')
    second = p.start('make', 'stage2', folder=other, STAND_IN_GO=str(go))
    try:
        until(second, 'waiting for another build')
    finally:
        os.write(writer, b'.')
        results = ended(first), ended(second)
    for result in results:
        expect(result, 0)
    same(len(p.calls('cargo')), 1)
    same(p.built(other), p.built())
    p.nothing_left()


def test_a_build_that_is_killed_leaves_nothing_to_the_next(p):
    go, writer = stopping(p)
    first = p.start('tools/seed.py', 'build', 'target/boot.wasm', TWK_CLI='none', STAND_IN_GO=str(go))
    until(first, 'cargo has started')
    first.send_signal(signal.SIGKILL)
    first.wait()
    second = p.start('make', 'stage2', STAND_IN_GO=str(go))
    try:
        until(second, 'waiting for another build')
    finally:
        os.write(writer, b'.')
        first.communicate()
        result = ended(second)
    expect(result, 0)
    p.nothing_left()


def test_a_seed_that_cannot_be_made_leaves_nothing(p):
    p.forget_seeds()
    expect(p.run('make', 'stage2', STAND_IN_CARGO_FAILS='1'), 1, 'could not be built through the Rust compiler')
    p.nothing_left()
    same(list(p.seeds.glob('*.wasm')), [])
    same((p.repo / 'target/boot.wasm').exists(), False)


def test_a_build_that_fails_later_keeps_the_last_compiler(p):
    for line, text in (('broken', 'but cannot build the compiler'), ('restless', 'no fixed point')):
        p.source(f'{PLAIN}{line}\n')
        p.write('target/boot.wasm', 'the last one')
        os.utime(p.repo / 'target/boot.wasm', (1e9, 1e9))
        expect(p.run('make', 'stage2'), 1, text, without=['pin-seed'])
        same((p.repo / 'target/boot.wasm').read_text(), 'the last one')
        same((p.repo / 'target/twk').exists(), False)
        p.nothing_left()


def test_a_machine_without_a_C_compiler_hears_that(p):
    p.source(PLAIN)
    expect(p.run('make', 'stage2', STAND_IN_NO_C='1'), 1, 'no C today', 'as a native program', without=['pin-seed'])
    same((p.repo / 'target/boot.wasm').exists(), False)


def test_a_machine_with_an_old_node_hears_that(p):
    p.source(PLAIN)
    expect(p.run('make', 'stage2', STAND_IN_OLD_NODE='1'), 1, 'Node.js v1.2.3 is too old', without=['pin-seed'])


def test_a_machine_without_node_hears_that(p):
    nothing = p.folder / 'nothing'
    nothing.mkdir()
    expect(p.run(shutil.which('bash'), 'tools/self_host.sh', 'first.wasm', 'target/boot.wasm', PATH=str(nothing), TWK_CLI='none'),
           1, 'there is no Node.js')


def test_a_source_that_the_seed_does_not_know_needs_a_new_pin(p):
    for part in 'bridge', 'uses':
        p.source(f'knows a b\n{part} a b\ngenerator 1\n')
        expect(p.run('make', 'stage2'), 1, 'the seed cannot build this source', p.pin()['commit'], 'make pin-seed',
               'git commit tools/seed.pin')
        p.nothing_left()
    commit = p.commit()
    old = p.seed()
    expect(p.run('make', 'pin-seed'), 0, 'Commit tools/seed.pin')
    same(p.pin()['commit'], commit)
    same(old.exists() and p.seed() != old, True)
    expect(p.run('make', 'stage2'), 0)
    p.nothing_left()


def test_a_pin_is_a_commit_and_not_what_somebody_is_working_on(p):
    first, before = p.git('rev-parse', 'HEAD'), p.pin()
    p.write('boot/main.tw', f'{PLAIN}mistake\n')
    expect(p.run('make', 'pin-seed'), 1, 'not committed')
    same(p.pin(), before)
    expect(p.run('make', 'pin-seed', f'COMMIT={first}'), 0)
    same(p.pin()['commit'], first)


def test_a_pin_stays_if_the_commit_cannot_be_built(p):
    before = p.pin()
    p.write('boot/main.tw', f'{PLAIN}mistake\n')
    p.commit()
    expect(p.run('make', 'pin-seed'), 1, 'could not be built')
    same(p.pin(), before)
    p.nothing_left()


def test_a_commit_that_is_not_here_can_be_fetched(p):
    p.forget_seeds()
    p.write('tools/seed.pin', f'commit {"2" * 40}\nsha256 {"1" * 64}\n')
    expect(p.run('make', 'stage2'), 1, f'git fetch origin {"2" * 40}')
    p.nothing_left()


def test_a_pin_after_a_conflict_is_an_error(p):
    pin = (p.repo / 'tools/seed.pin').read_text()
    p.write('tools/seed.pin', f'<<<<<<< one\n{pin}=======\n{pin}>>>>>>> other\n')
    expect(p.run('make', 'stage2'), 1, 'If two branches moved the pin')


def test_settings_of_the_build_do_not_reach_the_seed(p):
    p.forget_seeds()
    expect(p.run('make', 'stage2', 'FROM_STAGE0=elsewhere', TWINKLE_ALWAYS_COPY='1', TWK_CLI='node none'), 1)
    # The build here got a wrong command. The seed was made all the same.
    same(p.seed().exists(), True)
    same([line.endswith(' []') for line in p.calls('cargo')], [True])


def test_both_ways_lead_to_the_same_compiler(p):
    p.source(PLAIN.replace('generator 1', 'generator 2'))
    expect(p.run('make', 'check-stage0'), 0, 'lead to the same compiler')


def test_a_difference_between_the_ways_is_an_error(p):
    p.source(f'{PLAIN}inherits\n')
    p.commit()
    expect(p.run('make', 'pin-seed'), 0)
    expect(p.run('make', 'check-stage0'), 0)
    p.write('src/main.rs', 'another')
    shutil.rmtree(p.repo / 'target')
    expect(p.run('make', 'check-stage0'), 1, 'is not the one built through stage0')


# ---- Mistakes: the test that notices it, a file, what is right in it, and what is wrong

MISTAKES = [
    (test_a_damaged_seed_is_made_again,
     'tools/seed.py', 'if hashlib.sha256(seed).hexdigest() == checksum:',
     'if True:'),
    (test_a_seed_that_differs_from_the_pin_is_not_used,
     'tools/seed.py', 'if got != checksum:',
     'if False:'),
    (test_two_at_once_make_one_seed,
     'tools/seed.py', '        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)',
     '        pass'),
    (test_two_at_once_make_one_seed,
     'tools/seed.py', '            seed = seed_in(seeds, checksum)  # another build can have made it meanwhile',
     '            pass'),
    (test_a_build_that_is_killed_leaves_nothing_to_the_next,
     'tools/seed.py', '        shutil.rmtree(left)',
     '        pass'),
    (test_a_build_that_is_killed_leaves_nothing_to_the_next,
     'tools/seed.py', 'pass_fds=[lock.fileno()]',
     'pass_fds=[]'),
    (test_a_seed_that_cannot_be_made_leaves_nothing,
     'tools/seed.py', 'if made.returncode:',
     'if False:'),
    (test_a_build_that_fails_later_keeps_the_last_compiler,
     'tools/seed.py', 'if code == CANNOT_START:',
     'if code:'),
    (test_a_source_that_the_seed_does_not_know_needs_a_new_pin,
     'tools/seed.py', 'CANNOT_START = 3',
     'CANNOT_START = 4'),
    (test_a_pin_is_a_commit_and_not_what_somebody_is_working_on,
     'tools/seed.py', "if name is None and git('status', '--porcelain', '--untracked-files=no'):",
     'if False:'),
    (test_settings_of_the_build_do_not_reach_the_seed,
     'tools/seed.py', "ours = ('MAKE', 'MFLAGS', 'TWINKLE_',",
     "ours = ('MAKE', 'MFLAGS',"),
    (test_settings_of_the_build_do_not_reach_the_seed,
     'tools/seed.py', "ours = ('MAKE', 'MFLAGS',",
     'ours = ('),
    (test_a_commit_that_is_not_here_can_be_fetched,
     'tools/seed.py', 'if archive.wait() or unpacked.returncode:',
     'if False:'),
    (test_a_damaged_seed_is_made_again,
     'tools/seed.py', '    new.replace(seeds /',
     '    shutil.copy(new, seeds /'),
    (test_a_damaged_seed_is_made_again,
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
    (test_a_source_that_the_seed_does_not_know_needs_a_new_pin,
     'tools/self_host.sh', 'build -o "$dir/new.wasm" || exit 3',
     'build -o "$dir/new.wasm"'),
    (test_a_source_that_the_seed_does_not_know_needs_a_new_pin,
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
    (test_a_difference_between_the_ways_is_an_error,
     'Makefile', '\t@cmp $(STAGE2_WASM) $(FROM_STAGE0)/boot.wasm',
     '\t@true'),
    (test_a_difference_between_the_ways_is_an_error,
     'Makefile', '\t$(MAKE) boot-from-stage0\n',
     '\tmkdir -p $(FROM_STAGE0); cp $(STAGE2_WASM) $(FROM_STAGE0)/boot.wasm\n'),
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
    if me in ('cargo', 'node', 'twk'):
        stand_in(me, sys.argv[1:])
    else:
        main()
