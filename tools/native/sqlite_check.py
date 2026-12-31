#!/usr/bin/env python3
"""examples/sqlite with the SQLite of this machine, as native programs.

    tools/native/sqlite_check.py [--native TWK]

- `twk test` of the example, also with a collection at every 7th allocation, where all objects are checked and memory that was freed is overwritten,
  and once more where all objects move as well.
- The program for notes, and what happens to somebody who uses the database inside of its own transaction.
- Mistakes in the module and in its C file, each of which a test has to notice: memory of SQLite that is not copied in time, wrong lengths, statements and
  databases that stay open, turns that are not kept.

Without SQLite nothing runs. It says so, and ends with the code that run_all.py shows as `NOT RUN`.
"""
import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

from check import HERE, NOT_RUN, ROOT, copy_of_runtime, jobs, limited, native_twk, not_killed

EXAMPLE = f'{ROOT}/examples/sqlite'
LIMIT = 100
# Only the programs that are tested collect so often, and not the compiler that builds them. So it is written into their runtime.
SETS = r'(void tw_start_heap\(void\) \{\n)(  choose_size\(\);\n  options\.check)'
OFTEN = {'TW_GC_EVERY': '7', 'TW_GC_CHECK': '1'}
MODES = {'a collection at every 7th allocation': OFTEN, 'and all objects move': {**OFTEN, 'TW_GC_MOVE': '1'}}
WAITS_FOR_ITSELF = '''use sqlite

db := sqlite.open(":memory:").unwrap()
_ := db.transaction(fn(tx) { db.script("select 1") })
'''
M, C = 'sqlite.tw', 'native/bind.c'
# A name, the file, what is there, what comes in its place, the test that notices it, and what it says.
MISTAKES = [
    ('texts are not copied when they are bound', C, r'length, SQLITE_TRANSIENT, SQLITE_UTF8', 'length, SQLITE_STATIC, SQLITE_UTF8', 'several values at once', 'expected text'),
    ('blobs are not copied when they are bound', C, r'bytes, length, SQLITE_TRANSIENT\)', 'bytes, length, SQLITE_STATIC)', 'several values at once', 'expected text'),
    ('a text is bound up to its first zero', C, r'bytes, length, SQLITE_TRANSIENT, SQLITE_UTF8', 'bytes, strlen(bytes), SQLITE_TRANSIENT, SQLITE_UTF8', 'zero bytes', 'expected text'),
    ('a text is read up to its first zero', M, r'bytes_at\(from, statement\.column_length\(i\)\)\)\.map', 'bytes_at(from, from.map(fn(p) { p.length() }).unwrap_or(0))).map', 'values there and back',
     'expected text'),
    ('a statement too many is not ended', M, r'(only_comment\(rest.*\n)    _ := statement\.finalize\(\)\n', r'\1', 'wrong SQL', 'does not close the database'),
    ('the one behind it is not ended', M, r'(\.Some\(statement\) => \{\n)      _ := statement\.finalize\(\)\n', r'\1', 'wrong SQL', 'does not close the database'),
    ('statements are not ended by `close`', M, r'(is_over\.set\(true\)\n)    db\.end_statements\(\)\n', r'\1', 'values there and back', 'does not close the database'),
    ('statements are forgotten when there are many', M, r'(>= most_statements \{\n)    db\.end_statements\(\)\n', r'\1    db.statements.set(Dict.new())\n', 'far more statements',
     'does not close the database'),
    ('a statement is not reset', M, r'  _ := statement\.reset\(\)\n', '', 'an error in the middle', 'bad parameter|expected'),
    ('a database that did not open stays', M, r'(problem := connection\.problem\(code\)\n)    _ := connection\.close\(\)\n', r'\1', 'cannot be opened', 'expected 0, got'),
    ('buffers for reading are not freed', M, r'(b := buffer\.new\(length\)\n)      defer b\.free\(\)\n', r'\1', 'large values', 'were not freed'),
    ('buffers for binding are not freed', M, r'(b := buffer\.from_bytes\(bytes\)\n)  defer b\.free\(\)\n', r'\1', 'large values', 'were not freed'),
    # Each call still has a turn, but not the transaction as a whole. Without any turns two tasks would be in SQLite at once, which can end in any way.
    ('others have their turn in the middle of a transaction', M, r'(    tx := new_database\(.*\)\n)((?:.*\n)*?)    _ := tx\.turn\.send\(true\)\n',
     r'\1    tx.turn = db.turn\n    _ := db.turn.send(true)\n\2', 'tasks take turns', 'cannot start a transaction within a transaction|rolled back|expected integer'),
    ('an error keeps the turn', M, r'  _ := db\.turn\.send\(true\)\n  case result \{', '  if result.is_ok() {\n    _ := db.turn.send(true)\n  }\n  case result {', 'what the tables do not allow',
     'deadlock'),
    ('an error in a transaction does not undo it', M, r'if !keep and', 'if false and', 'an error in a transaction', 'was rolled back|expected|cannot'),
    ('SQL can leave a transaction open', M, r'if db\.depth == 0 and !db\.is_over', 'if false and !db.is_over', 'SQL that begins', 'expected'),
    ('a commit that failed is not undone', M, r'if db\.depth == 0 and !db\.is_over', 'if false and !db.is_over', 'a commit that fails', 'expected'),
    ('a transaction goes on after SQLite has undone it', M, r'if db\.depth > 0 and db\.connection\.is_outside_transaction\(\)', 'if false', 'SQLite itself', 'expected'),
]


