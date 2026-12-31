#!/usr/bin/env python3
"""Checks that boot/tests/suites/file_errors_suite.tw notices an operation of `@std.fs` that gives an error with a wrong path.

    python3 tools/file_errors_mistakes.py [--compiler TWK] [--jobs N]

The suite runs with a copy of the module. In each run one place that puts a path into an error has another one. The places are found in the source, so
that a new operation without a test shows up here.
"""
import argparse
import os
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SUITE = 'file_errors_suite'
# The last argument of what makes an error of a path in a function that programs call, and what `rename` puts in. TMPDIR is not for the suite.
PLACES = re.compile(r'(?<=, )path(?=\)+$)|(?<=error_at\()path(?=, \.Other)|(?<=\n    found\[0\],\n    cond \{\n      found\[1\] == "" => )path'
                    r'|(?<=e\.path = )from|(?<=e\.new_path = \.Some\()to|(?<=\$\{from\})\$\{to\}|(?<=")\$\{from\}(?=\$\{to\})', re.M)
NAME = re.compile(r'^(?:pub )?fn (\w+)', re.M)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--compiler', default=f'{ROOT}/target/twk')
    p.add_argument('--jobs', type=int, default=4)
    args = p.parse_args()
    with open(f'{ROOT}/boot/stdlib/fs.tw', encoding='utf-8') as f:
        module = f.read()
    with open(f'{ROOT}/boot/tests/suites/{SUITE}.tw', encoding='utf-8') as f:
        suite = f.read().replace('use @std.fs\n', 'use fs\n')

    def outcome(source):
        with tempfile.TemporaryDirectory() as folder:
            for name, text in [('twinkle.toml', ''), ('fs.tw', source), (f'{SUITE}.tw', suite),
                               ('main.tw', f'use @std.testing as runner\nuse {SUITE}\nrunner.run_all([{SUITE}.suite()])\n')]:
                with open(f'{folder}/{name}', 'w', encoding='utf-8') as f:
                    f.write(text)
            done = subprocess.run([args.compiler, 'run', f'{folder}/main.tw'], cwd=ROOT, capture_output=True, text=True, errors='replace',
                                  env={**os.environ, 'NO_COLOR': '1'})
        total = re.search(r'^Ran \d+ tests: \d+ passed(, \d+ failed)?', done.stdout, re.M)
        return 'does not run: ' + (done.stderr or done.stdout)[-600:] if not total else 'notices' if total[1] else 'passes'

    if outcome(module) != 'passes':
        sys.exit(f'without a mistake: {outcome(module)}')
    places = [m for m in PLACES.finditer(module)]
    names = [NAME.findall(module, 0, m.start())[-1] for m in places]
    # In a text the wrong path is nothing, elsewhere it is another string.
    changed = [module[:m.start()] + ('' if m[0].startswith('$') else '"wrong"') + module[m.end():] for m in places]
    failed = 0
    with ThreadPoolExecutor(args.jobs) as pool:
        for name, m, result in zip(names, places, pool.map(outcome, changed)):
            failed += result != 'notices'
            print(f'{"ok" if result == "notices" else "FAILED":7}{name}: {m[0]}' + ('' if result == 'notices' else f': {result}'), flush=True)
    missing = {n for n in re.findall(r'^pub fn (\w+)\(.*!FsError', module, re.M) if not n.startswith('make_temp_')} - set(names)
    if missing:
        print(f'FAILED no place found in {", ".join(sorted(missing))}')
    sys.exit(bool(failed or missing))


if __name__ == '__main__':
    main()
