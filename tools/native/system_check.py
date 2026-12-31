#!/usr/bin/env python3
"""What depends on the system and its processor (tools/native/twinkle_system.h, twinkle_processor.h), and has no counterpart on Wasm to
compare with: the size of the heap if nobody sets it, which respects the limit of a container; the end of a
program that runs out of stack or address space; the registers that the collector sees; memory that goes
back to the system; and the bits of NaN.

    tools/native/system_check.py [--builds O0,O2]
"""
import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile

from check import BUILDS, HERE, OTHER_START, ROOT, ROSETTA, ROSETTA_ENDS_IT, RUNTIME, copy_of_runtime, natively, outcome

LINUX = 'linux' in os.environ.get('NATIVE_TARGET', sys.platform)
UNLIMITED_V1 = '9223372036854771712'
# A name, the files that the program sees, and the limit that it has to find.
GROUPS = [
    ('no groups', {}, 'none'),
    ('no limit', {'proc/self/cgroup': '0::/\n', 'sys/fs/cgroup/memory.max': 'max\n'}, 'none'),
    ('a container', {'proc/self/cgroup': '0::/\n', 'sys/fs/cgroup/memory.max': '1572864000\n'}, '1572864000'),
    ('a service, with a lower limit above it',
     {'proc/self/cgroup': '0::/system.slice/some.service\n',
      'sys/fs/cgroup/system.slice/some.service/memory.max': '4000000000\n',
      'sys/fs/cgroup/system.slice/memory.max': '3000000000\n'}, '3000000000'),
    ('a service, with the lower limit',
     {'proc/self/cgroup': '0::/system.slice/some.service\n',
      'sys/fs/cgroup/system.slice/some.service/memory.max': '2000000000\n',
      'sys/fs/cgroup/system.slice/memory.max': 'max\n'}, '2000000000'),
    ('the older form', {'proc/self/cgroup': '3:cpu,cpuacct:/a\n2:memory:/a/b\n1:name=systemd:/a\n',
                        'sys/fs/cgroup/memory/a/b/memory.limit_in_bytes': '700000000\n',
                        'sys/fs/cgroup/memory/a/memory.limit_in_bytes': f'{UNLIMITED_V1}\n'}, '700000000'),
    ('the older form, with a path from outside of the container',
     {'proc/self/cgroup': '5:hugetlb,memory:/docker/0123\n0::/docker/0123\n',
      'sys/fs/cgroup/memory/memory.limit_in_bytes': '600000000\n'}, '600000000'),
    ('the older form without a limit', {'proc/self/cgroup': '2:memory:/\n',
                                        'sys/fs/cgroup/memory/memory.limit_in_bytes': f'{UNLIMITED_V1}\n'}, UNLIMITED_V1),
    ('a group for something else', {'proc/self/cgroup': '2:memory_other:/\n',
                                    'sys/fs/cgroup/memory/memory.limit_in_bytes': '5\n'}, 'none'),
]
# The same for processors. All that the machine has are `None`.
SHARES = [
    ('no limit', {'proc/self/cgroup': '0::/\n', 'sys/fs/cgroup/cpu.max': 'max 100000\n'}, None),
    ('no groups', {}, None),
    ('one', {'proc/self/cgroup': '0::/\n', 'sys/fs/cgroup/cpu.max': '100000 100000\n'}, 1),
    ('one and a half', {'proc/self/cgroup': '0::/\n', 'sys/fs/cgroup/cpu.max': '150000 100000\n'}, 2),
    ('a small part of one', {'proc/self/cgroup': '0::/\n', 'sys/fs/cgroup/cpu.max': '1000 100000\n'}, 1),
    ('more than there are', {'proc/self/cgroup': '0::/\n', 'sys/fs/cgroup/cpu.max': '900000000 100000\n'}, None),
    ('a lower limit above it', {'proc/self/cgroup': '0::/a/b\n', 'sys/fs/cgroup/a/b/cpu.max': 'max 100000\n',
                                'sys/fs/cgroup/a/cpu.max': '50000 50000\n'}, 1),
    ('the older form', {'proc/self/cgroup': '3:cpu,cpuacct:/a\n2:memory:/b\n', 'sys/fs/cgroup/cpu/a/cpu.cfs_quota_us': '110000\n',
                        'sys/fs/cgroup/cpu/a/cpu.cfs_period_us': '100000\n'}, 2),
    ('the older form without a limit', {'proc/self/cgroup': '3:cpu:/\n', 'sys/fs/cgroup/cpu/cpu.cfs_quota_us': '-1\n',
                                        'sys/fs/cgroup/cpu/cpu.cfs_period_us': '100000\n'}, None),
]
NAN = 0x7FF8000000000000
# Mistakes in the function that gives memory back: a name, a text in twinkle.c, what comes in its place, and
# what the test has to say.
GIVEN_BACK_MISTAKES = [
    ('it stays', 'if (mmap((void *)first, (size_t)(last - first), PROT_READ | PROT_WRITE,\n'
     '           MAP_PRIVATE | MAP_ANON | MAP_NORESERVE | MAP_FIXED, -1, 0) == MAP_FAILED) {',
     'if (!memset((void *)first, 0, (size_t)(last - first))) {', 'there is memory'),
    ('the start of a part is left out', 'memset((void *)at, 0, (size_t)(first - at));', '', 'wrong byte'),
    ('the end of a part is left out', 'memset((void *)last, 0, (size_t)(end - last));', '', 'wrong byte'),
    ('the page before goes as well', 'mmap((void *)first, (size_t)(last - first)',
     'mmap((void *)(first - page), (size_t)(last - first + page)', 'wrong byte'),
]


def output(command):
    return subprocess.run(natively(command), capture_output=True, text=True, check=True).stdout


