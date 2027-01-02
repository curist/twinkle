"""Puts mistakes into copies of the compiler and checks that its test suites notice them. Used by the
scripts `*_mistakes.py`, which have the mistakes and the suites.

A mistake is one change in a file under `src`. The text to change has to be in its file exactly once, so
that a mistake can not stop being made without notice. The suites are compiled by the compiler as it is.
What they compile themselves gets the mistake, so a failure is always one of a program in a test.

What notices a mistake is named as `parser`, for src/tests/suites/parser_suite.tw, or as `compiler/parser.tw`, for the
test blocks in that file below boot.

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

ROOT = Path(__file__).resolve().parents[2]

# Printed when the compiler has been compiled and the suites start.
STARTED = 'the suites start'


def entry_of(suites):
    """A program that runs the suites with these names."""
    uses = ''.join(f'use .suites.{name}_suite\n' for name in sorted(suites))
    calls = ', '.join(f'{name}_suite.suite()' for name in suites)
    return f'use @std.testing as testing\n\n{uses}\nprintln("{STARTED}")\ntesting.run_all([{calls}])\n'


def in_blocks(name):
    return name.endswith('.tw')


def changes(mistake):
    """File, text and what it becomes, of each place that the mistake changes."""
    return [mistake[i:i + 3] for i in range(1, len(mistake), 3)]


def not_once(mistakes):
    """What cannot be changed, since the text is not in its file exactly once."""
    counted = ((name, file, (ROOT / 'src' / file).read_text().count(old))
               for name, *places in mistakes for file, old, _ in changes((name, *places)))
    return [f'{count} times in {file}, not once: {name}' for name, file, count in counted if count != 1]


def run(compiler, tests, seconds=None, mistake=()):
    """Runs the tests in a copy of the compiler with a mistake. Returns the exit code, negative for a
    signal, and what they say, of the first kind of tests that fails. They get `seconds` of processor time."""
    with tempfile.TemporaryDirectory() as folder:
        shutil.copy(ROOT / 'twinkle.toml', folder)
        boot = Path(folder) / 'src'
        shutil.copytree(ROOT / 'src', boot)
        # Some suites read these programs.
        shutil.copytree(ROOT / 'examples', Path(folder) / 'examples')
        suites, files = [t for t in tests if not in_blocks(t)], [t for t in tests if in_blocks(t)]
        commands = []
        if suites:
            entry = boot / 'tests/mistakes_only.tw'
            entry.write_text(entry_of(suites))
            commands.append(['run', entry])
        if files:
            commands.append(['test', *(f'src/{file}' for file in files)])
        for file, old, new in changes(mistake):
            text = (boot / file).read_text()
            (boot / file).write_text(text.replace(old, new))
        for command in commands:
            # The shell becomes the compiler, so the limit is that of the process that does it all. With `twk test` it is the one of
            # each of its two processes.
            limited = ['sh', '-c', f'ulimit -t {seconds or "unlimited"} && exec "$@"', 'sh', compiler, *command]
            done = subprocess.run(limited, capture_output=True, text=True, errors='replace', cwd=folder)
            said = re.sub(r'\x1b\[[0-9;]*m', '', done.stdout + done.stderr)
            if done.returncode or not has_started(said):
                break
    return done.returncode, said


def has_started(said):
    """Whether the compiler has taken the tests. `twk test` says at the end how many it ran, if there were any."""
    return STARTED in said or re.search(r'^Ran \d+ tests?:', said, re.M) is not None


def judge(code, said):
    """What noticed the mistake, or None."""
    # If the suites did not start, the compiler has rejected the mistake, which says nothing about the tests.
    if code == 0 or not has_started(said):
        return None
    # Test blocks have no suite in front of their name.
    by = re.findall(r'^ *x (.*::.*)' if STARTED in said else r'^ *x (.*)', said, re.M)
    if by:
        return summary(by)
    # A compact marker still shows failed tests if another test then stops the run before the summary.
    if STARTED in said and re.search(r'(?m)^[.x]*x[.x]*$', said.split(STARTED, 1)[1]):
        return 'a test fails'
    # A test that only hangs has not noticed anything: it has to say what is wrong.
    if -code in (signal.SIGXCPU, signal.SIGKILL):
        return None
    # The changed compiler stops at a program of a test, or makes one that stops the run.
    return 'a test stops the run'


def summary(names):
    return names[0] + (f' and {len(names) - 1} more' if names[1:] else '')


def main(doc, tests, mistakes, harmless=()):
    """Makes each of the mistakes, a list of (name, file, text, what it becomes), and runs the tests. The last three may follow
    again, for a mistake in several places. `harmless` are changes that no test may notice."""
    p = argparse.ArgumentParser(description=doc, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('names', nargs='*', metavar='NAME')
    p.add_argument('--compiler', default=ROOT / 'tools/build/twk_for_suites.sh', type=Path)
    p.add_argument('--jobs', type=int, default=4, help='mistakes at a time (default: 4)')
    args = p.parse_args()
    compiler = args.compiler.resolve()
    wrong = not_once([*mistakes, *harmless])
    if wrong:
        print('\n'.join(wrong))
        return 1
    chosen = [m for m in mistakes if not args.names or any(n in m[0] for n in args.names)]
    if not chosen:
        print('no mistake has such a name')
        return 1

    for control in (('without a mistake',), *harmless):
        code, said = run(compiler, tests, mistake=control)
        if code or not has_started(said):
            print(f'the tests fail {control[0]}:\n{said[-3000:]}')
            return 1
        print(f'ok      {control[0]}', flush=True)
    used = resource.getrusage(resource.RUSAGE_CHILDREN)
    seconds = 30 + 5 * int(used.ru_utime + used.ru_stime)
    print(f'each mistake gets {seconds} s of processor time', flush=True)

    missed = 0
    with ThreadPoolExecutor(args.jobs) as pool:
        runs = pool.map(lambda m: run(compiler, tests, seconds, m), chosen)
        for (name, *_), (code, said) in zip(chosen, runs):
            noticed = judge(code, said)
            if noticed:
                print(f'ok      {name}: {noticed}', flush=True)
            else:
                missed += 1
                print(f'MISSED  {name}' + (f', the tests did not run:\n{said[-1500:]}' if code else ''), flush=True)
    return 1 if missed else 0

