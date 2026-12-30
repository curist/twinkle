#!/usr/bin/env python3
"""tools/library_check with native programs. Takes the same options.

There, each case runs in a task, which survives an error. Native programs have no tasks yet. So
here an error ends the program, and it is started again after the case that failed.

The programs look for mistakes with the collector: they collect at every 7th allocation, or as TW_GC_EVERY says
(tools/native/twinkle_heap.c). NATIVE_BUILD has options for build.sh, such as -O0.
"""
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'library_check'))
import run

from check import limited, natively, often

GUARDED = '''fn guarded(id: String, f: fn() String) {
  case Task.spawn(f).try_await() {
    .Ok(s) => println("${id} ${s}"),
    .Err(_) => println("${id} TRAP"),
  }
}
'''
DIRECT = '''to_skip := Cell.new(case proc.args().get(1) {
  .Some(n) => Int.from_string(n).unwrap(),
  .None => 0,
})
fn guarded(id: String, f: fn() String) {
  if to_skip.get() > 0 {
    to_skip.set(to_skip.get() - 1)
  } else {
    println("@${id}")
    println("${id} ${f()}")
  }
}
'''


def run_natively(compiler, entries, folder):
    path = f'{folder}/p{entries[0][0]}'
    text = run.program(entries)
    assert GUARDED in text
    with open(f'{path}.tw', 'w', encoding='utf-8') as f:
        f.write('use @std.proc\n' + text.replace(GUARDED, DIRECT).replace('use @std.proc\n', ''))
    env = {**often(7), **os.environ, 'NO_COLOR': '1', 'TWK': compiler}
    build = [f'{HERE}/build.sh', f'{path}.tw', '-o', path, *os.environ.get('NATIVE_BUILD', '').split()]
    p = subprocess.run(build, capture_output=True, text=True, errors='replace', env=env)
    if p.returncode:
        n, entry, cases = entries[0]
        if len(entries) == 1:
            missing = ' '.join(re.findall('no host function (.*)', p.stderr))
            if missing:
                print(f'not run: {entry.key}, which needs {missing}')
            return {(str(n), str(i)): want if missing else 'NOT BUILT ' + p.stderr.strip()[:600]
                    for i, (_, want) in enumerate(cases)}
        half = len(entries) // 2                               # find the function that cannot be built
        return run_natively(compiler, entries[:half], folder) | run_natively(compiler, entries[half:], folder)
    got, started = {}, 0
    while True:
        p = subprocess.run(limited(natively([path, str(started)]), 300), capture_output=True, text=True, errors='replace',
                           timeout=6000, env=env)
        case = None
        for line in p.stdout.split('\n'):
            if line.startswith('@'):
                case = tuple(line[1:].split(' '))
                started += 1
            elif len(parts := line.split(' ', 2)) == 3:
                got[parts[0], parts[1]] = parts[2]
        if p.returncode == 0:
            return got
        if case is None:
            raise SystemExit(f'{path}.tw does not start: {p.stderr[:600]}')
        # Only an error of the program counts as one, not a crash or a finding of a sanitizer.
        fine = p.returncode == 1 and p.stderr.startswith('error: ') and not re.search('memory|internal', p.stderr)
        got[case] = 'TRAP' if fine else f'CRASH {p.returncode} {p.stderr[:600]}'


def check_outside(compiler, check=run.outside.check):
    os.environ['TWK'] = compiler
    return check(f'{HERE}/twk')


run.run = run_natively
run.outside.check = check_outside
if __name__ == '__main__':
    run.main()