def usable_processors():
    """Without the limits of groups."""
    return int(output(['nproc'] if LINUX else ['sysctl', '-n', 'hw.activecpu']))


def usable_memory():
    """The bytes that a program may use, by other means than its own."""
    if not LINUX:
        return int(output(['sysctl', '-n', 'hw.memsize']))
    memory = int(re.search(r'MemTotal: *(\d+) kB', output(['cat', '/proc/meminfo']))[1]) << 10
    # The groups of today's Linux. GROUPS has the older ones.
    group = re.search(r'^0::/(.*)$', output(['cat', '/proc/self/cgroup']), re.M)
    parts = group[1].split('/') if group else []
    for n in range(len(parts) + 1):
        file = '/'.join(['/sys/fs/cgroup', *parts[:n], 'memory.max'])
        limit = output(['sh', '-c', 'cat "$0" 2>/dev/null || echo max', file]).strip()
        memory = min(memory, int(limit)) if limit != 'max' else memory
    return memory


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--twk', default=os.environ.get('TWK', f'{ROOT}/target/twk'))
    p.add_argument('--builds', default='O0,O2')
    args = p.parse_args()
    failed = 0

    def expect(name, got, want):
        nonlocal failed
        failed += got != want
        print(f'{"ok" if got == want else "FAILED":7}{name}' + ('' if got == want else f': {got}, wanted {want}'), flush=True)

    with tempfile.TemporaryDirectory() as folder:
        def build(source, name, options, runtime=HERE):
            subprocess.run([f'{runtime}/build.sh', f'{HERE}/{source}', '-o', f'{folder}/{name}', *options],
                           check=True, env={**os.environ, 'TWK': args.twk})
            return f'{folder}/{name}'

        limit = build('system/group_limit.c', 'group_limit', ['-O2', '-DTW_NEVER_FREE'])
        there = str(usable_processors())
        cases = [*((f'memory with {name}', files, want, 'memory') for name, files, want in GROUPS),
                 *((f'processors with {name}', files, there if want is None else str(min(want, int(there))), 'processors') for name, files, want in SHARES)]
        for i, (name, files, want, what) in enumerate(cases):
            os.makedirs(f'{folder}/{i}')
            for file, text in files.items():
                path = f'{folder}/{i}/{file}'
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, 'w') as f:
                    f.write(text)
            expect(name, output([limit, f'{folder}/{i}', what]).strip(), want)
        if share := os.environ.get('NATIVE_PROCESSORS'):
            expect('processors that the container has', output([limit, '/', 'processors']).strip(), share)
        if LINUX:
            expect('processors that the process is kept on', output(['taskset', '-c', '0', limit, f'{folder}/none', 'processors']).strip(), '1')

        registers = build('system/registers.c', 'registers', ['-O2', '-DTW_NEVER_FREE'])
        expect('registers that the collector does not see', output([registers]).split(), ['end'])

        given_back = build('system/given_back.c', 'given_back', ['-O2', '-DTW_NEVER_FREE'])
        expect('memory that is given back', output([given_back]), 'end\n')
        for i, (name, text, instead, message) in enumerate(GIVEN_BACK_MISTAKES):
            copy = f'{folder}/mistake_{i}'
            os.makedirs(f'{copy}/system')
            for file in [*RUNTIME, 'system/given_back.c']:
                shutil.copy(f'{HERE}/{file}', f'{copy}/{file}')
            with open(f'{copy}/twinkle.c') as f:
                source = f.read()
            expect(f'the place of the mistake: {name}', source.count(text), 1)
            with open(f'{copy}/twinkle.c', 'w') as f:
                f.write(source.replace(text, instead))
            subprocess.run([f'{copy}/build.sh', f'{copy}/system/given_back.c', '-o', f'{copy}/exe', '-O2', '-DTW_NEVER_FREE'],
                           check=True, env={**os.environ, 'TWK': args.twk})
            expect(f'mistake: {name}', message in output([f'{copy}/exe']), True)

        for build_name in args.builds.split(','):
            nan = build('system/nan.tw', f'nan_{build_name}', BUILDS[build_name])
            expect(f'{build_name} each NaN of a calculation has the same bits', set(output([nan]).split()), {str(NAN)})

            endless = build('system/endless_recursion.tw', f'endless_{build_name}', BUILDS[build_name])
            if ROSETTA and outcome(natively([endless])) == ROSETTA_ENDS_IT:
                other = f'{folder}/other_start_{build_name}'
                expect(f'{build_name} another start of the stack', copy_of_runtime(other, 'twinkle_processor.h', *OTHER_START), None)
                endless = build('system/endless_recursion.tw', f'endless_{build_name}', BUILDS[build_name], other)
            expect(f'{build_name} endless recursion', outcome(natively([endless])), (b'before\n', 'stack overflow', 1))
            if LINUX:
                # The first stack comes before the heap.
                for kilobytes, error in [('1000000', 'no address space for the stack'),
                                         ('4000000', 'no address space for the collector (a smaller TW_HEAP_MB needs less)')]:
                    little = ['sh', '-c', 'ulimit -v "$1"; exec "$0"', nan, kilobytes]
                    expect(f'{build_name} too little address space, {kilobytes} KB',
                           outcome(natively(little), {'TW_HEAP_MB': '2000'}), (b'', error, 1))

        environment = {k: v for k, v in os.environ.items() if k != 'TW_HEAP_MB'}
        run = subprocess.run(natively([nan]), capture_output=True, text=True, env={**environment, 'TW_GC_STATS': '1'})
        size = re.search(r'MB of (\d+)$', run.stderr, re.M)
        expect('the heap has half of the memory', int(size[1]) if size else run.stderr, usable_memory() // 2 >> 20)
    print(f'{failed} failed')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
