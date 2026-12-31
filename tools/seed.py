#!/usr/bin/env python3
"""The seed: the compiler that every build starts from, so that it does not need the Rust compiler.

    tools/seed.py build OUTPUT.wasm     the compiler from the source here, starting with the seed
    tools/seed.py pin [COMMIT]          makes a seed from a commit (default: HEAD), and builds start from it now
    tools/seed.py commit                prints the commit of the seed

tools/seed.pin names the commit from which the seed is built, and its checksum. The seed itself is not in the
repository. All worktrees of a machine share it, in $TWINKLE_SEEDS, by default ~/.cache/twinkle/seeds. A seed
that is missing is made there: from the pinned commit, through the Rust compiler (`make boot-from-stage0`).
A seed with another checksum is never used.
"""
import fcntl
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PIN = ROOT / 'tools/seed.pin'
HEADER = ('# The compiler that builds start from, see docs/design/compiler-architecture.md. '
          '`make pin-seed` writes this file.\n')
CANNOT_START = 3  # how self_host.sh ends if the first compiler cannot build the source

TOO_OLD = '''
error: the seed cannot build this source.
The seed is the compiler of commit {commit}.

- If the message above is about a mistake in the source, correct that.
- If the source is right, but uses a feature of the language or a module of the library that is newer than the
  seed, the seed has to be a newer one. Commit your changes, and then:

      make pin-seed                  # builds the commit you are on through the Rust compiler
      git commit tools/seed.pin

  `make pin-seed COMMIT=...` takes another commit. The best one already knows the feature, but does not use it
  in the compiler yet: then every commit can be built from its own seed.'''


def fail(text):
    sys.exit(f'error: {text}')


def say(text):
    print(f'seed: {text}', file=sys.stderr, flush=True)


def folder():
    chosen = os.environ.get('TWINKLE_SEEDS')
    if chosen:
        return Path(chosen).absolute()
    # Beside what native builds keep, see boot/lib/native/store.tw.
    return Path(os.environ.get('XDG_CACHE_HOME') or Path.home() / '.cache') / 'twinkle/seeds'


def read_pin():
    lines = [line.split() for line in PIN.read_text().splitlines() if line and not line.startswith('#')]
    pin = dict(line for line in lines if len(line) == 2)
    if [name for name, *_ in lines] != ['commit', 'sha256'] or len(pin) != 2:
        fail(f'{PIN} has to have a line `commit ...` and a line `sha256 ...`. If two branches moved the pin, '
             'merge the rest, commit, and run `make pin-seed`')
    return pin['commit'], pin['sha256']


def seed_in(seeds, checksum):
    """The bytes of a seed that is there and is the right one."""
    file = seeds / f'{checksum}.wasm'
    try:
        seed = file.read_bytes()
    except FileNotFoundError:
        return None
    if hashlib.sha256(seed).hexdigest() == checksum:
        return seed
    say(f'{file} is damaged: its checksum is another one. It is made again.')
    return None


def source_of(commit, target):
    archive = subprocess.Popen(['git', '-C', ROOT, 'archive', commit], stdout=subprocess.PIPE)
    unpacked = subprocess.run(['tar', '-x', '-C', target], stdin=archive.stdout)
    archive.stdout.close()
    if archive.wait() or unpacked.returncode:
        fail(f'this repository has no commit {commit}, from which the seed is built. '
             f'`git fetch origin {commit}` gets it')


def environment():
    """Nothing that was meant for the build here may change what the seed becomes."""
    ours = ('MAKE', 'MFLAGS', 'TWINKLE_', 'TWK_', 'BOOT_WASM', 'STAGE2_WASM', 'CARGO_TARGET_DIR')
    return {name: value for name, value in os.environ.items() if not name.startswith(ours)}


def make(seeds, commit, lock):
    """Builds the compiler of a commit through the Rust compiler. The programs of the build hold the lock too, so
    if only this one is killed, the next build waits for them to end."""
    # Left by a build that was killed: nobody else builds now.
    for left in seeds.glob('building-*'):
        shutil.rmtree(left)
    say(f'building the compiler of commit {commit} through the Rust compiler, once for this machine')
    with tempfile.TemporaryDirectory(prefix='building-', dir=seeds) as copy:
        source_of(commit, copy)
        # What it prints is not what this command answers.
        made = subprocess.run(['make', 'boot-from-stage0'], cwd=copy, env=environment(), stdout=sys.stderr,
                              pass_fds=[lock.fileno()])
        if made.returncode:
            fail(f'the compiler of commit {commit} could not be built through the Rust compiler')
        return Path(copy, 'target/from-stage0/boot.wasm').read_bytes()


def store(seeds, seed, checksum):
    """Others see all of the file or nothing. Whoever calls it holds the lock."""
    new = seeds / 'new'
    new.write_bytes(seed)
    new.replace(seeds / f'{checksum}.wasm')


def locked(seeds):
    """Only one seed is made at a time. The system frees the lock when this process ends, however it ends."""
    seeds.mkdir(parents=True, exist_ok=True)
    lock = open(seeds / 'lock', 'w')
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        say('waiting for another build that makes a seed')
        fcntl.flock(lock, fcntl.LOCK_EX)
    return lock


def pinned_seed():
    commit, checksum = read_pin()
    seeds = folder()
    seed = seed_in(seeds, checksum)
    if seed is None:
        with locked(seeds) as lock:
            seed = seed_in(seeds, checksum)  # another build can have made it meanwhile
            if seed is None:
                seed = make(seeds, commit, lock)
                got = hashlib.sha256(seed).hexdigest()
                if got != checksum:
                    fail(f'the compiler of commit {commit} has the checksum\n  {got}, but tools/seed.pin says\n'
                         f'  {checksum}.\nIt is not used. Either tools/seed.pin was edited, or a build is not the '
                         'same everywhere, which is a mistake to look for')
                store(seeds, seed, checksum)
    return commit, seed


def build(output):
    commit, seed = pinned_seed()
    with tempfile.NamedTemporaryFile(suffix='.wasm') as first:
        first.write(seed)
        first.flush()
        code = subprocess.run([ROOT / 'tools/self_host.sh', first.name, output], cwd=ROOT).returncode
    if code == CANNOT_START:
        print(TOO_OLD.format(commit=commit), file=sys.stderr)
    sys.exit(code)


def git(*words):
    result = subprocess.run(['git', '-C', ROOT, *words], stdout=subprocess.PIPE, text=True)
    if result.returncode:
        fail(f'`git {" ".join(words)}` failed')
    return result.stdout.strip()


def pin(name):
    if name is None and git('status', '--porcelain', '--untracked-files=no'):
        fail('there are changes that are not committed. The seed is built from a commit, so they would not be '
             'in it. Commit them, or name a commit: `make pin-seed COMMIT=...`')
    commit = git('rev-parse', '--verify', f'{name or "HEAD"}^{{commit}}')
    seeds = folder()
    with locked(seeds) as lock:
        seed = make(seeds, commit, lock)
        checksum = hashlib.sha256(seed).hexdigest()
        store(seeds, seed, checksum)
    PIN.write_text(f'{HEADER}commit {commit}\nsha256 {checksum}\n')
    say(f'builds start from the compiler of commit {commit} now. Commit tools/seed.pin.')


def main():
    command, *names = sys.argv[1:] or ['']
    if command == 'build' and len(names) == 1:
        build(names[0])
    elif command == 'pin' and len(names) <= 1:
        pin(names[0] if names else None)
    elif command == 'commit' and not names:
        print(read_pin()[0])
    else:
        sys.exit(__doc__)


if __name__ == '__main__':
    main()
