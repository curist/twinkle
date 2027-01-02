#!/usr/bin/env python3
"""The seed: the compiler that every build starts from. It is a released version of the package @twinkle-lang/twinkle on npm.

    tools/build/seed.py build OUTPUT.wasm     the compiler from the source here, starting with the seed
    tools/build/seed.py pin VERSION           builds start from this version from now on

tools/build/seed.pin names the version, and the checksum of its package. The package is one file, which is fetched once and kept for all
worktrees in $TWINKLE_SEEDS, by default ~/.cache/twinkle/seeds. With it there, a build needs no network. Nothing is installed: the
package is unpacked for the build, and its compiler runs with the JavaScript that came with it. A file with another
checksum is never used.

$TWINKLE_REGISTRY is another address for https://registry.npmjs.org, for a mirror and for the tests.
"""
import hashlib
import http.client
import os
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PIN = ROOT / 'tools/build/seed.pin'
HEADER = ('# The release that builds start from, and the checksum of its package, see docs/design/compiler-architecture.md.\n'
          '# `make pin-seed VERSION=...` writes this file.\n')
CANNOT_START = 3  # how self_host.sh ends if the first compiler cannot build the source
SILENCE = 60  # seconds without a byte until a download is given up

TOO_OLD = '''
error: the seed cannot build this source.
The seed is version {version} of @twinkle-lang/twinkle.

- If the message above is about a mistake in the source, correct that.
- If the source is right, it uses a feature of the language or a module of the library that version {version} does not know.
  src/ may use something new only once a released version knows it. Until then, write it without. If there is such a version:

      make pin-seed VERSION=...'''


def fail(text):
    sys.exit(f'error: {text}')


def say(text):
    print(f'seed: {text}', file=sys.stderr, flush=True)


def folder():
    chosen = os.environ.get('TWINKLE_SEEDS')
    if chosen:
        return Path(chosen).absolute()
    # Beside what native builds keep, see src/lib/native/store.tw.
    return Path(os.environ.get('XDG_CACHE_HOME') or Path.home() / '.cache') / 'twinkle/seeds'


def address(version):
    registry = os.environ.get('TWINKLE_REGISTRY') or 'https://registry.npmjs.org'
    return f'{registry.rstrip("/")}/@twinkle-lang/twinkle/-/twinkle-{version}.tgz'


def checksum_of(package):
    return hashlib.sha256(package).hexdigest()


def read_pin():
    lines = [line.split() for line in PIN.read_text().splitlines() if line and not line.startswith('#')]
    pin = dict(line for line in lines if len(line) == 2)
    if [name for name, *_ in lines] != ['version', 'sha256'] or len(pin) != 2:
        fail(f'{PIN} has to have a line `version ...` and a line `sha256 ...`. If two branches moved the pin, '
             'run `make pin-seed VERSION=...` with the newer version')
    return pin['version'], pin['sha256']


def fetched(version, by_hand=''):
    url = address(version)
    say(f'fetching {url}, once for this machine')
    try:
        with urllib.request.urlopen(url, timeout=SILENCE) as answer:
            return answer.read()
    except urllib.error.HTTPError as e:
        if e.code == 404:
            fail(f'there is no version {version} of @twinkle-lang/twinkle: {url} does not exist')
        fail(f'cannot fetch {url}: {e}')
    except (OSError, http.client.HTTPException, ValueError) as e:  # no network, an answer that ends too early, a wrong address
        fail(f'cannot fetch {url}: {getattr(e, "reason", e)}{by_hand}')


def store(seeds, package):
    """Others see all of the file or nothing. Two builds at once write the same."""
    seeds.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=seeds, prefix='new-', delete=False) as new:
        try:
            new.write(package)
            new.close()
            os.replace(new.name, seeds / f'{checksum_of(package)}.tgz')
        except BaseException:
            os.unlink(new.name)
            raise


def pinned_package(version, checksum):
    """The bytes of the package, which have the right checksum."""
    file = folder() / f'{checksum}.tgz'
    try:
        package = file.read_bytes()
        if checksum_of(package) == checksum:
            return package
        say(f'{file} is damaged: its checksum is another one. It is fetched again.')
    except FileNotFoundError:
        pass
    package = fetched(version, f'.\nA build needs the network once. Or put this file there by hand, as\n  {file}')
    got = checksum_of(package)
    if got != checksum:
        fail(f'the package of version {version} has the checksum\n  {got}, but tools/build/seed.pin says\n  {checksum}.\n'
             'It is not used. Either tools/build/seed.pin was edited, or this is not the package that was released')
    store(folder(), package)
    return package


def build(output):
    version, checksum = read_pin()
    package = pinned_package(version, checksum)
    with tempfile.TemporaryDirectory(prefix='twinkle-seed-') as unpacked:
        if subprocess.run(['tar', '-xzf', '-', '-C', unpacked], input=package).returncode:
            fail(f'the package of version {version} cannot be unpacked')
        # All packages of npm have their files in a folder with this name.
        first = ['node', f'{unpacked}/package/node.mjs']
        code = subprocess.run([ROOT / 'tools/build/self_host.sh', output, *first], cwd=ROOT).returncode
    if code == CANNOT_START:
        print(TOO_OLD.format(version=version), file=sys.stderr)
    sys.exit(code)


def pin(version):
    package = fetched(version)
    store(folder(), package)
    PIN.write_text(f'{HEADER}version {version}\nsha256 {checksum_of(package)}\n')
    say(f'builds start from version {version} now. Commit tools/build/seed.pin.')


def main():
    command, *names = sys.argv[1:] or ['']
    if command == 'build' and len(names) == 1:
        build(names[0])
    elif command == 'pin' and len(names) == 1:
        pin(names[0])
    else:
        sys.exit(__doc__)


if __name__ == '__main__':
    main()
