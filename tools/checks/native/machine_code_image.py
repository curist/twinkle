#!/usr/bin/env python3
"""Images that are damaged: none may reach memory that it does not have, and what is wrong has to be found before anything runs.

    tools/checks/native/machine_code_image.py               damaged images, then loaders without one of their checks
    tools/checks/native/machine_code_image.py --no-mistakes

machine_code/damaged_images.c changes numbers of a good image at random, with a fixed seed, and loads what the loader accepts. The sanitizers of clang
watch it. Each check of the loader has to say no at least once. Then one check after the other is taken out of src/runtime/c/twinkle_machine_code.h, which
has to be noticed. Only on macOS with arm64. Half a minute of processor time.
"""
import argparse
import os
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

from check import C_RUNTIME, HERE, NOT_RUN, ROOT, copy_of_runtime, jobs, no_machine_code

sys.path.insert(0, f'{HERE}/machine_code')
from loader import build_loader  # noqa: E402

HEADER = f'{C_RUNTIME}/twinkle_machine_code.h'
ROUNDS = 60000
SOURCE = '''use @std.buffer
names := ["a", "b"]
counts: Dict<String, Int> = Dict.new()
fn twice(n: Int) Int { 2 * n }
room := buffer.new(8)
for name, i in names { counts[name] = twice(i) }
println(Task.spawn(fn() { counts.len() + room.len() }).await())
'''
# Every `return "..."` in the two functions that check.
CHECK = re.compile(r'return "([^"]*)"( #part)?;')


def checks():
    """What the loader can say, by the lines that say it. That of a part is for each part."""
    with open(HEADER) as f:
        lines = f.read().split('\n')
    return lines, [i for i, line in enumerate(lines) if CHECK.search(line)]


def messages(lines, which):
    found = set()
    for i in which:
        for text, part in CHECK.findall(lines[i]):
            if part:
                found |= {text + name for name in re.findall(r'^  TW_CHECK_PART\((\w+),', '\n'.join(lines), re.M)}
            else:
                found.add(text)
    return found


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--twk', default=os.path.abspath(os.environ.get('TWK', f'{ROOT}/target/twk')))
    p.add_argument('--no-mistakes', action='store_true')
    p.add_argument('--rounds', type=int, default=ROUNDS)
    p.add_argument('--seed', type=int, default=1)
    p.add_argument('--jobs', type=int, default=jobs(6))
    args = p.parse_args()
    if no_machine_code():
        return NOT_RUN
    failed = 0
    with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(args.jobs) as pool:
        with open(f'{folder}/source.tw', 'w') as f:
            f.write(SOURCE)
        subprocess.run([args.twk, 'run', f'{ROOT}/src/tests/make_whole_program.tw', '--', f'{folder}/source.tw', f'{folder}/good'], check=True)

        # Each check says no unless the number of its line is the one that is left out, so that all of them are in one program.
        lines, which = checks()
        os.makedirs(f'{folder}/runtime')
        copy_of_runtime(f'{folder}/runtime')
        with open(f'{folder}/runtime/twinkle_machine_code.h', 'w') as f:
            f.write('static int left_out;\n' + '\n'.join(CHECK.sub(rf'if (left_out != {i}) \g<0>', line) if i in which else line for i, line in enumerate(lines)))
        program = build_loader(args.twk, f'{folder}/runtime', '-O1', '-g', '-fsanitize=address,undefined', '-fno-sanitize-recover=all', source='damaged_images.c',
                               build=f'{folder}/runtime/build.sh')

        def run(without):
            """What it says, and the error that ends it."""
            p = subprocess.run([program, f'{folder}/good.image', str(args.seed), str(args.rounds), str(without)], capture_output=True, text=True)
            return p.returncode, set(p.stdout.split('\n')) - {''}, p.stderr

        want = messages(lines, which) | {'loaded: some'}
        code, said, error = run(-1)
        if code or said != want:
            failed += 1
            print(f'FAILED damaged images: exit code {code}\n{error[:3000]}\nnever said: {want - said}\nnot expected: {said - want}')
        else:
            print('ok     damaged images')
        if not args.no_mistakes and not failed:
            for i, (code, said, error) in zip(which, pool.map(run, which)):
                what = CHECK.search(lines[i])[1]
                reason = re.search(r'(?:ERROR: AddressSanitizer: |runtime error: |error: )(.*)', error)
                # What only the code could run into is not seen here, but the loader no longer says it.
                noticed = code != 0 and reason or code == 0 and said != want
                failed += not noticed
                print(f'{"ok    " if noticed else "MISSED"} without a check of {what} (line {i + 1})' + (f': {reason[1][:80] if reason else "never said"}' if noticed else ''))
    print(f'{failed} failed')
    return min(failed, 1)


if __name__ == '__main__':
    sys.exit(main())