def missing():
    """Why this machine cannot build programs with SQLite, or None. Asked with a program in C, so that no mistake of ours can look like this."""
    compiler = os.environ.get('CC') or shutil.which('clang') or shutil.which('cc')
    if not compiler:
        return 'there is no C compiler that knows the libraries of this system'
    with tempfile.TemporaryDirectory() as folder:
        done = subprocess.run([*compiler.split(), '-x', 'c', '-', '-lsqlite3', '-o', f'{folder}/program'], capture_output=True, text=True,
                              input='#include <sqlite3.h>\nint main(void) { return sqlite3_libversion_number() < 3020000; }\n')
        if done.returncode:
            return f'there is no SQLite for programs in C here. On Debian it is libsqlite3-dev\n{done.stderr.strip()}'
    return None


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--native', default=os.environ.get('TWK_BUILDS'), help='the compiler as a native program (default: TWK_BUILDS, or builds it)')
    args = p.parse_args()
    why = 'programs for another system cannot use the SQLite of this one' if os.environ.get('NATIVE_TARGET') else missing()
    if why:
        print(f'NOT RUN: {why}')
        return NOT_RUN
    failed = 0

    def report(name, problem):
        nonlocal failed
        failed += bool(problem)
        print(f'{"FAILED" if problem else "ok":7}{name}' + (f'\n    {problem}' if problem else ''), flush=True)

    with tempfile.TemporaryDirectory() as work:
        work = os.path.realpath(work)
        native = native_twk(args.native, work)
        # With zig, programs for Linux have a C library of their own, which does not go together with libraries of the system.
        environment = {**os.environ, 'NO_COLOR': '1', 'TWK_TEST_FILTER': '', 'TWK_TEST_REPORT': '', 'TWINKLE_STORE': os.environ.get('NATIVE_STORE', f'{work}/store'),
                       'TWINKLE_C_RUNTIME': HERE, **({'CC': os.environ.get('CC', 'clang')} if sys.platform == 'linux' else {})}

        def run(command, folder, **more):
            done = subprocess.run(limited(command, LIMIT), capture_output=True, text=True, errors='replace', stdin=subprocess.DEVNULL, cwd=folder, env={**environment, **more})
            not_killed(done.returncode, command)
            return done

        def project(name):
            folder = f'{work}/{name}'
            shutil.copytree(EXAMPLE, folder, ignore=shutil.ignore_patterns('target', '*.db', 'notes'))
            return folder

        def tested(done):
            """What is wrong with a run of tests that all have to pass."""
            return '' if done.returncode == 0 and re.search(r'^Ran \d+ tests: \d+ passed$', done.stdout, re.M) else f'{done.stdout}{done.stderr}'

        right = project('right')
        report('all tests', tested(run([native, 'test'], right)))
        for i, (name, sets) in enumerate(MODES.items()):
            runtime = f'{work}/collects_{i}'
            lines = ''.join(f'  setenv("{key}", "{value}", 1);\\n' for key, value in sets.items())
            problem = copy_of_runtime(runtime, 'twinkle_heap.c', SETS, rf'\1{lines}\2')
            report(f'all tests, {name}', problem or tested(run([native, 'test'], right, TWINKLE_C_RUNTIME=runtime)))

        def notes():
            built = run([native, 'build', 'main.tw', '--native', '-o', 'notes'], right)
            if built.returncode:
                return built.stderr
            for words, says, code in [(['add', 'buy bread', 'home', 'shop'], 'added 1\n', 0), (['add', 'call Zoë', 'home'], 'added 2\n', 0),
                                      (['add', 'twice', 'home', 'home'], 'error: UNIQUE constraint failed: tags.note, tags.name\n', 1), (['done', '1'], 'done\n', 0),
                                      (['list'], '[x] 1 buy bread\n[ ] 2 call Zoë\n', 0), (['list', 'shop'], '[x] 1 buy bread\n', 0)]:
                done = run([f'{right}/notes', *words], right)
                if done.returncode != code or not (done.stdout + done.stderr).startswith(says):
                    return f'{words}: {done.returncode} {done.stdout}{done.stderr}'
            return ''
        report('the program for notes', notes())

        with open(f'{right}/waits.tw', 'w') as f:
            f.write(WAITS_FOR_ITSELF)
        built = run([native, 'build', 'waits.tw', '--native', '-o', 'waits'], right)
        done = built if built.returncode else run([f'{right}/waits'], right)
        report('the database inside of its own transaction', '' if done.returncode == 1 and 'error: task deadlock' in done.stderr else f'{done.stdout}{done.stderr}')

        def mistake(numbered):
            i, (_, file, pattern, instead, test, says) = numbered
            folder = project(f'mistake_{i}')
            with open(f'{folder}/{file}') as f:
                text, count = re.subn(pattern, instead, f.read())
            if count != 1:
                return f'the text to change is there {count} times'
            if file == C:
                text = f'#include <string.h>\n{text}'
            with open(f'{folder}/{file}', 'w') as f:
                f.write(text)
            done = run([native, 'test', 'sqlite_tests.tw', '--filter', test], folder)
            return '' if done.returncode == 1 and ', 1 failed' in done.stdout and re.search(says, done.stdout) else f'nobody notices it: {done.stdout}{done.stderr}'

        with ThreadPoolExecutor(jobs(4)) as pool:
            for (name, *_), problem in zip(MISTAKES, pool.map(mistake, enumerate(MISTAKES))):
                report(f'noticed: {name}', problem)
    print(f'{failed} failed')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
