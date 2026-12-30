"""Puts mistakes into copies of the compiler and checks that its test suites notice them. Used by the
scripts `*_mistakes.py`, which have the mistakes and the suites.

A mistake is one change in a file under `boot`. The text to change has to be in its file exactly once, so
that a mistake can not stop being made without notice. The suites are compiled by the compiler as it is.
What they compile themselves gets the mistake, so a failure is always one of a program in a test.

A mistake can make a program endless. A run gets several times the processor time that the suites
need without a mistake, and running out of it counts as noticed. Waiting for other programs does
not use it up.
"""
import argparse
import re
import resource
import shutil
import signal
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Printed when the compiler has been compiled and the suites start.
STARTED = 'the suites start'


def entry_of(suites):
    """A program that runs the suites with these names."""
    uses = ''.join(f'use .suites.{name}_suite\n' for name in sorted(suites))
    calls = ', '.join(f'{name}_suite.suite()' for name in suites)
    return f'use @std.testing as testing\n\n{uses}\nprintln("{STARTED}")\ntesting.run_all([{calls}])\n'


def run(compiler, entry_text, seconds=None, change=None):
    """Runs the suites in a copy of the compiler with one change. Returns the exit code, negative for a
    signal, and what they say. They get `seconds` of processor time."""
    with tempfile.TemporaryDirectory() as folder:
        shutil.copy(ROOT / 'twinkle.toml', folder)
        boot = Path(folder) / 'boot'
        shutil.copytree(ROOT / 'boot', boot)
        # Some suites read these programs.
        for programs in ('tests/run', 'examples'):
            shutil.copytree(ROOT / programs, Path(folder) / programs)
        entry = boot / 'tests/mistakes_only.tw'
        entry.write_text(entry_text)
        if change:
            file, old, new = change
            text = (boot / file).read_text()
            (boot / file).write_text(text.replace(old, new))
        # The shell becomes the compiler, so the limit is that of the one process that does it all.
        limited = ['sh', '-c', f'ulimit -t {seconds or "unlimited"} && exec "$@"', 'sh', compiler, 'run', entry]
        done = subprocess.run(limited, capture_output=True, text=True, errors='replace', cwd=folder)
    return done.returncode, re.sub(r'\x1b\[[0-9;]*m', '', done.stdout + done.stderr)


def judge(code, said):
    """What noticed the mistake, or None."""
    # If the suites did not start, the compiler has rejected the mistake, which says nothing about the tests.
    if code == 0 or STARTED not in said:
        return None
    by = re.findall(r'^ *x (.*::.*)', said, re.M)
    if by:
        return by[0] + (f' and {len(by) - 1} more' if by[1:] else '')
    # A test that only hangs has not noticed anything: it has to say what is wrong.
    if -code in (signal.SIGXCPU, signal.SIGKILL):
        return None
    # The changed compiler stops at a program of a test, or makes one that stops the run.
    return 'a test stops the run'


def main(doc, suites, mistakes):
    """Makes each of the mistakes, a list of (name, file, text, what it becomes), and runs the suites."""
    p = argparse.ArgumentParser(description=doc, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('names', nargs='*', metavar='NAME')
    p.add_argument('--compiler', default=ROOT / 'target/twk', type=Path)
    p.add_argument('--jobs', type=int, default=4, help='mistakes at a time (default: 4)')
    args = p.parse_args()
    compiler = args.compiler.resolve()
    entry = entry_of(suites)
    sources = {file: (ROOT / 'boot' / file).read_text() for _, file, _, _ in mistakes}

    wrong = [f'{sources[file].count(old)} times in {file}, not once: {name}'
             for name, file, old, _ in mistakes if sources[file].count(old) != 1]
    if wrong:
        print('\n'.join(wrong))
        return 1
    chosen = [m for m in mistakes if not args.names or any(n in m[0] for n in args.names)]
    if not chosen:
        print('no mistake has such a name')
        return 1

    code, said = run(compiler, entry)
    if code or STARTED not in said:
        print(f'the suites fail without a mistake:\n{said[-3000:]}')
        return 1
    used = resource.getrusage(resource.RUSAGE_CHILDREN)
    seconds = 30 + 5 * int(used.ru_utime + used.ru_stime)
    print(f'ok      without a mistake; each mistake gets {seconds} s of processor time', flush=True)

    missed = 0
    with ThreadPoolExecutor(args.jobs) as pool:
        runs = pool.map(lambda m: run(compiler, entry, seconds, m[1:]), chosen)
        for (name, *_), (code, said) in zip(chosen, runs):
            noticed = judge(code, said)
            if noticed:
                print(f'ok      {name}: {noticed}', flush=True)
            else:
                missed += 1
                print(f'MISSED  {name}' + (f', the suites did not run:\n{said[-1500:]}' if code else ''), flush=True)
    return 1 if missed else 0

